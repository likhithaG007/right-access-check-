"""Unit and integration tests for AI-assisted accessibility remediation."""

import functools
import http.server
import json
import os
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import joblib
import requests

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import app as flask_app
from modules.accessibility_analyzer import analyze_accessibility
from modules.ai_accessibility_fixer import (
    apply_fixes_to_html,
    extract_supported_issues,
    generate_ai_suggestions,
    verify_remediation,
)
from modules.crawler import extract_crawl_data_from_html
from modules.ml_feature_extractor import extract_features, prepare_feature_dataframe
from modules.performance_analyzer import analyze_performance
from modules.usability_analyzer import analyze_usability


SAMPLE_BROKEN_HTML = """
<html>
<head></head>
<body>
  <h1>Community Accessibility Portal</h1>
  <p>Welcome to our English resource center.</p>
  <img src="/uploads/img_0042.png">
  <button><span aria-hidden="true">*</span></button>
  <a href="/contact"></a>
  <form>
    <input type="email" name="email" placeholder="Email address">
  </form>
</body>
</html>
""".strip()


def _mock_http_response(ok=True, status_code=200, json_data=None, reason="OK"):
    resp = MagicMock()
    resp.ok = ok
    resp.status_code = status_code
    resp.reason = reason
    if json_data is None:
        resp.json.side_effect = ValueError("Invalid JSON")
    else:
        resp.json.return_value = json_data
    return resp


def _models_list_response(*model_names):
    return _mock_http_response(
        ok=True,
        status_code=200,
        json_data={
            "models": [
                {
                    "name": name,
                    "supportedGenerationMethods": ["generateContent"],
                }
                for name in model_names
            ]
        },
    )


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


def _start_temp_server(directory: Path):
    handler = functools.partial(_QuietHandler, directory=str(directory))
    server = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


class TestIssueExtractionAndPatching(unittest.TestCase):
    """Tests for extracting all 6 issue types and isolated BeautifulSoup patching."""

    def test_extract_all_six_supported_issue_types(self):
        crawl_data = extract_crawl_data_from_html(
            SAMPLE_BROKEN_HTML, url="https://example.test"
        )
        results = analyze_accessibility(crawl_data)
        issues = extract_supported_issues(crawl_data, results)

        checks = {item["check"] for item in issues}
        self.assertEqual(
            checks,
            {
                "Page Title",
                "Page Language",
                "Image 1 Alternative Text",
                "Button 1 Accessible Name",
                "Link 1 Accessible Name",
                "Form 1 Input 1",
            },
        )

        by_check = {item["check"]: item for item in issues}
        self.assertEqual(by_check["Page Language"]["original_html"], "<html>")
        self.assertIn("<img", by_check["Image 1 Alternative Text"]["original_html"])
        self.assertIn("<button>", by_check["Button 1 Accessible Name"]["original_html"])
        self.assertIn("<a ", by_check["Link 1 Accessible Name"]["original_html"])
        self.assertIn("<input", by_check["Form 1 Input 1"]["original_html"])
        self.assertIn("Community Accessibility Portal", by_check["Page Title"]["context"]["headings"])

    def test_isolated_patching_for_all_six_issue_types_preserves_original(self):
        original_snapshot = str(SAMPLE_BROKEN_HTML)
        fixes = [
            {"check": "Page Title", "fix_value": "Community Accessibility Portal"},
            {"check": "Page Language", "fix_value": "en"},
            {"check": "Image 1 Alternative Text", "fix_value": "Team workshop banner"},
            {"check": "Button 1 Accessible Name", "fix_value": "Open menu"},
            {"check": "Link 1 Accessible Name", "fix_value": "Contact Us"},
            {"check": "Form 1 Input 1", "fix_value": "Email address"},
        ]

        corrected_html, details = apply_fixes_to_html(original_snapshot, fixes)

        # Original string must remain completely unchanged
        self.assertEqual(original_snapshot, SAMPLE_BROKEN_HTML)
        self.assertNotEqual(corrected_html, original_snapshot)
        self.assertEqual(len(details), 6)
        self.assertTrue(all(item["applied"] for item in details))

        # Re-analyze corrected HTML using existing functions
        corrected_crawl = extract_crawl_data_from_html(corrected_html, url="https://example.test")
        after_results = analyze_accessibility(corrected_crawl)
        after_by_check = {item["check"]: item["status"] for item in after_results}

        for fix in fixes:
            self.assertEqual(after_by_check[fix["check"]], "PASS")

    def test_decorative_image_fix_yields_manual_review(self):
        corrected_html, details = apply_fixes_to_html(
            SAMPLE_BROKEN_HTML,
            [{"check": "Image 1 Alternative Text", "mark_decorative": True}],
        )
        self.assertTrue(details[0]["applied"])
        after_results = analyze_accessibility(extract_crawl_data_from_html(corrected_html))
        after_by_check = {item["check"]: item["status"] for item in after_results}
        self.assertEqual(after_by_check["Image 1 Alternative Text"], "MANUAL_REVIEW")


class TestGeminiSuggestionsAndErrors(unittest.TestCase):
    """Tests for mocked Gemini responses, guardrails, and error handling."""

    def setUp(self):
        self.crawl_data = extract_crawl_data_from_html(
            SAMPLE_BROKEN_HTML, url="https://example.test"
        )
        self.accessibility_results = analyze_accessibility(self.crawl_data)

    def test_suggestion_ready_needs_human_input_and_guardrail(self):
        ai_items = [
            {
                "check": "Page Title",
                "status": "SUGGESTION_READY",
                "fix_value": "Community Accessibility Portal",
                "explanation": "Inferred from H1 heading.",
                "human_prompt": "",
            },
            {
                "check": "Page Language",
                "status": "SUGGESTION_READY",
                "fix_value": "en",
                "explanation": "Page text is English.",
                "human_prompt": "",
            },
            {
                "check": "Image 1 Alternative Text",
                "status": "NEEDS_HUMAN_INPUT",
                "fix_value": "",
                "explanation": "Opaque filename img_0042.png.",
                "human_prompt": "What does img_0042.png depict?",
            },
            {
                "check": "Button 1 Accessible Name",
                "status": "SUGGESTION_READY",
                "fix_value": "button",  # generic filler -> downgraded by guardrail
                "explanation": "Generic label.",
                "human_prompt": "",
            },
            {
                "check": "Link 1 Accessible Name",
                "status": "SUGGESTION_READY",
                "fix_value": "Contact Us",
                "explanation": "Inferred from href=/contact.",
                "human_prompt": "",
            },
            {
                "check": "Form 1 Input 1",
                "status": "SUGGESTION_READY",
                "fix_value": "Email address",
                "explanation": "Inferred from placeholder.",
                "human_prompt": "",
            },
        ]
        gen_resp = _mock_http_response(
            json_data={
                "candidates": [
                    {"content": {"parts": [{"text": f"```json\n{json.dumps(ai_items)}\n```"}]}}
                ]
            }
        )

        with patch("modules.ai_accessibility_fixer.get_gemini_api_key", return_value="fake-key"), \
             patch("modules.ai_accessibility_fixer.requests.get", return_value=_models_list_response("models/gemini-3.5-flash-lite")), \
             patch("modules.ai_accessibility_fixer.requests.post", return_value=gen_resp):
            out = generate_ai_suggestions(self.crawl_data, self.accessibility_results)

        self.assertTrue(out["ok"])
        self.assertEqual(out["model_used"], "models/gemini-3.5-flash-lite")
        by_check = {s["check"]: s for s in out["suggestions"]}

        self.assertEqual(by_check["Page Title"]["suggestion_status"], "SUGGESTION_READY")
        self.assertEqual(by_check["Page Title"]["proposed_html"], "<title>Community Accessibility Portal</title>")
        self.assertEqual(by_check["Image 1 Alternative Text"]["suggestion_status"], "NEEDS_HUMAN_INPUT")
        self.assertIn("img_0042.png", by_check["Image 1 Alternative Text"]["human_prompt"])
        self.assertEqual(by_check["Button 1 Accessible Name"]["suggestion_status"], "NEEDS_HUMAN_INPUT")
        self.assertEqual(by_check["Button 1 Accessible Name"]["proposed_html"], "")

    def test_missing_api_key(self):
        with patch("modules.ai_accessibility_fixer.get_gemini_api_key", return_value=None):
            out = generate_ai_suggestions(self.crawl_data, self.accessibility_results)
        self.assertFalse(out["ok"])
        self.assertIn("GEMINI_API_KEY", out["error"])

    def test_timeout_error(self):
        with patch("modules.ai_accessibility_fixer.get_gemini_api_key", return_value="fake-key"), \
             patch("modules.ai_accessibility_fixer.requests.get", return_value=_models_list_response("models/gemini-3.5-flash-lite")), \
             patch("modules.ai_accessibility_fixer.requests.post", side_effect=requests.Timeout("timed out")):
            out = generate_ai_suggestions(self.crawl_data, self.accessibility_results)
        self.assertFalse(out["ok"])
        self.assertIn("Timeout", out["error"])

    def test_http_404_fallback_and_429_error(self):
        not_found = _mock_http_response(
            ok=False, status_code=404,
            json_data={"error": {"status": "NOT_FOUND", "message": "Deprecated"}},
        )
        ok_resp = _mock_http_response(
            json_data={"candidates": [{"content": {"parts": [{"text": "[]"}]}}]}
        )

        with patch("modules.ai_accessibility_fixer.get_gemini_api_key", return_value="fake-key"), \
             patch(
                 "modules.ai_accessibility_fixer.requests.get",
                 return_value=_models_list_response("models/gemini-3.5-flash-lite", "models/gemini-flash-lite-latest"),
             ), \
             patch("modules.ai_accessibility_fixer.requests.post", side_effect=[not_found, ok_resp]):
            out = generate_ai_suggestions(self.crawl_data, self.accessibility_results)
        self.assertTrue(out["ok"])
        self.assertEqual(out["model_used"], "models/gemini-flash-lite-latest")

        rate_limit = _mock_http_response(
            ok=False, status_code=429,
            json_data={"error": {"status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded"}},
        )
        with patch("modules.ai_accessibility_fixer.get_gemini_api_key", return_value="fake-key"), \
             patch("modules.ai_accessibility_fixer.requests.get", return_value=_models_list_response("models/gemini-3.5-flash-lite")), \
             patch("modules.ai_accessibility_fixer.requests.post", return_value=rate_limit):
            err_out = generate_ai_suggestions(self.crawl_data, self.accessibility_results)
        self.assertFalse(err_out["ok"])
        self.assertIn("429", err_out["error"])

    def test_malformed_and_blocked_responses(self):
        bad_json = _mock_http_response(
            json_data={"candidates": [{"content": {"parts": [{"text": "{not valid json"}]}}]}
        )
        blocked = _mock_http_response(
            json_data={"candidates": [], "promptFeedback": {"blockReason": "SAFETY"}}
        )

        for mock_resp in (bad_json, blocked):
            with patch("modules.ai_accessibility_fixer.get_gemini_api_key", return_value="fake-key"), \
                 patch("modules.ai_accessibility_fixer.requests.get", return_value=_models_list_response("models/gemini-3.5-flash-lite")), \
                 patch("modules.ai_accessibility_fixer.requests.post", return_value=mock_resp):
                out = generate_ai_suggestions(self.crawl_data, self.accessibility_results)
            self.assertFalse(out["ok"])
            self.assertIn("Invalid response", out["error"])


class TestVerificationAndHistory(unittest.TestCase):
    """Tests for RESOLVED / UNRESOLVED / MANUAL_REVIEW verification and JSON history."""

    def test_verification_classifications_and_history_recording(self):
        crawl_data = extract_crawl_data_from_html(
            SAMPLE_BROKEN_HTML, url="https://example.test/page"
        )
        results = analyze_accessibility(crawl_data)

        fixes = [
            {"check": "Page Title", "fix_value": "Community Accessibility Portal"},
            {"check": "Page Language", "fix_value": "en"},
            {"check": "Image 1 Alternative Text", "mark_decorative": True, "human_input_used": True},
            {"check": "Button 1 Accessible Name", "fix_value": ""},  # remains FAIL -> UNRESOLVED
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            hist_path = Path(tmpdir) / "reports" / "remediation_history.json"
            ver1 = verify_remediation(crawl_data, results, fixes, history_path=hist_path)
            ver2 = verify_remediation(
                crawl_data,
                results,
                [{"check": "Link 1 Accessible Name", "fix_value": "Contact Us"}],
                history_path=hist_path,
            )

            statuses = {i["check"]: i["verification_status"] for i in ver1["verification_items"]}
            self.assertEqual(statuses["Page Title"], "RESOLVED")
            self.assertEqual(statuses["Page Language"], "RESOLVED")
            self.assertEqual(statuses["Image 1 Alternative Text"], "MANUAL_REVIEW")
            self.assertEqual(statuses["Button 1 Accessible Name"], "UNRESOLVED")
            self.assertEqual(ver1["summary"], {"resolved": 2, "unresolved": 1, "manual_review": 1})

            self.assertTrue(hist_path.exists())
            records = json.loads(hist_path.read_text(encoding="utf-8"))
            self.assertEqual(len(records), 2)
            self.assertEqual(records[0]["url"], "https://example.test/page")
            self.assertEqual(records[0]["summary"], ver1["summary"])
            self.assertEqual(records[1]["items"][0]["verification_status"], "RESOLVED")


class TestFlaskRemediationRoutesAndRegression(unittest.TestCase):
    """End-to-end Flask route tests and ML/analyzer preservation checks."""

    def setUp(self):
        flask_app.SCAN_STORE.clear()

    def tearDown(self):
        flask_app.SCAN_STORE.clear()

    def test_scan_store_bounded_eviction(self):
        for i in range(25):
            flask_app.save_scan_state({"scan_id": f"id-{i}"})
        self.assertEqual(len(flask_app.SCAN_STORE), flask_app.MAX_SCAN_STORE_SIZE)
        self.assertNotIn("id-0", flask_app.SCAN_STORE)
        self.assertIn("id-24", flask_app.SCAN_STORE)

    def test_routes_suggestions_approval_rejection_human_input_and_previews(self):
        secret_sentinel = "AIzaSy_SECRET_TEST_DO_NOT_LEAK"

        with tempfile.TemporaryDirectory() as tmpdir:
            site_dir = Path(tmpdir) / "site"
            site_dir.mkdir()
            (site_dir / "page.html").write_text(SAMPLE_BROKEN_HTML, encoding="utf-8")
            hist_path = Path(tmpdir) / "reports" / "remediation_history.json"

            server, port = _start_temp_server(site_dir)
            try:
                target_url = f"http://127.0.0.1:{port}/page.html"
                client = flask_app.app.test_client()

                # 1. Scan page via POST /
                resp_scan = client.post("/", data={"website": target_url})
                self.assertEqual(resp_scan.status_code, 200)
                scan_html = resp_scan.get_data(as_text=True)
                self.assertIn("5. AI-Assisted Accessibility Suggestions &amp; Verification", scan_html)
                self.assertIn("1. Accessibility Analysis", scan_html)
                self.assertIn("2. Usability Analysis", scan_html)
                self.assertIn("3. Performance Analysis", scan_html)
                self.assertEqual(len(flask_app.SCAN_STORE), 1)
                scan_id = next(iter(flask_app.SCAN_STORE))
                orig_html = flask_app.SCAN_STORE[scan_id]["crawl_data"]["html"]

                # 2. Expired scan_id returns error cleanly
                resp_expired = client.post("/generate-suggestions", data={"scan_id": "missing"})
                self.assertIn("Scan session not found or expired", resp_expired.get_data(as_text=True))

                # 3. API failure never leaks secret
                err_resp = _mock_http_response(
                    ok=False, status_code=403,
                    json_data={"error": {"status": "PERMISSION_DENIED", "message": "Denied"}},
                )
                with patch("modules.ai_accessibility_fixer.get_gemini_api_key", return_value=secret_sentinel), \
                     patch("modules.ai_accessibility_fixer.requests.get", return_value=_models_list_response("models/gemini-3.5-flash-lite")), \
                     patch("modules.ai_accessibility_fixer.requests.post", return_value=err_resp):
                    resp_err = client.post("/generate-suggestions", data={"scan_id": scan_id})
                err_html = resp_err.get_data(as_text=True)
                self.assertIn("403", err_html)
                self.assertNotIn(secret_sentinel, err_html)

                # 4. Generate suggestions (mocked Gemini)
                ai_items = [
                    {"check": "Page Title", "status": "SUGGESTION_READY", "fix_value": "Portal", "explanation": "From H1", "human_prompt": ""},
                    {"check": "Page Language", "status": "SUGGESTION_READY", "fix_value": "en", "explanation": "English", "human_prompt": ""},
                    {"check": "Image 1 Alternative Text", "status": "NEEDS_HUMAN_INPUT", "fix_value": "", "explanation": "Unclear", "human_prompt": "Describe img_0042.png"},
                    {"check": "Button 1 Accessible Name", "status": "NEEDS_HUMAN_INPUT", "fix_value": "", "explanation": "Icon only", "human_prompt": "Button purpose?"},
                    {"check": "Link 1 Accessible Name", "status": "SUGGESTION_READY", "fix_value": "Contact", "explanation": "From href", "human_prompt": ""},
                    {"check": "Form 1 Input 1", "status": "SUGGESTION_READY", "fix_value": "Email", "explanation": "From placeholder", "human_prompt": ""},
                ]
                gen_resp = _mock_http_response(
                    json_data={"candidates": [{"content": {"parts": [{"text": json.dumps(ai_items)}]}}]}
                )
                with patch("modules.ai_accessibility_fixer.get_gemini_api_key", return_value=secret_sentinel), \
                     patch("modules.ai_accessibility_fixer.requests.get", return_value=_models_list_response("models/gemini-3.5-flash-lite")), \
                     patch("modules.ai_accessibility_fixer.requests.post", return_value=gen_resp):
                    resp_sug = client.post("/generate-suggestions", data={"scan_id": scan_id})
                sug_html = resp_sug.get_data(as_text=True)
                self.assertNotIn(secret_sentinel, sug_html)
                self.assertIn("Original HTML", sug_html)
                self.assertIn("Proposed Corrected HTML", sug_html)
                self.assertIn("Describe img_0042.png", sug_html)

                # 5. Reject all (no approval checkboxes checked)
                resp_none = client.post("/verify-fixes", data={"scan_id": scan_id, "fix_value_0": "Portal"})
                self.assertIn("No fixes were approved", resp_none.get_data(as_text=True))
                self.assertIsNone(flask_app.SCAN_STORE[scan_id]["verification_result"])

                # 6. Partial approval + human input + decorative + unresolved + rejected check
                suggestions = flask_app.SCAN_STORE[scan_id]["ai_suggestions"]
                idx = {s["check"]: i for i, s in enumerate(suggestions)}
                form_data = {
                    "scan_id": scan_id,
                    f"approve_{idx['Page Title']}": "1",
                    f"fix_value_{idx['Page Title']}": "Portal",
                    f"approve_{idx['Image 1 Alternative Text']}": "1",
                    f"mark_decorative_{idx['Image 1 Alternative Text']}": "1",
                    f"approve_{idx['Button 1 Accessible Name']}": "1",
                    f"fix_value_{idx['Button 1 Accessible Name']}": "Toggle Menu",
                    # Link 1 intentionally rejected (unchecked)
                    f"fix_value_{idx['Link 1 Accessible Name']}": "Contact",
                    # Form 1 Input 1 approved empty -> UNRESOLVED
                    f"approve_{idx['Form 1 Input 1']}": "1",
                    f"fix_value_{idx['Form 1 Input 1']}": "",
                    f"approve_{idx['Page Language']}": "1",
                    f"fix_value_{idx['Page Language']}": "en",
                }

                orig_verify = flask_app.verify_remediation
                with patch(
                    "app.verify_remediation",
                    side_effect=lambda c, r, f: orig_verify(c, r, f, history_path=hist_path),
                ):
                    resp_ver = client.post("/verify-fixes", data=form_data)

                ver_html = resp_ver.get_data(as_text=True)
                self.assertEqual(resp_ver.status_code, 200)
                self.assertNotIn(secret_sentinel, ver_html)
                self.assertIn('sandbox=""', ver_html)
                self.assertIn("srcdoc=", ver_html)
                self.assertIn("RESOLVED", ver_html)
                self.assertIn("UNRESOLVED", ver_html)
                self.assertIn("MANUAL_REVIEW", ver_html)
                self.assertIn("Unapproved (not applied):", ver_html)

                ver = flask_app.SCAN_STORE[scan_id]["verification_result"]
                self.assertEqual(ver["approved_count"], 5)
                self.assertEqual(ver["rejected_count"], 1)
                self.assertEqual(ver["rejected_checks"], ["Link 1 Accessible Name"])
                self.assertEqual(ver["summary"], {"resolved": 3, "unresolved": 1, "manual_review": 1})
                self.assertNotIn('aria-label="Contact"', ver["corrected_html"])
                self.assertIn('aria-label="Toggle Menu"', ver["corrected_html"])
                self.assertEqual(flask_app.SCAN_STORE[scan_id]["crawl_data"]["html"], orig_html)
                self.assertTrue(hist_path.exists())
            finally:
                server.shutdown()
                server.server_close()

    def test_both_ml_models_and_analyzers_remain_functional(self):
        synth_model = joblib.load(PROJECT_ROOT / "models" / "random_forest_synthetic_model.pkl")
        synth_cols = joblib.load(PROJECT_ROOT / "models" / "synthetic_feature_columns.pkl")
        orig_model = joblib.load(PROJECT_ROOT / "models" / "random_forest_model.pkl")
        orig_cols = joblib.load(PROJECT_ROOT / "models" / "feature_columns.pkl")

        crawl_data = extract_crawl_data_from_html(
            SAMPLE_BROKEN_HTML,
            url="https://example.test",
            base_data={"load_time": 0.4, "status_code": 200},
        )
        features = extract_features(crawl_data)

        df_synth = prepare_feature_dataframe(features, synth_cols)
        df_orig = prepare_feature_dataframe(features, orig_cols)

        self.assertIn(int(synth_model.predict(df_synth)[0]), (0, 1))
        self.assertIn(int(orig_model.predict(df_orig)[0]), (0, 1))
        self.assertGreater(len(analyze_accessibility(crawl_data)), 0)
        self.assertGreater(len(analyze_usability({**crawl_data, "title": crawl_data.get("title") or ""})), 0)
        self.assertGreater(len(analyze_performance(crawl_data)), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
