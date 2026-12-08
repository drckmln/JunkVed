"""Optional Supabase mirror of the local JunkVend ledger."""

from datetime import datetime
from threading import Event, Thread

from config import MACHINE_ID, SUPABASE_SERVER_KEY, SUPABASE_URL, USE_MOCK_HARDWARE


SYNC_INTERVAL_SECONDS = 15


def _cloud_timestamp(value):
    return datetime.fromisoformat(value).astimezone().isoformat()


class SupabaseClient:
    def __init__(self):
        self.client = None
        self._stop = Event()
        if USE_MOCK_HARDWARE or "your-project-id" in SUPABASE_URL or SUPABASE_SERVER_KEY in (
            "", "your-supabase-anon-key"
        ):
            return

        try:
            from supabase import ClientOptions, create_client

            self.client = create_client(
                SUPABASE_URL, SUPABASE_SERVER_KEY,
                options=ClientOptions(postgrest_client_timeout=3),
            )
            print("[CLOUD] Supabase sync configured.")
        except Exception as exc:
            print(f"[CLOUD] Supabase unavailable ({type(exc).__name__}); using the local ledger.")

    def get_citizen(self, qcitizen_id: str) -> dict | None:
        """Look up a resident missing from the local ledger, if configured."""
        if self.client is None:
            return None
        try:
            result = self.client.table("citizens").select("*").eq("qcitizen_id", qcitizen_id).execute()
            return result.data[0] if result.data else None
        except Exception as exc:
            print(f"[CLOUD] Citizen lookup unavailable ({type(exc).__name__}).")
            return None

    def start_sync(self, ledger):
        if self.client is not None:
            Thread(target=self._sync_loop, args=(ledger,), name="JunkVendCloudSync", daemon=True).start()

    def stop_sync(self):
        self._stop.set()

    def _sync_loop(self, ledger):
        while not self._stop.is_set():
            try:
                self._sync_once(ledger)
            except Exception as exc:
                print(f"[CLOUD] Sync pending; retrying in {SYNC_INTERVAL_SECONDS}s ({type(exc).__name__}).")
            self._stop.wait(SYNC_INTERVAL_SECONDS)

    def _upsert(self, table, key, row):
        self.client.table(table).upsert(row, on_conflict=key).execute()

    def _sync_once(self, ledger):
        for row in ledger.unsynced_deposits():
            if self._stop.is_set():
                return
            self._upsert("transactions", "reference_no", {
                "reference_no": row["reference_no"], "machine_id": row["machine_id"],
                "citizen_id": row["qcitizen_id"], "bottle_category": row["category"],
                "weight_g": row["weight_g"], "unit_value": row["unit_value"],
                "credited_amount": row["payout"], "new_balance": row["balance_after"],
                "timestamp": _cloud_timestamp(row["created_at"]),
            })
            ledger.mark_deposit_synced(row["reference_no"])

        for row in ledger.unsynced_balances():
            if self._stop.is_set():
                return
            self._upsert("citizens", "qcitizen_id", row)
            ledger.mark_balance_synced(row["qcitizen_id"], row["balance"])

        if self._stop.is_set():
            return
        status = ledger.get_state()
        self._upsert("machines", "id", {
            "id": MACHINE_ID, "storage_fill_level": float(status.get("bin_fill_pct", 0)),
            "status": status.get("status", "OFFLINE"), "last_ping": datetime.now().astimezone().isoformat(),
            "collection_needed": status.get("collection_due") == "1",
        })

        for row in ledger.unsynced_reports():
            if self._stop.is_set():
                return
            self._upsert("kiosk_events", "event_id", {**row, "created_at": _cloud_timestamp(row["created_at"])})
            ledger.mark_report_synced(row["event_id"])
