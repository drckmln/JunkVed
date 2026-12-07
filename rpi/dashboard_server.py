#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =============================================================================
# dashboard_server.py -- Run the JunkVend dashboards without the machine
# =============================================================================
# Use this on a laptop when you do not have the Raspberry Pi / prototype.
# It serves the same Admin and Citizen dashboards against the seeded local
# SQLite ledger, so demo deposits, collections, and redemptions all work.
#
# Usage:
#   python rpi/dashboard_server.py
#   python rpi/dashboard_server.py --port 8010
#   python rpi/dashboard_server.py --no-browser
# =============================================================================

import argparse
import json
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import STORE_DB_PATH, USE_MOCK_HARDWARE, WEB_HOST, WEB_PORT


def port_is_free(host, port):
    bind_host = host or "0.0.0.0"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((bind_host, port))
            return True
        except OSError:
            return False


def _dashboard_url(host, port):
    if not host or host == "0.0.0.0":
        host = "127.0.0.1"
    return f"http://{host}:{port}/"


def wait_for_server(port, timeout=10.0, *, host="127.0.0.1"):
    url = _dashboard_url(host, port) + "api/health"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with opener.open(url, timeout=1) as resp:
                health = json.load(resp)
                if health.get("status") == "ok" and health.get("mode") in ("MOCK", "HARDWARE"):
                    return True
        except (OSError, ValueError, AttributeError):
            pass
        time.sleep(0.15)
    return False


def _announce_when_ready(host, port, open_browser):
    admin_url = _dashboard_url(host, port)
    if not wait_for_server(port, timeout=30, host=host):
        print(f"[WEB] Startup check failed. Check this window for errors at {admin_url}", flush=True)
        return

    print(f"\n[WEB] Ready. Keep this window open.\n"
          f"  Admin:   {admin_url}\n"
          f"  Citizen: {admin_url}citizen\n", flush=True)
    if open_browser:
        try:
            webbrowser.open(admin_url)
        except webbrowser.Error:
            pass  # Both links are already available above.


def run(host=WEB_HOST, port=WEB_PORT, open_browser=True):
    try:
        import uvicorn
        from server import app
    except ModuleNotFoundError as e:
        print("=" * 58)
        print("  JunkVend Dashboards -- startup error")
        print("=" * 58)
        print(f"  Missing Python package: {e.name}")
        print(f"  Python in use: {sys.executable}")
        print("\n  Install the requirements with:")
        print(f'    "{sys.executable}" -m pip install -r rpi/requirements.txt\n')
        return 1

    admin_url = _dashboard_url(host, port)

    print("=" * 58)
    print("  JunkVend Dashboards -- laptop demo mode (no hardware)")
    print("=" * 58)
    print(f"  LEDGER:   {STORE_DB_PATH}")
    print(f"  ACTIONS:  {'demo buttons enabled (mock mode)' if USE_MOCK_HARDWARE else 'demo buttons disabled'}")

    if not port_is_free(host, port):
        print(f"\n[ERROR] Port {port} is already in use.")
        print(f"        A JunkVend server may already be running at:")
        print(f"        {admin_url}")
        print(f"        Or start on another port:")
        print(f"        python rpi/dashboard_server.py --port 8010\n")
        return 1

    print(f"\n[WEB] Starting on {admin_url}. Press Ctrl+C to stop.", flush=True)
    threading.Thread(
        target=_announce_when_ready,
        args=(host, port, open_browser),
        daemon=True,
    ).start()

    uvicorn.run(app, host=host, port=port, log_level="info", access_log=False)
    return 0


def main():
    parser = argparse.ArgumentParser(
        description="Run the JunkVend Admin and Citizen dashboards without hardware."
    )
    parser.add_argument("--host", default=WEB_HOST, help="Bind address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=WEB_PORT, help="Port (default: 8000)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open a browser")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    return run(args.host, args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    raise SystemExit(main())
