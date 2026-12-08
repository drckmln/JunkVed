"""Exercise the mock kiosk with an isolated copy of the SQLite ledger."""

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def run_smoke_test(hw, ledger, rates):
    qcitizen_id = hw.scan_qr_code()
    citizen = ledger.get_citizen(qcitizen_id)
    assert citizen is not None, "Mock QR must match a demo resident"
    assert hw.is_bottle_in_cradle(), "Mock IR must see the bottle"

    result = hw.capture_and_classify()
    category = result["class_name"]
    weight = hw.read_weight(category)
    assert hw.validate_weight(category, weight), "Mock bottle weight is invalid"

    value = rates[category]
    deposit = ledger.add_deposit(qcitizen_id, citizen["name"], category, weight, 0,
                                 status="pending", unit_value=value)
    hw.accept_bottle()
    tx = ledger.finalize_route(deposit["reference_no"], accepted=True)
    assert tx["new_balance"] == round(citizen["balance"] + value, 2)
    assert 0 <= hw.read_bin_level()[0] <= 100
    hw.print_receipt({
        "citizen_id": qcitizen_id, "citizen_name": citizen["name"],
        "bottle_category": category, "weight_g": weight,
        "credited_amount": tx["payout"], "new_balance": tx["new_balance"],
        "reference_no": tx["reference_no"], "timestamp": tx["created_at"],
        "machine_id": tx["machine_id"], "unit_value": value,
    })


def main():
    if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")

    with TemporaryDirectory() as folder:
        os.environ["JUNKVEND_DB"] = str(Path(folder) / "smoke-test.sqlite")
        os.environ["JUNKVEND_SEED_DEMO"] = "1"
        from config import PAYOUT_RATES, USE_MOCK_HARDWARE

        if not USE_MOCK_HARDWARE:
            raise SystemExit("This smoke test requires mock mode (JUNKVEND_MOCK=1).")

        from hardware.controller import HardwareController
        from store import store

        hw = HardwareController()
        try:
            print("\n=== JunkVend Mock Hardware Test ===\n")
            run_smoke_test(hw, store, PAYOUT_RATES)
        finally:
            hw.close()
    print("\nAll mock hardware and ledger checks passed.")


if __name__ == "__main__":
    main()
