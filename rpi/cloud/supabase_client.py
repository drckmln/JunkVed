# =============================================================================
# cloud/supabase_client.py — Supabase Cloud Database Client
# =============================================================================
# Handles all cloud operations:
#   - Citizen lookup and balance updates
#   - Transaction recording
#   - Machine heartbeat / status reporting
#   - Offline fallback to SQLite when internet is unavailable
# =============================================================================

import sys
import os
import datetime
import threading
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import SUPABASE_URL, SUPABASE_SERVER_KEY, USE_MOCK_HARDWARE, MACHINE_ID


# ─────────────────────────────────────────────
# MOCK CITIZENS DATABASE (used when Supabase is not configured yet)
# ─────────────────────────────────────────────
MOCK_CITIZENS_DB = {
    "QC-2024-001928": {"qcitizen_id": "QC-2024-001928", "name": "Maria Santos",   "balance": 12.50, "contact": "09171234567"},
    "QC-2024-004471": {"qcitizen_id": "QC-2024-004471", "name": "Juan dela Cruz", "balance":  5.00, "contact": "09281234567"},
    "QC-2024-009823": {"qcitizen_id": "QC-2024-009823", "name": "Ana Reyes",      "balance":  0.00, "contact": "09391234567"},
}

MOCK_TRANSACTIONS = []   # In-memory transaction log for mock mode


class SupabaseClient:
    """
    Supabase cloud database client.
    Falls back to an in-memory mock database when:
      - USE_MOCK_HARDWARE = True, OR
      - SUPABASE_URL is not yet configured
    """

    def __init__(self):
        self.enabled = not USE_MOCK_HARDWARE and "your-project-id" not in SUPABASE_URL and SUPABASE_SERVER_KEY not in (
            "", "your-supabase-anon-key"
        )
        self._stop = threading.Event()
        self._is_mock = not self.enabled
        self._db = dict(MOCK_CITIZENS_DB) if USE_MOCK_HARDWARE else {}

        if USE_MOCK_HARDWARE:
            print("[CLOUD] ☁️  Running with MOCK DATABASE (no Supabase connection needed).")
        elif self.enabled:
            self._init_supabase()
        else:
            print("[CLOUD] Supabase not configured; using the local ledger.")

    def _init_supabase(self):
        """Initializes the real Supabase client."""
        try:
            from supabase import ClientOptions, create_client
            self.client = create_client(SUPABASE_URL, SUPABASE_SERVER_KEY, options=ClientOptions(postgrest_client_timeout=3))
            print("[CLOUD] Supabase sync configured.")
            self._is_mock = False
        except Exception as e:
            print(f"[CLOUD] ❌ Supabase connection failed: {e}. Falling back to offline mode.")
            self._is_mock = True
            self.enabled = False

    def start_sync(self, ledger):
        if not self.enabled:
            return

        def sync_loop():
            while not self._stop.is_set():
                try:
                    for row in ledger.unsynced_deposits():
                        if self._stop.is_set():
                            return
                        self.client.table("transactions").upsert({
                            "reference_no": row["reference_no"], "machine_id": row["machine_id"],
                            "citizen_id": row["qcitizen_id"], "bottle_category": row["category"],
                            "weight_g": row["weight_g"], "unit_value": row["unit_value"],
                            "credited_amount": row["payout"], "new_balance": row["balance_after"],
                            "timestamp": datetime.datetime.fromisoformat(row["created_at"]).astimezone().isoformat(),
                        }, on_conflict="reference_no").execute()
                        ledger.mark_deposit_synced(row["reference_no"])
                    for row in ledger.unsynced_balances():
                        if self._stop.is_set():
                            return
                        self.client.table("citizens").upsert({
                            "qcitizen_id": row["qcitizen_id"], "name": row["name"], "balance": row["balance"],
                        }, on_conflict="qcitizen_id").execute()
                        ledger.mark_balance_synced(row["qcitizen_id"], row["balance"])
                    status = ledger.get_state()
                    self.client.table("machines").upsert({
                        "id": MACHINE_ID, "storage_fill_level": float(status.get("bin_fill_pct", 0)),
                        "status": status.get("status", "OFFLINE"), "last_ping": datetime.datetime.now().astimezone().isoformat(),
                        "collection_needed": status.get("collection_due") == "1",
                    }, on_conflict="id").execute()
                    for row in ledger.unsynced_reports():
                        if self._stop.is_set():
                            return
                        row["created_at"] = datetime.datetime.fromisoformat(row["created_at"]).astimezone().isoformat()
                        self.client.table("kiosk_events").upsert(row, on_conflict="event_id").execute()
                        ledger.mark_report_synced(row["event_id"])
                except Exception as exc:
                    print(f"[CLOUD] Sync pending; retrying in 15s ({type(exc).__name__}).")
                self._stop.wait(15)

        threading.Thread(target=sync_loop, name="JunkVendCloudSync", daemon=True).start()

    def stop_sync(self):
        self._stop.set()

    # ─────────────────────────────────────────────
    # CITIZEN OPERATIONS
    # ─────────────────────────────────────────────

    def get_citizen(self, qcitizen_id: str) -> dict | None:
        """
        Fetches citizen data by QCitizen ID.
        Returns None if citizen is not found.
        """
        if self._is_mock:
            citizen = self._db.get(qcitizen_id)
            if citizen:
                print(f"[CLOUD] 👤 Mock DB lookup: {qcitizen_id} → Found ({citizen['name']})")
            else:
                print(f"[CLOUD] 👤 Mock DB lookup: {qcitizen_id} → Not found")
            return citizen

        try:
            response = self.client.table("citizens").select("*").eq("qcitizen_id", qcitizen_id).execute()
            if response.data:
                return response.data[0]
            return None
        except Exception as e:
            print(f"[CLOUD] ❌ get_citizen error: {e}")
            return self._db.get(qcitizen_id)  # Fallback to cache

    def update_balance(self, qcitizen_id: str, new_balance: float) -> bool:
        """Updates the citizen's balance in the database."""
        if self._is_mock:
            if qcitizen_id in self._db:
                self._db[qcitizen_id]["balance"] = new_balance
                print(f"[CLOUD] 💰 Mock DB updated balance for {qcitizen_id}: PHP {new_balance:.2f}")
            return True

        try:
            self.client.table("citizens").update({"balance": new_balance}).eq("qcitizen_id", qcitizen_id).execute()
            print(f"[CLOUD] ✅ Balance updated in Supabase: {qcitizen_id} → PHP {new_balance:.2f}")
            return True
        except Exception as e:
            print(f"[CLOUD] ❌ update_balance error: {e}")
            return False

    # ─────────────────────────────────────────────
    # TRANSACTION RECORDING
    # ─────────────────────────────────────────────

    def record_transaction(self, data: dict) -> bool:
        """
        Saves a deposit transaction to the database.
        Expected data keys: citizen_id, bottle_category, weight_g,
                           credited_amount, new_balance, reference_no
        """
        transaction = {
            **data,
            "timestamp":  datetime.datetime.now().isoformat(),
            "machine_id": MACHINE_ID,
        }

        if self._is_mock:
            MOCK_TRANSACTIONS.append(transaction)
            print(f"[CLOUD] 📝 Mock transaction recorded: {data['reference_no']} | PHP {data['credited_amount']:.2f}")
            self._print_transaction_log()
            return True

        try:
            self.client.table("transactions").insert(transaction).execute()
            print(f"[CLOUD] ✅ Transaction saved to Supabase: {data['reference_no']}")
            return True
        except Exception as e:
            print(f"[CLOUD] ❌ record_transaction error: {e}")
            # Save to offline SQLite instead
            from cloud.offline_store import OfflineStore
            OfflineStore().save_transaction(transaction)
            return False

    # ─────────────────────────────────────────────
    # MACHINE STATUS REPORTING
    # ─────────────────────────────────────────────

    def update_machine_status(self, fill_level: float, status: str = "ONLINE"):
        """Reports machine fill level and status to the cloud dashboard."""
        if self._is_mock:
            print(f"[CLOUD] 📡 Mock machine heartbeat: Fill={fill_level}% | Status={status}")
            return

        try:
            self.client.table("machines").update({
                "storage_fill_level": fill_level,
                "status":            status,
                "last_ping":         datetime.datetime.now().isoformat(),
            }).eq("id", MACHINE_ID).execute()
        except Exception as e:
            print(f"[CLOUD] ❌ update_machine_status error: {e}")

    # ─────────────────────────────────────────────
    # DEBUG HELPERS
    # ─────────────────────────────────────────────

    def _print_transaction_log(self):
        print(f"\n[CLOUD] 📋 Transaction Log ({len(MOCK_TRANSACTIONS)} total):")
        for t in MOCK_TRANSACTIONS[-5:]:  # Show last 5 only
            print(f"         ➜ [{t['timestamp'][:19]}] {t['citizen_id']} | "
                  f"{t['bottle_category']} | PHP {t['credited_amount']:.2f} | Ref: {t['reference_no']}")
        print()
