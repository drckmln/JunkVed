"""
Test visual PET profiles on images or a live camera. Without the acceptance
model, use the legacy classifier as a size-only preview.

Usage (from JunkVend/ or JunkVend/rpi/):
    python rpi/test_ai.py --image path/to/bottle.jpg
    python rpi/test_ai.py --image path/to/folder_of_images/
    python rpi/test_ai.py --webcam
"""
import argparse
import os
import sys
import time

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2
from ai.classifier import PredictionStreak, YOLOClassifier
from ai.pet_inspection import PETClassifier, PETInspector
from ai.webcam_detection import DETECTOR_MODEL, WebcamBottleDetector, crop_bottle
from config import (CAMERA_HEIGHT, CAMERA_INDEX, CAMERA_SOURCE, CAMERA_WIDTH,
                    CONFIDENCE_THRESHOLD, CONSECUTIVE_FRAMES_REQUIRED, DEFAULT_PET_MODEL_PATH,
                    PET_MODEL_PATH, PROTOTYPE_BOTTLE_DETECTOR)

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def print_result(label: str, result: dict):
    conf_pct = result["confidence"] * 100
    accepted = result["confidence"] >= CONFIDENCE_THRESHOLD
    status = "HIGH CONF" if accepted else f"LOW CONF (<{CONFIDENCE_THRESHOLD*100:.0f}%)"
    print(
        f"  {label:<30} -> raw={result['raw_class']:<10} "
        f"mapped={result['class_name']:<10} conf={conf_pct:5.1f}% [{status}]"
    )


def test_images(clf, target: str, inspector=None):
    if os.path.isdir(target):
        files = [
            os.path.join(target, f)
            for f in sorted(os.listdir(target))
            if os.path.splitext(f)[1].lower() in IMAGE_EXTS
        ]
    elif os.path.isfile(target):
        files = [target]
    else:
        print(f"Path not found: {target}")
        sys.exit(1)

    if not files:
        print(f"No images found in: {target}")
        sys.exit(1)

    print(f"\nTesting {len(files)} image(s) - {'PET profile (single frame)' if inspector else 'size preview only'}:\n")
    for path in files:
        frame = cv2.imread(path)
        if frame is None:
            print(f"  [SKIP] Could not read image: {path}")
            continue
        if inspector:
            observation = inspector.inspect_frame(frame)
            result = observation.prediction
            detail = observation.issue or f"{result['raw_class']} ({result['confidence']:.1%})"
            if result and result["confidence"] < CONFIDENCE_THRESHOLD:
                detail = "Uncertain - " + detail
            print(f"  {os.path.basename(path)}: {detail}")
        else:
            print_result(os.path.basename(path), clf.predict(frame, verbose=False))


def inspect_webcam_frame(frame, detector, clf, streak):
    boxes = detector.find_bottles(frame)
    result = clf.predict(crop_bottle(frame, boxes[0]), verbose=False) if len(boxes) == 1 else None
    count = streak.update(result)
    if not boxes:
        return boxes, "No bottle found", "Show one bottle in good light", (0, 190, 255)
    if len(boxes) > 1:
        return boxes, "Multiple bottles found", "Show one bottle at a time", (0, 190, 255)

    label = result["raw_class"].removeprefix("pb_")
    guess = f"Size guess: {label} | {result['confidence']:.1%}"
    if count == 0:
        guess = "Uncertain: " + guess
    return boxes, "Size preview only - PET unverified", guess, (0, 190, 255)


def inspect_pet_frame(frame, inspector, streak):
    observation = inspector.inspect_frame(frame)
    result = observation.prediction
    count = streak.update(result)
    waiting, accepted, rejected = (0, 190, 255), (40, 220, 60), (0, 0, 245)
    if observation.issue:
        return observation.boxes, "No eligibility decision", observation.issue, waiting
    if count == 0:
        return observation.boxes, "Uncertain - not eligible", f"Confidence: {result['confidence']:.1%}", waiting
    if count < CONSECUTIVE_FRAMES_REQUIRED:
        return observation.boxes, f"Hold still ({count}/{CONSECUTIVE_FRAMES_REQUIRED})", "Checking bottle profile", waiting
    if not result["eligible"]:
        return observation.boxes, "Ineligible bottle", result["reason"], rejected
    detail = f"{result['shape'].title()} | {result['volume_ml']} mL | {result['class_name'].replace('_', ' ').upper()} | {result['confidence']:.1%}"
    return observation.boxes, "Eligible PET profile - visual check", detail, accepted


def test_webcam(clf, camera_source, detector, inspector=None):
    if camera_source == "picamera2":
        from hardware.peripherals import PiCameraCapture

        cap = PiCameraCapture(CAMERA_WIDTH, CAMERA_HEIGHT)
    else:
        cap = cv2.VideoCapture(camera_source)
        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"Could not open camera {camera_source}. Close other camera apps or try --camera 1.")

    gui_available = True
    streak = PredictionStreak()
    last_report = 0.0
    try:
        print(f"\nCamera {camera_source} started. Press 'q' or Ctrl+C to stop.\n")
        while True:
            ret, frame = cap.read()
            if not ret:
                print("Failed to grab frame.")
                break

            if inspector:
                boxes, status, detail, color = inspect_pet_frame(frame, inspector, streak)
            else:
                boxes, status, detail, color = inspect_webcam_frame(frame, detector, clf, streak)

            if gui_available:
                try:
                    for x1, y1, x2, y2 in boxes:
                        cv2.rectangle(frame, (x1, y1), (x2 - 1, y2 - 1), color, 2)
                    scale = min(0.75, frame.shape[1] / 640 * 0.75)
                    for y, text in ((28, status), (54, detail)):
                        cv2.putText(frame, text, (12, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 4)
                        cv2.putText(frame, text, (12, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, 2)
                    cv2.imshow("JunkVend AI Test", frame)
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        break
                except cv2.error:
                    gui_available = False
                    print("[INFO] OpenCV GUI not available (headless); printing to console only.")

            now = time.monotonic()
            if not gui_available and now - last_report >= 1:
                print(f"{status}: {detail}", flush=True)
                last_report = now
    except KeyboardInterrupt:
        print("\nStopped by user.")
    finally:
        cap.release()
        if gui_available:
            try:
                cv2.destroyAllWindows()
            except cv2.error:
                pass


def main():
    parser = argparse.ArgumentParser(description="Test JunkVend PET profiles or preview bottle size")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--image", help="Path to a bottle image or folder of images")
    group.add_argument("--webcam", action="store_true", help="Run the visual inspection on a camera")
    parser.add_argument("--camera", type=int, help="OpenCV camera index (overrides JUNKVEND_CAMERA_SOURCE)")
    parser.add_argument("--detector-model", default=PROTOTYPE_BOTTLE_DETECTOR or DETECTOR_MODEL,
                        help="Local YOLO bottle detector weights (default: yolov8n.pt)")
    parser.add_argument("--pet-model", help="Trained PET acceptance ONNX model (see PET_MODEL.md)")
    args = parser.parse_args()

    try:
        path = args.pet_model or PET_MODEL_PATH
        has_pet_model = args.pet_model is not None or path != DEFAULT_PET_MODEL_PATH or os.path.isfile(path)
        clf = PETClassifier(path) if has_pet_model else YOLOClassifier()
        if not has_pet_model:
            print("Size preview only: install trained PET acceptance weights (see PET_MODEL.md).")
        detector = None
        if args.webcam or has_pet_model:
            print("Loading bottle detector (the first run may download yolov8n.pt)...", flush=True)
            detector = WebcamBottleDetector(args.detector_model)
        inspector = PETInspector(detector, clf) if has_pet_model else None
        if args.image:
            test_images(clf, args.image, inspector)
        else:
            source = args.camera if args.camera is not None else (CAMERA_SOURCE or CAMERA_INDEX)
            test_webcam(clf, source, detector, inspector)
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"AI test error: {exc}\n")


if __name__ == "__main__":
    main()
