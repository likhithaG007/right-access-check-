"""Tests for Gemini API reliability (503/429 backoff, 400/401/403 non-retry), fallback, and retry UI."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import app as flask_app
from modules.accessibility_analyzer import analyze_accessibility
from modules.ai_accessibility_fixer import generate_ai_suggestions
from modules.crawler import extract_crawl_data_from_html


SAMPLE_HTML = """<!DOCTYPE html>
<html>
<head></head>
<body>
  <h1>Community Accessibility Portal</h1>
  <img src="hero.png">
  <button></button>
</body>
</html>"""


def _mock_resp(ok=True, status_code=200, json_data=None, reason="OK"):
    resp = MagicMock()
    resp.ok = ok
    resp.status_code = status_code
    resp.reason = reason
    resp.json.return_value = json_data if json_data is not None else {}
    return resp


def _models_resp(*names):
    return _mock_resp(
        ok=True,
        status_code=200,
        json_data={
            "models": [
                {"name": name, "supportedGenerationMethods": ["generateContent"]}
                for name in names
            ]
        },
    )


class TestGeminiReliabilityAndFallback(unittest.TestCase):
    def setUp(self):
        flask_app.SCAN_STORE.clear()
        flask_app.app.config["TESTING"] = True
        self.crawl_data = extract_crawl_data_from_html(
            SAMPLE_HTML,
            url="https://remediation-reliability.test/",
            base_data={"load_time": 0.2, "status_code": 200},
        )
        self.acc_results = analyze_accessibility(self.crawl_data)

    def test_1_and_2_gemini_503_recovers_via_retry_or_healthy_model(self):
        ai_payload = [
            {"check": "Page Title", "status": "SUGGESTION_READY", "fix_value": "Community Accessibility Portal", "explanation": "From H1", "human_prompt": ""},
            {"check": "Page Language", "status": "SUGGESTION_READY", "fix_value": "en", "explanation": "English text", "human_prompt": ""},
        ]
        err_503 = _mock_resp(
            ok=False,
            status_code=503,
            json_data={"error": {"status": "UNAVAILABLE", "message": "This model is currently experiencing high demand."}},
        )
        ok_resp = _mock_resp(
            ok=True,
            status_code=200,
            json_data={"candidates": [{"content": {"parts": [{"text": json.dumps(ai_payload)}]}}]},
        )

        # Case A: First model returns 503 three times -> automatically switches to second healthy model
        with patch("modules.ai_accessibility_fixer.get_gemini_api_key", return_value="fake-key"), \
             patch("modules.ai_accessibility_fixer.requests.get", return_value=_models_resp("models/gemini-2.5-flash-lite", "models/gemini-2.5-flash")), \
             patch("modules.ai_accessibility_fixer.requests.post", side_effect=[err_503, err_503, err_503, ok_resp]), \
             patch("modules.ai_accessibility_fixer.time.sleep"):
            out = generate_ai_suggestions(self.crawl_data, self.acc_results)

        self.assertTrue(out["ok"])
        self.assertEqual(out["model_used"], "models/gemini-2.5-flash")
        self.assertTrue(all(item["suggestion_source"] == "gemini_ai" for item in out["suggestions"]))

    def test_3_gemini_429_rate_limit_retries_then_returns_fallback_if_exhausted(self):
        err_429 = _mock_resp(
            ok=False,
            status_code=429,
            json_data={"error": {"status": "RESOURCE_EXHAUSTED", "message": "Rate limit exceeded"}},
        )
        with patch("modules.ai_accessibility_fixer.get_gemini_api_key", return_value="fake-key"), \
             patch("modules.ai_accessibility_fixer.requests.get", return_value=_models_resp("models/gemini-2.5-flash-lite")), \
             patch("modules.ai_accessibility_fixer.requests.post", return_value=err_429) as mock_post, \
             patch("modules.ai_accessibility_fixer.time.sleep"):
            out = generate_ai_suggestions(self.crawl_data, self.acc_results)

        self.assertFalse(out["ok"])
        self.assertEqual(out["error_category"], "rate_limited")
        self.assertIn("429", out["error"])
        # 1 initial + 2 retries = 3 bounded attempts
        self.assertEqual(mock_post.call_count, 3)
        self.assertGreater(len(out["fallback_suggestions"]), 0)
        self.assertTrue(all(item["suggestion_source"] == "rule_based_fallback" for item in out["fallback_suggestions"]))
        self.assertTrue(all(item["suggestion_status"] == "NEEDS_HUMAN_INPUT" for item in out["fallback_suggestions"]))

    def test_4_invalid_api_key_401_403_400_not_retried_and_no_secret_leak(self):
        secret_key = "AIzaSy_NEVER_SHOW_INVALID_KEY"
        for status_code, err_status in ((401, "UNAUTHENTICATED"), (403, "PERMISSION_DENIED"), (400, "INVALID_ARGUMENT")):
            err_resp = _mock_resp(
                ok=False,
                status_code=status_code,
                json_data={"error": {"status": err_status, "message": "Invalid credentials or argument"}},
            )
            with patch("modules.ai_accessibility_fixer.get_gemini_api_key", return_value=secret_key), \
                 patch("modules.ai_accessibility_fixer.requests.get", return_value=_models_resp("models/gemini-2.5-flash-lite", "models/gemini-2.5-flash")), \
                 patch("modules.ai_accessibility_fixer.requests.post", return_value=err_resp) as mock_post, \
                 patch("modules.ai_accessibility_fixer.time.sleep"):
                out = generate_ai_suggestions(self.crawl_data, self.acc_results)

            self.assertFalse(out["ok"])
            self.assertEqual(mock_post.call_count, 1, msg=f"HTTP {status_code} should never retry or loop")
            self.assertIn(str(status_code), out["error"])
            self.assertNotIn(secret_key, out["error"])
            self.assertGreater(len(out["fallback_suggestions"]), 0)

    def test_5_timeout_retries_then_returns_clear_error_and_fallback(self):
        with patch("modules.ai_accessibility_fixer.get_gemini_api_key", return_value="fake-key"), \
             patch("modules.ai_accessibility_fixer.requests.get", return_value=_models_resp("models/gemini-2.5-flash-lite")), \
             patch("modules.ai_accessibility_fixer.requests.post", side_effect=requests.Timeout("read timed out")), \
             patch("modules.ai_accessibility_fixer.time.sleep"):
            out = generate_ai_suggestions(self.crawl_data, self.acc_results)

        self.assertFalse(out["ok"])
        self.assertEqual(out["error_category"], "network_timeout")
        self.assertIn("Timeout", out["error"])
        self.assertGreater(len(out["fallback_suggestions"]), 0)

    def test_6_7_and_8_remediation_fallback_retry_and_scan_workflow(self):
        client = flask_app.app.test_client()

        # Scan via supplied HTML (preserves existing scan workflow)
        r_scan = client.post(
            "/scan",
            data={"scan_mode": "supplied_html", "source_label": "Presentation Demo", "supplied_html": SAMPLE_HTML},
        )
        self.assertEqual(r_scan.status_code, 200)
        scan_id = next(iter(flask_app.SCAN_STORE))

        # Gemini 503 unavailability -> displays clear fallback notice, Rule-Based Guidance, and Retry button
        err_503 = _mock_resp(
            ok=False,
            status_code=503,
            json_data={"error": {"status": "UNAVAILABLE", "message": "This model is currently experiencing high demand."}},
        )
        with patch("modules.ai_accessibility_fixer.get_gemini_api_key", return_value="fake-key"), \
             patch("modules.ai_accessibility_fixer.requests.get", return_value=_models_resp("models/gemini-2.5-flash-lite")), \
             patch("modules.ai_accessibility_fixer.requests.post", return_value=err_503), \
             patch("modules.ai_accessibility_fixer.time.sleep"):
            r_503 = client.post("/generate-suggestions", data={"scan_id": scan_id})

        html_503 = r_503.get_data(as_text=True)
        self.assertEqual(r_503.status_code, 200)
        self.assertIn("Gemini is temporarily unavailable. Showing rule-based recommendations instead.", html_503)
        self.assertIn("Rule-Based Fallback (Not AI-Generated)", html_503)
        self.assertIn("Retry AI Suggestions", html_503)
        self.assertIn("503", html_503)
        self.assertEqual(flask_app.SCAN_STORE[scan_id]["suggestion_source"], "rule_based_fallback")

        # User can still manually enter a fix, approve it, and verify isolated preview while on fallback
        with tempfile.TemporaryDirectory() as tmpdir:
            hist = Path(tmpdir) / "history.json"
            orig_verify = flask_app.verify_remediation
            with patch("app.verify_remediation", side_effect=lambda c, r, f: orig_verify(c, r, f, history_path=hist)):
                r_ver = client.post(
                    "/verify-fixes",
                    data={
                        "scan_id": scan_id,
                        "approve_0": "1",
                        "fix_value_0": "Presentation Demo Portal",
                    },
                )
            self.assertEqual(r_ver.status_code, 200)
            self.assertIn("RESOLVED", r_ver.get_data(as_text=True))

        # Retry AI Suggestions -> Gemini recovers -> switches cleanly to AI-Generated suggestions
        ai_ok = [
            {"check": "Page Title", "status": "SUGGESTION_READY", "fix_value": "Community Accessibility Portal", "explanation": "From H1 heading.", "human_prompt": ""},
            {"check": "Page Language", "status": "SUGGESTION_READY", "fix_value": "en", "explanation": "English page text.", "human_prompt": ""},
        ]
        ok_resp = _mock_resp(
            ok=True,
            status_code=200,
            json_data={"candidates": [{"content": {"parts": [{"text": json.dumps(ai_ok)}]}}]},
        )
        with patch("modules.ai_accessibility_fixer.get_gemini_api_key", return_value="fake-key"), \
             patch("modules.ai_accessibility_fixer.requests.get", return_value=_models_resp("models/gemini-2.5-flash-lite")), \
             patch("modules.ai_accessibility_fixer.requests.post", return_value=ok_resp):
            r_retry = client.post("/generate-suggestions", data={"scan_id": scan_id})

        html_retry = r_retry.get_data(as_text=True)
        self.assertEqual(r_retry.status_code, 200)
        self.assertIn("AI suggestions generated successfully", html_retry)
        self.assertIn("AI-Generated", html_retry)
        self.assertNotIn("Gemini is temporarily unavailable", html_retry)
        self.assertEqual(flask_app.SCAN_STORE[scan_id]["suggestion_source"], "gemini_ai")


if __name__ == "__main__":
    unittest.main()
