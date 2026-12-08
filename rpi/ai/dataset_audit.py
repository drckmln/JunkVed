"""Require physical-item provenance and screen acceptance data for split leakage."""

import csv
import hashlib
import json
from pathlib import Path
import re

import cv2
import numpy as np


CAPTURE_NAME = re.compile(r"([a-z0-9][a-z0-9_-]{0,63})-[a-f0-9]{12}\.png")
ITEM_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


def verify_item(row, item, label, split, photo):
    if (not ITEM_ID.fullmatch(item) or row.get("label") != label or row.get("split") != split
            or not (row.get("evidence") or "").strip()):
        raise ValueError(f"Missing or inconsistent physical-item record for {photo}.")
    return item.casefold()


def load_photo_records(root):
    manifest = root / "verified_samples.csv"
    records = {}
    if manifest.is_file():
        with manifest.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if not {"file", "item_id", "label", "split", "evidence"} <= set(reader.fieldnames or []):
                raise ValueError("verified_samples.csv needs file,item_id,label,split,evidence columns.")
            for row in reader:
                if not row["file"] or row["file"] in records:
                    raise ValueError("Duplicate or empty file path in verified_samples.csv.")
                records[row["file"]] = row
    return records


def find_item(root, photo, split, label, records, items):
    relative = photo.relative_to(root).as_posix()
    match = CAPTURE_NAME.fullmatch(photo.name)
    if match and (root / "_items" / f"{match[1]}.json").is_file():
        item = match[1]
        if item not in items:
            row = json.loads((root / "_items" / f"{item}.json").read_text(encoding="utf-8"))
            if row.get("item") != item:
                raise ValueError(f"Capture metadata has the wrong physical-item ID for {photo}.")
            items[item] = row
        return verify_item(items[item], item, label, split, photo)
    row = records.get(relative)
    if row is None:
        raise ValueError(f"No physical-item provenance for {relative}; use capture_pet.py or verified_samples.csv.")
    return verify_item(row, row.get("item_id") or "", label, split, photo)


def fingerprint(photo):
    data = photo.read_bytes()
    pixels = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if pixels is None:
        raise ValueError(f"Unreadable training image: {photo}")
    gray = cv2.cvtColor(pixels, cv2.COLOR_BGR2GRAY)
    tiny = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    # Solid frames don't have a useful perceptual signature.
    phash = None
    if tiny.std() >= 5:
        coefficients = cv2.dct(tiny)[:8, :8].ravel()[1:]
        flags = np.packbits(coefficients > np.median(coefficients))
        phash = int.from_bytes(flags.tobytes(), "big")
    return hashlib.sha256(data).hexdigest(), hashlib.sha256(pixels.tobytes() + str(pixels.shape).encode()).hexdigest(), phash


def known_public_hashes(root):
    locations = {root.parent / "public_datasets", Path(__file__).resolve().parents[2] / "public_datasets"}
    files, decoded = set(), set()
    for location in locations:
        for manifest in location.glob("*/roboflow_manifest.json"):
            for row in json.loads(manifest.read_text(encoding="utf-8"))["images"]:
                files.add(row["sha256"])
                if row.get("pixel_sha256"):
                    decoded.add(row["pixel_sha256"])
                elif (manifest.parent / row["file"]).is_file():
                    # Support previously imported previews without a stored pixel fingerprint.
                    decoded.add(fingerprint(manifest.parent / row["file"])[1])
    return files, decoded


def audit_verified_dataset(root, dataset):
    """Fail before training if source records, groups or image splits are inconsistent."""
    if (root / "roboflow_manifest.json").is_file() or "public_datasets" in (p.lower() for p in root.parts):
        raise ValueError("Roboflow size-only data is not eligible for PET acceptance training.")
    records, items = load_photo_records(root), {}
    public_files, public_pixels = known_public_hashes(root)
    group_splits, exact, perceptual = {}, {}, []
    image_count = 0
    for (split, label), photos in dataset.items():
        for photo in photos:
            raw_hash, pixel_hash, phash = fingerprint(photo)
            if raw_hash in public_files or pixel_hash in public_pixels:
                raise ValueError(f"Unverified public image copied into acceptance data: {photo}")
            item = find_item(root, photo, split, label, records, items)
            previous = group_splits.setdefault(item, (split, label, photo))
            if previous[:2] != (split, label):
                raise ValueError(f"Physical item {item} crosses splits or labels: {previous[2]} and {photo}")

            previous = exact.setdefault(pixel_hash, (split, label, photo))
            if previous[:2] != (split, label):
                raise ValueError(f"Duplicate image crosses splits or labels: {previous[2]} and {photo}")

            if phash is not None:
                overlap = next((path for other, other_split, path in perceptual
                                if other_split != split and (phash ^ other).bit_count() <= 3), None)
                if overlap is not None:
                    raise ValueError(f"Possible near-duplicate across splits: {overlap} and {photo}. Review the source items.")
                perceptual.append((phash, split, photo))
            image_count += 1

    return image_count, len(group_splits)
