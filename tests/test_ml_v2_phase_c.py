"""Tests for Phase C ML V2 shadow integration into Flask scanning workflow."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import app as flask_app
from modules.crawler import extract_crawl_data_from_html
from modules.ml_v2_integration import (
    DIVERSE_V1_MODEL_DIR,
    PHASE_C_DISCLAIMER,
    load_diverse_v2_artifacts,
    predict_shadow_v2,
)


class TestMLV2PhaseCIntegration(unittest.TestCase):
    """Verify shadow V2 loading, schema checks, error resilience, and non-interference with V1/WCAG."""

    def setUp(self):
        flask_app.SCAN_STORE.clear()
        flask_app.GENERAL_CHAT_HISTORY.clear()

    def tearDown(self):
        flask_app.SCAN_STORE.clear()
        flask_app.GENERAL_CHAT_HISTORY.clear()

    def test_load_artifacts_schema_match_and_pass_fail_predictions(self):
        artifacts = load_diverse_v2_artifacts(DIVERSE_V1_MODEL_DIR)
        self.assertTrue(artifacts["loaded"])
        self.assertEqual(artifacts["status"], "READY")
        self.assertEqual(len(artifacts["feature_columns"]), 31)

        clean_html = (
            "<!DOCTYPE html><html lang='en'><head><title>Accessible Portal</title>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'></head>"
            "<body><header><nav><a href='/about'>About Services</a></nav></header>"
            "<main><h1>Welcome Portal</h1><p>Helpful guide text.</p>"
            "<img src='ok.png' alt='Campus building'><button type='button'>Continue</button></main></body></html>"
        )
        clean_crawl = extract_crawl_data_from_html(
            clean_html,
            base_data={
                "load_time": 0.2,
                "status_code": 200,
                "color_data": [
                    {
                        "tag": "p",
                        "text": "Helpful guide text.",
                        "color": "rgb(17, 24, 39)",
                        "background_color": "rgb(255, 255, 255)",
                        "font_size": "16px",
                        "font_weight": "400",
                    }
                ],
            },
        )
        res_pass = predict_shadow_v2(clean_crawl)
        self.assertTrue(res_pass["available"])
        self.assertEqual(res_pass["status"], "PASS")
        self.assertEqual(res_pass["model_version"], "diversified_v1")
        self.assertEqual(res_pass["model_status"], "Experimental")
        self.assertAlmostEqual(res_pass["pass_probability"] + res_pass["fail_probability"], 100.0, places=1)
        self.assertEqual(res_pass["disclaimer"], PHASE_C_DISCLAIMER)

        test09_html = (PROJECT_ROOT / "test_sites" / "test09.html").read_text(encoding="utf-8")
        fail_crawl = extract_crawl_data_from_html(test09_html, base_data={"load_time": 0.3, "status_code": 200})
        res_fail = predict_shadow_v2(fail_crawl)
        self.assertTrue(res_fail["available"])
        self.assertEqual(res_fail["status"], "FAIL")
        self.assertGreater(res_fail["fail_probability"], res_fail["pass_probability"])
        self.assertAlmostEqual(res_fail["pass_probability"] + res_fail["fail_probability"], 100.0, places=1)

    def test_missing_artifacts_schema_mismatch_and_invalid_features(self):
        # Missing directory
        with tempfile.TemporaryDirectory() as empty_dir:
            res_missing = predict_shadow_v2({"html": "<html><body><h1>Hi</h1></body></html>"}, model_dir=Path(empty_dir))
            self.assertFalse(res_missing["available"])
            self.assertEqual(res_missing["status"], "UNAVAILABLE")

        # Empty crawl_data -> INSUFFICIENT_EVIDENCE
        res_empty = predict_shadow_v2({})
        self.assertFalse(res_empty["available"])
        self.assertEqual(res_empty["status"], "INSUFFICIENT_EVIDENCE")

        # Schema version mismatch simulated via extract_features_v2 return patch
        with patch(
            "modules.ml_v2_integration.extract_features_v2",
            return_value={"schema_version": "0.0.1"},
        ):
            res_schema = predict_shadow_v2({"html": "<html><body><h1>Hi</h1></body></html>"})
            self.assertFalse(res_schema["available"])
            self.assertEqual(res_schema["status"], "SCHEMA_MISMATCH")

        # Invalid non-numeric feature value simulated safely
        sample_html = "<!DOCTYPE html><html lang='en'><head><title>T</title></head><body><main><h1>Hi</h1></main></body></html>"
        crawl = extract_crawl_data_from_html(sample_html)
        from modules.ml_feature_extractor_v2 import extract_accessibility_feature_vector_v2

        bad_vec = extract_accessibility_feature_vector_v2(crawl)
        bad_vec["missing_alt_ratio"] = "not-a-number"
        with patch(
            "modules.ml_v2_integration.extract_accessibility_feature_vector_v2",
            return_value=bad_vec,
        ):
            res_invalid = predict_shadow_v2(crawl)
            self.assertFalse(res_invalid["available"])
            self.assertEqual(res_invalid["status"], "INVALID_FEATURES")

    def test_scan_results_display_v1_v2_and_wcag_separately_and_survive_v2_error(self):
        client = flask_app.app.test_client()
        inaccessible_html = (
            "<!DOCTYPE html><html><head></head><body>"
            "<img src='hero.png'><button></button><a href='/x'></a>"
            "</body></html>"
        )

        # 1. Supplied HTML scan renders V1 Baseline, Experimental ML V2, and Rule-Based WCAG separately
        resp = client.post(
            "/scan",
            data={
                "scan_mode": "supplied_html",
                "source_label": "Phase C Audit HTML",
                "supplied_html": inaccessible_html,
            },
        )
        self.assertEqual(resp.status_code, 200)
        page_html = resp.get_data(as_text=True)
        self.assertIn("ML Prediction: FAIL (V1 Baseline)", page_html)
        self.assertIn("Experimental ML V2 Prediction", page_html)
        self.assertIn("Model version: diversified_v1", page_html)
        self.assertIn("Model status: Experimental", page_html)
        self.assertIn(PHASE_C_DISCLAIMER, page_html)

        sid, st = next(iter(flask_app.SCAN_STORE.items()))
        wcag_failed_before = st["prediction_result"]["wcag_evaluation"]["summary"]["failed_criteria"]
        v1_status_before = st["prediction_result"]["status"]
        self.assertGreater(wcag_failed_before, 0)

        # 2. Even if V2 fails unexpectedly, live/supplied scanning finishes cleanly without interrupting scan
        flask_app.SCAN_STORE.clear()
        with patch("app.predict_shadow_v2", side_effect=RuntimeError("simulated V2 crash")):
            resp_err = client.post(
                "/scan",
                data={
                    "scan_mode": "supplied_html",
                    "source_label": "Resilience Check",
                    "supplied_html": inaccessible_html,
                },
            )
        self.assertEqual(resp_err.status_code, 200)
        err_html = resp_err.get_data(as_text=True)
        self.assertIn("Supplied HTML export analyzed successfully", err_html)
        self.assertIn("Experimental ML V2 Unavailable (PREDICTION_ERROR)", err_html)
        self.assertIn("simulated V2 crash", err_html)

        _, st_after = next(iter(flask_app.SCAN_STORE.items()))
        self.assertEqual(st_after["prediction_result"]["wcag_evaluation"]["summary"]["failed_criteria"], wcag_failed_before)
        self.assertEqual(st_after["prediction_result"]["status"], v1_status_before)

        # 3. Even if V2 returns PASS via mock, it never overrides Rule-Based WCAG FAIL or V1 FAIL
        flask_app.SCAN_STORE.clear()
        with patch(
            "app.predict_shadow_v2",
            return_value={
                "available": True,
                "status": "PASS",
                "pass_probability": 99.0,
                "fail_probability": 1.0,
                "model_version": "diversified_v1",
                "model_status": "Experimental",
                "explanation": "Mocked PASS",
                "warnings": [],
                "disclaimer": PHASE_C_DISCLAIMER,
                "error": None,
            },
        ):
            resp_override_check = client.post(
                "/scan",
                data={
                    "scan_mode": "supplied_html",
                    "source_label": "Non-Override Check",
                    "supplied_html": inaccessible_html,
                },
            )
        _, st_non = next(iter(flask_app.SCAN_STORE.items()))
        self.assertEqual(st_non["prediction_result"]["status"], "FAIL")
        self.assertEqual(st_non["prediction_result"]["wcag_evaluation"]["summary"]["failed_criteria"], wcag_failed_before)
        self.assertEqual(st_non["prediction_result"]["ml_v2_prediction"]["status"], "PASS")
        self.assertIn("Mocked PASS", resp_override_check.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
