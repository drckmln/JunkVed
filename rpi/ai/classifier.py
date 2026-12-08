# =============================================================================
# ai/classifier.py — YOLOv8 ONNX Inference Engine (Real Hardware Mode)
# =============================================================================
# This class runs your trained best.onnx model.
# Only used when USE_MOCK_HARDWARE = False.
# Requires: ultralytics, onnxruntime, opencv-python
# =============================================================================

import math
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import (
    MODEL_PATH,
    MODEL_INPUT_SIZE,
    MODEL_CLASS_NAMES,
    CATEGORY_MAPPING,
    CONFIDENCE_THRESHOLD,
    CONSECUTIVE_FRAMES_REQUIRED,
)


class PredictionStreak:
    """Count consecutive high-confidence predictions of the same class."""

    def __init__(self):
        self.raw_class = None
        self.count = 0

    def update(self, result):
        if (result is None or not math.isfinite(result["confidence"])
                or result["confidence"] < CONFIDENCE_THRESHOLD):
            self.raw_class = None
            self.count = 0
        elif result["raw_class"] != self.raw_class:
            self.raw_class = result["raw_class"]
            self.count = 1
        else:
            self.count += 1
        return self.count


class YOLOClassifier:
    """
    Runs the exported YOLOv8n-cls ONNX model for bottle classification.
    Supports Ultralytics, ONNX Runtime, or OpenCV DNN as inference backends,
    and maps model labels (e.g., 'pb_500ml') to JunkVend categories ('pet_medium').
    """

    def __init__(self):
        if not os.path.exists(MODEL_PATH):
            raise FileNotFoundError(
                f"[AI] Model not found at '{MODEL_PATH}'. "
                "Train your model on Google Colab and copy best.onnx here."
            )

        self._backend = None
        self.class_names = list(MODEL_CLASS_NAMES)
        self._load_backend()

    def _load_backend(self):
        """Loads the lightest available ONNX inference backend."""
        try:
            from ultralytics import YOLO
            self.model = YOLO(MODEL_PATH, task="classify")
            self._backend = "ultralytics"
            print(f"[AI] ✅ Model loaded (Ultralytics): {MODEL_PATH}")
            return
        except ImportError:
            pass

        try:
            import onnxruntime as ort
            self.session = ort.InferenceSession(MODEL_PATH)
            self.input_name = self.session.get_inputs()[0].name
            self._backend = "onnxruntime"
            print(f"[AI] ✅ Model loaded (ONNX Runtime): {MODEL_PATH}")
            return
        except ImportError:
            pass

        import cv2
        self.net = cv2.dnn.readNetFromONNX(MODEL_PATH)
        self._backend = "opencv_dnn"
        print(f"[AI] ✅ Model loaded (OpenCV DNN): {MODEL_PATH}")

    def _preprocess(self, frame):
        """Center-crops and normalizes a BGR OpenCV frame to NCHW float32 RGB."""
        import cv2
        import numpy as np

        h, w = frame.shape[:2]
        crop_size = min(h, w)
        y0 = (h - crop_size) // 2
        x0 = (w - crop_size) // 2
        cropped = frame[y0:y0 + crop_size, x0:x0 + crop_size]
        resized = cv2.resize(cropped, (MODEL_INPUT_SIZE, MODEL_INPUT_SIZE))
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        return np.transpose(rgb, (2, 0, 1))[np.newaxis, ...]

    def predict(self, frame, *, verbose: bool = True) -> dict:
        """
        Runs inference on a single OpenCV frame.
        Args:
            frame: OpenCV image (numpy array from cv2.VideoCapture)
        Returns:
            {"class_name": str, "raw_class": str, "confidence": float}
        """
        import numpy as np

        if self._backend == "ultralytics":
            results = self.model(frame, verbose=False)
            top_class_id = int(results[0].probs.top1)
            raw_class = results[0].names[top_class_id]
            confidence = float(results[0].probs.top1conf)
        elif self._backend == "onnxruntime":
            blob = self._preprocess(frame)
            probs = self.session.run(None, {self.input_name: blob})[0][0]
            top_class_id = int(np.argmax(probs))
            raw_class = self.class_names[top_class_id]
            confidence = float(probs[top_class_id])
        else:
            blob = self._preprocess(frame)
            self.net.setInput(blob)
            probs = self.net.forward()[0]
            top_class_id = int(np.argmax(probs))
            raw_class = self.class_names[top_class_id]
            confidence = float(probs[top_class_id])

        mapped_class = CATEGORY_MAPPING.get(raw_class, raw_class)
        if verbose:
            print(f"[AI] 🤖 Predicted: {raw_class} → {mapped_class} | Confidence: {confidence*100:.1f}%")
        return {
            "class_name": mapped_class,
            "raw_class": raw_class,
            "confidence": confidence,
        }

    def classify_stable(self, camera, n_frames: int = None) -> dict | None:
        """
        Captures N consecutive frames and returns a classification only if
        the same class appears N times in a row with confidence >= threshold.
        This prevents false positives from motion blur or shadows.

        Args:
            camera: Hardware camera object (must have capture_frame() method)
            n_frames: Number of consistent frames required (default: CONSECUTIVE_FRAMES_REQUIRED)

        Returns:
            Classification dict if stable, or None if no stable result.
        """
        import time

        n = n_frames or CONSECUTIVE_FRAMES_REQUIRED
        streak = PredictionStreak()

        for _ in range(n + 2):  # Sample a few extra frames for stability
            frame = camera.capture_frame()
            result = self.predict(frame) if frame is not None else None
            if streak.update(result) >= n:
                return result

            time.sleep(0.05)  # ~20 FPS

        return None  # Could not get stable classification
