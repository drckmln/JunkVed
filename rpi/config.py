# =============================================================================
# config.py — JunkVend Global Configuration
# =============================================================================

import os

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def env_flag(name, default):
    value = os.getenv(name, str(int(default))).strip().lower()
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be 0 or 1")

# ─────────────────────────────────────────────
# HARDWARE TOGGLE
# Set True while developing on your laptop.
# Set False when deploying on the real RPi 5.
# ─────────────────────────────────────────────
USE_MOCK_HARDWARE = env_flag("JUNKVEND_MOCK", True)
SEED_DEMO_DATA = env_flag("JUNKVEND_SEED_DEMO", USE_MOCK_HARDWARE)

# ─────────────────────────────────────────────
# SUPABASE CLOUD CONFIG
# Set via environment variables (or .env) before production deployment.
# ─────────────────────────────────────────────
SUPABASE_URL = os.getenv("SUPABASE_URL", "https://your-project-id.supabase.co")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "your-supabase-anon-key")
SUPABASE_SERVER_KEY = os.getenv("SUPABASE_SERVER_KEY", SUPABASE_ANON_KEY)

# ─────────────────────────────────────────────
# ESP32 SERIAL COMMUNICATION (Real Hardware Only)
# ─────────────────────────────────────────────
ESP32_PORT = os.getenv("JUNKVEND_ESP32_PORT", "/dev/ttyUSB0")
ESP32_BAUD_RATE = 115200
QR_DEVICE = os.getenv("JUNKVEND_QR_DEVICE", "")    # Linux evdev path for a USB HID scanner
QR_SERIAL_PORT = os.getenv("JUNKVEND_QR_SERIAL_PORT", "")  # Alternative: newline-terminated serial scanner
QR_BAUD_RATE = int(os.getenv("JUNKVEND_QR_BAUD", "9600"))
PRINTER_DEVICE = os.getenv("JUNKVEND_PRINTER_DEVICE", "")  # e.g. /dev/usb/lp0
PRINTER_SERIAL_PORT = os.getenv("JUNKVEND_PRINTER_SERIAL_PORT", "")
PRINTER_BAUD_RATE = int(os.getenv("JUNKVEND_PRINTER_BAUD", "9600"))
FEEDER_ENABLED = env_flag("JUNKVEND_FEEDER", False)
FEED_PULSE_MS = int(os.getenv("JUNKVEND_FEED_PULSE_MS", "600"))
MACHINE_ID = os.getenv("JUNKVEND_MACHINE_ID", "JV-KIOSK-01")

# ─────────────────────────────────────────────
# AI CLASSIFIER CONFIG
# ─────────────────────────────────────────────
MODEL_PATH = os.path.join(_BASE_DIR, "ai", "models", "best.onnx")
MODEL_INPUT_SIZE = 224                 # Must match imgsz used during ONNX export
CONFIDENCE_THRESHOLD = 0.85            # Minimum confidence to accept (85%)
CONSECUTIVE_FRAMES_REQUIRED = 3        # Must classify same result N times in a row

# Exact class index order embedded in best.onnx
MODEL_CLASS_NAMES = [
    "pb_1.5L",
    "pb_1L",
    "pb_250ml",
    "pb_350ml",
    "pb_500ml",
]

# Maps raw Roboflow/model class labels to JunkVend payout & weight categories
CATEGORY_MAPPING = {
    "pb_250ml": "pet_small",
    "pb_350ml": "pet_small",
    "pb_500ml": "pet_medium",
    "pb_1L":    "pet_large",
    "pb_1.5L":  "pet_large",
}

# ─────────────────────────────────────────────
# BOTTLE WEIGHT TOLERANCE TABLE (grams)
# Used by load cell fraud detection.
# ExpectedMin, ExpectedMax for each category.
# ─────────────────────────────────────────────
WEIGHT_TOLERANCE = {
    "pet_small":  {"min": 10.0,  "max": 20.0},   # 250ml - 350ml empty PET
    "pet_medium": {"min": 16.0,  "max": 30.0},   # 500ml - 600ml empty PET
    "pet_large":  {"min": 28.0,  "max": 50.0},   # 1L - 1.5L empty PET
}

# ─────────────────────────────────────────────
# PAYOUT RATES (PHP per accepted bottle)
# ─────────────────────────────────────────────
PAYOUT_RATES = {
    "pet_small":  0.50,
    "pet_medium": 1.00,
    "pet_large":  1.50,
}

# ─────────────────────────────────────────────
# BIN CAPACITY ALERT
# Sends an SMS alert via Semaphore when fill level exceeds this threshold.
# ─────────────────────────────────────────────
BIN_ALERT_THRESHOLD_PERCENT = 85
BIN_STOP_PERCENT = 95
BIN_EMPTY_CM = float(os.getenv("JUNKVEND_BIN_EMPTY_CM", "60"))
BIN_FULL_CM = float(os.getenv("JUNKVEND_BIN_FULL_CM", "25"))
BIN_POLL_SECONDS = 5
COLLECTION_EMPTY_PERCENT = 15

# ─────────────────────────────────────────────
# SEMAPHORE SMS CONFIG (Philippine SMS API)
# Sign up at https://semaphore.co
# ─────────────────────────────────────────────
SEMAPHORE_API_KEY = os.getenv("SEMAPHORE_API_KEY", "your-semaphore-api-key")
BARANGAY_CONTACT_NUMBER = os.getenv("BARANGAY_CONTACT_NUMBER", "09XXXXXXXXX")
ADMIN_TOKEN = os.getenv("JUNKVEND_ADMIN_TOKEN", "")
REDEMPTION_MINIMUM = os.getenv("JUNKVEND_REDEEM_MIN_PHP", "")  # Set the approved minimum before use.

# ─────────────────────────────────────────────
# OFFLINE SQLITE DB (for when internet is down)
# ─────────────────────────────────────────────
OFFLINE_DB_PATH = "offline_transactions.db"

STORE_DB_PATH = os.getenv("JUNKVEND_DB", os.path.join(
    _BASE_DIR, "junkvend.db" if USE_MOCK_HARDWARE else "junkvend_hardware.db"
))

WEB_HOST = os.getenv("JUNKVEND_WEB_HOST", "0.0.0.0" if USE_MOCK_HARDWARE else "127.0.0.1")
WEB_PORT = int(os.getenv("JUNKVEND_WEB_PORT", "8000"))
DASHBOARD_DIR = os.path.join(os.path.dirname(_BASE_DIR), "dashboard")
DEMO_ACTIONS_ENABLED = USE_MOCK_HARDWARE

# ─────────────────────────────────────────────
# DISPLAY / KIOSK SERVER
# The Python backend hosts a local WebSocket server.
# The Kiosk UI connects to this on the same machine.
# ─────────────────────────────────────────────
KIOSK_WS_HOST = "localhost"
KIOSK_WS_PORT = 8765

# ─────────────────────────────────────────────
# CAMERA
# ─────────────────────────────────────────────
CAMERA_INDEX = int(os.getenv("JUNKVEND_CAMERA_INDEX", "0"))
CAMERA_SOURCE = os.getenv("JUNKVEND_CAMERA_SOURCE", "")  # Optional stable V4L2 device path
PROTOTYPE_BOTTLE_DETECTOR = os.getenv("JUNKVEND_BOTTLE_DETECTOR", "")  # Local .pt path
if not USE_MOCK_HARDWARE and not PROTOTYPE_BOTTLE_DETECTOR:
    PROTOTYPE_BOTTLE_DETECTOR = os.path.join(_BASE_DIR, "ai", "models", "yolov8n.pt")
CAMERA_WIDTH  = 640
CAMERA_HEIGHT = 480
