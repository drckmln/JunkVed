from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ai.dataset_audit import audit_verified_dataset
from import_roboflow import archive_samples, import_samples


class DatasetAuditTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.root = self.base / "pet_dataset"
        self.label = "pet_500ml_round"
        self.images = [np.random.default_rng(i).integers(0, 256, (96, 96, 3), dtype=np.uint8) for i in (1, 2)]

    def physical_photos(self, images, items):
        photos = {}
        rows = ["file,item_id,label,split,evidence"]
        for split, image, item in zip(("train", "test"), images, items, strict=True):
            path = self.root / split / self.label / f"{split}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            self.assertTrue(cv2.imwrite(str(path), image))
            photos[(split, self.label)] = [path]
            rows.append(f"{path.relative_to(self.root).as_posix()},{item},{self.label},{split},synthetic audit test fixture")
        (self.root / "verified_samples.csv").write_text("\n".join(rows), encoding="utf-8")
        return photos

    def test_independent_physical_items_with_provenance_pass(self):
        photos = self.physical_photos(self.images, ["item-a", "item-b"])
        self.assertEqual(audit_verified_dataset(self.root, photos), (2, 2))
        (self.root / "verified_samples.csv").unlink()
        with self.assertRaisesRegex(ValueError, "No physical-item provenance"):
            audit_verified_dataset(self.root, photos)

    def test_different_views_of_same_item_cannot_cross_splits(self):
        photos = self.physical_photos(self.images, ["item-a", "item-a"])
        with self.assertRaisesRegex(ValueError, "Physical item .* crosses splits"):
            audit_verified_dataset(self.root, photos)

    def test_near_duplicate_cannot_cross_splits_under_new_item_id(self):
        image = self.images[0]
        resized = cv2.resize(image, (192, 192), interpolation=cv2.INTER_NEAREST)
        photos = self.physical_photos([image, resized], ["item-a", "item-b"])
        with self.assertRaisesRegex(ValueError, "Possible near-duplicate"):
            audit_verified_dataset(self.root, photos)

    def test_import_preserves_nominal_size_and_blocks_public_pixel_copies(self):
        _, png = cv2.imencode(".png", self.images[0])
        archive = self.base / "fixture.zip"
        with ZipFile(archive, "w") as handle:
            handle.writestr("wrapper/valid/pb-1-5L/size-only.png", png.tobytes())
        public = self.base / "public_datasets" / "fixture"
        manifest = import_samples(archive_samples(archive), public, "test_fixture", 1)
        imported, = manifest["images"]
        self.assertEqual((imported["source_split"], imported["source_label"], imported["nominal_volume_ml_from_label"]),
                         ("val", "pb-1-5L", 1500))
        self.assertIsNone(imported["pet_profile"])
        photos = self.physical_photos(self.images, ["item-a", "item-b"])
        with self.assertRaisesRegex(ValueError, "Unverified public image copied"):
            audit_verified_dataset(self.root, photos)
