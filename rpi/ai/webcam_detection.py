"""Locate a bottle and crop it for the webcam size-classification test."""

from pathlib import Path

import cv2


DETECTOR_MODEL = Path(__file__).with_name("models") / "yolov8n.pt"


class WebcamBottleDetector:
    def __init__(self, model_path=DETECTOR_MODEL):
        from ultralytics import YOLO

        self.model = YOLO(str(model_path), task="detect")
        self.bottle_id = next(
            (index for index, name in self.model.names.items() if name == "bottle"), None
        )
        if self.bottle_id is None:
            raise ValueError("The detector model has no 'bottle' class.")

    def find_bottles(self, frame):
        result = self.model.predict(frame, classes=[self.bottle_id], conf=0.35, verbose=False)[0]
        h, w = frame.shape[:2]
        boxes = []
        for coords in result.boxes.xyxy.cpu().tolist():
            x1, y1, x2, y2 = map(round, coords)
            x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
            if x1 < x2 and y1 < y2:
                boxes.append((x1, y1, x2, y2))
        return boxes


def crop_bottle(frame, box):
    """Take a square crop with context, without cutting off the detected bottle."""
    x1, y1, x2, y2 = box
    h, w = frame.shape[:2]
    side = max(x2 - x1, y2 - y1)
    side = round(side * 1.2)
    x = (x1 + x2 - side) // 2
    y = (y1 + y2 - side) // 2
    # Prefer real pixels when the square can fit within the image.
    if side <= w:
        x = max(0, min(x, w - side))
    if side <= h:
        y = max(0, min(y, h - side))
    right, bottom = x + side, y + side
    crop = frame[max(0, y):min(h, bottom), max(0, x):min(w, right)]
    return cv2.copyMakeBorder(
        crop, max(0, -y), max(0, bottom - h), max(0, -x), max(0, right - w),
        cv2.BORDER_REPLICATE,
    )
