import sys
from pathlib import Path
import unittest
from unittest.mock import Mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ai.pet_inspection import PETClassifier, PETInspector, bottle_profile, validate_pet_labels
from config import MODEL_PATH


LABELS = ["non_pet", "pet_1000ml_contoured", "pet_1500ml_contoured", "pet_250ml_round",
          "pet_350ml_round", "pet_500ml_round", "pet_500ml_square", "unsupported_pet"]


class PETInspectionTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((100, 100, 3), dtype=np.uint8)
        self.detector = Mock()
        self.detector.find_bottles.return_value = [(30, 10, 62, 90)]
        self.classifier = Mock()
        self.inspector = PETInspector(self.detector, self.classifier)

    def prediction(self, label, confidence=0.94):
        # Route mocked model probabilities through the production label decoder.
        clf = PETClassifier.__new__(PETClassifier)
        clf.labels, clf.input_name, clf.input_size = LABELS, "image", 24
        scores = np.full(len(LABELS), (1 - confidence) / (len(LABELS) - 1), dtype=np.float32)
        scores[LABELS.index(label)] = confidence
        clf.session = Mock()
        clf.session.run.return_value = [scores[None]]
        return clf.predict(self.frame)

    def test_size_only_export_cannot_start_pet_acceptance(self):
        with self.assertRaisesRegex(ValueError, "labels"):
            PETClassifier(MODEL_PATH)

    def test_complete_supported_bottle_maps_shape_and_payout_category(self):
        self.classifier.predict.return_value = self.prediction("pet_500ml_square")
        result = self.inspector.classify_stable(lambda: self.frame)
        self.assertTrue(result["eligible"])
        self.assertEqual((result["shape"], result["volume_ml"], result["class_name"]), ("square", 500, "pet_medium"))
        self.assertEqual(self.classifier.predict.call_count, 3)

    def test_explicit_non_pet_and_unsupported_profiles_reject(self):
        for label in ("non_pet", "unsupported_pet"):
            with self.subTest(label=label):
                self.classifier.predict.return_value = self.prediction(label)
                result = self.inspector.classify_stable(lambda: self.frame)
                self.assertFalse(result["eligible"])
                self.assertEqual(result["class_name"], label)
                self.assertTrue(result["reason"])

    def test_low_confidence_and_disagreement_between_shapes_block_credit(self):
        self.classifier.predict.return_value = self.prediction("pet_500ml_round", confidence=0.59)
        self.assertFalse(self.inspector.classify_stable(lambda: self.frame)["eligible"])
        p1, p2 = self.prediction("pet_500ml_round"), self.prediction("pet_500ml_square")
        self.classifier.predict.side_effect = [p1, p2, p1, p2, p1]
        self.assertFalse(self.inspector.classify_stable(lambda: self.frame)["eligible"])

    def test_missing_multiple_or_clipped_bottles_skip_classification(self):
        for boxes in ([], [(20, 20, 30, 80), (40, 20, 50, 80)], [(0, 10, 30, 79)]):
            with self.subTest(boxes=boxes):
                self.detector.find_bottles.return_value = boxes
                self.assertFalse(self.inspector.classify_stable(lambda: self.frame)["eligible"])
        self.classifier.predict.assert_not_called()

    def test_label_contract_requires_both_negative_classes_and_five_sizes(self):
        validate_pet_labels(LABELS)
        with self.assertRaises(ValueError):
            validate_pet_labels([label for label in LABELS if label != "unsupported_pet"])
        with self.assertRaises(ValueError):
            validate_pet_labels([label for label in LABELS if "1500ml" not in label])
        self.assertIsNone(bottle_profile("pet_750ml_round"))
