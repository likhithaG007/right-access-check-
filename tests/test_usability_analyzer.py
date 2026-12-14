"""Unit and end-to-end tests for crawler landmark integration, Usability Analyzer, and reports."""

import functools
import http.server
import json
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import app as flask_app
from modules.crawler import extract_crawl_data_from_html
from modules.report_generator import generate_json_report, generate_pdf_report
from modules.usability_analyzer import analyze_usability


def _by_check(results):
    return {item["check"]: item for item in results}


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


def _serve_directory(directory):
    handler = functools.partial(_QuietHandler, directory=str(directory))
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    return srv, port


class TestUsabilityAnalyzerFixes(unittest.TestCase):
    def setUp(self):
        flask_app.SCAN_STORE.clear()
        flask_app.app.config["TESTING"] = True
        self.client = flask_app.app.test_client()

    def test_semantic_and_aria_landmarks_pass_nav_and_main(self):
        semantic_html = """<!DOCTYPE html>
<html lang="en">
<head><title>Semantic Site</title></head>
<body>
  <header><nav aria-label="Main"><a href="/home">Home</a></nav></header>
  <main><h1>Welcome</h1><p>Structured content.</p></main>
</body>
</html>"""
        crawl = extract_crawl_data_from_html(semantic_html, url="https://semantic.test/")
        self.assertTrue(crawl["navigation_found"])
        self.assertTrue(crawl["main_found"])

        results = _by_check(analyze_usability(crawl))
        self.assertEqual(results["Page Title"]["status"], "PASS")
        self.assertEqual(results["Navigation"]["status"], "PASS")
        self.assertEqual(results["Main Content"]["status"], "PASS")
        self.assertEqual(results["Page Headings"]["status"], "PASS")
        self.assertEqual(results["Link Text"]["status"], "PASS")
        self.assertEqual(results["Page Content"]["status"], "PASS")

        aria_html = """<!DOCTYPE html>
<html lang="en">
<head><title>ARIA Landmarks Site</title></head>
<body>
  <div role="banner"><div role="navigation"><a href="/about">About</a></div></div>
  <div role="main"><h1>ARIA Heading</h1><p>Body text.</p></div>
</body>
</html>"""
        aria_crawl = extract_crawl_data_from_html(aria_html, url="https://aria.test/")
        self.assertTrue(aria_crawl["navigation_found"])
        self.assertTrue(aria_crawl["main_found"])

        aria_results = _by_check(analyze_usability(aria_crawl))
        self.assertEqual(aria_results["Navigation"]["status"], "PASS")
        self.assertEqual(aria_results["Main Content"]["status"], "PASS")

    def test_missing_nav_and_missing_main_are_detected_independently(self):
        missing_nav_html = """<!DOCTYPE html>
<html lang="en"><head><title>No Nav</title></head>
<body><main><h1>Only Main</h1><p>Some copy.</p><a href="/docs">Docs</a></main></body></html>"""
        crawl_no_nav = extract_crawl_data_from_html(missing_nav_html)
        self.assertFalse(crawl_no_nav["navigation_found"])
        self.assertTrue(crawl_no_nav["main_found"])
        res_no_nav = _by_check(analyze_usability(crawl_no_nav))
        self.assertEqual(res_no_nav["Navigation"]["status"], "MANUAL_REVIEW")
        self.assertEqual(res_no_nav["Main Content"]["status"], "PASS")

        missing_main_html = """<!DOCTYPE html>
<html lang="en"><head><title>No Main</title></head>
<body><nav><a href="/home">Home</a></nav><h1>No Main</h1><p>Some copy.</p></body></html>"""
        crawl_no_main = extract_crawl_data_from_html(missing_main_html)
        self.assertTrue(crawl_no_main["navigation_found"])
        self.assertFalse(crawl_no_main["main_found"])
        res_no_main = _by_check(analyze_usability(crawl_no_main))
        self.assertEqual(res_no_main["Navigation"]["status"], "PASS")
        self.assertEqual(res_no_main["Main Content"]["status"], "MANUAL_REVIEW")

    def test_empty_links_and_unnamed_links_and_missing_html_not_evaluated(self):
        no_links_html = """<!DOCTYPE html>
<html lang="en"><head><title>Standalone Notice</title></head>
<body><nav aria-label="Empty"></nav><main><h1>Notice</h1><p>Standalone notice with zero links.</p></main></body></html>"""
        crawl_no_links = extract_crawl_data_from_html(no_links_html)
        res_no_links = _by_check(analyze_usability(crawl_no_links))
        self.assertEqual(res_no_links["Link Text"]["status"], "NOT_EVALUATED")
        self.assertIn("empty link collection", res_no_links["Link Text"]["message"].lower())

        summary = flask_app.count_status(list(res_no_links.values()))
        self.assertEqual(summary, {"pass": 5, "fail": 0, "manual": 0, "not_evaluated": 1, "total": 6})

        unnamed_links_html = """<!DOCTYPE html>
<html lang="en"><head><title>Bad Links</title></head>
<body><main><h1>Test</h1><a href="/next"></a></main></body></html>"""
        res_unnamed = _by_check(analyze_usability(extract_crawl_data_from_html(unnamed_links_html)))
        self.assertEqual(res_unnamed["Link Text"]["status"], "FAIL")

        # Partial dict without html/navigation_found/main_found must mark landmarks NOT_EVALUATED
        res_partial = _by_check(analyze_usability({"title": "Only Title", "page_text": "Copy", "headings": [], "links": []}))
        self.assertEqual(res_partial["Navigation"]["status"], "NOT_EVALUATED")
        self.assertEqual(res_partial["Main Content"]["status"], "NOT_EVALUATED")

    def test_supplied_html_landmarks_summary_and_reports(self):
        supplied_html = """<!DOCTYPE html>
<html lang="en">
<head><title>Supplied Landmark Portal</title></head>
<body>
  <header><nav aria-label="Global"><a href="/home">Home</a><a href="/help">Help</a></nav></header>
  <main><h1>Portal Main</h1><p>Clean structured document.</p></main>
</body>
</html>"""
        resp = self.client.post(
            "/scan",
            data={
                "scan_mode": "supplied_html",
                "source_label": "Semantic Export",
                "supplied_html": supplied_html,
            },
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn("6 of 6 checks passed", body)
        self.assertIn("6 passed · 0 failed · 0 manual review · 0 not evaluated", body)

        scan_id, state = next(iter(flask_app.SCAN_STORE.items()))
        self.assertEqual(
            state["prediction_result"]["usability_summary"],
            {"pass": 6, "fail": 0, "manual": 0, "not_evaluated": 0, "total": 6},
        )

        # JSON & PDF reports reflect corrected usability breakdown including not_evaluated count
        report_json = json.loads(generate_json_report(state).decode("utf-8"))
        self.assertEqual(
            report_json["usability"]["summary"],
            {"passed": 6, "failed": 0, "manual_review": 0, "not_evaluated": 0, "total_checks": 6},
        )
        pdf_bytes = generate_pdf_report(state)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))

    def test_live_website_scan_reflects_actual_landmarks_without_forcing_six_of_six(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            (tmp_path / "full.html").write_text(
                "<!DOCTYPE html><html lang='en'><head><title>Full Site</title></head>"
                "<body><nav><a href='/a'>Link A</a></nav><main><h1>Heading</h1><p>Content</p></main></body></html>",
                encoding="utf-8",
            )
            (tmp_path / "minimal.html").write_text(
                "<!DOCTYPE html><html lang='en'><head><title>Minimal Site</title></head>"
                "<body><p>Standalone paragraph without landmarks, headings, or links.</p></body></html>",
                encoding="utf-8",
            )
            srv, port = _serve_directory(tmp_path)
            try:
                r_full = self.client.post("/scan", data={"website": f"http://127.0.0.1:{port}/full.html"})
                self.assertEqual(r_full.status_code, 200)
                full_html = r_full.get_data(as_text=True)
                self.assertIn("6 of 6 checks passed", full_html)

                r_min = self.client.post("/scan", data={"website": f"http://127.0.0.1:{port}/minimal.html"})
                self.assertEqual(r_min.status_code, 200)
                min_html = r_min.get_data(as_text=True)
                # Minimal page passes Page Title + Page Content (2), fails Page Headings (1),
                # has Navigation + Main Content MANUAL_REVIEW (2), and Link Text NOT_EVALUATED (1)
                self.assertIn("2 of 6 checks passed", min_html)
                self.assertIn("2 passed · 1 failed · 2 manual review · 1 not evaluated", min_html)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
