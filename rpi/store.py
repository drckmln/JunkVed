import datetime
import json
import os
import random
import sqlite3
import sys
import threading
import uuid
from contextlib import contextmanager
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import (
    BIN_ALERT_THRESHOLD_PERCENT,
    BIN_STOP_PERCENT,
    COLLECTION_EMPTY_PERCENT,
    DEMO_ACTIONS_ENABLED,
    MACHINE_ID,
    PAYOUT_RATES,
    SEED_DEMO_DATA,
    STORE_DB_PATH,
    USE_MOCK_HARDWARE,
    WEIGHT_TOLERANCE,
)

CATEGORY_LABELS = {
    "pet_small": "PET Small",
    "pet_medium": "PET Medium",
    "pet_large": "PET Large",
    "non_pet": "Non-PET",
    "unknown": "Unknown",
}

REWARDS = [
    {"id": "load5", "title": "Mobile Load", "cost": 5.00, "sub": "₱5 airtime, any network",
     "bg": "#e8f1fb", "fg": "#1d4ed8"},
    {"id": "grocery10", "title": "Grocery Voucher", "cost": 10.00, "sub": "₱10 sari-sari store voucher",
     "bg": "#e7f6ef", "fg": "#047857"},
    {"id": "snack3", "title": "Snack Voucher", "cost": 3.00, "sub": "₱3 partner canteen treat",
     "bg": "#fef4e2", "fg": "#b45309"},
    {"id": "school8", "title": "School Supplies", "cost": 8.00, "sub": "Notebook & pens bundle",
     "bg": "#f3ecf9", "fg": "#7d3c98"},
]

LEVELS = [
    (0, "Eco Starter", 100),
    (100, "Eco Saver", 250),
    (250, "Green Champion", 500),
    (500, "Eco Hero", 1000),
    (1000, "Barangay Legend", 2000),
]

SEED_CITIZENS = [
    ("QC-2024-001928", "Maria Santos", "09171234567", 13.50, "2026-01-15"),
    ("QC-2024-004471", "Juan dela Cruz", "09281234567", 6.50, "2026-02-03"),
    ("QC-2024-009823", "Ana Reyes", "09391234567", 2.00, "2026-03-21"),
    ("QC-2024-002055", "Pedro Ramos", "09182223344", 4.50, "2026-04-08"),
    ("QC-2024-006712", "Liza Mendoza", "09295556677", 8.00, "2026-05-19"),
    ("QC-2024-003340", "Carlo Bautista", "09367778899", 3.50, "2026-06-02"),
]

DEFAULT_STATE = {
    "fsm_state": "IDLE",
    "bin_fill_pct": "78.0",
    "distance_cm": "13.2",
    "status": "ONLINE",
    "alert_active": "0",
    "last_update": "",
    "bin_last_read": "",
    "collection_due": "0",
    "sms_status": "Ready",
}


def _now():
    return datetime.datetime.now().replace(microsecond=0).isoformat()


class Store:
    def __init__(self, db_path=None):
        self.db_path = db_path or STORE_DB_PATH
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=10000")
        return conn

    @contextmanager
    def _session(self):
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self):
        with self._lock, self._session() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS citizens (
                    qcitizen_id TEXT PRIMARY KEY,
                    name        TEXT NOT NULL,
                    contact     TEXT,
                    balance     REAL NOT NULL DEFAULT 0,
                    member_since TEXT
                );
                CREATE TABLE IF NOT EXISTS transactions (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    reference_no TEXT UNIQUE NOT NULL,
                    qcitizen_id  TEXT,
                    citizen_name TEXT,
                    category     TEXT,
                    model_class  TEXT,
                    weight_g     REAL DEFAULT 0,
                    payout       REAL DEFAULT 0,
                    status       TEXT NOT NULL,
                    reason       TEXT,
                    created_at   TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS collections (
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    log_id     TEXT UNIQUE NOT NULL,
                    collector  TEXT,
                    volume_l   REAL,
                    weight_kg  REAL,
                    status     TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS alerts (
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind       TEXT NOT NULL,
                    title      TEXT NOT NULL,
                    message    TEXT,
                    created_at TEXT NOT NULL,
                    cleared    INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS redemptions (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    qcitizen_id  TEXT NOT NULL,
                    reward_id    TEXT NOT NULL,
                    reward_title TEXT,
                    cost         REAL NOT NULL,
                    created_at   TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS machine_state (
                    key   TEXT PRIMARY KEY,
                    value TEXT
                );
                CREATE TABLE IF NOT EXISTS reporting_outbox (
                    event_id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    machine_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                """
            )
            for table, fields in {
                "citizens": {"cloud_dirty": "INTEGER DEFAULT 0"},
                "transactions": {"machine_id": "TEXT", "unit_value": "REAL", "balance_after": "REAL", "cloud_synced": "INTEGER DEFAULT 1"},
                "redemptions": {"operator": "TEXT", "reference_no": "TEXT"},
            }.items():
                present = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
                for column, kind in fields.items():
                    if column not in present:
                        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
            for key, value in DEFAULT_STATE.items():
                if not USE_MOCK_HARDWARE:
                    value = {"bin_fill_pct": "0", "distance_cm": "0", "status": "OFFLINE"}.get(key, value)
                conn.execute(
                    "INSERT OR IGNORE INTO machine_state (key, value) VALUES (?, ?)",
                    (key, value),
                )
            conn.execute(
                "UPDATE machine_state SET value = ? WHERE key = 'last_update' AND value = ''",
                (_now(),),
            )
            count = conn.execute("SELECT COUNT(*) FROM citizens").fetchone()[0]
            if count == 0 and SEED_DEMO_DATA:
                self._seed(conn)
            conn.commit()

    def _seed(self, conn):
        now = datetime.datetime.now()
        for cid, name, contact, balance, since in SEED_CITIZENS:
            conn.execute(
                "INSERT INTO citizens (qcitizen_id, name, contact, balance, member_since) VALUES (?, ?, ?, ?, ?)",
                (cid, name, contact, balance, since),
            )

        rng = random.Random(20261207)
        daily_counts = [4, 5, 5, 6, 7, 9, 10]
        cats = ["pet_small", "pet_medium", "pet_large"]
        weights = [0.40, 0.35, 0.25]
        seq = 0
        for offset, count in enumerate(daily_counts):
            day = now - datetime.timedelta(days=6 - offset)
            for _ in range(count):
                seq += 1
                cid, name, _contact, _bal, _since = SEED_CITIZENS[rng.randrange(len(SEED_CITIZENS))]
                cat = rng.choices(cats, weights=weights, k=1)[0]
                tol = WEIGHT_TOLERANCE[cat]
                weight = round(rng.uniform(tol["min"], tol["max"]), 1)
                payout = PAYOUT_RATES[cat]
                rejected = rng.random() < 0.08
                stamp = day.replace(
                    hour=rng.randint(7, 21),
                    minute=rng.randint(0, 59),
                    second=rng.randint(0, 59),
                    microsecond=0,
                )
                conn.execute(
                    """INSERT INTO transactions
                       (reference_no, qcitizen_id, citizen_name, category, model_class, weight_g,
                         payout, status, reason, created_at, machine_id, unit_value)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        f"JV-{stamp:%Y%m%d}-{seq:03d}",
                        cid,
                        name,
                        cat,
                        {"pet_small": "pb_350ml", "pet_medium": "pb_500ml", "pet_large": "pb_1L"}[cat],
                        weight,
                        0 if rejected else payout,
                        "rejected" if rejected else "accepted",
                        "Bottle contains liquid or foreign objects." if rejected else None,
                        stamp.isoformat(),
                        MACHINE_ID,
                        None if rejected else payout,
                    ),
                )

        for i, (days, collector, weight) in enumerate(
            [(2, "R. Dela Peña", 58.4), (6, "R. Dela Peña", 57.1), (10, "M. Aquino", 59.0)]
        ):
            stamp = (now - datetime.timedelta(days=days)).replace(microsecond=0)
            conn.execute(
                """INSERT INTO collections (log_id, collector, volume_l, weight_kg, status, created_at)
                   VALUES (?, ?, ?, ?, 'completed', ?)""",
                (f"CL-{stamp:%Y%m%d}-{i + 1:02d}", collector, 60.0, weight, stamp.isoformat()),
            )

        seed_alerts = [
            ("warn", "Thermal printer paper low", "58mm roll at ~18% — replace at next collection.", 12),
            ("ok", "Offline cache synced", "3 queued SQLite transactions uploaded to Supabase.", 34),
            ("ok", "AI model healthy", "best.onnx loaded · 5 classes · 85% confidence threshold.", 60),
        ]
        for kind, title, message, minutes in seed_alerts:
            stamp = (now - datetime.timedelta(minutes=minutes)).replace(microsecond=0)
            conn.execute(
                "INSERT INTO alerts (kind, title, message, created_at) VALUES (?, ?, ?, ?)",
                (kind, title, message, stamp.isoformat()),
            )

    def _state(self, conn):
        return {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM machine_state")}

    def _set_state(self, conn, key, value):
        conn.execute(
            "INSERT INTO machine_state (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )

    def get_state(self):
        with self._session() as conn:
            return self._state(conn)

    def get_citizen(self, qcitizen_id):
        with self._session() as conn:
            row = conn.execute(
                "SELECT * FROM citizens WHERE qcitizen_id = ?", (qcitizen_id,)
            ).fetchone()
            return dict(row) if row else None

    def list_citizens(self):
        with self._session() as conn:
            rows = conn.execute(
                "SELECT qcitizen_id, name, balance FROM citizens ORDER BY name"
            ).fetchall()
            return [dict(r) for r in rows]

    def upsert_citizen(self, data):
        cid = data.get("qcitizen_id") or data.get("citizen_id")
        if not cid:
            return None
        with self._lock, self._session() as conn:
            existing = conn.execute(
                "SELECT * FROM citizens WHERE qcitizen_id = ?", (cid,)
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE citizens SET name = ?, contact = ? WHERE qcitizen_id = ?",
                    (data.get("name", existing["name"]), data.get("contact", existing["contact"]), cid),
                )
            else:
                conn.execute(
                    "INSERT INTO citizens (qcitizen_id, name, contact, balance, member_since) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        cid,
                        data.get("name", "Resident"),
                        data.get("contact", ""),
                        float(data.get("balance", 0.0)),
                        datetime.date.today().isoformat(),
                    ),
                )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM citizens WHERE qcitizen_id = ?", (cid,)
            ).fetchone()
            return dict(row)

    def add_deposit(self, qcitizen_id, citizen_name, category, weight_g, payout,
                    status="accepted", reference_no=None, model_class=None, reason=None,
                    created_at=None, unit_value=None):
        stamp = created_at or _now()
        seq = reference_no or f"JV-{datetime.datetime.now():%Y%m%d}-{uuid_short()}"
        with self._lock, self._session() as conn:
            if not conn.execute(
                "SELECT 1 FROM citizens WHERE qcitizen_id = ?", (qcitizen_id,)
            ).fetchone():
                conn.execute(
                    "INSERT INTO citizens (qcitizen_id, name, contact, balance, member_since) "
                    "VALUES (?, ?, ?, 0, ?)",
                    (qcitizen_id, citizen_name, "", datetime.date.today().isoformat()),
                )
            conn.execute(
                """INSERT INTO transactions
                   (reference_no, qcitizen_id, citizen_name, category, model_class, weight_g,
                     payout, status, reason, created_at, machine_id, unit_value)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    seq, qcitizen_id, citizen_name, category, model_class or category,
                    float(weight_g or 0), float(payout or 0), status, reason, stamp, MACHINE_ID,
                    unit_value if unit_value is not None else (float(payout) if status == "accepted" else None),
                ),
            )
            if status == "accepted" and payout:
                conn.execute(
                    "UPDATE citizens SET balance = ROUND(balance + ?, 2) WHERE qcitizen_id = ?",
                    (float(payout), qcitizen_id),
                )
            conn.commit()
            balance = conn.execute(
                "SELECT balance FROM citizens WHERE qcitizen_id = ?", (qcitizen_id,)
            ).fetchone()[0]
            row = conn.execute(
                "SELECT * FROM transactions WHERE reference_no = ?", (seq,)
            ).fetchone()
            tx = dict(row)
        tx["new_balance"] = round(balance, 2)
        return tx

    def pending_routes(self):
        with self._session() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT * FROM transactions WHERE status = 'pending' ORDER BY id"
            )]

    def finalize_route(self, reference, *, accepted, reason=None):
        """Settle a stored routing attempt once. A pending intent never credits a balance."""
        with self._lock, self._session() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM transactions WHERE reference_no = ?", (reference,)).fetchone()
            if row is None or row["status"] != "pending":
                raise ValueError("Deposit not pending or already settled.")
            payout = row["unit_value"] if accepted else 0.0
            state = "accepted" if accepted else "rejected"
            conn.execute(
                "UPDATE transactions SET status=?, payout=?, reason=?, cloud_synced=? WHERE id=?",
                (state, payout, reason, int(not accepted or USE_MOCK_HARDWARE), row["id"]),
            )
            if accepted:
                conn.execute("UPDATE citizens SET balance=ROUND(balance+?, 2), cloud_dirty=? WHERE qcitizen_id=?",
                             (payout, int(not USE_MOCK_HARDWARE), row["qcitizen_id"]))
            balance = conn.execute("SELECT balance FROM citizens WHERE qcitizen_id=?", (row["qcitizen_id"],)).fetchone()[0]
            conn.execute("UPDATE transactions SET balance_after=? WHERE id=?", (balance, row["id"]))
            return {**dict(row), "status": state, "payout": payout, "new_balance": balance}

    def unsynced_deposits(self, limit=10):
        with self._session() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT * FROM transactions WHERE status='accepted' AND cloud_synced=0 ORDER BY id LIMIT ?", (limit,)
            )]

    def mark_deposit_synced(self, reference):
        with self._lock, self._session() as conn:
            conn.execute("UPDATE transactions SET cloud_synced=1 WHERE reference_no=?", (reference,))

    def unsynced_balances(self):
        with self._session() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT qcitizen_id, name, balance FROM citizens WHERE cloud_dirty=1 ORDER BY qcitizen_id LIMIT 10"
            )]

    def mark_balance_synced(self, qcitizen_id, sent_balance):
        with self._lock, self._session() as conn:
            conn.execute("UPDATE citizens SET cloud_dirty=0 WHERE qcitizen_id=? AND balance=?",
                         (qcitizen_id, sent_balance))

    def update_sms_status(self, status):
        with self._lock, self._session() as conn:
            if self._state(conn).get("alert_active") == "1":
                self._set_state(conn, "sms_status", status)

    def _queue_report(self, conn, kind, payload):
        if not USE_MOCK_HARDWARE:
            conn.execute("INSERT INTO reporting_outbox VALUES (?, ?, ?, ?, ?)",
                         (uuid.uuid4().hex, kind, MACHINE_ID, _now(), json.dumps(payload)))

    def unsynced_reports(self, limit=10):
        with self._session() as conn:
            reports = [dict(row) for row in conn.execute(
                "SELECT * FROM reporting_outbox ORDER BY rowid LIMIT ?", (limit,)
            )]
            return [{**row, "payload": json.loads(row["payload"])} for row in reports]

    def mark_report_synced(self, event_id):
        with self._lock, self._session() as conn:
            conn.execute("DELETE FROM reporting_outbox WHERE event_id=?", (event_id,))

    def update_telemetry(self, fsm_state=None, fill_pct=None, distance_cm=None, status=None):
        raised = False
        with self._lock, self._session() as conn:
            if fsm_state is not None:
                self._set_state(conn, "fsm_state", fsm_state)
            if status is not None:
                self._set_state(conn, "status", status)
            if fill_pct is not None:
                fill_pct = max(0.0, min(100.0, round(float(fill_pct), 1)))
                self._set_state(conn, "bin_fill_pct", fill_pct)
                self._set_state(conn, "distance_cm", distance_cm if distance_cm is not None else round(60 * (1 - fill_pct / 100), 1))
                self._set_state(conn, "bin_last_read", _now())
                if fill_pct >= BIN_ALERT_THRESHOLD_PERCENT:
                    self._set_state(conn, "alert_active", 1)
                    self._set_state(conn, "collection_due", 1)
                    active = conn.execute(
                        "SELECT COUNT(*) FROM alerts WHERE kind IN ('warn','crit') AND title LIKE 'Bin%' AND cleared = 0"
                    ).fetchone()[0]
                    if active == 0:
                        level = "crit" if fill_pct >= BIN_STOP_PERCENT else "warn"
                        title = "Bin is full" if fill_pct >= BIN_STOP_PERCENT else "Bin fill threshold reached"
                        message = f"Storage bin at {fill_pct:.0f}% capacity. Collection needed."
                        self._set_state(conn, "sms_status", "Awaiting notification")
                        conn.execute(
                            "INSERT INTO alerts (kind, title, message, created_at) VALUES (?, ?, ?, ?)",
                            (level, title, message, _now()),
                        )
                        self._queue_report(conn, "collection_alert", {"fill_pct": fill_pct, "distance_cm": distance_cm})
                        raised = True
                else:
                    self._set_state(conn, "alert_active", 0)
                    self._set_state(conn, "sms_status", "Ready")
                    conn.execute(
                        "UPDATE alerts SET cleared = 1 WHERE title LIKE 'Bin%' AND cleared = 0"
                    )
            self._set_state(conn, "last_update", _now())
            conn.commit()
        return raised

    def bump_fill(self, delta):
        with self._session() as conn:
            current = float(self._state(conn).get("bin_fill_pct", "0"))
        new_fill = max(0.0, min(100.0, round(current + delta, 1)))
        self.update_telemetry(fill_pct=new_fill)
        return new_fill

    def mark_collected(self, collector="R. Dela Peña", *, verified=False):
        stamp = _now()
        with self._lock, self._session() as conn:
            state = self._state(conn)
            fill = float(state.get("bin_fill_pct", "0"))
            if verified:
                if state.get("status") != "ONLINE":
                    raise ValueError("The kiosk must be online with a working bin sensor.")
                last_read = state.get("bin_last_read")
                if not last_read or (datetime.datetime.now() - datetime.datetime.fromisoformat(last_read)).total_seconds() > 15:
                    raise ValueError("Wait for a fresh bin sensor reading before logging collection.")
                if state.get("collection_due") != "1" or fill > COLLECTION_EMPTY_PERCENT:
                    raise ValueError("Collection requires a due alert and a sensor-confirmed empty bin.")
            weight = None if verified else round(max(0.1, 60.0 * fill / 100.0 * 0.014), 1)
            log_id = f"CL-{datetime.datetime.now():%Y%m%d}-{uuid_short()}"
            conn.execute(
                """INSERT INTO collections (log_id, collector, volume_l, weight_kg, status, created_at)
                   VALUES (?, ?, ?, ?, 'completed', ?)""",
                (log_id, collector, None if verified else 60.0, weight, stamp),
            )
            if not verified:
                self._set_state(conn, "bin_fill_pct", "8.0")
                self._set_state(conn, "distance_cm", "55.2")
            self._set_state(conn, "alert_active", "0")
            self._set_state(conn, "collection_due", "0")
            self._set_state(conn, "sms_status", "Ready")
            self._set_state(conn, "last_update", stamp)
            conn.execute("UPDATE alerts SET cleared = 1 WHERE title LIKE 'Bin%' AND cleared = 0")
            conn.execute(
                "INSERT INTO alerts (kind, title, message, created_at) VALUES ('ok', ?, ?, ?)",
                ("Bin emptied & alert cleared",
                 "Collection logged after the bin was emptied.", stamp),
            )
            row = conn.execute("SELECT * FROM collections WHERE log_id = ?", (log_id,)).fetchone()
            self._queue_report(conn, "collection", dict(row))
            return dict(row)

    def redeem_at_counter(self, qcitizen_id, amount, minimum, operator):
        if not all(v.is_finite() and v > 0 and v == v.quantize(Decimal("0.01")) for v in (amount, minimum)):
            raise ValueError("Use positive peso amounts with at most two decimal places.")
        if not operator.strip():
            raise ValueError("An operator name is required.")
        with self._lock, self._session() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT balance FROM citizens WHERE qcitizen_id=?", (qcitizen_id,)).fetchone()
            if row is None:
                raise ValueError("Citizen not found.")
            balance = Decimal(str(row["balance"]))
            if balance < minimum or amount > balance:
                raise ValueError("Balance is below the approved threshold or the requested amount.")
            reference = f"RD-{datetime.datetime.now():%Y%m%d}-{uuid_short()}"
            conn.execute("UPDATE citizens SET balance=?, cloud_dirty=? WHERE qcitizen_id=?",
                         (float(balance - amount), int(not USE_MOCK_HARDWARE), qcitizen_id))
            conn.execute("""INSERT INTO redemptions(qcitizen_id,reward_id,reward_title,cost,created_at,operator,reference_no)
                          VALUES(?,'counter','at the redemption counter',?,?,?,?)""",
                         (qcitizen_id, float(amount), _now(), operator.strip(), reference))
            self._queue_report(conn, "redemption", {"reference_no": reference, "qcitizen_id": qcitizen_id,
                                                    "amount": float(amount), "operator": operator.strip()})
            return reference, balance - amount

    def redeem(self, qcitizen_id, reward_id):
        reward = next((r for r in REWARDS if r["id"] == reward_id), None)
        if not reward:
            return False, {"error": "Unknown reward."}
        with self._lock, self._session() as conn:
            citizen = conn.execute(
                "SELECT * FROM citizens WHERE qcitizen_id = ?", (qcitizen_id,)
            ).fetchone()
            if not citizen:
                return False, {"error": "Citizen not found."}
            already = conn.execute(
                "SELECT 1 FROM redemptions WHERE qcitizen_id = ? AND reward_id = ?",
                (qcitizen_id, reward_id),
            ).fetchone()
            if already:
                return False, {"error": "Reward already redeemed."}
            if citizen["balance"] < reward["cost"]:
                return False, {"error": "Insufficient balance."}
            conn.execute(
                "UPDATE citizens SET balance = ROUND(balance - ?, 2) WHERE qcitizen_id = ?",
                (reward["cost"], qcitizen_id),
            )
            conn.execute(
                "INSERT INTO redemptions (qcitizen_id, reward_id, reward_title, cost, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (qcitizen_id, reward_id, reward["title"], reward["cost"], _now()),
            )
            conn.commit()
            balance = conn.execute(
                "SELECT balance FROM citizens WHERE qcitizen_id = ?", (qcitizen_id,)
            ).fetchone()[0]
        return True, {"balance": round(balance, 2), "reward": reward}

    def _week_series(self, conn, qcitizen_id=None):
        today = datetime.date.today()
        series = []
        for i in range(6, -1, -1):
            day = today - datetime.timedelta(days=i)
            params = [day.isoformat()]
            where = "status = 'accepted' AND date(created_at) = ?"
            if qcitizen_id:
                where += " AND qcitizen_id = ?"
                params.append(qcitizen_id)
            count = conn.execute(
                f"SELECT COUNT(*) FROM transactions WHERE {where}", params
            ).fetchone()[0]
            series.append({"label": day.strftime("%a"), "count": count, "date": day.isoformat()})
        return series

    def snapshot(self):
        with self._session() as conn:
            state = self._state(conn)
            today = datetime.date.today().isoformat()
            row = conn.execute(
                """SELECT COUNT(*) AS bottles, COALESCE(SUM(weight_g),0) AS weight,
                          COALESCE(SUM(payout),0) AS payout
                   FROM transactions WHERE status = 'accepted' AND date(created_at) = ?""",
                (today,),
            ).fetchone()
            all_row = conn.execute(
                """SELECT COALESCE(SUM(weight_g),0) AS weight, COALESCE(SUM(payout),0) AS payout
                   FROM transactions WHERE status = 'accepted'"""
            ).fetchone()
            counts = {cat: 0 for cat in ("pet_small", "pet_medium", "pet_large")}
            for r in conn.execute(
                """SELECT category, COUNT(*) AS n FROM transactions
                   WHERE status = 'accepted' AND date(created_at) = ? GROUP BY category""",
                (today,),
            ):
                if r["category"] in counts:
                    counts[r["category"]] = r["n"]
            leaderboard = [
                {"name": r["citizen_name"], "amount": round(r["amount"], 2)}
                for r in conn.execute(
                    """SELECT citizen_name, SUM(payout) AS amount FROM transactions
                       WHERE status = 'accepted' AND date(created_at) = ?
                       GROUP BY citizen_name ORDER BY amount DESC LIMIT 5""",
                    (today,),
                )
            ]
            transactions = [
                dict(r) for r in conn.execute(
                    "SELECT * FROM transactions ORDER BY id DESC LIMIT 15"
                )
            ]
            collections = [
                dict(r) for r in conn.execute(
                    "SELECT * FROM collections ORDER BY id DESC LIMIT 10"
                )
            ]
            alerts = [
                dict(r) for r in conn.execute(
                    "SELECT * FROM alerts WHERE cleared = 0 ORDER BY id DESC LIMIT 8"
                )
            ]
            active_citizens = conn.execute("SELECT COUNT(*) FROM citizens").fetchone()[0]
            fill = float(state.get("bin_fill_pct", "0"))
            machine = {
                "id": MACHINE_ID,
                "status": state.get("status", "ONLINE"),
                "fsm_state": state.get("fsm_state", "IDLE"),
                "bin_fill_pct": fill,
                "distance_cm": float(state.get("distance_cm", "0")),
                "capacity_l": 60,
                "alert_active": bool(int(state.get("alert_active", "0"))),
                "sms_status": state.get("sms_status", "Ready"),
                "collection_due": state.get("collection_due") == "1",
                "bin_last_read": state.get("bin_last_read", ""),
                "allow_demo": DEMO_ACTIONS_ENABLED,
                "last_update": state.get("last_update", ""),
            }
            return {
                "machine": machine,
                "kpis": {
                    "fill_pct": fill,
                    "bottles_today": row["bottles"],
                    "weight_today_kg": round(row["weight"] / 1000.0, 2),
                    "incentives_today": round(row["payout"], 2),
                    "active_citizens": active_citizens,
                    "all_time_weight_kg": round(all_row["weight"] / 1000.0, 2),
                    "all_time_incentives": round(all_row["payout"], 2),
                },
                "week": self._week_series(conn),
                "counts": counts,
                "transactions": transactions,
                "collections": collections,
                "alerts": alerts,
                "leaderboard": leaderboard,
            }

    def citizen_snapshot(self, qcitizen_id):
        with self._session() as conn:
            row = conn.execute(
                "SELECT * FROM citizens WHERE qcitizen_id = ?", (qcitizen_id,)
            ).fetchone()
            if not row:
                return None
            citizen = dict(row)
            today = datetime.date.today().isoformat()
            month_start = datetime.date.today().replace(day=1).isoformat()

            def sums(where, params):
                return conn.execute(
                    f"""SELECT COUNT(*) AS bottles, COALESCE(SUM(weight_g),0) AS weight,
                               COALESCE(SUM(payout),0) AS payout
                        FROM transactions WHERE status = 'accepted' AND {where}""",
                    params,
                ).fetchone()

            month = sums("date(created_at) >= ? AND qcitizen_id = ?", (month_start, qcitizen_id))
            day = sums("date(created_at) = ? AND qcitizen_id = ?", (today, qcitizen_id))
            total = sums("qcitizen_id = ?", (qcitizen_id,))
            visits = conn.execute(
                """SELECT COUNT(DISTINCT date(created_at)) FROM transactions
                   WHERE status = 'accepted' AND qcitizen_id = ?""",
                (qcitizen_id,),
            ).fetchone()[0]

            history = [
                dict(r) for r in conn.execute(
                    """SELECT * FROM transactions WHERE qcitizen_id = ? AND status != 'pending'
                       ORDER BY id DESC LIMIT 50""",
                    (qcitizen_id,),
                )
            ]
            redemptions = [
                dict(r) for r in conn.execute(
                    "SELECT * FROM redemptions WHERE qcitizen_id = ? ORDER BY id DESC LIMIT 20",
                    (qcitizen_id,),
                )
            ]
            redeemed_ids = {r["reward_id"] for r in redemptions}
            rewards = [{**r, "redeemed": r["id"] in redeemed_ids} for r in REWARDS]

            activity = []
            for t in history[:8]:
                accepted = t["status"] == "accepted"
                activity.append({
                    "kind": "deposit" if accepted else "reject",
                    "title": "Bottle accepted" if accepted else "Bottle rejected",
                    "text": (CATEGORY_LABELS.get(t["category"], t["category"]) +
                             f" · {t['weight_g']:.1f} g"),
                    "amount": t["payout"] if accepted else 0.0,
                    "created_at": t["created_at"],
                })
            for r in redemptions[:8]:
                activity.append({
                    "kind": "redeem",
                    "title": "Redeemed " + (r["reward_title"] or r["reward_id"]),
                    "text": f"₱{r['cost']:.2f} deducted from balance",
                    "amount": -r["cost"],
                    "created_at": r["created_at"],
                })
            activity.sort(key=lambda a: a["created_at"], reverse=True)

            points = int(total["payout"] * 25)
            level_index = 0
            for i, (threshold, _name, _next) in enumerate(LEVELS):
                if points >= threshold:
                    level_index = i
            level_name = LEVELS[level_index][1]
            next_points = LEVELS[min(level_index + 1, len(LEVELS) - 1)][0]
            if level_index < len(LEVELS) - 1:
                current_threshold = LEVELS[level_index][0]
                span = max(1, next_points - current_threshold)
                progress = int((points - current_threshold) / span * 100)
                next_name = LEVELS[level_index + 1][1]
            else:
                progress = 100
                next_name = "Max level"

            rank_row = conn.execute(
                """SELECT qcitizen_id, SUM(payout) AS amount FROM transactions
                   WHERE status = 'accepted' AND date(created_at) >= ?
                   GROUP BY qcitizen_id ORDER BY amount DESC""",
                (month_start,),
            ).fetchall()
            rank_ids = [r["qcitizen_id"] for r in rank_row]
            rank = rank_ids.index(qcitizen_id) + 1 if qcitizen_id in rank_ids else len(rank_ids) + 1
            machine_state = self._state(conn)

            return {
                "citizen": {
                    "qcitizen_id": citizen["qcitizen_id"],
                    "name": citizen["name"],
                    "balance": round(citizen["balance"], 2),
                    "member_since": citizen["member_since"],
                },
                "stats": {
                    "bottles_month": month["bottles"],
                    "weight_month_kg": round(month["weight"] / 1000.0, 2),
                    "co2_month_kg": round(month["weight"] / 1000.0 * 1.5, 2),
                    "visits": visits,
                    "earned_today": round(day["payout"], 2),
                    "earned_month": round(month["payout"], 2),
                    "earned_all_time": round(total["payout"], 2),
                    "bottles_all_time": total["bottles"],
                },
                "week": self._week_series(conn, qcitizen_id),
                "history": history,
                "activity": activity[:10],
                "rewards": rewards,
                "level": {
                    "index": level_index + 1,
                    "points": points,
                    "name": level_name,
                    "next_name": next_name,
                    "next_points": next_points,
                    "progress_pct": progress,
                    "rank": rank,
                    "rank_total": len(rank_ids),
                },
                "kiosk": {
                    "id": MACHINE_ID,
                    "location": "MATA Compound, Brgy. Culiat, QC",
                    "fill_pct": float(machine_state.get("bin_fill_pct", "0")),
                    "status": "Accepting bottles" if float(machine_state.get("bin_fill_pct", "0")) < 95 else "Paused — bin full",
                },
            }


def uuid_short():
    import uuid
    return str(uuid.uuid4())[:6].upper()


store = Store()
