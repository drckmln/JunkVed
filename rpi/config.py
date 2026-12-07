# =============================================================================
# config.py — JunkVend Global Configuration
# =============================================================================

import os

# ─────────────────────────────────────────────
# HARDWARE TOGGLE
# Set True while developing on your laptop.
# Set False when deploying on the real RPi 5.
# ─────────────────────────────────────────────
USE_MOCK_HARDWARE = True

# ─────────────────────────────────────────────
# SUPABASE CLOUD CONFIG
# Set via environment variables (or .env) before production deployment.
# ─────────────────────────────────────────────
SUPABASE_URL = os.getenv("SUPABASE_URL", "https://your-project-id.supabase.co")
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "your-supabase-anon-key")

# ─────────────────────────────────────────────
# ESP32 SERIAL COMMUNICATION (Real Hardware Only)
# ─────────────────────────────────────────────
ESP32_PORT = "/dev/ttyUSB0"     # On Linux RPi: /dev/ttyUSB0 or /dev/ttyAMA0
ESP32_BAUD_RATE = 115200

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))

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

# ─────────────────────────────────────────────
# SEMAPHORE SMS CONFIG (Philippine SMS API)
# Sign up at https://semaphore.co
# ─────────────────────────────────────────────
SEMAPHORE_API_KEY = os.getenv("SEMAPHORE_API_KEY", "your-semaphore-api-key")
BARANGAY_CONTACT_NUMBER = os.getenv("BARANGAY_CONTACT_NUMBER", "09XXXXXXXXX")

# ─────────────────────────────────────────────
# OFFLINE SQLITE DB (for when internet is down)
# ─────────────────────────────────────────────
OFFLINE_DB_PATH = "offline_transactions.db"

STORE_DB_PATH = os.getenv("JUNKVEND_DB", os.path.join(_BASE_DIR, "junkvend.db"))

WEB_HOST = os.getenv("JUNKVEND_WEB_HOST", "0.0.0.0")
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
CAMERA_INDEX = 0    # 0 = default laptop cam or first USB cam on RPi
CAMERA_WIDTH  = 640
CAMERA_HEIGHT = 480
