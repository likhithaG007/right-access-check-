"""Unit and integration tests for AccessAI Assistant chatbot (Stage 3)."""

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

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import app as flask_app
from modules.accessibility_analyzer import analyze_accessibility
from modules.ai_chatbot import (
    MAX_USER_MESSAGE_LENGTH,
    ask_access_ai,
    build_scan_html_context,
)
from modules.crawler import extract_crawl_data_from_html
from modules.performance_analyzer import analyze_performance
from modules.usability_analyzer import analyze_usability


SAMPLE_HTML_A = """
<html>
<head></head>
<body>
  <h1>Alpha Clinic</h1>
  <img src="/assets/clinic_logo.png">
  <button><span aria-hidden="true">+</span></button>
</body>
</html>
""".strip()

SAMPLE_HTML_B = """
<html lang="en">
<head><title>Beta Shop</title></head>
<body>
  <h1>Beta Shop</h1>
  <a href="/sale"></a>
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


def _models_list_response(*names):
    return _mock_http_response(
        json_data={
            "models": [
                {"name": name, "supportedGenerationMethods": ["generateContent"]}
                for name in names
            ]
        }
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


class TestAccessAIChatbotUnit(unittest.TestCase):
    """Unit tests for modules/ai_chatbot.py with mocked Gemini API calls."""

    def setUp(self):
        self.crawl_data = extract_crawl_data_from_html(
            SAMPLE_HTML_A,
            url="https://alpha.test",
            base_data={"load_time": 0.4, "status_code": 200},
        )
        self.acc = analyze_accessibility(self.crawl_data)
        self.usa = analyze_usability({**self.crawl_data, "title": self.crawl_data.get("title") or ""})
        self.perf = analyze_performance(self.crawl_data)
        self.html_ctx = build_scan_html_context(self.crawl_data, self.acc)

    def test_context_aware_answer_with_code_example(self):
        captured_payload = {}

        def fake_post(url, headers=None, json=None, timeout=None):
            captured_payload["headers"] = headers
            captured_payload["body"] = json
            return _mock_http_response(
                json_data={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": (
                                            "1. Add a descriptive `aria-label` to `Button 1 Accessible Name`.\n"
                                            "```html\n<button aria-label=\"Add item\">+</button>\n```\n"
                                            "Manual keyboard testing is also required."
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                }
            )

        with patch("modules.ai_chatbot.get_gemini_api_key", return_value="secret-key"), \
             patch("modules.ai_chatbot.requests.get", return_value=_models_list_response("models/gemini-3.5-flash-lite")), \
             patch("modules.ai_chatbot.requests.post", side_effect=fake_post):
            res = ask_access_ai(
                scan_id="scan-123",
                accessibility_findings=self.acc,
                usability_findings=self.usa,
                performance_findings=self.perf,
                html_context=self.html_ctx,
                user_question="How do I fix Button 1?",
                conversation_history=[],
            )

        self.assertTrue(res["ok"])
        self.assertIn("```html", res["reply"])
        sys_text = captured_payload["body"]["system_instruction"]["parts"][0]["text"]
        self.assertIn("scan-123", sys_text)
        self.assertIn("Button 1 Accessible Name", sys_text)
        self.assertIn("clinic_logo.png", sys_text)
        self.assertIn("UNTRUSTED_SCAN_CONTEXT_DATA", sys_text)

    def test_follow_up_conversation_history_forwarded(self):
        captured_contents = []

        def fake_post(url, headers=None, json=None, timeout=None):
            captured_contents.append(json["contents"])
            return _mock_http_response(
                json_data={
                    "candidates": [{"content": {"parts": [{"text": "Follow-up CSS answer."}]}}]
                }
            )

        history = [
            {"role": "user", "content": "Why did Button 1 fail?"},
            {"role": "assistant", "content": "Because it lacks an accessible name."},
        ]

        with patch("modules.ai_chatbot.get_gemini_api_key", return_value="secret-key"), \
             patch("modules.ai_chatbot.requests.get", return_value=_models_list_response("models/gemini-3.5-flash-lite")), \
             patch("modules.ai_chatbot.requests.post", side_effect=fake_post):
            res = ask_access_ai(
                scan_id="scan-123",
                accessibility_findings=self.acc,
                usability_findings=self.usa,
                performance_findings=self.perf,
                html_context=self.html_ctx,
                user_question="Can you show CSS focus styling for that button too?",
                conversation_history=history,
            )

        self.assertTrue(res["ok"])
        sent = captured_contents[0]
        self.assertEqual(len(sent), 3)
        self.assertEqual(sent[0]["role"], "user")
        self.assertEqual(sent[1]["role"], "model")
        self.assertEqual(sent[2]["role"], "user")
        self.assertIn("CSS focus styling", sent[2]["parts"][0]["text"])

    def test_missing_api_key_timeout_http_and_invalid_responses(self):
        # Missing API key
        with patch("modules.ai_chatbot.get_gemini_api_key", return_value=None):
            r_missing = ask_access_ai("s", self.acc, self.usa, self.perf, self.html_ctx, "Hello")
        self.assertFalse(r_missing["ok"])
        self.assertIn("GEMINI_API_KEY", r_missing["error"])

        # Timeout
        with patch("modules.ai_chatbot.get_gemini_api_key", return_value="k"), \
             patch("modules.ai_chatbot.requests.get", return_value=_models_list_response("models/gemini-3.5-flash-lite")), \
             patch("modules.ai_chatbot.requests.post", side_effect=requests.Timeout("timeout")):
            r_to = ask_access_ai("s", self.acc, self.usa, self.perf, self.html_ctx, "Hello")
        self.assertFalse(r_to["ok"])
        self.assertIn("Timeout", r_to["error"])

        # HTTP 429 rate limit
        rate_err = _mock_http_response(
            ok=False, status_code=429,
            json_data={"error": {"status": "RESOURCE_EXHAUSTED", "message": "Rate limit"}},
        )
        with patch("modules.ai_chatbot.get_gemini_api_key", return_value="k"), \
             patch("modules.ai_chatbot.requests.get", return_value=_models_list_response("models/gemini-3.5-flash-lite")), \
             patch("modules.ai_chatbot.requests.post", return_value=rate_err):
            r_429 = ask_access_ai("s", self.acc, self.usa, self.perf, self.html_ctx, "Hello")
        self.assertFalse(r_429["ok"])
        self.assertIn("429", r_429["error"])

        # Invalid JSON and empty candidate
        for bad in (
            _mock_http_response(json_data=None),
            _mock_http_response(json_data={"candidates": [], "promptFeedback": {"blockReason": "SAFETY"}}),
        ):
            with patch("modules.ai_chatbot.get_gemini_api_key", return_value="k"), \
                 patch("modules.ai_chatbot.requests.get", return_value=_models_list_response("models/gemini-3.5-flash-lite")), \
                 patch("modules.ai_chatbot.requests.post", return_value=bad):
                r_bad = ask_access_ai("s", self.acc, self.usa, self.perf, self.html_ctx, "Hello")
            self.assertFalse(r_bad["ok"])
            self.assertIn("Invalid response", r_bad["error"])

        # Empty and oversized messages
        r_empty = ask_access_ai("s", self.acc, self.usa, self.perf, self.html_ctx, "   ")
        self.assertFalse(r_empty["ok"])
        r_long = ask_access_ai("s", self.acc, self.usa, self.perf, self.html_ctx, "x" * (MAX_USER_MESSAGE_LENGTH + 1))
        self.assertFalse(r_long["ok"])


class TestAccessAIFlaskRoutes(unittest.TestCase):
    """Flask route tests for /assistant and /api/chat including conversation isolation."""

    def setUp(self):
        flask_app.SCAN_STORE.clear()
        flask_app.GENERAL_CHAT_HISTORY.clear()

    def tearDown(self):
        flask_app.SCAN_STORE.clear()
        flask_app.GENERAL_CHAT_HISTORY.clear()

    def test_assistant_and_api_chat_end_to_end_with_isolation(self):
        secret_sentinel = "AIzaSy_DO_NOT_EXPOSE_CHAT_KEY"

        with tempfile.TemporaryDirectory() as tmpdir:
            site_dir = Path(tmpdir)
            (site_dir / "alpha.html").write_text(SAMPLE_HTML_A, encoding="utf-8")
            (site_dir / "beta.html").write_text(SAMPLE_HTML_B, encoding="utf-8")

            server, port = _start_temp_server(site_dir)
            try:
                client = flask_app.app.test_client()

                # General mode works smoothly even before any scan exists
                resp_empty = client.get("/assistant")
                self.assertEqual(resp_empty.status_code, 200)
                empty_html = resp_empty.get_data(as_text=True)
                self.assertIn("General Accessibility Mode (No scan active)", empty_html)
                self.assertIn("General Accessibility Chat", empty_html)

                general_reply = _mock_http_response(
                    json_data={
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {
                                            "text": (
                                                "**Problem:** Image alt text is missing.\n"
                                                "**Why it matters:** Screen readers cannot describe images.\n"
                                                "**Steps:**\n1. Inspect image.\n2. Add alt text.\n"
                                                "**Before:**\n```html\n<img src=\"a.png\">\n```\n"
                                                "**After:**\n```html\n<img src=\"a.png\" alt=\"Campus\">\n```\n"
                                                "**Code explanation:** Adds meaningful alt attribute.\n"
                                                "**Expected result:** Screen readers announce the image."
                                            )
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                )
                with patch("modules.ai_chatbot.get_gemini_api_key", return_value=secret_sentinel), \
                     patch("modules.ai_chatbot.requests.get", return_value=_models_list_response("models/gemini-3.5-flash-lite")), \
                     patch("modules.ai_chatbot.requests.post", return_value=general_reply):
                    r_gen = client.post("/api/chat", json={"scan_id": "general", "message": "How do I fix missing alt text?"})
                self.assertEqual(r_gen.status_code, 200)
                self.assertTrue(r_gen.get_json()["ok"])
                self.assertEqual(len(flask_app.GENERAL_CHAT_HISTORY), 2)

                # Scan two distinct websites
                client.post("/dashboard", data={"website": f"http://127.0.0.1:{port}/alpha.html"})
                client.post("/dashboard", data={"website": f"http://127.0.0.1:{port}/beta.html"})

                scan_ids = list(flask_app.SCAN_STORE.keys())
                self.assertEqual(len(scan_ids), 2)
                scan_a, scan_b = scan_ids[0], scan_ids[1]

                # Expired scan_id checks
                resp_exp_page = client.get("/assistant?scan_id=expired-id")
                self.assertEqual(resp_exp_page.status_code, 200)
                self.assertIn("not found or expired", resp_exp_page.get_data(as_text=True))

                resp_exp_api = client.post(
                    "/api/chat",
                    json={"scan_id": "expired-id", "message": "Hello"},
                )
                self.assertEqual(resp_exp_api.status_code, 404)
                self.assertFalse(resp_exp_api.get_json()["ok"])

                # Page loads for scan A
                resp_a = client.get(f"/assistant?scan_id={scan_a}")
                self.assertEqual(resp_a.status_code, 200)
                html_a = resp_a.get_data(as_text=True)
                self.assertIn("AccessAI Assistant", html_a)
                self.assertIn("alpha.html", html_a)
                self.assertIn("beta.html", html_a)
                self.assertIn("Clear Conversation", html_a)

                # Chat on scan A (turn 1 + follow-up turn 2)
                replies = iter([
                    _mock_http_response(json_data={"candidates": [{"content": {"parts": [{"text": "Alpha fix step 1.\n```html\n<title>Alpha</title>\n```"}]}}]}),
                    _mock_http_response(json_data={"candidates": [{"content": {"parts": [{"text": "Follow-up for Alpha."}]}}]}),
                    _mock_http_response(json_data={"candidates": [{"content": {"parts": [{"text": "Beta link fix."}]}}]}),
                ])

                with patch("modules.ai_chatbot.get_gemini_api_key", return_value=secret_sentinel), \
                     patch("modules.ai_chatbot.requests.get", return_value=_models_list_response("models/gemini-3.5-flash-lite")), \
                     patch("modules.ai_chatbot.requests.post", side_effect=lambda *a, **kw: next(replies)):
                    r1 = client.post("/api/chat", json={"scan_id": scan_a, "message": "Explain Alpha issues"})
                    r2 = client.post("/api/chat", json={"scan_id": scan_a, "message": "And follow up?"})
                    r3 = client.post("/api/chat", json={"scan_id": scan_b, "message": "Explain Beta link"})

                self.assertEqual(r1.status_code, 200)
                self.assertEqual(r2.status_code, 200)
                self.assertEqual(r3.status_code, 200)
                self.assertNotIn(secret_sentinel, r1.get_data(as_text=True))

                # Verify conversation isolation between scan A (4 messages) and scan B (2 messages)
                self.assertEqual(len(flask_app.SCAN_STORE[scan_a]["chat_history"]), 4)
                self.assertEqual(len(flask_app.SCAN_STORE[scan_b]["chat_history"]), 2)
                self.assertEqual(flask_app.SCAN_STORE[scan_a]["chat_history"][1]["content"], "Alpha fix step 1.\n```html\n<title>Alpha</title>\n```")
                self.assertEqual(flask_app.SCAN_STORE[scan_b]["chat_history"][1]["content"], "Beta link fix.")

                # Clear conversation on scan A does not affect scan B
                r_clear = client.post("/api/chat", json={"scan_id": scan_a, "action": "clear"})
                self.assertEqual(r_clear.status_code, 200)
                self.assertEqual(flask_app.SCAN_STORE[scan_a]["chat_history"], [])
                self.assertEqual(len(flask_app.SCAN_STORE[scan_b]["chat_history"]), 2)

                # API error surfaces cleanly with 502 and no key leak
                err_resp = _mock_http_response(
                    ok=False, status_code=429,
                    json_data={"error": {"status": "RESOURCE_EXHAUSTED", "message": "Quota hit"}},
                )
                with patch("modules.ai_chatbot.get_gemini_api_key", return_value=secret_sentinel), \
                     patch("modules.ai_chatbot.requests.get", return_value=_models_list_response("models/gemini-3.5-flash-lite")), \
                     patch("modules.ai_chatbot.requests.post", return_value=err_resp):
                    r_err = client.post("/api/chat", json={"scan_id": scan_b, "message": "More help"})
                self.assertEqual(r_err.status_code, 502)
                err_json = r_err.get_json()
                self.assertFalse(err_json["ok"])
                self.assertIn("429", err_json["error"])
                self.assertNotIn(secret_sentinel, r_err.get_data(as_text=True))
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
