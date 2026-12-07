"""
test_ai.py - Test the trained best.onnx model on image files or a live webcam.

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
from ai.webcam_detection import DETECTOR_MODEL, WebcamBottleDetector, crop_bottle
from config import CAMERA_INDEX, CONFIDENCE_THRESHOLD, CONSECUTIVE_FRAMES_REQUIRED

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def print_result(label: str, result: dict):
    conf_pct = result["confidence"] * 100
    accepted = result["confidence"] >= CONFIDENCE_THRESHOLD
    status = "HIGH CONF" if accepted else f"LOW CONF (<{CONFIDENCE_THRESHOLD*100:.0f}%)"
    print(
        f"  {label:<30} -> raw={result['raw_class']:<10} "
        f"mapped={result['class_name']:<10} conf={conf_pct:5.1f}% [{status}]"
    )


def test_images(clf: YOLOClassifier, target: str):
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

    print(f"\nTesting {len(files)} image(s) with best.onnx:\n")
    for path in files:
        frame = cv2.imread(path)
        if frame is None:
            print(f"  [SKIP] Could not read image: {path}")
            continue
        res = clf.predict(frame)
        print_result(os.path.basename(path), res)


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
    if count >= CONSECUTIVE_FRAMES_REQUIRED:
        return boxes, "Stable size guess", guess, (40, 220, 60)
    if count == 0:
        return boxes, "Unsure of size", guess, (0, 190, 255)
    return boxes, f"Hold still ({count}/{CONSECUTIVE_FRAMES_REQUIRED})", guess, (0, 190, 255)


def test_webcam(clf: YOLOClassifier, cam_index: int, detector_model=DETECTOR_MODEL):
    cap = cv2.VideoCapture(cam_index)
    if not cap.isOpened():
        cap.release()
        print(f"Could not open webcam at index {cam_index}. Close other camera apps or try --camera 1.")
        sys.exit(1)

    gui_available = True
    streak = PredictionStreak()
    last_report = 0.0
    try:
        print("Loading the bottle detector (the first run may download yolov8n.pt)...", flush=True)
        try:
            detector = WebcamBottleDetector(detector_model)
        except (ImportError, OSError, RuntimeError, ValueError) as exc:
            print(f"Could not load the webcam bottle detector: {exc}", file=sys.stderr)
            print("Check that Ultralytics is installed and the model can download, "
                  "or supply a local detector with --detector-model.", file=sys.stderr)
            sys.exit(1)

        print(f"\nWebcam started (camera {cam_index}). Press 'q' or Ctrl+C to stop.")
        print("The camera guesses bottle size; it does not verify PET or accept deposits.\n")
        while True:
            ret, frame = cap.read()
            if not ret:
                print("Failed to grab frame.")
                break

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
    parser = argparse.ArgumentParser(description="Test JunkVend best.onnx bottle classifier")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--image", help="Path to a bottle image or folder of images")
    group.add_argument("--webcam", action="store_true", help="Find bottles and estimate their size from webcam")
    parser.add_argument("--camera", type=int, default=CAMERA_INDEX, help="Webcam index (default from config.py)")
    parser.add_argument("--detector-model", default=DETECTOR_MODEL,
                        help="Path to a local YOLO bottle detector for --webcam (default: yolov8n.pt)")
    args = parser.parse_args()

    clf = YOLOClassifier()
    if args.image:
        test_images(clf, args.image)
    else:
        test_webcam(clf, args.camera, args.detector_model)


if __name__ == "__main__":
    main()
