#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =============================================================================
# main.py -- JunkVend Application Entry Point
# =============================================================================
# Run this file to start the JunkVend machine:
#   python main.py
#
# The machine will:
#   1. Initialize all hardware (or mocks in development mode)
#   2. Connect to Supabase cloud database
#   3. Start the web dashboards (admin + citizen)
#   4. Start the main state machine event loop
#   5. Run indefinitely until Ctrl+C
# =============================================================================

import sys
import os
import socket
import webbrowser

if sys.stdout.encoding != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import USE_MOCK_HARDWARE, WEB_HOST, WEB_PORT
from state_machine import JunkVendMachine
import runtime


def _lan_ip():
    """Best-effort LAN address so phones can open the dashboards."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
        finally:
            sock.close()
    except Exception:
        return None


def _print_dashboard_urls(port, open_browser=False):
    admin = f"http://127.0.0.1:{port}/"
    citizen = admin + "citizen"
    print(f"[WEB] Admin dashboard:   {admin}")
    print(f"[WEB] Citizen dashboard: {citizen}")
    lan = _lan_ip()
    if lan:
        print(f"[WEB] LAN access:        http://{lan}:{port}/")
    if open_browser:
        webbrowser.open(admin)


def main():
    args = set(sys.argv[1:])

    if "--web-only" in args:
        from dashboard_server import run

        port = WEB_PORT
        if "--port" in sys.argv:
            try:
                port = int(sys.argv[sys.argv.index("--port") + 1])
            except (ValueError, IndexError):
                print("[WEB] Invalid --port value; using", WEB_PORT)
        return run(WEB_HOST, port, open_browser="--no-browser" not in args)

    print("\n" + "=" * 52)
    print("  JunkVend -- Smart Reverse Vending Machine")
    print("  MATA Compound, Barangay Culiat, QC")
    print("=" * 52)

    mode = "MOCK (Development)" if USE_MOCK_HARDWARE else "REAL HARDWARE (Production)"
    print(f"  Mode: {mode}")
    print("=" * 52 + "\n")

    if "--no-web" not in args:
        try:
            from dashboard_server import port_is_free, wait_for_server
            from server import start_web_server_background

            if not port_is_free(WEB_HOST, WEB_PORT):
                print(f"[WEB] Port {WEB_PORT} is already in use.")
                print(f"[WEB] If JunkVend is already running, open http://127.0.0.1:{WEB_PORT}/")
                print(f"[WEB] Otherwise stop the other app or run:")
                print(f"      python rpi/main.py --web-only --port 8010\n")
            else:
                start_web_server_background(WEB_HOST, WEB_PORT)
                if wait_for_server(WEB_PORT, timeout=8):
                    _print_dashboard_urls(WEB_PORT, open_browser="--open" in args)
                    print()
                else:
                    print(f"[WEB] Dashboard failed to start on port {WEB_PORT}.")
                    print("[WEB] Run this to see the error:")
                    print("      python rpi/dashboard_server.py\n")
        except ModuleNotFoundError as e:
            print(f"[WEB] Missing Python package: {e.name}")
            print(f"[WEB] Python in use: {sys.executable}")
            print("[WEB] Fix it with:")
            print(f"      \"{sys.executable}\" -m pip install -r rpi/requirements.txt\n")
        except Exception as e:
            print(f"[WEB] Failed to start dashboards: {e}")
            print(f"[WEB] Python in use: {sys.executable}\n")

    machine = JunkVendMachine()
    runtime.machine = machine
    machine.run()


if __name__ == "__main__":
    raise SystemExit(main())
