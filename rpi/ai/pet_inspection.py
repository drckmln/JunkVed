"""Visual PET eligibility and bottle profile inspection for the Pi and laptop."""

import ast
from dataclasses import dataclass
from pathlib import Path
import re

import cv2
import numpy as np

from ai.classifier import PredictionStreak
from ai.webcam_detection import crop_bottle
from config import CONFIDENCE_THRESHOLD, CONSECUTIVE_FRAMES_REQUIRED, PET_MODEL_PATH


VOLUME_CATEGORIES = {250: "pet_small", 350: "pet_small", 500: "pet_medium",
                     1000: "pet_large", 1500: "pet_large"}
REJECT_LABELS = {"non_pet": "Item classified as non-PET.",
                 "unsupported_pet": "PET profile is not accepted by this kiosk."}
PROFILE = re.compile(r"pet_(250|350|500|1000|1500)ml_(round|square|contoured)")


def bottle_profile(label):
    if not isinstance(label, str):
        return None
    match = PROFILE.fullmatch(label)
    if not match:
        return None
    volume_ml, shape = int(match[1]), match[2]
    return {"class_name": VOLUME_CATEGORIES[volume_ml], "volume_ml": volume_ml, "shape": shape}


def validate_pet_labels(labels):
    names = set(labels)
    missing = REJECT_LABELS.keys() - names
    profiles = [bottle_profile(label) for label in names if label not in REJECT_LABELS]
    if any(profile is None for profile in profiles) or len(names) != len(labels):
        raise ValueError("Use unique pet_<volume>ml_<shape>, non_pet and unsupported_pet labels.")
    if missing or {p["volume_ml"] for p in profiles} != set(VOLUME_CATEGORIES):
        raise ValueError("PET model must include all five supported volumes, non_pet and unsupported_pet.")


class PETClassifier:
    """Read a trained Ultralytics classification ONNX export, using its own label order."""

    def __init__(self, model_path=PET_MODEL_PATH):
        path = Path(model_path)
        if not path.is_file():
            raise FileNotFoundError(f"PET acceptance model missing: {path}. See PET_MODEL.md for training/export.")
        import onnxruntime as ort

        self.session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        metadata = self.session.get_modelmeta().custom_metadata_map
        try:
            names = ast.literal_eval(metadata["names"])
            if not isinstance(names, dict) or set(names) != set(range(len(names))):
                raise ValueError("Non-contiguous class indices")
            self.labels = [names[i] for i in range(len(names))]
        except (KeyError, SyntaxError, TypeError, ValueError) as exc:
            raise ValueError("PET ONNX model needs embedded Ultralytics class names.") from exc

        validate_pet_labels(self.labels)
        inputs, outputs = self.session.get_inputs(), self.session.get_outputs()
        if metadata.get("task") != "classify" or len(inputs) != 1 or len(outputs) != 1:
            raise ValueError("Use an Ultralytics classify ONNX export for PET acceptance.")
        picture, logits = inputs[0], outputs[0]
        shape = picture.shape
        if (len(shape) != 4 or shape[:2] != [1, 3] or not isinstance(shape[2], int)
                or shape[2] != shape[3] or shape[2] <= 0 or picture.type != "tensor(float)"
                or logits.shape != [1, len(self.labels)]):
            raise ValueError("PET ONNX model must use a fixed batch-1 square RGB input and one score per class.")
        self.input_name, self.input_size = picture.name, shape[2]

    def predict(self, crop):
        pixels = cv2.resize(crop, (self.input_size, self.input_size), interpolation=cv2.INTER_LINEAR)
        rgb = cv2.cvtColor(pixels, cv2.COLOR_BGR2RGB)
        blob = np.ascontiguousarray(rgb.transpose(2, 0, 1)[None], dtype=np.float32) / 255.0
        scores = self.session.run(None, {self.input_name: blob})[0][0]
        if (not np.isfinite(scores).all() or np.any(scores < 0) or np.any(scores > 1)
                or not np.isclose(scores.sum(), 1, atol=0.01)):
            raise RuntimeError("PET model returned invalid class probabilities.")
        best = int(np.argmax(scores))
        label, confidence = self.labels[best], float(scores[best])
        profile = bottle_profile(label)
        return {
            **(profile or {"class_name": label}), "raw_class": label, "confidence": confidence,
            "eligible": profile is not None, "reason": REJECT_LABELS.get(label),
        }


@dataclass(frozen=True)
class FrameInspection:
    boxes: list
    prediction: dict | None = None
    issue: str | None = None


def locate_bottle(frame, detector):
    if frame is None or not frame.size:
        return [], None, "Camera frame unavailable."
    boxes = detector.find_bottles(frame)
    if not boxes:
        return boxes, None, "No bottle detected."
    if len(boxes) != 1:
        return boxes, None, "Show only one bottle at a time."
    x1, y1, x2, y2 = boxes[0]
    height, width = frame.shape[:2]
    if min(x1, y1, width - x2, height - y2) < 3:
        return boxes, None, "Keep the entire bottle in view."
    return boxes, crop_bottle(frame, boxes[0]), None


class PETInspector:
    def __init__(self, detector, classifier):
        self.detector = detector
        self.classifier = classifier

    def inspect_frame(self, frame):
        boxes, crop, issue = locate_bottle(frame, self.detector)
        return FrameInspection(boxes, issue=issue) if issue else FrameInspection(boxes, self.classifier.predict(crop))

    def classify_stable(self, capture):
        streak = PredictionStreak()
        reason = "Could not identify a supported PET bottle."
        for _ in range(CONSECUTIVE_FRAMES_REQUIRED + 2):
            frame = self.inspect_frame(capture())
            count = streak.update(frame.prediction)
            if count >= CONSECUTIVE_FRAMES_REQUIRED:
                return frame.prediction
            if frame.issue:
                reason = frame.issue
            elif frame.prediction["confidence"] < CONFIDENCE_THRESHOLD:
                reason = "Bottle profile is uncertain. Try an empty, supported PET bottle."
            else:
                reason = "Bottle classification did not stabilize. Keep the bottle still."
        return {"class_name": "unknown", "eligible": False, "confidence": 0.0, "reason": reason}
