"""Tests for ML V2 dataset validation, training readiness, evaluation, prediction, and V1 preservation."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from modules.crawler import extract_crawl_data_from_html
from modules.ml_feature_extractor import extract_features, prepare_feature_dataframe
from modules.ml_feature_extractor_v2 import SCHEMA_VERSION_V2, extract_features_v2
from modules.wcag_ml_evaluator import evaluate_binary_predictions, summarize_dataset_sources
from modules.wcag_ml_predictor import load_v2_artifacts, predict_accessibility_v2
from modules.wcag_ml_trainer import (
    FORBIDDEN_ACCESSIBILITY_FEATURES,
    V2_ACCESSIBILITY_FEATURES,
    V2_DATASET_PATH,
    V2_MODEL_DIR,
    check_data_readiness,
    train_v2_model,
    validate_v2_dataset,
)


class TestWCAGMLV2Pipeline(unittest.TestCase):
    """Verify ML V2 training, preprocessing, prediction guards, and V1 non-interference."""

    def test_v2_dataset_and_model_artifacts_exist_and_schema_valid(self):
        self.assertTrue(V2_DATASET_PATH.exists(), "V2 dataset CSV should exist")
        df = pd.read_csv(V2_DATASET_PATH)
        self.assertTrue(validate_v2_dataset(df))
        self.assertEqual(len(df), 520)

        # Ensure forbidden usability/performance columns are excluded
        for col in FORBIDDEN_ACCESSIBILITY_FEATURES:
            self.assertNotIn(col, V2_ACCESSIBILITY_FEATURES)

        # Manual review rows from test_cases.csv must preserve NaN labels rather than forced binary labels
        manual_rows = df[df["expected_status"] == "MANUAL_REVIEW"]
        self.assertEqual(len(manual_rows), 2)
        self.assertTrue(manual_rows["label"].isna().all())

        artifacts = load_v2_artifacts(V2_MODEL_DIR)
        self.assertTrue(artifacts["loaded"])
        self.assertEqual(artifacts["metadata"]["schema_version"], SCHEMA_VERSION_V2)
        self.assertFalse(artifacts["metadata"]["criterion_wise_supported"])
        self.assertEqual(artifacts["feature_columns"], V2_ACCESSIBILITY_FEATURES)

    def test_missing_measurement_handling_and_data_readiness_stop_condition(self):
        # 1. Tiny dataset fails readiness check and stops training cleanly
        tiny_df = pd.read_csv(V2_DATASET_PATH).head(10)
        readiness = check_data_readiness(tiny_df)
        self.assertFalse(readiness["ready_for_binary_experimental_training"])
        with tempfile.TemporaryDirectory() as tmpdir:
            res = train_v2_model(df=tiny_df, model_dir=Path(tmpdir))
            self.assertFalse(res["trained"])
            self.assertIn("readiness", res)
            self.assertFalse((Path(tmpdir) / "wcag_v2_model.pkl").exists())

        # 2. Empty crawl_data returns INSUFFICIENT_EVIDENCE instead of predicting PASS/FAIL
        empty_bundle = extract_features_v2({})
        empty_pred = predict_accessibility_v2(empty_bundle, model_dir=V2_MODEL_DIR)
        self.assertFalse(empty_pred["available"])
        self.assertEqual(empty_pred["status"], "INSUFFICIENT_EVIDENCE")

        # 3. Supplied offline HTML without contrast measurements preserves missingness and emits warning
        offline_html = (
            "<!DOCTYPE html><html lang='en'><head><title>Offline</title></head>"
            "<body><main><h1>Ok</h1><img src='x.png'></main></body></html>"
        )
        offline_bundle = extract_features_v2(extract_crawl_data_from_html(offline_html))
        self.assertIsNone(offline_bundle["accessibility_ratios"]["low_contrast_ratio"])
        offline_pred = predict_accessibility_v2(offline_bundle, model_dir=V2_MODEL_DIR)
        self.assertTrue(offline_pred["available"])
        self.assertIn(offline_pred["status"], ("PASS", "FAIL"))
        self.assertTrue(any("contrast" in w.lower() for w in offline_pred["warnings"]))

    def test_model_training_isolation_and_prediction_with_temp_artifacts(self):
        df = pd.read_csv(V2_DATASET_PATH)
        with tempfile.TemporaryDirectory() as tmpdir:
            out = train_v2_model(df=df, model_dir=Path(tmpdir))
            self.assertTrue(out["trained"])
            self.assertIn("synthetic_holdout", out["metadata"]["evaluation"])
            self.assertIn("synthetic_group_cv", out["metadata"]["evaluation"])

            html = (PROJECT_ROOT / "test_sites" / "test09.html").read_text(encoding="utf-8")
            bundle = extract_features_v2(
                extract_crawl_data_from_html(
                    html,
                    base_data={
                        "color_data": [
                            {
                                "tag": "p",
                                "text": "Low contrast",
                                "color": "rgb(153, 153, 153)",
                                "background_color": "rgb(255, 255, 255)",
                                "font_size": "16px",
                                "font_weight": "400",
                            }
                        ]
                    },
                )
            )
            pred = predict_accessibility_v2(bundle, model_dir=Path(tmpdir))
            self.assertTrue(pred["available"])
            self.assertEqual(pred["status"], "FAIL")
            self.assertGreater(pred["fail_probability"], pred["pass_probability"])
            self.assertIn("Not a WCAG 2.2 certification", pred["disclaimer"])

    def test_schema_mismatch_feature_order_mismatch_and_missing_artifacts(self):
        sample_html = "<!DOCTYPE html><html lang='en'><head><title>T</title></head><body><main><h1>Hi</h1></main></body></html>"
        bundle = extract_features_v2(extract_crawl_data_from_html(sample_html))

        # Schema version mismatch
        bad_schema = dict(bundle, schema_version="0.9.0")
        res_schema = predict_accessibility_v2(bad_schema, model_dir=V2_MODEL_DIR)
        self.assertFalse(res_schema["available"])
        self.assertEqual(res_schema["status"], "SCHEMA_MISMATCH")

        # Feature order mismatch
        reversed_order = list(reversed(V2_ACCESSIBILITY_FEATURES))
        res_order = predict_accessibility_v2(
            bundle,
            model_dir=V2_MODEL_DIR,
            expected_feature_order=reversed_order,
        )
        self.assertFalse(res_order["available"])
        self.assertEqual(res_order["status"], "FEATURE_ORDER_MISMATCH")

        # Missing model artifacts directory
        with tempfile.TemporaryDirectory() as empty_dir:
            res_missing = predict_accessibility_v2(bundle, model_dir=Path(empty_dir))
            self.assertFalse(res_missing["available"])
            self.assertEqual(res_missing["status"], "NOT_TRAINED")

    def test_evaluator_helpers(self):
        metrics = evaluate_binary_predictions([0, 0, 1, 1], [0, 1, 1, 1])
        self.assertEqual(metrics["support"], 4)
        self.assertEqual(metrics["confusion_matrix"], [[1, 1], [0, 2]])
        self.assertEqual(metrics["recall"], 1.0)

        df = pd.read_csv(V2_DATASET_PATH)
        summary = summarize_dataset_sources(df)
        self.assertEqual(summary["source_breakdown"]["synthetic_html"], 500)
        self.assertEqual(summary["source_breakdown"]["project_test_case"], 20)
        self.assertFalse(summary["is_real_world_dataset"])

    def test_v1_models_and_datasets_preserved_and_functional(self):
        for fname in (
            "random_forest_model.pkl",
            "feature_columns.pkl",
            "random_forest_synthetic_model.pkl",
            "synthetic_feature_columns.pkl",
        ):
            self.assertTrue((PROJECT_ROOT / "models" / fname).exists())

        syn_cols = joblib.load(PROJECT_ROOT / "models" / "synthetic_feature_columns.pkl")
        syn_model = joblib.load(PROJECT_ROOT / "models" / "random_forest_synthetic_model.pkl")
        self.assertEqual(len(syn_cols), 16)

        html = (PROJECT_ROOT / "test_sites" / "test09.html").read_text(encoding="utf-8")
        v1_feats = extract_features(extract_crawl_data_from_html(html, base_data={"load_time": 0.2}))
        df_v1 = prepare_feature_dataframe(v1_feats, syn_cols)
        pred_v1 = int(syn_model.predict(df_v1)[0])
        self.assertIn(pred_v1, (0, 1))


if __name__ == "__main__":
    unittest.main()
