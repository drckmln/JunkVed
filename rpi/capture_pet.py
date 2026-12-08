"""Save verified bottle photos from a laptop or Pi camera for PET model training."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import uuid

import cv2

from ai.pet_inspection import REJECT_LABELS, bottle_profile, locate_bottle
from ai.webcam_detection import DETECTOR_MODEL, WebcamBottleDetector
from config import CAMERA_HEIGHT, CAMERA_INDEX, CAMERA_SOURCE, CAMERA_WIDTH, PROTOTYPE_BOTTLE_DETECTOR


SPLIT_WEIGHTS = {"train": 0.70, "val": 0.15, "test": 0.15}


def choose_split(records, label):
    counts = Counter(row["split"] for row in records if row["label"] == label)
    for split in SPLIT_WEIGHTS:
        if not counts[split]:
            return split
    total = sum(counts.values()) + 1
    return max(SPLIT_WEIGHTS, key=lambda split: total * SPLIT_WEIGHTS[split] - counts[split])


def load_item(data, item, label, split, evidence):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", item):
        raise ValueError("Use a unique item ID with lowercase letters, digits, hyphens or underscores.")
    if label not in REJECT_LABELS and bottle_profile(label) is None:
        raise ValueError("Use a label from PET_MODEL.md, for example pet_500ml_round or non_pet.")

    metadata = data / "_items" / f"{item}.json"
    if metadata.is_file():
        record = json.loads(metadata.read_text(encoding="utf-8"))
        if record["label"] != label or (split and record["split"] != split):
            raise ValueError(f"Item {item} is already registered as {record['split']}/{record['label']}.")
        return metadata, record

    if split is None:
        records = [json.loads(path.read_text(encoding="utf-8")) for path in metadata.parent.glob("*.json")]
        split = choose_split(records, label)
    if evidence is None:
        evidence = input("Verification note (resin/material and marked volume or rejection reason): ")
    if not evidence.strip():
        raise ValueError("Record how you verified the bottle before capturing photos.")
    return metadata, {"item": item, "label": label, "split": split, "evidence": evidence.strip()}


def capture(data, metadata, record, source, detector):
    if source == "picamera2":
        from hardware.peripherals import PiCameraCapture

        camera = PiCameraCapture(CAMERA_WIDTH, CAMERA_HEIGHT)
    else:
        camera = cv2.VideoCapture(source)
        if not camera.isOpened():
            camera.release()
            raise RuntimeError(f"Could not open camera {source}.")

    folder = data / record["split"] / record["label"]
    print(f"Item {record['item']} → {folder}. Press C to capture or Q to finish.", flush=True)
    count = 0
    message = "C: capture | Q: finish"
    window = "JunkVend PET photo capture"
    try:
        while True:
            ok, frame = camera.read()
            if not ok:
                raise RuntimeError("Camera stopped delivering frames.")
            preview = frame.copy()
            cv2.putText(preview, record["label"], (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 240, 255), 2)
            cv2.putText(preview, message, (10, 48), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 240, 255), 2)
            cv2.imshow(window, preview)
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27) or cv2.getWindowProperty(window, cv2.WND_PROP_VISIBLE) < 1:
                break
            if key != ord("c"):
                continue
            _, _, issue = locate_bottle(frame, detector)
            if issue:
                message = issue
                print(f"Skipped: {issue}", flush=True)
                continue
            folder.mkdir(parents=True, exist_ok=True)
            if not metadata.exists():
                metadata.parent.mkdir(parents=True, exist_ok=True)
                with metadata.open("x", encoding="utf-8") as handle:
                    json.dump(record, handle, ensure_ascii=False, indent=2)
            target = folder / f"{record['item']}-{uuid.uuid4().hex[:12]}.png"
            if not cv2.imwrite(str(target), frame):
                raise OSError(f"Could not save {target}")
            count += 1
            message = f"Saved {count} | C: capture | Q: finish"
            print(target, flush=True)
    finally:
        camera.release()
        cv2.destroyAllWindows()
    print(f"Saved {count} photo(s) for {record['item']}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("pet_dataset"))
    parser.add_argument("--label", required=True, help="Verified class label from PET_MODEL.md")
    parser.add_argument("--item", required=True, help="Unique ID for this physical bottle")
    parser.add_argument("--split", choices=SPLIT_WEIGHTS, help="Override automatic split for a new item")
    parser.add_argument("--evidence", help="Note recording the marking(s) or material you verified")
    parser.add_argument("--camera", type=int, help="OpenCV camera index (overrides JUNKVEND_CAMERA_SOURCE)")
    parser.add_argument("--detector-model", default=PROTOTYPE_BOTTLE_DETECTOR or DETECTOR_MODEL)
    args = parser.parse_args()
    try:
        dest = args.data.resolve()
        metadata, record = load_item(dest, args.item, args.label, args.split, args.evidence)
        source = args.camera if args.camera is not None else (CAMERA_SOURCE or CAMERA_INDEX)
        capture(dest, metadata, record, source, WebcamBottleDetector(args.detector_model))
    except (ImportError, OSError, RuntimeError, ValueError, cv2.error) as exc:
        parser.exit(1, f"Capture error: {exc}\n")


if __name__ == "__main__":
    main()
