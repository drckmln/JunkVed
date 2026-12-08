# =============================================================================
# hardware/controller.py — Hardware Abstraction Layer (HAL)
# =============================================================================
# This file provides a single unified interface to all hardware.
# The rest of the application ONLY calls this controller — never the
# hardware libraries directly. This makes swapping mock vs real seamless.
# =============================================================================

import sys
import os
import math
import time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import (
    USE_MOCK_HARDWARE,
    WEIGHT_TOLERANCE,
    CAMERA_INDEX, CAMERA_WIDTH, CAMERA_HEIGHT,
    ESP32_PORT, ESP32_BAUD_RATE, QR_DEVICE, QR_SERIAL_PORT, QR_BAUD_RATE,
    PRINTER_DEVICE, PRINTER_SERIAL_PORT, PRINTER_BAUD_RATE, BIN_EMPTY_CM, BIN_FULL_CM,
    FEEDER_ENABLED, FEED_PULSE_MS, CAMERA_SOURCE, PROTOTYPE_BOTTLE_DETECTOR,
)
from hardware.esp32_link import ESP32Link, HardwareFault


class HardwareController:
    """
    Central Hardware Abstraction Layer.
    All state machine logic calls methods on this class — never hardware directly.
    """

    def __init__(self):
        self.mock = USE_MOCK_HARDWARE
        self.feeder_enabled = False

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
        if not self.mock:
            present = self.link.request("READ_IR", "IR_STATE").get("present")
            if not isinstance(present, bool):
                raise HardwareFault("Invalid cradle sensor response")
            return present
        return self.ir_sensor.is_bottle_present()

    def prepare_empty_cradle(self):
        if not self.mock:
            if self.is_bottle_in_cradle():
                raise HardwareFault("Clear the scan cradle before restarting JunkVend")
            self.link.request("TARE_LOADCELL", "TARE_COMPLETE")

    def feed_once(self):
        if self.feeder_enabled:
            self.link.request("FEED", "FEED_DONE", duration_ms=FEED_PULSE_MS)

    def capture_and_classify(self) -> dict:
        """
        Captures camera frame(s) and runs the AI classifier.
        Returns classification result dict: {"class_name": str, "confidence": float}
        """
        if hasattr(self.classifier, "classify_stable"):
            result = self.classifier.classify_stable(self.camera)
            if result is None:
                return {"class_name": "unknown", "confidence": 0.0}
            return result

        frame = self.camera.capture_frame()
        return self.classifier.predict(frame)

    def capture_frame(self):
        """Captures a frame from the real OpenCV camera when USE_MOCK_HARDWARE=False."""
        ret, frame = self.cap.read()
        if not ret:
            raise HardwareFault("Failed to read frame from camera")
        if self.detector is not None:
            from ai.webcam_detection import crop_bottle
            boxes = self.detector.find_bottles(frame)
            if len(boxes) != 1:
                return None
            return crop_bottle(frame, boxes[0])
        return frame

    def read_weight(self, expected_category: str = "pet_medium") -> float:
        """
        Reads the load cell and returns the weight in grams.
        The physical scale is tared while the cradle is empty, before intake.
        """
        if self.mock:
            return self.load_cell.read_weight(expected_category)
        return self.link.number("READ_WEIGHT", "WEIGHT_READING", "weight_g")

    def validate_weight(self, category: str, measured_weight: float) -> bool:
        """
        Checks if the measured weight is within the acceptable range for the category.
        Returns False if the bottle is likely filled with liquid or foreign objects.
        """
        tolerance = WEIGHT_TOLERANCE.get(category)
        if not tolerance:
            return False
        is_valid = math.isfinite(measured_weight) and tolerance["min"] <= measured_weight <= tolerance["max"]
        if not is_valid:
            print(f"[HAL] ⚠️  Weight out of tolerance for {category}: "
                  f"{measured_weight}g (expected {tolerance['min']}–{tolerance['max']}g)")
        return is_valid

    def accept_bottle(self):
        """Rotates the diverter servo to route the bottle into the storage bin."""
        self._sort("ACCEPT")

    def reject_bottle(self):
        """Rotates the diverter servo to return the bottle to the user."""
        self._sort("REJECT")

    def _sort(self, action):
        if self.mock:
            self.servo.set_position(action.lower())
            time.sleep(1)
            self.servo.set_position("neutral")
            return
        if not self.is_bottle_in_cradle():
            raise HardwareFault("Bottle is no longer in the scan cradle")
        self.link.request("SORT", "SORT_DONE", action=action)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if not self.is_bottle_in_cradle():
                return
            time.sleep(0.15)
        raise HardwareFault("Cradle did not clear after sorting; check the chute")

    def read_bin_fill_percent(self) -> float:
        """
        Reads the ultrasonic sensor and converts distance to fill percentage.
        Bin depth is assumed to be 60cm. Returns 0.0 (empty) to 100.0 (full).
        """
        return self.read_bin_level()[0]

    def read_bin_level(self):
        if self.mock:
            distance_cm = self.ultrasonic.read_distance_cm()
            empty, full = 60.0, 0.0
        else:
            distance_cm = self.link.number("READ_ULTRASONIC", "BIN_LEVEL", "distance_cm")
            if not 0 < distance_cm <= 510:
                raise HardwareFault("Bin sensor returned an out-of-range distance")
            empty, full = BIN_EMPTY_CM, BIN_FULL_CM
        fill_pct = max(0.0, min(100.0, (empty - distance_cm) * 100 / (empty - full)))
        return round(fill_pct, 1), round(distance_cm, 1)

    def print_receipt(self, data: dict):
        """Sends receipt data to the thermal printer."""
        if self.mock:
            self.printer.print_receipt(data)
        else:
            from hardware.peripherals import print_escpos_receipt
            print_escpos_receipt(data, device=PRINTER_DEVICE, serial_port=PRINTER_SERIAL_PORT,
                                 baud=PRINTER_BAUD_RATE)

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
            from hardware.peripherals import HIDQRScanner, SerialQRScanner

            if bool(QR_DEVICE) == bool(QR_SERIAL_PORT):
                raise HardwareFault("Set exactly one of JUNKVEND_QR_DEVICE or JUNKVEND_QR_SERIAL_PORT")
            if bool(PRINTER_DEVICE) == bool(PRINTER_SERIAL_PORT):
                raise HardwareFault("Set exactly one of JUNKVEND_PRINTER_DEVICE or JUNKVEND_PRINTER_SERIAL_PORT")
            ports = [p for p in (ESP32_PORT, QR_SERIAL_PORT, PRINTER_SERIAL_PORT) if p]
            if len({os.path.realpath(p) for p in ports}) != len(ports):
                raise HardwareFault("ESP32, QR scanner, and printer must use separate serial ports")
            if not 0 < BIN_FULL_CM < BIN_EMPTY_CM <= 510:
                raise HardwareFault("Check the measured empty and full ultrasonic distances")
            if FEEDER_ENABLED and not 100 <= FEED_PULSE_MS <= 1500:
                raise HardwareFault("Feeder pulse must be 100–1500 ms")

            # Camera
            if CAMERA_SOURCE == "picamera2":
                from hardware.peripherals import PiCameraCapture
                self.cap = PiCameraCapture(CAMERA_WIDTH, CAMERA_HEIGHT)
            else:
                self.cap = cv2.VideoCapture(CAMERA_SOURCE or CAMERA_INDEX)
                if not self.cap.isOpened():
                    raise HardwareFault("Could not open the configured OpenCV/V4L2 camera")
                self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAMERA_WIDTH)
                self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAMERA_HEIGHT)

            # AI Classifier
            self.classifier = YOLOClassifier()
            self.detector = None
            if PROTOTYPE_BOTTLE_DETECTOR:
                from ai.webcam_detection import WebcamBottleDetector
                if not os.path.isfile(PROTOTYPE_BOTTLE_DETECTOR):
                    raise HardwareFault("Configured detector weights not found; download them before the demo")
                self.detector = WebcamBottleDetector(PROTOTYPE_BOTTLE_DETECTOR)

            # Camera wrapper that uses OpenCV
            self.camera = self  # self.capture_frame handles it

            # Serial link to ESP32
            self.qr_scanner = (SerialQRScanner(QR_SERIAL_PORT, QR_BAUD_RATE)
                               if QR_SERIAL_PORT else HIDQRScanner(QR_DEVICE))
            self.link = ESP32Link(ESP32_PORT, ESP32_BAUD_RATE)
            time.sleep(2)  # USB serial open can reset the ESP32.
            info = self.link.request("PING", "PONG")
            if info.get("protocol") != 1 or info.get("calibrated") is not True:
                raise HardwareFault("Flash the matching ESP32 sketch and calibrate the HX711 before deposits")
            if FEEDER_ENABLED and info.get("feeder") is not True:
                raise HardwareFault("Enable the feeder on the ESP32 sketch before using JUNKVEND_FEEDER")
            self.feeder_enabled = FEEDER_ENABLED

            print("[HAL] All real hardware initialized successfully.")

        except Exception as e:
            self.close()
            print(f"[HAL] ❌ Failed to initialize real hardware: {e}")
            raise

    def close(self):
        for name, method in (("link", "close"), ("qr_scanner", "close"), ("cap", "release")):
            dev = getattr(self, name, None)
            if dev is not None and hasattr(dev, method):
                try:
                    getattr(dev, method)()
                except OSError as exc:
                    print(f"[HAL] Could not close {name}: {exc}")
