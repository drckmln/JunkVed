"""Bench regressions; no camera, hardware, live SMS, or Supabase required."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hardware.esp32_link import ESP32Link, HardwareFault
from hardware.controller import HardwareController


class MemorySerial:
    def __init__(self):
        self.written = []
        self.chunks = []

    def write(self, data):
        packet = json.loads(data)
        self.written.append(packet)
        response = json.dumps({"event": "WEIGHT_READING", "id": packet["id"], "weight_g": 19.8}).encode() + b"\n"
        self.chunks = [b"boot message\r\n", b'{"event":"ERROR","id":"old"}\n', response[:12], response[12:]]
        return len(data)

    def read_until(self, delimiter, size):
        return self.chunks.pop(0) if self.chunks else b""


class SerialTests(unittest.TestCase):
    def test_read_ignores_stale_lines_and_reassembles_split_response(self):
        wire = MemorySerial()
        link = ESP32Link("stub", 115200, serial_conn=wire)
        self.assertEqual(link.number("READ_WEIGHT", "WEIGHT_READING", "weight_g"), 19.8)
        self.assertEqual(len(wire.written), 1)

    def test_failed_sort_is_not_retried(self):
        wire = MemorySerial()
        link = ESP32Link("stub", 115200, serial_conn=wire)
        with self.assertRaises(HardwareFault):
            link.request("SORT", "SORT_DONE", action="ACCEPT", timeout=0)
        self.assertEqual([m["cmd"] for m in wire.written], ["SORT"])

    def test_real_weight_is_not_tared_with_bottle_in_cradle(self):
        hw = HardwareController.__new__(HardwareController)
        hw.mock = False
        hw.link = Mock()
        hw.link.number.return_value = 22
        self.assertEqual(hw.read_weight(), 22)
        hw.link.number.assert_called_once_with("READ_WEIGHT", "WEIGHT_READING", "weight_g")
        hw.link.request.assert_not_called()


class PrototypeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import config
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        with patch.object(config, "STORE_DB_PATH", str(Path(scratch.name) / "import.sqlite")):
            import server
            import state_machine
            import store
        cls.server = server
        cls.fsm = state_machine
        cls.store_module = store

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        with patch.object(self.store_module, "SEED_DEMO_DATA", False):
            self.store = self.store_module.Store(str(Path(scratch.name) / "test.sqlite"))
        self.citizen = self.store.upsert_citizen({"qcitizen_id": "DEMO-QC-01", "name": "Demo", "balance": 10})

    def machine(self):
        m = self.fsm.JunkVendMachine.__new__(self.fsm.JunkVendMachine)
        m.mock = False
        m.hw = Mock()
        m.state = self.fsm.State.PROCESSING
        m.ctx = {"citizen": self.citizen, "bottle_category": "pet_medium", "weight_g": 22, "model_class": "pb_500ml"}
        m._poll_bin = Mock(return_value=10)
        return m

    def test_store_credits_only_after_routing_and_preserves_fixed_value(self):
        m = self.machine()

        def before_gate_ack():
            self.assertEqual(self.store.get_citizen("DEMO-QC-01")["balance"], 10)
            pending, = self.store.pending_routes()
            self.assertEqual((pending["payout"], pending["unit_value"]), (0, 1))

        m.hw.accept_bottle.side_effect = before_gate_ack
        with patch.object(self.fsm, "data_store", self.store):
            m._handle_processing()
        self.assertEqual(self.store.get_citizen("DEMO-QC-01")["balance"], 11)
        tx, = self.store.snapshot()["transactions"]
        self.assertEqual((tx["status"], tx["weight_g"], tx["payout"]), ("accepted", 22, 1))
        self.assertTrue(tx["machine_id"])
        with self.assertRaises(ValueError):
            self.store.finalize_route(tx["reference_no"], accepted=True)

    def test_jammed_gate_keeps_pending_without_credit(self):
        m = self.machine()
        m.hw.accept_bottle.side_effect = HardwareFault("jam")
        with patch.object(self.fsm, "data_store", self.store):
            with self.assertRaises(HardwareFault):
                m._handle_processing()
        self.assertEqual(self.store.get_citizen("DEMO-QC-01")["balance"], 10)
        pending, = self.store.pending_routes()
        self.store.finalize_route(pending["reference_no"], accepted=False, reason="Returned after inspection")
        self.assertEqual(self.store.get_citizen("DEMO-QC-01")["balance"], 10)

    def test_full_bin_blocks_acceptance_even_with_valid_weight(self):
        m = self.machine()
        m._poll_bin.return_value = 95
        with patch.object(self.fsm, "data_store", self.store):
            m._handle_processing()
        m.hw.accept_bottle.assert_not_called()
        self.assertEqual(m.state, "REJECTED")
        self.assertEqual(self.store.get_citizen("DEMO-QC-01")["balance"], 10)

    def test_size_guess_does_not_authorize_hardware_deposit(self):
        m = self.machine()
        m.state = self.fsm.State.CLASSIFYING
        m.hw.capture_and_classify.return_value = {"class_name": "pet_medium", "raw_class": "pb_500ml", "confidence": .99}
        with patch.object(self.fsm, "data_store", self.store), patch.object(self.fsm.time, "sleep"):
            m._step()
            self.assertEqual(m.state, "REJECTED")
            m._step()
        m.hw.reject_bottle.assert_called_once()
        m.hw.accept_bottle.assert_not_called()
        self.assertEqual(self.store.get_citizen("DEMO-QC-01")["balance"], 10)

    def test_matching_pet_profile_flows_through_weighing_and_ledger(self):
        m = self.machine()
        m.state = self.fsm.State.CLASSIFYING
        m.hw.capture_and_classify.return_value = {"class_name": "pet_medium", "raw_class": "pet_500ml_round",
                                                 "volume_ml": 500, "shape": "round", "confidence": .95, "eligible": True}
        m.hw.read_weight.return_value = 22.0
        m.hw.validate_weight.return_value = True
        with patch.object(self.fsm, "data_store", self.store):
            for state in ("WEIGHING", "PROCESSING", "PRINTING"):
                m._step()
                self.assertEqual(m.state, state)
        tx, = self.store.snapshot()["transactions"]
        self.assertEqual((tx["status"], tx["model_class"], tx["payout"]), ("accepted", "pet_500ml_round", 1))
        m.hw.validate_weight.assert_called_once_with("pet_medium", 22.0)

    def test_real_collection_checks_operator_token_and_fresh_empty_reading(self):
        from fastapi.testclient import TestClient
        self.store.update_telemetry(fill_pct=91, distance_cm=28)
        with patch.object(self.server, "data_store", self.store), patch.object(self.server, "DEMO_ACTIONS_ENABLED", False), \
             patch.object(self.server, "ADMIN_TOKEN", "test-operator"), patch.object(self.server.runtime, "machine", SimpleNamespace(mock=False)), \
             TestClient(self.server.app) as client:
            url, payload = "/api/collections", {"collector": "Test operator"}
            headers = {"X-Admin-Token": "test-operator"}
            self.assertEqual(client.post(url, json=payload).status_code, 403)
            self.assertEqual(client.post(url, json=payload, headers=headers).status_code, 409)
            self.store.update_telemetry(fill_pct=4, distance_cm=58)
            result = client.post(url, json=payload, headers=headers)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertIsNone(result.json()["collection"]["weight_kg"])
            self.assertEqual(float(self.store.get_state()["bin_fill_pct"]), 4)
            self.assertEqual(client.post(url, json=payload, headers=headers).status_code, 409)
            self.assertEqual(client.post("/api/redemptions", json={"qcitizen_id": "DEMO-QC-01", "reward_id": "load5"}).status_code, 403)

    def test_counter_redemption_threshold_and_audit(self):
        with self.assertRaises(ValueError):
            self.store.redeem_at_counter("DEMO-QC-01", Decimal("5"), Decimal("11"), "Clerk")
        ref, balance = self.store.redeem_at_counter("DEMO-QC-01", Decimal("5"), Decimal("10"), "Clerk")
        self.assertEqual(balance, 5)
        with self.store._session() as conn:
            row, = conn.execute("SELECT * FROM redemptions")
        self.assertEqual((row["cost"], row["operator"], row["reference_no"]), (5, "Clerk", ref))

    def test_cloud_queue_keeps_sale_balance_and_audits_until_acknowledged(self):
        with patch.object(self.store_module, "USE_MOCK_HARDWARE", False):
            tx = self.store.add_deposit("DEMO-QC-01", "Demo", "pet_medium", 22, 0,
                                       status="pending", unit_value=1)
            self.store.finalize_route(tx["reference_no"], accepted=True)
            self.store.update_telemetry(fill_pct=86, distance_cm=30)
            self.store.update_telemetry(fill_pct=4, distance_cm=58)
            self.store.mark_collected("Collector", verified=True)
            self.store.redeem_at_counter("DEMO-QC-01", Decimal("3"), Decimal("5"), "Clerk")
        reopened = self.store_module.Store(self.store.db_path)
        original, = reopened.unsynced_deposits()
        self.assertEqual(original["balance_after"], 11)
        self.assertEqual(reopened.unsynced_balances()[0]["balance"], 8)
        self.assertEqual([row["event_type"] for row in reopened.unsynced_reports()],
                         ["collection_alert", "collection", "redemption"])
        reopened.mark_balance_synced("DEMO-QC-01", 11)
        self.assertEqual(reopened.unsynced_balances()[0]["balance"], 8)
        reopened.mark_deposit_synced(original["reference_no"])
        self.assertEqual(reopened.unsynced_deposits(), [])


if __name__ == "__main__":
    unittest.main()
