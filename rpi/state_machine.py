# =============================================================================
# state_machine.py — JunkVend Core Transaction State Machine
# =============================================================================
# This is the "brain" of the vending machine. It manages the entire lifecycle
# of a single deposit transaction using a finite state machine (FSM).
#
# STATES:
#   IDLE          → Machine is waiting. Screen shows "Welcome / Scan ID".
#   SCANNING_ID   → QR scanner is active, waiting for QCitizen ID.
#   ID_VERIFIED   → Citizen found in DB. Showing "Hello, <Name>!".
#   WAITING_BOTTLE→ Machine is waiting for the resident to insert a bottle.
#   CLASSIFYING   → AI camera is analyzing the inserted bottle.
#   WEIGHING      → Load cell is measuring bottle weight.
#   PROCESSING    → Decision made; crediting account, actuating servo.
#   PRINTING      → Printing thermal receipt.
#   COMPLETE      → Transaction done. Showing summary. Returning to IDLE.
#   REJECTED      → Bottle was rejected. Showing reason. Returning to IDLE.
#   ERROR         → A hardware or network fault occurred.
# =============================================================================

import time
import datetime
import uuid
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import PAYOUT_RATES, CONFIDENCE_THRESHOLD, BIN_ALERT_THRESHOLD_PERCENT
from hardware.controller import HardwareController
from cloud.supabase_client import SupabaseClient
from store import store as data_store
from events import bus


# ─────────────────────────────────────────────
# Machine States
# ─────────────────────────────────────────────
class State:
    IDLE           = "IDLE"
    SCANNING_ID    = "SCANNING_ID"
    ID_VERIFIED    = "ID_VERIFIED"
    WAITING_BOTTLE = "WAITING_BOTTLE"
    CLASSIFYING    = "CLASSIFYING"
    WEIGHING       = "WEIGHING"
    PROCESSING     = "PROCESSING"
    PRINTING       = "PRINTING"
    COMPLETE       = "COMPLETE"
    REJECTED       = "REJECTED"
    ERROR          = "ERROR"


class JunkVendMachine:
    """
    JunkVend Finite State Machine.
    Call machine.run() to start the main event loop.
    """

    def __init__(self):
        self.hw     = HardwareController()
        self.cloud  = SupabaseClient()
        self.state  = State.IDLE

        # Current transaction context (cleared at the start of each transaction)
        self.ctx = {}

        data_store.update_telemetry(fsm_state=State.IDLE, status="ONLINE")
        bus.publish({"type": "update"})

        print("\n" + "=" * 50)
        print("  JunkVend — Smart Reverse Vending Machine")
        print("  MATA Compound, Barangay Culiat, QC")
        print("=" * 50 + "\n")

    # ─────────────────────────────────────────────
    # MAIN EVENT LOOP
    # ─────────────────────────────────────────────

    def run(self):
        """Starts the main state machine loop. Runs indefinitely."""
        print(f"[FSM] Machine started. Initial state: {self.state}\n")
        while True:
            try:
                self._step()
            except KeyboardInterrupt:
                print("\n[FSM] Shutdown signal received. Goodbye!")
                break
            except Exception as e:
                print(f"[FSM] ❌ Unhandled error: {e}")
                self._transition(State.ERROR)
                time.sleep(3)
                self._transition(State.IDLE)

    def _step(self):
        """Executes one step of the state machine based on the current state."""

        if self.state == State.IDLE:
            self._handle_idle()

        elif self.state == State.SCANNING_ID:
            self._handle_scanning_id()

        elif self.state == State.ID_VERIFIED:
            self._handle_id_verified()

        elif self.state == State.WAITING_BOTTLE:
            self._handle_waiting_bottle()

        elif self.state == State.CLASSIFYING:
            self._handle_classifying()

        elif self.state == State.WEIGHING:
            self._handle_weighing()

        elif self.state == State.PROCESSING:
            self._handle_processing()

        elif self.state == State.PRINTING:
            self._handle_printing()

        elif self.state == State.COMPLETE:
            self._handle_complete()

        elif self.state == State.REJECTED:
            self._handle_rejected()

        elif self.state == State.ERROR:
            self._handle_error()

    # ─────────────────────────────────────────────
    # STATE HANDLERS
    # ─────────────────────────────────────────────

    def _handle_idle(self):
        """IDLE: Reset context, display welcome screen, wait for resident."""
        self._reset_context()
        print(f"\n[{State.IDLE}] 👋 Welcome! Ready to accept recyclable bottles.")
        print("          Scan your QCitizen ID to begin...")
        self._notify_ui("IDLE", {"message": "Scan your QCitizen ID to begin"})
        time.sleep(1)
        self._transition(State.SCANNING_ID)

    def _handle_scanning_id(self):
        """SCANNING_ID: Activate the QR scanner and wait for a valid scan."""
        print(f"\n[{State.SCANNING_ID}] 🪪 Waiting for QCitizen ID QR scan...")
        self._notify_ui("SCANNING_ID", {"message": "Hold your QCitizen ID over the scanner"})

        qcitizen_id = self.hw.scan_qr_code()

        if not qcitizen_id:
            print("[SCANNING_ID] No scan detected. Retrying...")
            time.sleep(1)
            return

        # Look up the citizen: local ledger first, cloud as source/fallback
        citizen = data_store.get_citizen(qcitizen_id)

        if not citizen:
            cloud_citizen = self.cloud.get_citizen(qcitizen_id)
            if cloud_citizen:
                citizen = data_store.upsert_citizen(cloud_citizen)

        if not citizen:
            print(f"[SCANNING_ID] ? QCitizen ID '{qcitizen_id}' not found in database.")
            self._notify_ui("ERROR", {"message": "QCitizen ID not recognized. Please register at the Barangay Hall."})
            time.sleep(3)
            self._transition(State.IDLE)
            return

        # Store citizen context for this transaction
        self.ctx["citizen"] = citizen
        print(f"[SCANNING_ID] ✅ Citizen verified: {citizen['name']} | Balance: PHP {citizen['balance']:.2f}")
        self._transition(State.ID_VERIFIED)

    def _handle_id_verified(self):
        """ID_VERIFIED: Greet the citizen and prompt them to insert a bottle."""
        citizen = self.ctx["citizen"]
        self._notify_ui("ID_VERIFIED", {
            "citizen_name": citizen["name"],
            "balance": citizen["balance"],
            "message": f"Hello, {citizen['name'].split()[0]}! Insert a bottle to begin."
        })
        print(f"\n[{State.ID_VERIFIED}] Hello, {citizen['name']}!")
        print(f"           Current Balance: PHP {citizen['balance']:.2f}")
        time.sleep(2)
        self._transition(State.WAITING_BOTTLE)

    def _handle_waiting_bottle(self):
        """WAITING_BOTTLE: Poll the IR sensor for a bottle in the cradle."""
        print(f"\n[{State.WAITING_BOTTLE}] ⏳ Waiting for bottle insertion...")
        self._notify_ui("WAITING_BOTTLE", {"message": "Insert your clean, empty PET bottle"})

        # Poll the IR sensor until a bottle is detected (or timeout)
        timeout = 30    # seconds
        start   = time.time()
        while time.time() - start < timeout:
            if self.hw.is_bottle_in_cradle():
                print("[WAITING_BOTTLE] 🍶 Bottle detected in cradle!")
                time.sleep(0.5)  # Let it settle
                self._transition(State.CLASSIFYING)
                return
            time.sleep(0.5)

        # Timeout — return to idle
        print("[WAITING_BOTTLE] ⏰ Timeout. No bottle inserted. Returning to IDLE.")
        self._transition(State.IDLE)

    def _handle_classifying(self):
        """CLASSIFYING: Run the AI camera classifier on the bottle."""
        print(f"\n[{State.CLASSIFYING}] 🤖 Scanning and classifying bottle...")
        self._notify_ui("CLASSIFYING", {"message": "Scanning your bottle..."})

        result = self.hw.capture_and_classify()

        class_name   = result["class_name"]
        confidence   = result["confidence"]

        # Reject non-PET items
        if class_name == "non_pet":
            self.ctx["reject_reason"] = "Object is not a recyclable PET plastic bottle."
            self.ctx["model_class"] = class_name
            print(f"[CLASSIFYING] ? Rejected: non-PET object detected ({confidence*100:.1f}%)")
            self._record_rejection("non_pet", 0.0, self.ctx["reject_reason"])
            self._transition(State.REJECTED)
            return

        # Reject if confidence is too low (unsure what it is)
        if class_name == "empty_cradle" or confidence < CONFIDENCE_THRESHOLD:
            self.ctx["reject_reason"] = "Could not identify the bottle. Please try again."
            self.ctx["model_class"] = class_name
            print(f"[CLASSIFYING] ? Low confidence or empty cradle ({confidence*100:.1f}%)")
            if class_name != "empty_cradle":
                self._record_rejection("unknown", 0.0, self.ctx["reject_reason"])
            self._transition(State.REJECTED)
            return

        # Valid PET bottle classified
        self.ctx["bottle_category"] = class_name
        self.ctx["model_class"]     = class_name
        self.ctx["ai_confidence"]   = confidence
        print(f"[CLASSIFYING] ✅ Accepted: {class_name} ({confidence*100:.1f}% confidence)")
        self._transition(State.WEIGHING)

    def _handle_weighing(self):
        """WEIGHING: Measure bottle weight and validate against fraud thresholds."""
        category = self.ctx["bottle_category"]
        print(f"\n[{State.WEIGHING}] ⚖️  Measuring weight for: {category}")
        self._notify_ui("WEIGHING", {"message": "Checking bottle weight..."})

        weight = self.hw.read_weight(category)
        self.ctx["weight_g"] = weight

        # Validate weight against tolerance table
        is_valid = self.hw.validate_weight(category, weight)

        if not is_valid:
            self.ctx["reject_reason"] = (
                "Bottle appears to contain liquid or foreign objects. "
                "Please empty the bottle before depositing."
            )
            self._record_rejection(category, weight, self.ctx["reject_reason"])
            print(f"[WEIGHING] ❌ Weight validation FAILED: {weight}g for {category}")
            self.hw.reject_bottle()
            self._transition(State.REJECTED)
            return

        print(f"[WEIGHING] ✅ Weight OK: {weight}g for {category}")
        self._transition(State.PROCESSING)

    def _handle_processing(self):
        """PROCESSING: Credit the citizen's account and actuate the sorting gate."""
        citizen  = self.ctx["citizen"]
        category = self.ctx["bottle_category"]
        weight   = self.ctx["weight_g"]

        current = data_store.get_citizen(citizen["qcitizen_id"]) or citizen
        credit_amount = PAYOUT_RATES.get(category, 0.00)

        print(f"\n[{State.PROCESSING}] ?? Crediting PHP {credit_amount:.2f} to {current['name']}")

        # Generate transaction reference number
        ref_no = f"JV-{datetime.datetime.now().strftime('%Y%m%d')}-{str(uuid.uuid4())[:6].upper()}"
        tx = data_store.add_deposit(
            qcitizen_id=current["qcitizen_id"],
            citizen_name=current["name"],
            category=category,
            weight_g=weight,
            payout=credit_amount,
            status="accepted",
            reference_no=ref_no,
            model_class=self.ctx.get("model_class"),
        )
        new_balance = tx["new_balance"]

        self.ctx["reference_no"]   = ref_no
        self.ctx["credited_amount"] = credit_amount
        self.ctx["new_balance"]    = new_balance
        self.ctx["citizen"]        = {**current, "balance": new_balance}

        print(f"            New Balance: PHP {new_balance:.2f}")
        self._notify_ui("PROCESSING", {
            "message": f"Credited PHP {credit_amount:.2f}!",
            "credited_amount": credit_amount,
            "new_balance": new_balance
        })

        # Mirror the transaction and balance to the cloud (mock or Supabase)
        self.cloud.record_transaction({
            "citizen_id":       current["qcitizen_id"],
            "bottle_category":  category,
            "weight_g":         weight,
            "credited_amount":  credit_amount,
            "new_balance":      new_balance,
            "reference_no":     ref_no,
        })
        self.cloud.update_balance(current["qcitizen_id"], new_balance)

        # Physically route the bottle into storage
        self.hw.accept_bottle()

        # Check bin fill level and alert if needed
        self._check_bin_level()

        bus.publish({"type": "update"})
        self._transition(State.PRINTING)

    def _handle_printing(self):
        """PRINTING: Print the thermal receipt."""
        print(f"\n[{State.PRINTING}] 🧾 Printing receipt...")
        citizen = self.ctx["citizen"]

        receipt_data = {
            "citizen_id":      citizen["qcitizen_id"],
            "citizen_name":    citizen["name"],
            "bottle_category": self.ctx["bottle_category"],
            "weight_g":        self.ctx["weight_g"],
            "credited_amount": self.ctx["credited_amount"],
            "new_balance":     self.ctx["new_balance"],
            "reference_no":    self.ctx["reference_no"],
            "timestamp":       datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

        self.hw.print_receipt(receipt_data)
        self._transition(State.COMPLETE)

    def _handle_complete(self):
        """COMPLETE: Show success screen briefly, then return to IDLE."""
        print(f"\n[{State.COMPLETE}] ✅ Transaction complete! Returning to IDLE in 5 seconds...")
        self._notify_ui("COMPLETE", {
            "message": "Thank you for recycling!",
            "credited_amount": self.ctx.get("credited_amount", 0),
            "new_balance":     self.ctx.get("new_balance", 0)
        })
        time.sleep(5)
        self._transition(State.IDLE)

    def _handle_rejected(self):
        """REJECTED: Show rejection reason and return the bottle to the user."""
        reason = self.ctx.get("reject_reason", "This item cannot be accepted.")
        print(f"\n[{State.REJECTED}] ❌ Bottle rejected: {reason}")
        self._notify_ui("REJECTED", {"message": reason})

        # If bottle is still in cradle (not yet physically ejected), reject it now
        self.hw.reject_bottle()
        time.sleep(4)
        self._transition(State.IDLE)

    def _handle_error(self):
        """ERROR: A critical error occurred. Display error screen."""
        print(f"\n[{State.ERROR}] 🔴 Machine error. Restarting in 5 seconds...")
        self._notify_ui("ERROR", {"message": "Machine error. Please try again in a moment."})
        time.sleep(5)

    # ─────────────────────────────────────────────
    # HELPERS
    # ─────────────────────────────────────────────

    def _transition(self, new_state: str):
        """Moves the FSM to a new state."""
        print(f"[FSM] ── {self.state} → {new_state}")
        self.state = new_state
        data_store.update_telemetry(fsm_state=new_state)
        bus.publish({"type": "status", "state": new_state})

    def _reset_context(self):
        """Clears the transaction context for a fresh transaction."""
        self.ctx = {
            "citizen":          None,
            "bottle_category":  None,
            "weight_g":         None,
            "credited_amount":  None,
            "new_balance":      None,
            "reference_no":     None,
            "reject_reason":    None,
            "model_class":      None,
        }

    def _record_rejection(self, category, weight_g, reason):
        citizen = self.ctx.get("citizen")
        if not citizen:
            return
        ref_no = f"JV-{datetime.datetime.now().strftime('%Y%m%d')}-{str(uuid.uuid4())[:6].upper()}"
        data_store.add_deposit(
            qcitizen_id=citizen["qcitizen_id"],
            citizen_name=citizen["name"],
            category=category,
            weight_g=weight_g,
            payout=0.0,
            status="rejected",
            reference_no=ref_no,
            model_class=self.ctx.get("model_class"),
            reason=reason,
        )
        self.ctx["reference_no"] = ref_no
        print(f"[LEDGER] Rejected attempt recorded: {ref_no}")
        bus.publish({"type": "update"})

    def _check_bin_level(self):
        """Reads the ultrasonic sensor and sends an SMS alert if bin is nearly full."""
        fill_pct = self.hw.read_bin_fill_percent()
        raised = data_store.update_telemetry(
            fill_pct=fill_pct,
            distance_cm=round(60.0 * (1 - fill_pct / 100.0), 1),
        )
        print(f"[FSM] 📦 Bin fill level: {fill_pct}%")

        if raised:
            print(f"[FSM] 🚨 Bin is {fill_pct}% full! Sending SMS alert to barangay...")
            self._send_sms_alert(fill_pct)

    def _send_sms_alert(self, fill_pct: float):
        """Sends an SMS alert via Semaphore API (Philippine SMS)."""
        from config import SEMAPHORE_API_KEY, BARANGAY_CONTACT_NUMBER
        import requests

        if SEMAPHORE_API_KEY == "your-semaphore-api-key":
            print("[SMS] ℹ️  Semaphore API key not configured. Skipping SMS (mock).")
            return

        message = (
            f"JunkVend Alert: Storage bin at MATA Compound is {fill_pct:.0f}% full. "
            "Please collect the recyclables. — JunkVend System"
        )
        try:
            response = requests.post("https://api.semaphore.co/api/v4/messages", data={
                "apikey":     SEMAPHORE_API_KEY,
                "number":     BARANGAY_CONTACT_NUMBER,
                "message":    message,
                "sendername": "JUNKVENDQC"
            }, timeout=10)
            if response.status_code == 200:
                print(f"[SMS] ✅ Alert sent to {BARANGAY_CONTACT_NUMBER}")
            else:
                print(f"[SMS] ❌ SMS failed: {response.text}")
        except Exception as e:
            print(f"[SMS] ❌ SMS error: {e}")

    def _notify_ui(self, state: str, data: dict):
        """
        Sends a state update to the Kiosk UI via WebSocket.
        The UI reads this and updates the on-screen display instantly.
        (In this version, just prints to console.)
        """
        import json
        payload = json.dumps({"state": state, "data": data})
        bus.publish({"type": "kiosk", "state": state, "data": data})
        print(f"[UI] 📤 → {payload}")
