"""End-to-end SaaS workflow, live HTTP startup, error handling, and safety tests."""

import functools
import http.server
import json
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from werkzeug.serving import make_server

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import app as flask_app


DEMO_HTML = """
<html>
<head></head>
<body>
  <h1>Accessible Demo Portal</h1>
  <p>Welcome to our community accessibility portal in English.</p>
  <img src="/images/banner_01.png">
  <button><span aria-hidden="true">*</span></button>
  <a href="/about"></a>
  <form>
    <input type="text" name="full_name" placeholder="Full Name">
  </form>
</body>
</html>
""".strip()


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


def _start_static_server(directory: Path):
    handler = functools.partial(_QuietHandler, directory=str(directory))
    server = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def _mock_http_response(ok=True, status_code=200, json_data=None):
    resp = MagicMock()
    resp.ok = ok
    resp.status_code = status_code
    resp.reason = "OK"
    resp.json.return_value = json_data
    return resp


def _models_resp():
    return _mock_http_response(
        json_data={
            "models": [
                {
                    "name": "models/gemini-3.5-flash-lite",
                    "supportedGenerationMethods": ["generateContent"],
                }
            ]
        }
    )


class TestSaaSEndToEndAndStartup(unittest.TestCase):
    """Comprehensive workflow, live HTTP startup, and safety verification."""

    def setUp(self):
        flask_app.SCAN_STORE.clear()
        flask_app.GENERAL_CHAT_HISTORY.clear()

    def tearDown(self):
        flask_app.SCAN_STORE.clear()
        flask_app.GENERAL_CHAT_HISTORY.clear()

    def test_complete_saas_workflow_and_safety_guarantees(self):
        secret_sentinel = "AIzaSy_E2E_SECRET_NEVER_EXPOSE"

        with tempfile.TemporaryDirectory() as tmpdir:
            site_dir = Path(tmpdir) / "site"
            site_dir.mkdir()
            demo_file = site_dir / "demo.html"
            demo_file.write_text(DEMO_HTML, encoding="utf-8")
            hist_path = Path(tmpdir) / "reports" / "remediation_history.json"

            orig_load = flask_app.load_remediation_history
            orig_verify = flask_app.verify_remediation

            server, port = _start_static_server(site_dir)
            try:
                demo_url = f"http://127.0.0.1:{port}/demo.html"
                client = flask_app.app.test_client()

                # 1. Home page (minimal hero + 4 compact highlights only)
                r_home = client.get("/")
                self.assertEqual(r_home.status_code, 200)
                home_html = r_home.get_data(as_text=True)
                self.assertIn("Right Access Check AI", home_html)
                self.assertIn("Make Every Website More Accessible.", home_html)
                self.assertIn("Start Scanning", home_html)
                self.assertIn("View Dashboard", home_html)
                self.assertNotIn("How It Works", home_html)
                self.assertNotIn("Technology Overview", home_html)
                self.assertIn('href="/scan"', home_html)
                self.assertIn('href="/dashboard"', home_html)
                self.assertIn('href="/assistant"', home_html)
                self.assertIn('href="/remediation"', home_html)

                # 2. Scan Website page (GET /scan + POST /scan) + Analytics Dashboard (GET /dashboard)
                r_scan_get = client.get("/scan")
                self.assertEqual(r_scan_get.status_code, 200)
                self.assertIn("Scan Your Website", r_scan_get.get_data(as_text=True))

                r_scan = client.post("/scan", data={"website": demo_url})
                self.assertEqual(r_scan.status_code, 200)
                scan_html = r_scan.get_data(as_text=True)
                self.assertIn("Website analysis completed successfully!", scan_html)
                self.assertIn("Overall Audit Result", scan_html)
                self.assertIn("Priority Issues", scan_html)
                self.assertIn("Next Actions", scan_html)
                self.assertIn("1. Accessibility Analysis", scan_html)
                self.assertIn("2. Usability Analysis", scan_html)
                self.assertIn("3. Performance Analysis", scan_html)
                self.assertIn("4. Extracted Machine Learning Features", scan_html)
                self.assertIn("5. AI-Assisted Accessibility Suggestions &amp; Verification", scan_html)
                self.assertIn("synthetic", scan_html.lower())
                self.assertIn("is not WCAG certification", scan_html)
                self.assertNotIn("Accuracy", scan_html)

                scan_id = next(iter(flask_app.SCAN_STORE))
                original_html_snapshot = flask_app.SCAN_STORE[scan_id]["crawl_data"]["html"]

                r_dash = client.get(f"/dashboard?scan_id={scan_id}")
                self.assertEqual(r_dash.status_code, 200)
                dash_html = r_dash.get_data(as_text=True)
                # Dashboard must be a true Overview: NO URL scan form and NO repeated detailed analyzer tables
                self.assertNotIn('name="website"', dash_html)
                self.assertNotIn("Extracted ML Features", dash_html)
                self.assertNotIn("1. Accessibility Analysis", dash_html)
                self.assertIn("Total Scans", dash_html)
                self.assertIn("Accessibility Issues", dash_html)
                self.assertIn("Passed Checks", dash_html)
                self.assertIn("Failed Checks", dash_html)
                self.assertIn("Manual Reviews", dash_html)
                self.assertIn("Overall Accessibility Health", dash_html)
                self.assertIn("What needs attention?", dash_html)
                self.assertIn("Top Corrections Needed", dash_html)
                self.assertIn("Why it matters:", dash_html)
                self.assertIn("Fix in Remediation Center", dash_html)
                self.assertIn("Critical:", dash_html)
                self.assertIn("High:", dash_html)
                self.assertIn("Medium:", dash_html)
                self.assertIn("Issue Distribution", dash_html)
                self.assertIn("Scan Trends", dash_html)
                self.assertIn("This prediction is based on the existing Random Forest model and is not a WCAG certification.", dash_html)
                self.assertIn("issueDistributionChart", dash_html)
                self.assertIn("scanTrendsChart", dash_html)
                self.assertIn("Recent Scan Activity", dash_html)
                self.assertIn('href="/scan"', dash_html)

                # 3. AI Assistant page + mocked chat turn + follow-up
                r_asst = client.get(f"/assistant?scan_id={scan_id}")
                self.assertEqual(r_asst.status_code, 200)
                self.assertIn("AccessAI Assistant", r_asst.get_data(as_text=True))

                chat_replies = iter([
                    _mock_http_response(json_data={"candidates": [{"content": {"parts": [{"text": "1. Add a descriptive `<title>`.\n```html\n<title>Accessible Demo Portal</title>\n```"}]}}]}),
                    _mock_http_response(json_data={"candidates": [{"content": {"parts": [{"text": "Keyboard navigation also requires manual testing."}]}}]}),
                ])
                with patch("modules.ai_chatbot.get_gemini_api_key", return_value=secret_sentinel), \
                     patch("modules.ai_chatbot.requests.get", return_value=_models_resp()), \
                     patch("modules.ai_chatbot.requests.post", side_effect=lambda *a, **kw: next(chat_replies)):
                    c1 = client.post("/api/chat", json={"scan_id": scan_id, "message": "Why did my site fail?"})
                    c2 = client.post("/api/chat", json={"scan_id": scan_id, "message": "What needs manual testing?"})

                self.assertEqual(c1.status_code, 200)
                self.assertEqual(c2.status_code, 200)
                self.assertNotIn(secret_sentinel, c1.get_data(as_text=True))
                self.assertEqual(len(flask_app.SCAN_STORE[scan_id]["chat_history"]), 4)

                # 4. Remediation Center -> Suggestions -> Approval/Rejection -> Previews & History
                with patch("app.load_remediation_history", side_effect=lambda limit=10: orig_load(limit=limit, history_path=hist_path)), \
                     patch("app.verify_remediation", side_effect=lambda c, r, f: orig_verify(c, r, f, history_path=hist_path)):
                    r_rem = client.get(f"/remediation?scan_id={scan_id}")
                    self.assertEqual(r_rem.status_code, 200)
                    self.assertIn("Remediation Center", r_rem.get_data(as_text=True))
                    self.assertIn("Audit History", r_rem.get_data(as_text=True))

                    ai_items = [
                        {"check": "Page Title", "status": "SUGGESTION_READY", "fix_value": "Accessible Demo Portal", "explanation": "From H1", "human_prompt": ""},
                        {"check": "Page Language", "status": "SUGGESTION_READY", "fix_value": "en", "explanation": "English", "human_prompt": ""},
                        {"check": "Image 1 Alternative Text", "status": "NEEDS_HUMAN_INPUT", "fix_value": "", "explanation": "Opaque filename", "human_prompt": "Describe banner_01.png"},
                        {"check": "Button 1 Accessible Name", "status": "NEEDS_HUMAN_INPUT", "fix_value": "", "explanation": "Icon button", "human_prompt": "Button purpose?"},
                        {"check": "Link 1 Accessible Name", "status": "SUGGESTION_READY", "fix_value": "About Us", "explanation": "From href", "human_prompt": ""},
                        {"check": "Form 1 Input 1", "status": "SUGGESTION_READY", "fix_value": "Full Name", "explanation": "From placeholder", "human_prompt": ""},
                    ]
                    gen_resp = _mock_http_response(json_data={"candidates": [{"content": {"parts": [{"text": json.dumps(ai_items)}]}}]})

                    with patch("modules.ai_accessibility_fixer.get_gemini_api_key", return_value=secret_sentinel), \
                         patch("modules.ai_accessibility_fixer.requests.get", return_value=_models_resp()), \
                         patch("modules.ai_accessibility_fixer.requests.post", return_value=gen_resp):
                        r_sug = client.post("/generate-suggestions", data={"scan_id": scan_id})
                    sug_html = r_sug.get_data(as_text=True)
                    self.assertEqual(r_sug.status_code, 200)
                    self.assertNotIn(secret_sentinel, sug_html)
                    self.assertIn("Original HTML", sug_html)
                    self.assertIn("Proposed Corrected HTML", sug_html)

                    # Reject all (no approval checkboxes)
                    r_rej = client.post("/verify-fixes", data={"scan_id": scan_id})
                    self.assertIn("No fixes were approved", r_rej.get_data(as_text=True))
                    self.assertFalse(hist_path.exists())

                    # Approve subset with human input, decorative MANUAL_REVIEW, and leave Link 1 rejected
                    idx = {s["check"]: i for i, s in enumerate(flask_app.SCAN_STORE[scan_id]["ai_suggestions"])}
                    r_ver = client.post(
                        "/verify-fixes",
                        data={
                            "scan_id": scan_id,
                            f"approve_{idx['Page Title']}": "1",
                            f"fix_value_{idx['Page Title']}": "Accessible Demo Portal",
                            f"approve_{idx['Page Language']}": "1",
                            f"fix_value_{idx['Page Language']}": "en",
                            f"approve_{idx['Image 1 Alternative Text']}": "1",
                            f"mark_decorative_{idx['Image 1 Alternative Text']}": "1",
                            f"approve_{idx['Button 1 Accessible Name']}": "1",
                            f"fix_value_{idx['Button 1 Accessible Name']}": "Open Menu",
                            f"approve_{idx['Form 1 Input 1']}": "1",
                            f"fix_value_{idx['Form 1 Input 1']}": "Full Name",
                        },
                    )
                    ver_html = r_ver.get_data(as_text=True)
                    self.assertEqual(r_ver.status_code, 200)
                    self.assertNotIn(secret_sentinel, ver_html)
                    self.assertIn('sandbox=""', ver_html)
                    self.assertIn("srcdoc=", ver_html)
                    self.assertIn("RESOLVED", ver_html)
                    self.assertIn("MANUAL_REVIEW", ver_html)
                    self.assertIn("Link 1 Accessible Name", ver_html)

                    # Live file and original HTML in memory remain untouched
                    self.assertEqual(demo_file.read_text(encoding="utf-8"), DEMO_HTML)
                    self.assertEqual(flask_app.SCAN_STORE[scan_id]["crawl_data"]["html"], original_html_snapshot)
                    self.assertTrue(hist_path.exists())
            finally:
                server.shutdown()
                server.server_close()

    def test_error_handling_across_routes(self):
        client = flask_app.app.test_client()

        # Invalid URL on /scan
        r_bad_url = client.post("/scan", data={"website": "not-a-valid-url"})
        self.assertEqual(r_bad_url.status_code, 200)
        self.assertIn("URL must start with http:// or https://", r_bad_url.get_data(as_text=True))

        # Invalid JSON on /api/chat
        r_bad_json = client.post("/api/chat", data="not json", content_type="application/json")
        self.assertEqual(r_bad_json.status_code, 400)

        # Missing API key surfaces cleanly on both chat and remediation
        with tempfile.TemporaryDirectory() as tmpdir:
            site_dir = Path(tmpdir)
            (site_dir / "demo.html").write_text(DEMO_HTML, encoding="utf-8")
            server, port = _start_static_server(site_dir)
            try:
                client.post("/dashboard", data={"website": f"http://127.0.0.1:{port}/demo.html"})
                scan_id = next(iter(flask_app.SCAN_STORE))
                with patch("modules.ai_chatbot.get_gemini_api_key", return_value=None), \
                     patch("modules.ai_accessibility_fixer.get_gemini_api_key", return_value=None):
                    r_chat = client.post("/api/chat", json={"scan_id": scan_id, "message": "Help"})
                    r_sug = client.post("/generate-suggestions", data={"scan_id": scan_id})
                self.assertEqual(r_chat.status_code, 502)
                self.assertIn("GEMINI_API_KEY", r_chat.get_json()["error"])
                self.assertEqual(r_sug.status_code, 200)
                self.assertIn("GEMINI_API_KEY", r_sug.get_data(as_text=True))
            finally:
                server.shutdown()
                server.server_close()

    def test_live_flask_server_startup_and_demo_scan(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            site_dir = Path(tmpdir)
            (site_dir / "demo.html").write_text(DEMO_HTML, encoding="utf-8")
            static_server, static_port = _start_static_server(site_dir)

            flask_server = make_server("127.0.0.1", 0, flask_app.app)
            flask_port = flask_server.server_port
            flask_thread = threading.Thread(target=flask_server.serve_forever, daemon=True)
            flask_thread.start()

            try:
                base = f"http://127.0.0.1:{flask_port}"
                for route in ("/", "/scan", "/dashboard", "/assistant", "/remediation", "/static/css/style.css", "/static/js/app.js"):
                    resp = requests.get(f"{base}{route}", timeout=10)
                    self.assertEqual(resp.status_code, 200, f"Route failed: {route}")

                # Live HTTP demonstration scan via /scan
                scan_resp = requests.post(
                    f"{base}/scan",
                    data={"website": f"http://127.0.0.1:{static_port}/demo.html"},
                    timeout=30,
                )
                self.assertEqual(scan_resp.status_code, 200)
                self.assertIn("Website analysis completed successfully!", scan_resp.text)
                self.assertIn("ML Prediction:", scan_resp.text)

                dash_resp = requests.get(f"{base}/dashboard", timeout=10)
                self.assertEqual(dash_resp.status_code, 200)
                self.assertIn("Total Scans", dash_resp.text)
                self.assertNotIn('name="website"', dash_resp.text)
            finally:
                flask_server.shutdown()
                flask_server.server_close()
                static_server.shutdown()
                static_server.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
