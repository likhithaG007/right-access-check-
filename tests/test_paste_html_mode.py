"""Tests for the Scan Website two-mode segmented UI (Live URL vs Paste HTML Code)."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import app as flask_app


COMPLETE_HTML_DOC = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Authorized Portal Snapshot</title>
  <script src="https://evil.invalid/tracker.js"></script>
</head>
<body>
  <header><nav><a href="https://external.invalid/home">Home</a></nav></header>
  <main>
    <h1>Dashboard Export</h1>
    <img src="https://external.invalid/banner.png">
    <button></button>
    <script>window.__shouldNeverExecute = true; alert('xss');</script>
  </main>
</body>
</html>
"""


class TestPasteHtmlScanMode(unittest.TestCase):
    def setUp(self):
        flask_app.SCAN_STORE.clear()
        flask_app.app.config["TESTING"] = True
        self.client = flask_app.app.test_client()

    def test_scan_page_renders_segmented_tabs_and_preserves_live_url_controls(self):
        resp = self.client.get("/scan")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        self.assertIn('role="tablist"', html)
        self.assertIn('id="tab-live-url"', html)
        self.assertIn('id="tab-paste-html"', html)
        self.assertIn("Live Website URL", html)
        self.assertIn("Paste Source Code", html)
        self.assertIn('id="website"', html)
        self.assertIn('name="website"', html)
        self.assertIn('id="supplied_html"', html)
        self.assertIn('name="supplied_html"', html)
        self.assertIn('data-html-scan-form', html)

    def test_rejects_empty_plain_text_json_unknown_tags_and_binary_inputs(self):
        invalid_samples = [
            ("", "Please paste HTML markup"),
            ("   \n\t  ", "Please paste HTML markup"),
            ("Just plain English text without any HTML tags.", "does not appear to contain valid HTML tags"),
            ("Check math 2 < 3 and 5 > 1 only", "does not appear to contain valid HTML tags"),
            ('{"html": "<h1>Fake JSON</h1>"}', "appears to be JSON rather than HTML"),
            ("<notanhtmltag><item>Hello</item></notanhtmltag>", "does not contain recognized HTML elements"),
            ("<html>\x00<body>binary</body></html>", "invalid binary bytes"),
        ]
        for payload, expected_fragment in invalid_samples:
            resp = self.client.post(
                "/scan",
                data={
                    "scan_mode": "supplied_html",
                    "source_label": "Invalid Input Check",
                    "supplied_html": payload,
                },
            )
            self.assertEqual(resp.status_code, 200)
            body = resp.get_data(as_text=True)
            self.assertIn(expected_fragment, body, msg=f"Failed for payload={payload!r}")
            self.assertEqual(len(flask_app.SCAN_STORE), 0)
            self.assertIn('id="tab-paste-html"', body)
            self.assertIn('aria-selected="true"', body)

    def test_paste_html_analyzes_offline_without_network_calls_or_js_execution_and_supports_downloads(self):
        # Ensure live crawler & HTTP verification are never invoked when analyzing pasted HTML
        with patch.object(flask_app, "crawl_website", side_effect=AssertionError("crawl_website must not be called")), \
             patch.object(flask_app, "verify_target_url", side_effect=AssertionError("verify_target_url must not be called")):
            resp = self.client.post(
                "/scan",
                data={
                    "scan_mode": "supplied_html",
                    "source_label": "Pasted Authorized Export",
                    "supplied_html": COMPLETE_HTML_DOC,
                },
            )

        self.assertEqual(resp.status_code, 200)
        page = resp.get_data(as_text=True)

        # Must display full results cleanly without injecting unescaped <script> from user HTML
        self.assertIn("Supplied HTML Scan", page)
        self.assertIn("Supplied HTML: Pasted Authorized Export", page)
        self.assertIn("Overall Audit Result", page)
        self.assertIn("Accessibility", page)
        self.assertIn("Usability", page)
        self.assertIn("Performance", page)
        self.assertIn("WCAG 2.2", page)
        self.assertIn("Experimental ML V2 Prediction", page)
        self.assertIn("Download Your Audit Report", page)
        self.assertNotIn("<script>window.__shouldNeverExecute", page)

        self.assertEqual(len(flask_app.SCAN_STORE), 1)
        scan_id, state = next(iter(flask_app.SCAN_STORE.items()))
        self.assertEqual(state["scan_source"], "supplied_html")
        self.assertIsNotNone(state["prediction_result"].get("wcag_evaluation"))

        # Verify both PDF and JSON downloads work for the Paste HTML scan
        pdf_resp = self.client.get(f"/download-report/pdf/{scan_id}")
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertEqual(pdf_resp.mimetype, "application/pdf")
        self.assertTrue(pdf_resp.data.startswith(b"%PDF-"))

        json_resp = self.client.get(f"/download-report/json/{scan_id}")
        self.assertEqual(json_resp.status_code, 200)
        self.assertEqual(json_resp.mimetype, "application/json")
        parsed_json = json.loads(json_resp.data.decode("utf-8"))
        self.assertEqual(parsed_json["scan_id"], scan_id)
        self.assertEqual(parsed_json["scan_source"], "supplied_html")


if __name__ == "__main__":
    unittest.main()
