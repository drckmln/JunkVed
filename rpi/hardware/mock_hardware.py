# =============================================================================
# hardware/mock_hardware.py — Mock Simulators for All Physical Hardware
# =============================================================================
# All functions here mimic real hardware behavior using:
#   - Random values for sensors
#   - Console prints for actuators
#   - Fake QR codes for testing
# When USE_MOCK_HARDWARE = False in config.py, these are never called.
# =============================================================================

import random
import time
import datetime


class MockCamera:
    """
    Simulates the Raspberry Pi Camera Module 3 or a USB webcam.
    Instead of capturing a real frame, returns a fake classification result.
    """

    # Cycle through these results to simulate a sequence of deposits
    _scenario_queue = [
        "pet_medium",   # Simulates a valid 500ml bottle
        "pet_small",    # Simulates a valid 350ml bottle
        "non_pet",      # Simulates a rejected can
        "pet_large",    # Simulates a valid 1.5L bottle
        "pet_medium",   # Simulates a liquid-filled bottle (caught by weight check)
    ]
    _scenario_index = 0

    def capture_frame(self):
        """Returns a mock camera frame object (dict simulating what OpenCV returns)."""
        category = self._get_next_scenario()
        print(f"[MOCK CAMERA] 📷 Captured frame → simulating: {category}")
        return {"mock_category": category, "timestamp": time.time()}

    def _get_next_scenario(self):
        cat = self._scenario_queue[self._scenario_index % len(self._scenario_queue)]
        self._scenario_index += 1
        return cat

    def release(self):
        print("[MOCK CAMERA] Camera released.")


class MockClassifier:
    """
    Simulates the YOLOv8n-cls ONNX inference engine.
    In real mode, this runs a neural network. In mock mode, reads the
    mock_category from the frame dict and returns it with a fake confidence score.
    """

    LABELS = ["empty_cradle", "non_pet", "pet_large", "pet_medium", "pet_small"]

    def predict(self, frame: dict) -> dict:
        """
        Returns:
            {
                "class_name": str,
                "confidence": float,
                "all_scores": dict
            }
        """
        category = frame.get("mock_category", "empty_cradle")

        # Simulate realistic confidence scores
        if category == "empty_cradle":
            confidence = round(random.uniform(0.92, 0.99), 3)
        elif category == "non_pet":
            confidence = round(random.uniform(0.78, 0.95), 3)
        else:
            # Valid PET bottles have high confidence
            confidence = round(random.uniform(0.85, 0.97), 3)

        print(f"[MOCK AI]     🤖 Predicted: {category} | Confidence: {confidence*100:.1f}%")

        return {
            "class_name": category,
            "confidence": confidence,
        }


class MockHX711:
    """
    Simulates the HX711 Load Cell amplifier + Load Cell sensor.
    Returns a simulated weight in grams based on the expected bottle type.
    """

    # Weight profiles for each bottle type (grams)
    WEIGHT_PROFILES = {
        "pet_small":  (12.0, 16.5),    # Normal empty small PET
        "pet_medium": (18.0, 24.5),    # Normal empty medium PET
        "pet_large":  (30.0, 46.0),    # Normal empty large PET
        "non_pet":    (12.0, 18.0),    # Aluminum can / glass
    }

    # Fraud scenario: the 5th bottle in MockCamera queue is filled with liquid
    _call_count = 0

    def read_weight(self, expected_category: str = "pet_medium") -> float:
        """
        Returns a simulated weight reading in grams.
        On the 4th call, simulates a liquid-filled bottle to test fraud detection.
        """
        self._call_count += 1

        # Simulate fraud: liquid-filled bottle on 4th transaction
        if self._call_count == 4 and expected_category == "pet_medium":
            fraudulent_weight = round(random.uniform(180.0, 220.0), 1)
            print(f"[MOCK HX711]  ⚖️  Weight: {fraudulent_weight}g  ⚠️  (Liquid detected!)")
            return fraudulent_weight

        min_w, max_w = self.WEIGHT_PROFILES.get(expected_category, (10.0, 50.0))
        weight = round(random.uniform(min_w, max_w), 1)
        print(f"[MOCK HX711]  ⚖️  Weight: {weight}g")
        return weight

    def tare(self):
        """Simulates re-zeroing the load cell."""
        print("[MOCK HX711]  🔄 Tare (zero) complete.")


class MockIRSensor:
    """
    Simulates the E18-D80NK Adjustable Infrared Photoelectric Sensor.
    Returns True when a bottle is detected in the scan cradle.
    """

    def is_bottle_present(self) -> bool:
        # In mock mode, always returns True during a transaction
        print("[MOCK IR]     🔴 IR Sensor: Bottle detected in cradle.")
        return True


class MockUltrasonicSensor:
    """
    Simulates the JSN-SR04T Waterproof Ultrasonic Sensor for bin fill level.
    Returns a distance in centimeters from the sensor to the bottle pile surface.
    Bin is 60cm deep. 0cm = full, 60cm = empty.
    """

    _simulated_fill_cm = 13.2  # Start at ~78% full (matches dashboard demo state)

    def read_distance_cm(self) -> float:
        """Returns simulated distance (cm). Lower = more full."""
        # Simulate gradual filling over multiple transactions
        self._simulated_fill_cm = max(0.0, self._simulated_fill_cm - 2.0)
        fill_pct = round((1 - self._simulated_fill_cm / 60.0) * 100, 1)
        print(f"[MOCK SONIC]  📡 Bin distance: {self._simulated_fill_cm:.1f}cm | Fill: {fill_pct}%")
        return self._simulated_fill_cm


class MockServo:
    """
    Simulates the MG996R Metal Gear Servo Motor that controls the diverter gate.
    - "accept" → +45° (routes bottle to storage bin)
    - "reject" → -45° (returns bottle to the user)
    - "neutral" → 0°  (closed / ready position)
    """

    POSITIONS = {
        "neutral": 0,
        "accept":  45,
        "reject": -45,
    }

    def set_position(self, direction: str):
        angle = self.POSITIONS.get(direction, 0)
        emoji = {"accept": "✅", "reject": "❌", "neutral": "⏸️"}.get(direction, "❓")
        print(f"[MOCK SERVO]  {emoji} Diverter gate → {direction.upper()} ({angle}°)")
        time.sleep(0.3)  # Simulate physical movement delay


class MockQRScanner:
    """
    Simulates the GM65 QR Code Scanner reading a QCitizen ID card.
    In mock mode, generates a fake QCitizen ID string.
    """

    _test_citizens = [
        {"qcitizen_id": "QC-2024-001928", "name": "Maria Santos",   "balance": 12.50},
        {"qcitizen_id": "QC-2024-004471", "name": "Juan dela Cruz", "balance": 5.00},
        {"qcitizen_id": "QC-2024-009823", "name": "Ana Reyes",      "balance": 0.00},
    ]
    _citizen_index = 0

    def scan(self) -> str:
        """Simulates scanning a QCitizen ID QR code. Returns the QCitizen ID string."""
        citizen = self._test_citizens[self._citizen_index % len(self._test_citizens)]
        self._citizen_index += 1
        print(f"[MOCK QR]     🪪 QR Scanned: {citizen['qcitizen_id']} ({citizen['name']})")
        return citizen["qcitizen_id"]


class MockThermalPrinter:
    """
    Simulates the 58mm ESC/POS Thermal Receipt Printer.
    Prints a formatted receipt to the console instead of paper.
    """

    def print_receipt(self, data: dict):
        """
        Expected data dict keys:
            citizen_id, citizen_name, bottle_category, weight_g,
            credited_amount, new_balance, reference_no, timestamp
        """
        timestamp = data.get("timestamp", datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        print("\n" + "=" * 42)
        print("        JUNKYARD VENDING MACHINE")
        print("    MATA Compound, Brgy. Culiat, QC")
        print("=" * 42)
        print(f"  Ref No:    {data.get('reference_no', 'JV-MOCK-0001')}")
        print(f"  Date/Time: {timestamp}")
        print("-" * 42)
        print(f"  Citizen:   {data.get('citizen_name', 'Unknown')}")
        print(f"  ID:        {data.get('citizen_id', 'N/A')}")
        print("-" * 42)
        print(f"  Bottle:    {data.get('bottle_category', 'N/A').replace('_', ' ').upper()}")
        print(f"  Weight:    {data.get('weight_g', 0):.1f}g")
        print(f"  Credited:  PHP {data.get('credited_amount', 0):.2f}")
        print(f"  Balance:   PHP {data.get('new_balance', 0):.2f}")
        print("=" * 42)
        print("   Thank you for keeping our barangay")
        print("          clean and green! 🌿")
        print("=" * 42 + "\n")
