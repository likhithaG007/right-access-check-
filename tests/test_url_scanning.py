"""Reliable URL scanning, HTTP verification, SSRF guard, and scan isolation tests."""

import functools
import http.server
import io
import os
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import app as flask_app
from modules.url_validator import validate_url, verify_target_url


class _CustomStatusHandler(http.server.BaseHTTPRequestHandler):
    """Serve controlled 200, 301 redirect, 403, 404, 429, and 500 endpoints locally."""

    redirect_target_url = None

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        if self.path == "/test09.html":
            body = (
                "<!DOCTYPE html><html lang='en'><head><title>Test 09 Page</title></head>"
                "<body><h2>Test 09 Heading</h2><img src='x.jpg'><button>+</button></body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/page-two.html":
            body = (
                "<!DOCTYPE html><html lang='en'><head><title>Second Distinct Page</title></head>"
                "<body><main><h1>Second Page</h1><p>Unique page two body.</p></main></body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/redirect-good":
            self.send_response(301)
            self.send_header("Location", "/test09.html")
            self.end_headers()
        elif self.path == "/redirect-ssrf":
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
            self.end_headers()
        elif self.path == "/js-redirect-ssrf":
            body = (
                "<!DOCTYPE html><html><head>"
                "<meta http-equiv='refresh' content='0;url=http://169.254.169.254/latest/meta-data/'>"
                "</head><body>Redirecting...</body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/cloudflare-block":
            body = (
                "<!DOCTYPE html><html><head><title>Just a moment...</title></head>"
                "<body><div class='cf-turnstile'>Checking your browser</div></body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/unauthorized":
            body = b"<html><body>Authentication required</body></html>"
            self.send_response(401)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/unavailable":
            body = b"<html><body>Temporarily unavailable</body></html>"
            self.send_response(503)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/forbidden":
            body = b"<html><head><title>403 Forbidden</title></head><body>Access Denied</body></html>"
            self.send_response(403)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/too-many":
            body = b"<html><body>Rate limit exceeded</body></html>"
            self.send_response(429)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/server-err":
            body = b"<html><body>Internal Server Error</body></html>"
            self.send_response(500)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)
        else:
            body = b"<html><head><title>404 Not Found</title></head><body>Not Found</body></html>"
            self.send_response(404)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)


def _start_status_server():
    server = socketserver.TCPServer(("127.0.0.1", 0), _CustomStatusHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


class TestReliableURLScanningAndSecurity(unittest.TestCase):
    """Tests for SSRF protection, URL verification, redirects, errors, and scan isolation."""

    def setUp(self):
        flask_app.SCAN_STORE.clear()
        flask_app.GENERAL_CHAT_HISTORY.clear()

    def tearDown(self):
        flask_app.SCAN_STORE.clear()
        flask_app.GENERAL_CHAT_HISTORY.clear()

    def test_ssrf_blocks_private_loopback_metadata_and_unsafe_redirects(self):
        # In public mode (allow_local=False), loopback/private/metadata must ALL fail
        for blocked_url in (
            "http://127.0.0.1:8002/test09.html",
            "http://localhost:5000/",
            "http://10.0.0.1/admin",
            "http://172.16.0.5/internal",
            "http://192.168.1.1/router",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::1]:8000/",
            "ftp://example.com/file",
            "javascript:alert(1)",
            "http://user:pass@example.com/",
        ):
            res = verify_target_url(blocked_url, allow_local=False)
            self.assertFalse(res["ok"], f"Expected SSRF/validation block for {blocked_url}")

        # Even in local development (allow_local=True), cloud metadata MUST remain blocked
        meta_res = verify_target_url("http://169.254.169.254/latest/meta-data/", allow_local=True)
        self.assertFalse(meta_res["ok"])

        # Cloud env vars force local allowance off automatically
        with patch.dict(os.environ, {"RENDER": "true", "ALLOW_LOCAL_TARGETS": "true"}):
            from modules.config import is_local_scan_allowed
            self.assertFalse(is_local_scan_allowed())

        # Redirect to metadata IP must be blocked before following
        srv, port = _start_status_server()
        try:
            redir_ssrf = verify_target_url(f"http://127.0.0.1:{port}/redirect-ssrf", allow_local=True)
            self.assertFalse(redir_ssrf["ok"])
            self.assertIn("Blocked", redir_ssrf["error"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_error_handling_malformed_dns_403_404_429_500_never_saved_as_scans(self):
        client = flask_app.app.test_client()
        srv, port = _start_status_server()
        try:
            preflight_cases = [
                ("not-a-valid-url", "URL must start with http:// or https://"),
                ("https://nonexistent.invalid.example.tld/page", "DNS resolution failed"),
                (f"http://127.0.0.1:{port}/unauthorized", "HTTP 401 Unauthorized"),
                (f"http://127.0.0.1:{port}/missing.html", "HTTP 404 Not Found"),
                (f"http://127.0.0.1:{port}/too-many", "HTTP 429 Too Many Requests"),
                (f"http://127.0.0.1:{port}/unavailable", "HTTP 503 Temporarily Unavailable"),
                (f"http://127.0.0.1:{port}/server-err", "HTTP 500 Server Error"),
            ]
            for bad_url, expected_fragment in preflight_cases:
                with patch("app.crawl_website") as mock_crawl:
                    resp = client.post("/scan", data={"website": bad_url})
                mock_crawl.assert_not_called()
                self.assertEqual(resp.status_code, 200)
                html = resp.get_data(as_text=True)
                self.assertIn(expected_fragment, html)
                self.assertNotIn("DNS resolution failed", html if "DNS" not in expected_fragment else "NO_OP")
                self.assertNotIn("Website analysis completed successfully!", html)
                self.assertEqual(len(flask_app.SCAN_STORE), 0)

            # Requests 403 triggers exactly ONE Playwright check; if browser also gets 403, stop cleanly
            resp_403 = client.post("/scan", data={"website": f"http://127.0.0.1:{port}/forbidden"})
            self.assertEqual(resp_403.status_code, 200)
            html_403 = resp_403.get_data(as_text=True)
            self.assertIn("HTTP 403 Forbidden", html_403)
            self.assertNotIn("DNS resolution failed", html_403)
            self.assertEqual(len(flask_app.SCAN_STORE), 0)

            # CAPTCHA / Cloudflare challenge interstitial is never bypassed or stored
            resp_cf = client.post("/scan", data={"website": f"http://127.0.0.1:{port}/cloudflare-block"})
            self.assertEqual(resp_cf.status_code, 200)
            html_cf = resp_cf.get_data(as_text=True)
            self.assertIn("Cloudflare", html_cf)
            self.assertEqual(len(flask_app.SCAN_STORE), 0)

            # Playwright route_validator blocks metadata redirect during browser navigation
            resp_js_ssrf = client.post("/scan", data={"website": f"http://127.0.0.1:{port}/js-redirect-ssrf"})
            self.assertEqual(resp_js_ssrf.status_code, 200)
            html_js = resp_js_ssrf.get_data(as_text=True)
            self.assertIn("Blocked", html_js)
            self.assertEqual(len(flask_app.SCAN_STORE), 0)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_redirect_and_two_distinct_consecutive_urls_isolated(self):
        client = flask_app.app.test_client()
        srv, port = _start_status_server()
        try:
            url_redirected = f"http://127.0.0.1:{port}/redirect-good"
            expected_final = f"http://127.0.0.1:{port}/test09.html"
            url_second = f"http://127.0.0.1:{port}/page-two.html"

            r1 = client.post("/scan", data={"website": url_redirected})
            self.assertEqual(r1.status_code, 200)
            html1 = r1.get_data(as_text=True)
            self.assertIn("Website analysis completed successfully!", html1)
            self.assertIn(url_redirected, html1)
            self.assertIn(expected_final, html1)
            self.assertIn("Test 09 Page", html1)

            r2 = client.post("/scan", data={"website": url_second})
            self.assertEqual(r2.status_code, 200)
            html2 = r2.get_data(as_text=True)
            self.assertIn("Website analysis completed successfully!", html2)
            self.assertIn(url_second, html2)
            self.assertNotIn(expected_final, html2.split("Overall Audit Result")[1].split("Priority Issues")[0])

            scan_ids = list(flask_app.SCAN_STORE.keys())
            self.assertEqual(len(scan_ids), 2)
            self.assertNotEqual(scan_ids[0], scan_ids[1])

            s1 = flask_app.SCAN_STORE[scan_ids[0]]
            s2 = flask_app.SCAN_STORE[scan_ids[1]]
            self.assertEqual(s1["submitted_url"], url_redirected)
            self.assertEqual(s1["final_url"], expected_final)
            self.assertEqual(s1["crawl_data"]["title"], "Test 09 Page")
            self.assertEqual(s2["submitted_url"], url_second)
            self.assertEqual(s2["final_url"], url_second)
            self.assertEqual(s2["crawl_data"]["title"], "Second Distinct Page")

            # Check scan ID isolation on Dashboard and Remediation routes
            dash1 = client.get(f"/dashboard?scan_id={scan_ids[0]}").get_data(as_text=True)
            dash2 = client.get(f"/dashboard?scan_id={scan_ids[1]}").get_data(as_text=True)
            self.assertIn(expected_final, dash1)
            self.assertIn(url_second, dash2)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_public_live_urls_and_local_test09_scan(self):
        # Verify real public URL A (https://example.com), real public URL C (https://www.iana.org/help/example-domains),
        # and local test_sites/test09.html served on 127.0.0.1:8002
        client = flask_app.app.test_client()

        for public_url in ("https://example.com", "https://www.iana.org/help/example-domains"):
            resp = client.post("/scan", data={"website": public_url})
            self.assertEqual(resp.status_code, 200)
            html = resp.get_data(as_text=True)
            self.assertIn("Website analysis completed successfully!", html, f"Failed on {public_url}")

        handler = functools.partial(
            http.server.SimpleHTTPRequestHandler,
            directory=str(PROJECT_ROOT / "test_sites"),
        )
        # Try explicit port 8002 as specified in case B; fall back to ephemeral port only if 8002 is busy
        try:
            srv8002 = socketserver.TCPServer(("127.0.0.1", 8002), handler)
            bound_port = 8002
        except OSError:
            srv8002 = socketserver.TCPServer(("127.0.0.1", 0), handler)
            bound_port = srv8002.server_address[1]

        thread = threading.Thread(target=srv8002.serve_forever, daemon=True)
        thread.start()
        try:
            local_url = f"http://127.0.0.1:{bound_port}/test09.html"
            resp_local = client.post("/scan", data={"website": local_url})
            self.assertEqual(resp_local.status_code, 200)
            local_html = resp_local.get_data(as_text=True)
            self.assertIn("Website analysis completed successfully!", local_html)
            self.assertIn("Community Health Portal - Accessibility Test 09", local_html)
        finally:
            srv8002.shutdown()
            srv8002.server_close()

    def test_supplied_html_mode_distinct_from_live_scans(self):
        client = flask_app.app.test_client()
        srv, port = _start_status_server()
        try:
            # 1. A blocked 403 URL stops cleanly, never enters SCAN_STORE, and opens Supplied HTML fallback
            blocked_url = f"http://127.0.0.1:{port}/forbidden"
            r_blocked = client.post("/scan", data={"website": blocked_url})
            self.assertEqual(r_blocked.status_code, 200)
            blocked_html = r_blocked.get_data(as_text=True)
            self.assertIn("HTTP 403 Forbidden", blocked_html)
            self.assertEqual(len(flask_app.SCAN_STORE), 0)

            # 2. Empty supplied HTML is rejected clearly
            r_empty = client.post("/scan", data={"scan_mode": "supplied_html", "supplied_html": ""})
            self.assertEqual(r_empty.status_code, 200)
            self.assertIn("Please paste HTML markup", r_empty.get_data(as_text=True))
            self.assertEqual(len(flask_app.SCAN_STORE), 0)

            # 3. Valid pasted HTML is analyzed offline, distinctly labelled, and never mixed with blocked_url
            sample_html = (
                "<!DOCTYPE html><html lang='en'><head><title>Authorized Export</title></head>"
                "<body><main><h1>Authorized Portal</h1><img src='hero.png'><button></button></main></body></html>"
            )
            r_pasted = client.post(
                "/scan",
                data={
                    "scan_mode": "supplied_html",
                    "source_label": "Authorized Portal Export",
                    "supplied_html": sample_html,
                },
            )
            self.assertEqual(r_pasted.status_code, 200)
            pasted_page = r_pasted.get_data(as_text=True)
            self.assertIn("Supplied HTML Scan", pasted_page)
            self.assertIn("Supplied HTML: Authorized Portal Export", pasted_page)
            self.assertIn("User-Supplied HTML / Authorized Export", pasted_page)
            self.assertNotIn(blocked_url, pasted_page)

            # 4. File upload (.html) also works cleanly as a separate scan ID
            upload_bytes = (
                "<!DOCTYPE html><html lang='en'><head><title>Uploaded Snapshot</title></head>"
                "<body><main><h1>Clean Snapshot</h1><p>Accessible snapshot.</p></main></body></html>"
            ).encode("utf-8")
            r_upload = client.post(
                "/scan",
                data={
                    "scan_mode": "supplied_html",
                    "html_file": (io.BytesIO(upload_bytes), "snapshot.html"),
                },
                content_type="multipart/form-data",
            )
            self.assertEqual(r_upload.status_code, 200)
            upload_page = r_upload.get_data(as_text=True)
            self.assertIn("Supplied HTML: snapshot.html", upload_page)
            self.assertEqual(len(flask_app.SCAN_STORE), 2)
            for state in flask_app.SCAN_STORE.values():
                self.assertEqual(state["scan_source"], "supplied_html")
                self.assertIsNone(state["http_status_code"])
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
