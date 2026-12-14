"""Tests for Phase B.1+B.2 diversified dataset, retraining, grouped splits, and model preservation."""

import csv
import json
import sys
import unittest
from pathlib import Path

import joblib
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from modules.crawler import extract_crawl_data_from_html
from modules.ml_feature_extractor import extract_features, prepare_feature_dataframe
from modules.ml_feature_extractor_v2 import SCHEMA_VERSION_V2, extract_features_v2
from modules.wcag_ml_diverse_generator import DIVERSE_MANIFEST_PATH, DIVERSE_PAGES_DIR
from modules.wcag_ml_diverse_trainer import (
    DIVERSE_DATASET_PATH,
    DIVERSE_MODEL_DIR,
    validate_diverse_dataset_quality,
)
from modules.wcag_ml_predictor import load_v2_artifacts, predict_accessibility_v2
from modules.wcag_ml_trainer import (
    FORBIDDEN_ACCESSIBILITY_FEATURES,
    V2_ACCESSIBILITY_FEATURES,
    V2_DATASET_PATH,
    V2_MODEL_DIR,
)


class TestWCAGMLV2Diverse(unittest.TestCase):
    """Verify diversified V2 dataset integrity, grouped splits, predictor, and V1/baseline V2 preservation."""

    def test_diverse_dataset_schema_labels_templates_and_duplicates(self):
        self.assertTrue(DIVERSE_DATASET_PATH.exists())
        self.assertTrue(DIVERSE_MANIFEST_PATH.exists())

        df = pd.read_csv(DIVERSE_DATASET_PATH)
        quality = validate_diverse_dataset_quality(df)
        self.assertTrue(quality["valid"])
        self.assertEqual(quality["synthetic_diverse_records"], 720)
        self.assertEqual(quality["template_count"], 12)
        self.assertEqual(quality["duplicate_html_pages"], 0)
        self.assertLess(abs(quality["shortcut_label_correlations"]["contrast_checked_count"]), 0.15)
        self.assertLess(abs(quality["shortcut_label_correlations"]["has_skip_link"]), 0.15)

        for col in FORBIDDEN_ACCESSIBILITY_FEATURES:
            self.assertNotIn(col, V2_ACCESSIBILITY_FEATURES)

        # MANUAL_REVIEW separated from binary labels
        manual = df[df["expected_status"] == "MANUAL_REVIEW"]
        self.assertEqual(len(manual), 2)
        self.assertTrue(manual["label"].isna().all())

        # No label encoding leaked into generated filenames
        with open(DIVERSE_MANIFEST_PATH, "r", encoding="utf-8") as fh:
            manifest = list(csv.DictReader(fh))
        for row in manifest:
            fname = row["file_name"].lower()
            self.assertNotIn("pass", fname)
            self.assertNotIn("fail", fname)
            self.assertTrue((DIVERSE_PAGES_DIR / row["file_name"]).exists())

    def test_grouped_split_integrity_and_diverse_model_loading(self):
        artifacts = load_v2_artifacts(DIVERSE_MODEL_DIR)
        self.assertTrue(artifacts["loaded"])
        meta = artifacts["metadata"]

        self.assertEqual(meta["schema_version"], SCHEMA_VERSION_V2)
        self.assertFalse(meta["criterion_wise_supported"])
        self.assertEqual(artifacts["feature_columns"], V2_ACCESSIBILITY_FEATURES)

        train_groups = set(meta["split_summary"]["train_template_groups"])
        test_groups = set(meta["split_summary"]["test_template_groups"])
        self.assertTrue(train_groups.isdisjoint(test_groups))
        self.assertEqual(len(train_groups) + len(test_groups), 12)
        # Ensure independent test_cases never leaked into synthetic training groups
        self.assertFalse(any(g.startswith("test_case_") for g in train_groups))

    def test_determinism_missing_values_and_schema_order_guards(self):
        html = (PROJECT_ROOT / "test_sites" / "test09.html").read_text(encoding="utf-8")
        crawl = extract_crawl_data_from_html(html)
        b1 = extract_features_v2(crawl)
        b2 = extract_features_v2(crawl)
        self.assertEqual(b1, b2)

        # Offline supplied HTML missing contrast preserves NaN/warning cleanly
        pred_offline = predict_accessibility_v2(b1, model_dir=DIVERSE_MODEL_DIR)
        self.assertTrue(pred_offline["available"])
        self.assertEqual(pred_offline["status"], "FAIL")
        self.assertTrue(any("contrast" in w.lower() for w in pred_offline["warnings"]))

        # Empty crawl_data returns INSUFFICIENT_EVIDENCE
        pred_empty = predict_accessibility_v2(extract_features_v2({}), model_dir=DIVERSE_MODEL_DIR)
        self.assertFalse(pred_empty["available"])
        self.assertEqual(pred_empty["status"], "INSUFFICIENT_EVIDENCE")

        # Schema & feature order checks
        bad_schema = dict(b1, schema_version="1.0.0")
        self.assertEqual(
            predict_accessibility_v2(bad_schema, model_dir=DIVERSE_MODEL_DIR)["status"],
            "SCHEMA_MISMATCH",
        )
        self.assertEqual(
            predict_accessibility_v2(
                b1,
                model_dir=DIVERSE_MODEL_DIR,
                expected_feature_order=list(reversed(V2_ACCESSIBILITY_FEATURES)),
            )["status"],
            "FEATURE_ORDER_MISMATCH",
        )

    def test_v1_and_original_phase_b_v2_preserved(self):
        # Original Phase B V2 artifacts intact
        self.assertTrue(V2_DATASET_PATH.exists())
        orig_v2_df = pd.read_csv(V2_DATASET_PATH)
        self.assertEqual(len(orig_v2_df), 520)
        orig_v2_art = load_v2_artifacts(V2_MODEL_DIR)
        self.assertTrue(orig_v2_art["loaded"])
        self.assertEqual(orig_v2_art["metadata"]["dataset_summary"]["total_records"], 520)

        # V1 models intact and working
        cols_v1 = joblib.load(PROJECT_ROOT / "models" / "synthetic_feature_columns.pkl")
        model_v1 = joblib.load(PROJECT_ROOT / "models" / "random_forest_synthetic_model.pkl")
        html = (PROJECT_ROOT / "test_sites" / "test09.html").read_text(encoding="utf-8")
        feats_v1 = extract_features(extract_crawl_data_from_html(html, base_data={"load_time": 0.2}))
        pred_v1 = int(model_v1.predict(prepare_feature_dataframe(feats_v1, cols_v1))[0])
        self.assertIn(pred_v1, (0, 1))


if __name__ == "__main__":
    unittest.main()
