"""Run local staff operations or read ESP32 sensors from the Pi terminal."""

import argparse
import json
import time
from decimal import Decimal, InvalidOperation

from config import ESP32_BAUD_RATE, ESP32_PORT, REDEMPTION_MINIMUM
from hardware.esp32_link import ESP32Link, HardwareFault
from hardware.peripherals import scan_id


def probe(port):
    link = ESP32Link(port, ESP32_BAUD_RATE)
    try:
        time.sleep(2)  # Some USB bridges reset the controller when opened.
        for cmd, reply in (("PING", "PONG"), ("READ_IR", "IR_STATE"), ("READ_RAW", "RAW_READING"),
                           ("READ_ULTRASONIC", "BIN_LEVEL")):
            print(json.dumps(link.request(cmd, reply)))
    finally:
        link.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    check = sub.add_parser("probe", help="Check serial, IR, raw load cell and distance without sorting or feeding")
    check.add_argument("--port", default=ESP32_PORT)
    enroll = sub.add_parser("enroll", help="Register a verified QCitizen ID (initial balance PHP 0)")
    enroll.add_argument("qcitizen_id")
    enroll.add_argument("name")
    redeem = sub.add_parser("redeem", help="Record an in-person redemption after verifying identity")
    redeem.add_argument("qcitizen_id")
    redeem.add_argument("amount", type=Decimal)
    redeem.add_argument("--operator", required=True)
    sub.add_parser("pending", help="List routing attempts requiring physical inspection")
    resolve = sub.add_parser("resolve", help="Settle one inspected routing attempt while the kiosk is stopped")
    resolve.add_argument("reference")
    resolve.add_argument("outcome", choices=("accepted", "rejected"))
    resolve.add_argument("--operator", required=True)
    args = parser.parse_args()

    try:
        if args.action == "probe":
            probe(args.port)
            return
        from store import store

        if args.action == "enroll":
            qid = scan_id(args.qcitizen_id)
            if not qid or not args.name.strip():
                raise ValueError("Provide a supported scanner ID and verified resident name.")
            if store.get_citizen(qid):
                raise ValueError("This ID is already enrolled.")
            store.upsert_citizen({"qcitizen_id": qid, "name": args.name.strip()})
            print("Resident enrolled.")
        elif args.action == "redeem":
            if not REDEMPTION_MINIMUM:
                raise ValueError("Set JUNKVEND_REDEEM_MIN_PHP to the approved minimum first.")
            reference, balance = store.redeem_at_counter(
                args.qcitizen_id.strip(), args.amount, Decimal(REDEMPTION_MINIMUM), args.operator,
            )
            print(f"Redemption {reference}; remaining balance PHP {balance:.2f}")
        elif args.action == "pending":
            for row in store.pending_routes():
                print(f"{row['reference_no']} {row['qcitizen_id']} {row['category']} {row['weight_g']:.1f} g")
        else:
            if not args.operator.strip():
                raise ValueError("Operator name is required.")
            row = store.finalize_route(args.reference, accepted=args.outcome == "accepted",
                                       reason=f"Physical review by {args.operator.strip()}")
            print(f"{row['reference_no']} {row['status']}; balance PHP {row['new_balance']:.2f}")
    except (HardwareFault, ValueError, OSError, InvalidOperation) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
