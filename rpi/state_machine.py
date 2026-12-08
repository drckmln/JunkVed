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
import math
import threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import PAYOUT_RATES, CONFIDENCE_THRESHOLD, BIN_STOP_PERCENT, BIN_POLL_SECONDS, MACHINE_ID
from hardware.controller import HardwareController
from cloud.supabase_client import SupabaseClient
from store import store as data_store
from events import bus
import runtime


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
    PAUSED         = "PAUSED"


class JunkVendMachine:
    """
    JunkVend Finite State Machine.
    Call machine.run() to start the main event loop.
    """

    def __init__(self):
        self.hw     = HardwareController()
        self.mock = self.hw.mock
        self.cloud  = SupabaseClient()
        self.state  = State.IDLE
        self.last_bin_poll = float("-inf")
        self.fill_pct = None
        self.halted = False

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
        if not self.mock:
            self.cloud.start_sync(data_store)
        try:
            while True:
                try:
                    self._step()
                except Exception as exc:
                    print(f"[FSM] Hardware/transaction error: {exc}")
                    self.halted = not self.mock
                    self._transition(State.ERROR)
                    self._notify_ui("ERROR", {"message": "Machine needs attention. Please notify the operator."})
        except KeyboardInterrupt:
            print("\n[FSM] Shutdown signal received. Goodbye!")
        finally:
            self.cloud.stop_sync()
            self.hw.close()
            data_store.update_telemetry(status="OFFLINE")
            self._notify_ui("OFFLINE", {"message": "Kiosk controller stopped"})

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

        elif self.state == State.PAUSED:
            self._handle_paused()

    # ─────────────────────────────────────────────
    # STATE HANDLERS
    # ─────────────────────────────────────────────

    def _handle_idle(self):
        """IDLE: Reset context, display welcome screen, wait for resident."""
        self._reset_context()
        if not self.mock:
            if data_store.pending_routes():
                raise RuntimeError("Unsettled routing attempt: check the physical bottle and use the operator tool")
            self._poll_bin()
            if self.fill_pct >= BIN_STOP_PERCENT:
                self._transition(State.PAUSED)
                return
        print(f"\n[{State.IDLE}] 👋 Welcome! Ready to accept recyclable bottles.")
        print("          Scan your QCitizen ID to begin...")
        self._notify_ui("IDLE", {"message": "Scan your QCitizen ID to begin"})
        time.sleep(1)
        self._transition(State.SCANNING_ID)

    def _handle_scanning_id(self):
        """SCANNING_ID: Activate the QR scanner and wait for a valid scan."""
        if not self.mock:
            self._poll_bin()
            if self.fill_pct >= BIN_STOP_PERCENT:
                self._transition(State.PAUSED)
                return
        if runtime.kiosk["state"] != "SCANNING_ID":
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
        self.hw.prepare_empty_cradle()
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
        deadline = time.monotonic() + 30
        next_feed, attempts = time.monotonic(), 0
        while time.monotonic() < deadline:
            if not self.mock:
                self._poll_bin()
                if self.fill_pct >= BIN_STOP_PERCENT:
                    if self.hw.is_bottle_in_cradle():
                        self.ctx["reject_reason"] = "Storage is full. Please take your bottle back."
                        self._transition(State.REJECTED)
                    else:
                        self._transition(State.PAUSED)
                    return
            if self.hw.is_bottle_in_cradle():
                print("[WAITING_BOTTLE] 🍶 Bottle detected in cradle!")
                time.sleep(0.5)  # Let it settle
                self._transition(State.CLASSIFYING)
                return
            if self.hw.feeder_enabled and attempts < 3 and time.monotonic() >= next_feed:
                self.hw.feed_once()
                attempts += 1
                next_feed = time.monotonic() + 2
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
        self.ctx["model_class"] = result.get("raw_class", class_name)

        # Reject non-PET items
        if (class_name not in PAYOUT_RATES or not math.isfinite(confidence)
                or confidence < CONFIDENCE_THRESHOLD or (not self.mock and result.get("eligible") is not True)):
            reason = result.get("reason") or "Could not identify an eligible PET bottle. Please try again."
            self.ctx["reject_reason"] = reason
            print(f"[CLASSIFYING] Rejected: {reason}")
            if class_name != "empty_cradle":
                self._record_rejection("non_pet" if class_name == "non_pet" else "unknown", 0.0, reason)
            self._transition(State.REJECTED)
            return

        # Valid PET bottle classified
        self.ctx["bottle_category"] = class_name
        self.ctx["volume_ml"] = result.get("volume_ml")
        self.ctx["shape"] = result.get("shape")
        print(f"[CLASSIFYING] Matched profile: {self.ctx['model_class']} ({confidence*100:.1f}% confidence)")
        self._transition(State.WEIGHING)

    def _handle_weighing(self):
        """WEIGHING: Measure bottle weight and validate against fraud thresholds."""
        category = self.ctx["bottle_category"]
        print(f"\n[{State.WEIGHING}] ⚖️  Measuring weight for: {category}")
        self._notify_ui("WEIGHING", {"message": "Checking bottle weight...", "category": category,
                                      "volume_ml": self.ctx.get("volume_ml"), "shape": self.ctx.get("shape")})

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
        credit_amount = PAYOUT_RATES[category]

        if not self.mock and self._poll_bin(force=True) >= BIN_STOP_PERCENT:
            self.ctx["reject_reason"] = "Storage is full. Please take your bottle back."
            self._record_rejection(category, weight, self.ctx["reject_reason"])
            self._transition(State.REJECTED)
            return

        # Generate transaction reference number
        ref_no = f"JV-{datetime.datetime.now().strftime('%Y%m%d')}-{str(uuid.uuid4())[:6].upper()}"
        data_store.add_deposit(
            qcitizen_id=current["qcitizen_id"],
            citizen_name=current["name"],
            category=category,
            weight_g=weight,
            payout=0,
            unit_value=credit_amount,
            status="pending",
            reference_no=ref_no,
            model_class=self.ctx.get("model_class"),
        )
        self._notify_ui("PROCESSING", {"message": "Routing your bottle…", "category": category,
                                       "volume_ml": self.ctx.get("volume_ml"), "shape": self.ctx.get("shape"),
                                       "weight_g": weight, "unit_value": credit_amount})
        self.hw.accept_bottle()
        tx = data_store.finalize_route(ref_no, accepted=True)
        new_balance = tx["new_balance"]

        self.ctx["reference_no"]   = ref_no
        self.ctx["credited_amount"] = credit_amount
        self.ctx["new_balance"]    = new_balance
        self.ctx["citizen"]        = {**current, "balance": new_balance}
        self.ctx["timestamp"]      = tx["created_at"]

        print(f"            New Balance: PHP {new_balance:.2f}")
        self._notify_ui("PROCESSING", {
            "message": f"Credited PHP {credit_amount:.2f}!",
            "credited_amount": credit_amount,
            "new_balance": new_balance
        })

        if self.mock:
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
            "timestamp":       self.ctx["timestamp"],
            "machine_id":      MACHINE_ID,
            "unit_value":      PAYOUT_RATES[self.ctx["bottle_category"]],
        }

        try:
            self.hw.print_receipt(receipt_data)
            self.ctx["receipt_printed"] = True
        except Exception as exc:
            self.ctx["receipt_printed"] = False
            print(f"[PRINTER] Credited transaction {self.ctx['reference_no']}; receipt failed: {exc}")
        self._transition(State.COMPLETE)

    def _handle_complete(self):
        """COMPLETE: Show success screen briefly, then return to IDLE."""
        print(f"\n[{State.COMPLETE}] ✅ Transaction complete! Returning to IDLE in 5 seconds...")
        self._notify_ui("COMPLETE", {
            "message": "Thank you for recycling!" if self.ctx["receipt_printed"] else "Credited. Receipt unavailable; check your history.",
            "reference_no": self.ctx["reference_no"],
            "category": self.ctx["bottle_category"],
            "volume_ml": self.ctx.get("volume_ml"),
            "shape": self.ctx.get("shape"),
            "weight_g": self.ctx["weight_g"],
            "unit_value": self.ctx["credited_amount"],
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
        time.sleep(2)
        if not self.halted:
            self._transition(State.IDLE)

    def _handle_paused(self):
        if runtime.kiosk["state"] != "PAUSED":
            self._notify_ui("PAUSED", {"message": "Storage is full. Waiting for collection."})
        if self._poll_bin() < BIN_STOP_PERCENT:
            self._transition(State.IDLE)
        else:
            time.sleep(1)

    # ─────────────────────────────────────────────
    # HELPERS
    # ─────────────────────────────────────────────

    def _transition(self, new_state: str):
        """Moves the FSM to a new state."""
        print(f"[FSM] ── {self.state} → {new_state}")
        self.state = new_state
        status = new_state if new_state in (State.ERROR, State.PAUSED) else "ONLINE"
        data_store.update_telemetry(fsm_state=new_state, status=status)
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

    def _poll_bin(self, *, force=False):
        if force or time.monotonic() - self.last_bin_poll >= BIN_POLL_SECONDS:
            self._check_bin_level()
        return self.fill_pct

    def _check_bin_level(self):
        """Reads the ultrasonic sensor and sends an SMS alert if bin is nearly full."""
        fill_pct, distance_cm = self.hw.read_bin_level()
        raised = data_store.update_telemetry(fill_pct=fill_pct, distance_cm=distance_cm)
        self.fill_pct = fill_pct
        self.last_bin_poll = time.monotonic()
        bus.publish({"type": "update"})
        print(f"[FSM] 📦 Bin fill level: {fill_pct}%")

        if raised:
            print(f"[FSM] 🚨 Bin is {fill_pct}% full! Sending SMS alert to barangay...")
            threading.Thread(target=self._send_sms_alert, args=(fill_pct,), daemon=True).start()

    def _send_sms_alert(self, fill_pct: float):
        """Sends an SMS alert via Semaphore API (Philippine SMS)."""
        from config import SEMAPHORE_API_KEY, BARANGAY_CONTACT_NUMBER
        import requests

        if self.mock or SEMAPHORE_API_KEY in ("", "your-semaphore-api-key") or BARANGAY_CONTACT_NUMBER == "09XXXXXXXXX":
            data_store.update_sms_status("Demo only" if self.mock else "Not configured")
            bus.publish({"type": "update"})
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
            if response.ok and isinstance(response.json(), list) and response.json():
                data_store.update_sms_status("Submitted to SMS gateway")
            else:
                data_store.update_sms_status("SMS delivery request failed")
        except Exception as e:
            print(f"[SMS] Gateway request failed: {type(e).__name__}")
            data_store.update_sms_status("SMS delivery request failed")
        bus.publish({"type": "update"})

    def _notify_ui(self, state: str, data: dict):
        """
        Sends a state update to the Kiosk UI via WebSocket.
        The UI reads this and updates the on-screen display instantly.
        (In this version, just prints to console.)
        """
        import json
        runtime.kiosk = {"state": state, "data": data}
        payload = json.dumps(runtime.kiosk)
        bus.publish({"type": "kiosk", "state": state, "data": data})
        print(f"[UI] 📤 → {payload}")
