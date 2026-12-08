"""Train and export the visual PET profile model from labeled bottle photos."""

import argparse
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import cv2

from ai.dataset_audit import audit_verified_dataset
from ai.pet_inspection import PETClassifier, locate_bottle, validate_pet_labels
from ai.webcam_detection import DETECTOR_MODEL, WebcamBottleDetector
from config import CONFIDENCE_THRESHOLD, DEFAULT_PET_MODEL_PATH, MODEL_PATH


SPLITS = ("train", "val", "test")
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def index_dataset(source):
    dataset = {}
    labels = None
    for split in SPLITS:
        folder = source / split
        if not folder.is_dir():
            raise ValueError(f"Missing dataset split: {folder}")
        classes = sorted(p for p in folder.iterdir() if p.is_dir())
        if labels is None:
            labels = [p.name for p in classes]
            validate_pet_labels(labels)
        elif [p.name for p in classes] != labels:
            raise ValueError(f"{folder} must have the same class folders as train/.")
        for cls in classes:
            photos = sorted(p for p in cls.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS)
            if not photos:
                raise ValueError(f"No labeled images in {cls}.")
            dataset[(split, cls.name)] = photos
    return dataset


def crop_dataset(dataset, destination, detector):
    for (split, label), photos in dataset.items():
        folder = destination / split / label
        folder.mkdir(parents=True)
        count = 0
        for photo in photos:
            frame = cv2.imread(str(photo))
            _, crop, _ = locate_bottle(frame, detector)
            if crop is None:
                continue
            if not cv2.imwrite(str(folder / f"{count:06d}.png"), crop):
                raise OSError(f"Could not save cropped training photo for {photo}")
            count += 1
        print(f"{split}/{label}: kept {count}/{len(photos)} crops", flush=True)
        if not count:
            raise ValueError(f"No usable bottle crops for {split}/{label}. Review PET_MODEL.md.")


def report_held_out_decisions(classifier, dataset, cropped):
    """Report thresholded ONNX results, counting undetected samples as rejects."""
    print(f"Held-out single-frame decisions at {CONFIDENCE_THRESHOLD:.0%} confidence:")
    for (split, label), originals in dataset.items():
        if split != "test":
            continue
        positives = label.startswith("pet_")
        correct = wrong = 0
        for photo in (cropped / "test" / label).glob("*.png"):
            result = classifier.predict(cv2.imread(str(photo)))
            if result["eligible"] and result["confidence"] >= CONFIDENCE_THRESHOLD:
                if positives and result["raw_class"] == label:
                    correct += 1
                else:
                    wrong += 1
        if positives:
            print(f"  {label}: {correct}/{len(originals)} correct, {wrong} wrong profile, "
                  f"{len(originals) - correct - wrong} rejected")
        else:
            print(f"  {label}: {wrong}/{len(originals)} false accepts")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, type=Path, help="Labeled dataset with train/, val/ and test/")
    parser.add_argument("--output", type=Path, default=Path(DEFAULT_PET_MODEL_PATH), help="New ONNX destination")
    parser.add_argument("--epochs", type=int, default=40)
    parser.add_argument("--device", default="cpu", help="Training device (cpu or a CUDA index such as 0)")
    parser.add_argument("--detector-model", type=Path, default=DETECTOR_MODEL, help="Use the same detector as the kiosk")
    parser.add_argument("--initial-weights", type=Path, help="Optional trusted classification .pt warm start")
    parser.add_argument("--audit-only", action="store_true", help="Check dataset coverage and split integrity without training")
    args = parser.parse_args()
    output = args.output.resolve()

    try:
        source = args.data.resolve()
        if (source / "roboflow_manifest.json").exists():
            raise ValueError("Roboflow size-only data is not eligible for PET acceptance training.")
        dataset = index_dataset(source)
        images, items = audit_verified_dataset(source, dataset)
        print(f"Acceptance dataset audit passed: {images} images, {items} physical items.")
        if args.audit_only:
            return
        if output.suffix.lower() != ".onnx" or output == Path(MODEL_PATH).resolve() or output.exists():
            raise ValueError("Choose a new .onnx output. The existing model will not be overwritten.")
        if not output.parent.is_dir():
            raise ValueError(f"Output directory does not exist: {output.parent}")
        if args.epochs < 1:
            raise ValueError("--epochs must be positive.")
        if args.initial_weights and (args.initial_weights.suffix.lower() != ".pt" or not args.initial_weights.is_file()):
            raise ValueError("--initial-weights must point to an existing classification .pt checkpoint.")

        from ultralytics import YOLO

        with TemporaryDirectory(prefix="junkvend-pet-") as scratch:
            work = Path(scratch)
            cropped = work / "dataset"
            crop_dataset(dataset, cropped, WebcamBottleDetector(args.detector_model))
            weights = args.initial_weights or Path(MODEL_PATH).with_name("yolov8n-cls.pt")
            model = YOLO(str(weights), task="classify")
            if model.task != "classify":
                raise ValueError("Initial weights must be for a classification model.")
            model.train(data=str(cropped), imgsz=224, epochs=args.epochs, device=args.device,
                        workers=0, project=str(work / "training"), name="pet")
            best = YOLO(str(model.trainer.best), task="classify")
            metrics = best.val(data=str(cropped), split="test", imgsz=224, device=args.device,
                               workers=0, project=str(work / "training"), name="test")
            print(f"Held-out crop accuracy (top-1): {metrics.top1:.1%}")
            exported = best.export(format="onnx", imgsz=224, batch=1, dynamic=False,
                                   half=False, simplify=False, device="cpu")
            classifier = PETClassifier(exported)
            report_held_out_decisions(classifier, dataset, cropped)
            with output.open("xb") as target, Path(exported).open("rb") as source:
                shutil.copyfileobj(source, target)
        print(f"Saved {output}. Validate false acceptances in the actual kiosk before enabling deposits.")
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"Training error: {exc}\n")


if __name__ == "__main__":
    main()
