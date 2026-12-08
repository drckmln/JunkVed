"""Import PeraSaBasura v1 separately as unverified, size-only public data."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile

import cv2
import numpy as np


VERSION_URL = "https://universe.roboflow.com/studies-sby31/perasabasura_plastic-bottle/dataset/1"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
CDN = "https://transform.roboflow.com/ashD8soCSUWDJe68PZnKsJWQId23"
SIZE_LABELS = {"pb_250ml": 250, "pb_350ml": 350, "pb_500ml": 500, "pb_1L": 1000, "pb_1.5L": 1500}
PREVIEW = (
    ("9379c898312c2fb42586c2b65b005d8c", "pb_250ml"),
    ("0922c5ad11f94b946e495f4dc24f8cac", "pb_350ml"),
    ("1449b7b38ae256b02c90e88a16fabb00", "pb_350ml"),
    ("837dc85859a20dd9c7e28461b7296861", "pb_250ml"),
    ("bccd7c45ab8936bf037c9a7b72b8fb30", "pb_1L"),
    ("61163580fe316a6d216d12575c8a79a6", "pb_1L"),
    ("1dcca1a9f230c407d2e0d46d8397149d", "pb_1L"),
    ("303b8a8ccdc7b4dc6dacdbf66e9029cd", "pb_1L"),
    ("04e794c2fa119dcd8bb578955c17e798", "pb_250ml"),
    ("f8e199e42e5a1811f8213877c96c2451", "pb_500ml"),
    ("48c7d86cc9b220cc89732048a6053c29", "pb_250ml"),
    ("ed676aa279ce352b309a90591cc58d03", "pb_1L"),
)
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
EXPORT_SPLITS = {"train": "train", "val": "val", "valid": "val", "test": "test"}
MAX_IMAGE_BYTES = 20 * 1024 * 1024


def normalize_label(label):
    return re.sub(r"[^a-z0-9]", "", label.lower())


def preview_samples():
    for image_id, label in PREVIEW:
        url = f"{CDN}/{image_id}/thumb.jpg"
        with urlopen(url, timeout=20) as response:
            yield response.read(MAX_IMAGE_BYTES + 1), ".jpg", "preview", label, label, url


def archive_samples(archive):
    """Read Folder-format entries without extracting any archive paths."""
    labels = {normalize_label(label): label for label in SIZE_LABELS}
    with ZipFile(archive) as package:
        for entry in package.infolist():
            path = PurePosixPath(entry.filename)
            if (entry.is_dir() or path.name.startswith(".") or "__MACOSX" in path.parts
                    or path.suffix.lower() not in IMAGE_EXTENSIONS):
                continue
            if len(path.parts) < 3 or path.parts[-3].lower() not in EXPORT_SPLITS:
                raise ValueError(f"Expected a Folder export (split/class/image), found {entry.filename}")
            raw_label = path.parts[-2]
            if normalize_label(raw_label) not in labels:
                raise ValueError(f"Unexpected source class in Folder export: {raw_label}")
            if not 0 < entry.file_size <= MAX_IMAGE_BYTES:
                raise ValueError(f"Invalid image size in export: {entry.filename}")
            split = EXPORT_SPLITS[path.parts[-3].lower()]
            yield package.read(entry), path.suffix.lower(), split, labels[normalize_label(raw_label)], raw_label, entry.filename


def import_samples(samples, destination, provenance, expected):
    if destination.exists():
        raise ValueError(f"Output already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent, prefix="roboflow-import-") as temp:
        output = Path(temp) / "data"
        output.mkdir()
        rows, dimensions = [], Counter()
        byte_groups = defaultdict(set)
        for data, suffix, split, label, raw_label, source in samples:
            if len(rows) >= expected or not 0 < len(data) <= MAX_IMAGE_BYTES:
                raise ValueError("Unexpected number or size of images in import.")
            frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if frame is None:
                raise ValueError(f"Could not decode image: {source}")
            height, width = frame.shape[:2]
            dimensions[f"{width}x{height}"] += 1
            digest = hashlib.sha256(data).hexdigest()
            byte_groups[digest].add(split)
            relative = Path(split) / label / f"{len(rows) + 1:04d}{suffix}"
            target = output / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            rows.append({"file": relative.as_posix(), "source": source, "source_split": split,
                         "source_label": raw_label, "nominal_volume_ml_from_label": SIZE_LABELS[label],
                         "verification": "unverified_public_size_only", "pet_profile": None, "sha256": digest,
                         "pixel_sha256": hashlib.sha256(frame.tobytes() + str(frame.shape).encode()).hexdigest()})
        if len(rows) != expected:
            raise ValueError(f"Expected {expected} images, found {len(rows)}. Check export version and format.")
        if provenance == "folder_export" and Counter(row["source_split"] for row in rows) != {"train": 250, "val": 100}:
            raise ValueError("Folder export split counts do not match published v1 (250 train, 100 validation, no test).")

        manifest = {"source_url": VERSION_URL, "creator": "studies", "title": "PeraSaBasura_plastic-bottle",
                    "version": 1, "license": "CC BY 4.0", "license_url": LICENSE_URL,
                    "import_kind": provenance, "size_labels_only": True, "images": rows,
                    "audit": {"counts_by_size_ml": dict(Counter(r["nominal_volume_ml_from_label"] for r in rows)),
                              "dimensions": dict(dimensions), "exact_duplicate_files": len(rows) - len(byte_groups),
                              "exact_duplicate_groups_crossing_source_splits": sum(len(s) > 1 for s in byte_groups.values())}}
        (output / "roboflow_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        output.rename(destination)
        return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preview", action="store_true", help="Download the 12 published v1 thumbnails only")
    mode.add_argument("--archive", type=Path, help="Roboflow v1 Folder-format ZIP (350 images)")
    parser.add_argument("--dest", type=Path, help="New public dataset directory; never use pet_dataset/")
    args = parser.parse_args()
    name = "perasabasura-v1-preview" if args.preview else "perasabasura-v1"
    destination = (args.dest or Path("public_datasets") / name).resolve()
    if "pet_dataset" in (part.lower() for part in destination.parts):
        parser.error("Public data must be kept outside pet_dataset/.")
    try:
        manifest = import_samples(preview_samples() if args.preview else archive_samples(args.archive),
                                  destination, "version_preview" if args.preview else "folder_export",
                                  len(PREVIEW) if args.preview else 350)
        print(f"Imported {len(manifest['images'])} unverified size-only images to {destination}")
        print(json.dumps(manifest["audit"], indent=2))
    except (OSError, ValueError, BadZipFile, cv2.error) as exc:
        parser.exit(1, f"Import error: {exc}\n")


if __name__ == "__main__":
    main()
