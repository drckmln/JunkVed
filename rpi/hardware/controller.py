# =============================================================================
# hardware/controller.py — Hardware Abstraction Layer (HAL)
# =============================================================================
# This file provides a single unified interface to all hardware.
# The rest of the application ONLY calls this controller — never the
# hardware libraries directly. This makes swapping mock vs real seamless.
# =============================================================================

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import (
    USE_MOCK_HARDWARE,
    WEIGHT_TOLERANCE,
    CAMERA_INDEX, CAMERA_WIDTH, CAMERA_HEIGHT,
    ESP32_PORT, ESP32_BAUD_RATE
)


class HardwareController:
    """
    Central Hardware Abstraction Layer.
    All state machine logic calls methods on this class — never hardware directly.
    """

    def __init__(self):
        self.mock = USE_MOCK_HARDWARE

        if self.mock:
            # ── MOCK MODE: Import all simulators ──
            from hardware.mock_hardware import (
                MockCamera, MockClassifier, MockHX711, MockIRSensor,
                MockUltrasonicSensor, MockServo, MockQRScanner, MockThermalPrinter
            )
            self.camera     = MockCamera()
            self.classifier = MockClassifier()
            self.load_cell  = MockHX711()
            self.ir_sensor  = MockIRSensor()
            self.ultrasonic = MockUltrasonicSensor()
            self.servo      = MockServo()
            self.qr_scanner = MockQRScanner()
            self.printer    = MockThermalPrinter()
            print("[HAL] ⚙️  Running in MOCK HARDWARE mode. No physical sensors needed.")

        else:
            # ── REAL MODE: Import actual hardware drivers ──
            self._init_real_hardware()
            print("[HAL] ⚙️  Running in REAL HARDWARE mode.")

    # ─────────────────────────────────────────────────────────────────
    # PUBLIC API — Called by state_machine.py
    # ─────────────────────────────────────────────────────────────────

    def scan_qr_code(self) -> str:
        """
        Reads a QCitizen ID from the QR scanner.
        Returns the raw QCitizen ID string (e.g., "QC-2024-001928").
        """
        return self.qr_scanner.scan()

    def is_bottle_in_cradle(self) -> bool:
        """Returns True if an object is detected in the scan cradle."""
        return self.ir_sensor.is_bottle_present()

    def capture_and_classify(self) -> dict:
        """
        Captures camera frame(s) and runs the AI classifier.
        Returns classification result dict: {"class_name": str, "confidence": float}
        """
        if hasattr(self.classifier, "classify_stable"):
            result = self.classifier.classify_stable(self.camera)
            if result is None:
                return {"class_name": "empty_cradle", "confidence": 0.0}
            return result

        frame = self.camera.capture_frame()
        return self.classifier.predict(frame)

    def capture_frame(self):
        """Captures a frame from the real OpenCV camera when USE_MOCK_HARDWARE=False."""
        ret, frame = self.cap.read()
        if not ret:
            raise RuntimeError("[HAL] Failed to read frame from camera.")
        return frame

    def read_weight(self, expected_category: str = "pet_medium") -> float:
        """
        Reads the load cell and returns the weight in grams.
        Tares (re-zeros) the sensor before reading.
        """
        self.load_cell.tare()
        import time
        time.sleep(0.4)  # Wait 400ms for vibration to settle
        return self.load_cell.read_weight(expected_category)

    def validate_weight(self, category: str, measured_weight: float) -> bool:
        """
        Checks if the measured weight is within the acceptable range for the category.
        Returns False if the bottle is likely filled with liquid or foreign objects.
        """
        tolerance = WEIGHT_TOLERANCE.get(category)
        if not tolerance:
            return False
        is_valid = tolerance["min"] <= measured_weight <= tolerance["max"]
        if not is_valid:
            print(f"[HAL] ⚠️  Weight out of tolerance for {category}: "
                  f"{measured_weight}g (expected {tolerance['min']}–{tolerance['max']}g)")
        return is_valid

    def accept_bottle(self):
        """Rotates the diverter servo to route the bottle into the storage bin."""
        self.servo.set_position("accept")
        import time
        time.sleep(1.0)   # Give bottle time to slide through
        self.servo.set_position("neutral")

    def reject_bottle(self):
        """Rotates the diverter servo to return the bottle to the user."""
        self.servo.set_position("reject")
        import time
        time.sleep(1.0)
        self.servo.set_position("neutral")

    def read_bin_fill_percent(self) -> float:
        """
        Reads the ultrasonic sensor and converts distance to fill percentage.
        Bin depth is assumed to be 60cm. Returns 0.0 (empty) to 100.0 (full).
        """
        BIN_DEPTH_CM = 60.0
        distance_cm = self.ultrasonic.read_distance_cm()
        fill_pct = max(0.0, min(100.0, (1 - distance_cm / BIN_DEPTH_CM) * 100))
        return round(fill_pct, 1)

    def print_receipt(self, data: dict):
        """Sends receipt data to the thermal printer."""
        self.printer.print_receipt(data)

    def set_mock_fill(self, fill_pct: float):
        """Sets the mock ultrasonic fill level (used by the dashboard demo controls)."""
        if self.mock:
            self.ultrasonic._simulated_fill_cm = max(
                0.0, 60.0 * (1.0 - max(0.0, min(100.0, fill_pct)) / 100.0)
            )

    def reset_mock_bin(self):
        """Resets the mock bin to an empty state after a collection."""
        self.set_mock_fill(8.0)

    # ─────────────────────────────────────────────────────────────────
    # REAL HARDWARE INITIALIZATION (runs only when USE_MOCK_HARDWARE=False)
    # ─────────────────────────────────────────────────────────────────

    def _init_real_hardware(self):
        """
        Initializes all real hardware drivers.
        These imports only succeed on a Raspberry Pi 5 with drivers installed.
        """
        try:
            import cv2
            from ai.classifier import YOLOClassifier
            import serial

            # Camera
            self.cap = cv2.VideoCapture(CAMERA_INDEX)
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAMERA_WIDTH)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAMERA_HEIGHT)

            # AI Classifier
            self.classifier = YOLOClassifier()

            # Camera wrapper that uses OpenCV
            self.camera = self  # self.capture_frame handles it

            # Serial link to ESP32
            self.serial_conn = serial.Serial(ESP32_PORT, ESP32_BAUD_RATE, timeout=2)

            # TODO: Initialize GPIO-based IR sensor, QR scanner USB HID,
            #       ESC/POS thermal printer, etc.
            print("[HAL] All real hardware initialized successfully.")

        except Exception as e:
            print(f"[HAL] ❌ Failed to initialize real hardware: {e}")
            raise
