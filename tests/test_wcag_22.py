"""Comprehensive verification tests for W3C WCAG 2.2 Level A & Level AA evaluation."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import app as flask_app
from modules.accessibility_analyzer import analyze_accessibility, analyze_wcag_22
from modules.ai_accessibility_fixer import extract_supported_issues
from modules.crawler import extract_crawl_data_from_html
from modules.wcag_22 import WCAG_22_AAA_ADDITIONS, WCAG_22_CATALOGUE


INACCESSIBLE_HTML = """
<html>
<head>
  <meta name="viewport" content="width=device-width, user-scalable=no">
  <meta http-equiv="refresh" content="10;url=/next">
  <style>button:focus { outline: none; }</style>
</head>
<body>
  <marquee>Scrolling notice</marquee>
  <h2 id="dup">Section Before H1</h2>
  <img src="/banner.png">
  <button><span aria-hidden="true">*</span></button>
  <button aria-label="Save">Submit Form</button>
  <button style="width: 16px; height: 16px">x</button>
  <a href="/help"></a>
  <div onclick="openModal()">Clickable Div</div>
  <span tabindex="4">Positive Tabindex</span>
  <form>
    <input type="email" name="email">
    <select onchange="this.form.submit()"><option>A</option></select>
    <input type="password" onpaste="return false" autocomplete="off">
  </form>
  <table><tr><td>Cell without header</td></tr></table>
  <iframe src="/embed.html"></iframe>
  <video src="/clip.mp4"></video>
  <div id="dup">Duplicate ID</div>
</body>
</html>
""".strip()


ACCESSIBLE_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Community Accessibility Resource Center</title>
</head>
<body>
  <a href="#main-content">Skip to main content</a>
  <main id="main-content">
    <h1>Community Accessibility Resource Center</h1>
    <h2>Workshop Schedule</h2>
    <p>Accessible English informational page.</p>
    <img src="/campus.jpg" alt="Students collaborating at an accessibility workshop">
    <button type="button" aria-label="Register Now for Workshop">Register Now</button>
    <a href="/schedule">View Full Workshop Schedule</a>
    <form>
      <label for="user-email">Email Address</label>
      <input id="user-email" type="email" name="email" autocomplete="email">
    </form>
    <table>
      <thead><tr><th scope="col">Session</th></tr></thead>
      <tbody><tr><td>WCAG 2.2 Overview</td></tr></tbody>
    </table>
    <iframe src="/map.html" title="Campus Workshop Map"></iframe>
    <video src="/intro.mp4" controls>
      <track kind="captions" src="/captions.vtt" srclang="en" label="English">
    </video>
  </main>
</body>
</html>
""".strip()


class TestWCAG22CatalogueAndEvaluation(unittest.TestCase):
    """Tests for complete 55-criterion WCAG 2.2 Level A & AA evaluation."""

    def test_catalogue_completeness_all_principles_and_nine_wcag22_additions(self):
        self.assertEqual(len(WCAG_22_CATALOGUE), 55)
        level_a = [c for c in WCAG_22_CATALOGUE if c["level"] == "A"]
        level_aa = [c for c in WCAG_22_CATALOGUE if c["level"] == "AA"]
        self.assertEqual(len(level_a), 31)
        self.assertEqual(len(level_aa), 24)

        by_principle = {}
        for item in WCAG_22_CATALOGUE:
            by_principle[item["principle"]] = by_principle.get(item["principle"], 0) + 1
        self.assertEqual(
            by_principle,
            {"Perceivable": 20, "Operable": 20, "Understandable": 13, "Robust": 2},
        )

        # Verify 6 A/AA new WCAG 2.2 criteria + 3 AAA new criteria = 9 total new WCAG 2.2 additions
        new_aa_ids = {c["wcag_id"] for c in WCAG_22_CATALOGUE if c["is_wcag_22_new"]}
        new_aaa_ids = {c["wcag_id"] for c in WCAG_22_AAA_ADDITIONS if c["is_wcag_22_new"]}
        self.assertEqual(new_aa_ids, {"2.4.11", "2.5.7", "2.5.8", "3.2.6", "3.3.7", "3.3.8"})
        self.assertEqual(new_aaa_ids, {"2.4.12", "2.4.13", "3.3.9"})
        self.assertNotIn("4.1.1", {c["wcag_id"] for c in WCAG_22_CATALOGUE})

    def test_inaccessible_page_detects_exact_wcag_failures_and_evidence(self):
        crawl = extract_crawl_data_from_html(
            INACCESSIBLE_HTML,
            url="https://inaccessible.test/form",
            base_data={
                "color_data": [
                    {
                        "tag": "p",
                        "text": "Low contrast sample",
                        "color": "rgb(185, 185, 185)",
                        "background_color": "rgb(255, 255, 255)",
                    }
                ]
            },
        )
        wcag_eval = analyze_wcag_22(crawl)
        by_id = {c["wcag_id"]: c for c in wcag_eval["criteria_results"]}

        expected_failed = {
            "1.1.1", "1.2.2", "1.3.1", "1.3.2", "1.3.5", "1.4.3", "1.4.4", "1.4.10",
            "2.1.1", "2.2.1", "2.2.2", "2.4.1", "2.4.2", "2.4.3", "2.4.4", "2.4.6",
            "2.4.7", "2.5.3", "2.5.8", "3.1.1", "3.2.2", "3.3.2", "3.3.8", "4.1.2",
        }
        for wid in expected_failed:
            self.assertEqual(by_id[wid]["status"], "FAIL", f"Expected WCAG {wid} to FAIL")
            self.assertTrue(by_id[wid]["evidence"], f"Expected evidence for WCAG {wid}")
            self.assertEqual(by_id[wid]["page_url"], "https://inaccessible.test/form")

        # Manual-only criteria must remain MANUAL_REVIEW and never be marked PASS
        self.assertEqual(by_id["1.4.1"]["status"], "MANUAL_REVIEW")
        self.assertFalse(by_id["1.4.1"]["tested_automatically"])
        self.assertEqual(by_id["2.4.11"]["status"], "MANUAL_REVIEW")
        self.assertEqual(by_id["3.2.6"]["status"], "MANUAL_REVIEW")
        self.assertEqual(by_id["3.3.7"]["status"], "MANUAL_REVIEW")

        summary = wcag_eval["summary"]
        self.assertEqual(
            summary["passed_criteria"] + summary["failed_criteria"] + summary["manual_review_criteria"],
            55,
        )

        # Every element finding from analyze_accessibility carries WCAG 2.2 metadata + preserves remediation support
        acc_items = analyze_accessibility(crawl)
        for item in acc_items:
            self.assertTrue(item.get("wcag_id"))
            self.assertTrue(item.get("wcag_level"))
            self.assertTrue(item.get("evaluation_method"))
        supported = extract_supported_issues(crawl, acc_items)
        self.assertGreaterEqual(len(supported), 6)

    def test_accessible_page_passes_automated_checks_while_keeping_manual_honest(self):
        crawl = extract_crawl_data_from_html(
            ACCESSIBLE_HTML,
            url="https://accessible.test/home",
            base_data={
                "color_data": [
                    {
                        "tag": "p",
                        "text": "High contrast text",
                        "color": "rgb(15, 23, 42)",
                        "background_color": "rgb(255, 255, 255)",
                    }
                ]
            },
        )
        wcag_eval = analyze_wcag_22(crawl)
        by_id = {c["wcag_id"]: c for c in wcag_eval["criteria_results"]}

        for wid in ("1.1.1", "1.3.1", "1.3.5", "1.4.2", "1.4.3", "2.4.1", "2.4.2", "2.4.4", "2.5.3", "3.1.1", "3.3.2", "4.1.2"):
            self.assertEqual(by_id[wid]["status"], "PASS", f"Expected WCAG {wid} to PASS: {by_id[wid]['evidence']}")

        # Pure manual criteria must NEVER falsely report PASS on an accessible page
        for manual_id in ("1.2.1", "1.2.4", "1.4.1", "2.1.2", "2.4.11", "2.5.7", "3.2.6", "3.3.7", "4.1.3"):
            self.assertEqual(by_id[manual_id]["status"], "MANUAL_REVIEW")
            self.assertFalse(by_id[manual_id]["tested_automatically"])

        self.assertGreater(wcag_eval["summary"]["untested_criteria"], 0)
        self.assertEqual(wcag_eval["summary"]["failed_criteria"], 0)

    def test_wcag_22_findings_connected_across_scan_dashboard_assistant_and_remediation(self):
        flask_app.SCAN_STORE.clear()
        crawl = extract_crawl_data_from_html(INACCESSIBLE_HTML, url="https://demo.wcag.test")
        client = flask_app.app.test_client()

        ok_verify = {
            "ok": True,
            "submitted_url": "https://demo.wcag.test",
            "final_url": "https://demo.wcag.test",
            "redirected": False,
            "redirect_chain": [],
            "status_code": 200,
            "error": None,
        }
        with patch("app.verify_target_url", return_value=ok_verify), \
             patch("app.crawl_website", return_value=crawl):
            resp_scan = client.post("/scan", data={"website": "https://demo.wcag.test"})

        self.assertEqual(resp_scan.status_code, 200)
        scan_html = resp_scan.get_data(as_text=True)
        self.assertIn("WCAG 2.2 Level A &amp; Level AA Evaluation", scan_html)
        self.assertIn("Nine Additional WCAG 2.2 Success Criteria", scan_html)
        self.assertIn("2.4.11 Focus Not Obscured (Minimum)", scan_html)
        self.assertIn("1.3.5 Identify Input Purpose", scan_html)

        scan_id = next(iter(flask_app.SCAN_STORE))

        # Dashboard shows coverage + Top Corrections with WCAG IDs (without double counting)
        resp_dash = client.get(f"/dashboard?scan_id={scan_id}")
        dash_html = resp_dash.get_data(as_text=True)
        self.assertEqual(resp_dash.status_code, 200)
        self.assertIn("WCAG 2.2 Level A &amp; AA Criterion Coverage", dash_html)
        self.assertIn("Not Evaluated Auto:", dash_html)
        self.assertIn("WCAG ", dash_html)

        ws = flask_app.SCAN_STORE[scan_id]["prediction_result"]["wcag_evaluation"]["summary"]
        self.assertEqual(
            ws["passed_criteria"] + ws["failed_criteria"] + ws["manual_review_checked"] + ws["not_evaluated_criteria"],
            55,
        )
        self.assertNotEqual(ws["manual_review_criteria"], ws["not_evaluated_criteria"])

        # Remediation Center receives supported issues with WCAG badges
        resp_rem = client.get(f"/remediation?scan_id={scan_id}")
        rem_html = resp_rem.get_data(as_text=True)
        self.assertEqual(resp_rem.status_code, 200)
        self.assertIn("WCAG 2.4.2", rem_html)
        self.assertIn("WCAG 1.1.1", rem_html)

        # AccessAI Assistant prompt receives wcag_summary & wcag_failed_criteria in system instruction
        captured = {}
        mock_reply = MagicMock(
            ok=True,
            status_code=200,
            json=lambda: {"candidates": [{"content": {"parts": [{"text": "**Problem:** Missing alt text."}]}}]},
        )
        mock_models = MagicMock(
            ok=True,
            status_code=200,
            json=lambda: {"models": [{"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]}]},
        )

        def capture_post(url, headers=None, json=None, timeout=None):
            captured["body"] = json
            return mock_reply

        with patch("modules.ai_chatbot.get_gemini_api_key", return_value="fake-key"), \
             patch("modules.ai_chatbot.requests.get", return_value=mock_models), \
             patch("modules.ai_chatbot.requests.post", side_effect=capture_post):
            resp_chat = client.post("/api/chat", json={"scan_id": scan_id, "message": "Which WCAG criteria failed?"})

        self.assertEqual(resp_chat.status_code, 200)
        sys_text = captured["body"]["system_instruction"]["parts"][0]["text"]
        self.assertIn("wcag_failed_criteria", sys_text)
        self.assertIn("3.3.8", sys_text)
        flask_app.SCAN_STORE.clear()

    def test_wcag_241_only_failure_reaches_remediation_and_verifies_isolated_fix(self):
        flask_app.SCAN_STORE.clear()
        wcag_test_html = (
            "<!DOCTYPE html><html lang='en'><head><title>WCAG Test Page</title></head>"
            "<body><header><a href='/home'>Home</a></header>"
            "<h1>WCAG Test Heading</h1><p>Content missing skip link and main landmark.</p>"
            "<img src='/pic.jpg' alt='Campus courtyard'></body></html>"
        )
        crawl = extract_crawl_data_from_html(
            wcag_test_html,
            url="http://127.0.0.1:8000/wcag_test.html",
            base_data={"load_time": 0.12, "status_code": 200},
        )
        client = flask_app.app.test_client()

        ok_verify = {
            "ok": True,
            "submitted_url": "http://127.0.0.1:8000/wcag_test.html",
            "final_url": "http://127.0.0.1:8000/wcag_test.html",
            "redirected": False,
            "redirect_chain": [],
            "status_code": 200,
            "error": None,
        }
        with patch("app.verify_target_url", return_value=ok_verify), \
             patch("app.crawl_website", return_value=crawl):
            r_scan = client.post("/scan", data={"website": "http://127.0.0.1:8000/wcag_test.html"})
        self.assertEqual(r_scan.status_code, 200)
        scan_html = r_scan.get_data(as_text=True)
        self.assertIn("Website analysis completed successfully!", scan_html)
        self.assertIn("Bypass Blocks / Main Landmark (WCAG 2.4.1)", scan_html)

        scan_id = next(iter(flask_app.SCAN_STORE))
        orig_html = flask_app.SCAN_STORE[scan_id]["crawl_data"]["html"]

        r_rem = client.get(f"/remediation?scan_id={scan_id}")
        rem_html = r_rem.get_data(as_text=True)
        self.assertNotIn("No supported accessibility failures were detected", rem_html)
        self.assertIn("Navigation &amp; Landmarks — WCAG 2.4.1 Remediation", rem_html)
        self.assertIn("WCAG 2.4.1", rem_html)

        ai_bypass = [{"check": "Bypass Blocks / Main Landmark (WCAG 2.4.1)", "status": "SUGGESTION_READY", "fix_value": "Skip to main content", "explanation": "Adds skip link and <main> landmark around real body content.", "human_prompt": ""}]
        mock_sug = MagicMock(
            ok=True,
            status_code=200,
            json=lambda: {"candidates": [{"content": {"parts": [{"text": json.dumps(ai_bypass)}]}}]},
        )
        mock_models = MagicMock(
            ok=True,
            status_code=200,
            json=lambda: {"models": [{"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]}]},
        )

        with patch("modules.wcag_remediation.get_gemini_api_key", return_value="fake-key"), \
             patch("modules.wcag_remediation.requests.get", return_value=mock_models), \
             patch("modules.wcag_remediation.requests.post", return_value=mock_sug):
            r_gen = client.post("/generate-suggestions", data={"scan_id": scan_id})
        gen_html = r_gen.get_data(as_text=True)
        self.assertEqual(r_gen.status_code, 200)
        self.assertIn("SUGGESTION_READY", gen_html)
        self.assertIn("Skip to main content", gen_html)
        self.assertIn("main-content", gen_html)

        # Unapproved submission does not alter HTML or run verification
        r_unapproved = client.post("/verify-wcag-bypass-fix", data={"scan_id": scan_id, "bypass_fix_value": "Skip to main content"})
        self.assertIn("Approval checkbox must be selected", r_unapproved.get_data(as_text=True))

        # Approved fix verifies RESOLVED in isolated preview without touching original HTML
        with tempfile.TemporaryDirectory() as tmpdir:
            hist_path = Path(tmpdir) / "reports" / "remediation_history.json"
            orig_verify_fn = flask_app.verify_wcag_bypass_remediation
            with patch("app.verify_wcag_bypass_remediation", side_effect=lambda c, r, skip_label, human_input_used=False: orig_verify_fn(c, r, skip_label, human_input_used=human_input_used, history_path=hist_path)):
                r_ver = client.post(
                    "/verify-wcag-bypass-fix",
                    data={"scan_id": scan_id, "approve_bypass": "1", "bypass_fix_value": "Skip to main content"},
                )
        ver_html = r_ver.get_data(as_text=True)
        self.assertEqual(r_ver.status_code, 200)
        self.assertIn("RESOLVED", ver_html)
        self.assertIn('sandbox=""', ver_html)
        self.assertEqual(flask_app.SCAN_STORE[scan_id]["crawl_data"]["html"], orig_html)
        flask_app.SCAN_STORE.clear()

    def test_http_404_response_stops_pipeline_without_saving_error_scan(self):
        flask_app.SCAN_STORE.clear()
        client = flask_app.app.test_client()

        verify_404 = {
            "ok": False,
            "submitted_url": "http://127.0.0.1:8000/wcag_test.html",
            "final_url": "http://127.0.0.1:8000/wcag_test.html",
            "redirected": False,
            "redirect_chain": [],
            "status_code": 404,
            "error": "HTTP 404 Not Found: The requested page at 'http://127.0.0.1:8000/wcag_test.html' does not exist.",
        }
        with patch("app.verify_target_url", return_value=verify_404), \
             patch("app.crawl_website") as mock_crawl:
            r_scan = client.post("/scan", data={"website": "http://127.0.0.1:8000/wcag_test.html"})

        mock_crawl.assert_not_called()
        self.assertEqual(r_scan.status_code, 200)
        html = r_scan.get_data(as_text=True)
        self.assertNotIn("Website analysis completed successfully!", html)
        self.assertIn("HTTP 404 Not Found", html)
        self.assertEqual(len(flask_app.SCAN_STORE), 0)
        flask_app.SCAN_STORE.clear()


if __name__ == "__main__":
    unittest.main()
