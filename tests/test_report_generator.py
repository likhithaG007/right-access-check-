"""Comprehensive tests for JSON and PDF audit report generation and Flask downloads."""

import base64
import json
import re
import sys
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import app as flask_app
from modules.report_generator import (
    create_safe_report_filename,
    generate_json_report,
    generate_pdf_report,
    prepare_report_data,
    validate_scan_id,
)


def _extract_pdf_text_streams(pdf_bytes):
    """Decompress FlateDecode and ASCII85Decode PDF streams for verifying rendered text."""

    chunks = [pdf_bytes.decode("latin-1", errors="ignore")]
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", pdf_bytes, flags=re.DOTALL):
        raw = match.group(1)
        decoded_chunk = None
        try:
            decoded_chunk = zlib.decompress(raw).decode("latin-1", errors="ignore")
        except zlib.error:
            cleaned = raw.strip()
            if cleaned.endswith(b"~>"):
                if not cleaned.startswith(b"<~"):
                    cleaned = b"<~" + cleaned
                try:
                    decoded_bytes = base64.a85decode(cleaned, adobe=True)
                    decoded_chunk = zlib.decompress(decoded_bytes).decode("latin-1", errors="ignore")
                except (ValueError, zlib.error):
                    decoded_chunk = None
        chunks.append(decoded_chunk if decoded_chunk is not None else raw.decode("latin-1", errors="ignore"))
    return "\n".join(chunks)


class TestReportGeneratorAndDownloads(unittest.TestCase):
    """Verify JSON/PDF generation, edge cases, security guards, and Flask download routes."""

    def setUp(self):
        flask_app.SCAN_STORE.clear()
        flask_app.GENERAL_CHAT_HISTORY.clear()

    def tearDown(self):
        flask_app.SCAN_STORE.clear()
        flask_app.GENERAL_CHAT_HISTORY.clear()

    def test_safe_filename_and_scan_id_validation(self):
        self.assertTrue(validate_scan_id("806e7b81-c361-4fda-bd03-0bd5cbbd413b"))
        for bad_id in ("", "../etc/passwd", "..\\win", "abc/def", "bad id!", "x" * 70):
            self.assertFalse(validate_scan_id(bad_id), f"Expected rejection for {bad_id!r}")

        fname_pdf = create_safe_report_filename(
            "https://portal.example.edu/path?q=1&bad=../../",
            "806e7b81-c361-4fda-bd03-0bd5cbbd413b",
            "pdf",
            timestamp="2026-12-14T11:30:00Z",
        )
        self.assertTrue(fname_pdf.startswith("right_access_check_portal_example_edu_806e7b81_20261214_113000"))
        self.assertTrue(fname_pdf.endswith(".pdf"))
        self.assertNotIn("..", fname_pdf)
        self.assertNotIn("/", fname_pdf)
        self.assertNotIn("\\", fname_pdf)

    def test_pdf_and_json_contain_required_sections_unicode_and_long_lists(self):
        long_checks = [
            {
                "check": f"Image {i} Alternative Text",
                "status": "FAIL" if i % 2 == 0 else "PASS",
                "severity": "High" if i % 2 == 0 else "None",
                "wcag_id": "1.1.1",
                "wcag_name": "Non-text Content",
                "message": f"Image #{i} missing alt attribute — Español café & <script>alert(1)</script> © 📚",
                "affected_element": f'<img src="img_{i}.png?a=1&b=2">',
                "recommended_correction": "Add descriptive alt text.",
            }
            for i in range(1, 65)
        ]

        sample_state = {
            "scan_id": "11111111-2222-3333-4444-555555555555",
            "scan_source": "live_url",
            "scan_method": "Playwright Chromium Browser",
            "submitted_url": "https://unicode-café.example.org/portal",
            "final_url": "https://unicode-café.example.org/portal",
            "website_url": "https://unicode-café.example.org/portal",
            "http_status_code": 200,
            "timestamp": "2026-12-14T11:30:00+00:00",
            "crawl_data": {"load_time": 1.24, "status_code": 200},
            "ai_suggestions": [
                {
                    "check": "Image 2 Alternative Text",
                    "wcag_id": "1.1.1",
                    "target": "img",
                    "suggestion_status": "NEEDS_HUMAN_INPUT",
                    "explanation": "Human author must describe the image accurately.",
                    "original_html": '<img src="img_2.png">',
                    "proposed_html": '<img src="img_2.png" alt="Campus view">',
                }
            ],
            "verification_result": {
                "summary": {"resolved": 0, "manual_review": 1},
                "item_results": [
                    {"check": "Image 2 Alternative Text", "verification_status": "MANUAL_REVIEW"}
                ],
            },
            "prediction_result": {
                "scan_id": "11111111-2222-3333-4444-555555555555",
                "website_url": "https://unicode-café.example.org/portal",
                "status": "FAIL",
                "pass_probability": 12.5,
                "fail_probability": 87.5,
                "http_status_code": 200,
                "accessibility_summary": {"pass": 32, "fail": 32, "manual": 0},
                "usability_summary": {"pass": 5, "fail": 1, "manual": 0},
                "performance_summary": {"pass": 2, "fail": 0, "manual": 0},
                "accessibility_results": long_checks,
                "usability_results": [
                    {"check": "Page Title", "status": "PASS", "severity": "None", "message": "Has title."}
                ],
                "performance_results": [
                    {"check": "Page Loading Time", "status": "PASS", "severity": "None", "message": "Loaded in 1.24s."}
                ],
                "wcag_evaluation": {
                    "standard": "W3C WCAG 2.2",
                    "summary": {"principles": {"Perceivable": {"total": 20, "pass": 2, "fail": 1, "manual_checked": 5, "not_evaluated": 12}}},
                    "criteria_results": [
                        {"wcag_id": "1.1.1", "name": "Non-text Content", "principle": "Perceivable", "guideline": "1.1", "level": "A", "status": "FAIL", "tested_automatically": True, "evidence": "Missing alt"},
                        {"wcag_id": "2.4.2", "name": "Page Titled", "principle": "Operable", "guideline": "2.4", "level": "A", "status": "PASS", "tested_automatically": True, "evidence": "Present"},
                        {"wcag_id": "2.4.7", "name": "Focus Visible", "principle": "Operable", "guideline": "2.4", "level": "AA", "status": "MANUAL_REVIEW", "tested_automatically": True, "evidence": "Check focus"},
                        {"wcag_id": "1.2.1", "name": "Audio-only", "principle": "Perceivable", "guideline": "1.2", "level": "A", "status": "MANUAL_REVIEW", "tested_automatically": False, "evidence": "Manual only"},
                    ],
                },
                "ml_v2_prediction": {
                    "available": True,
                    "status": "FAIL",
                    "pass_probability": 22.1,
                    "fail_probability": 77.9,
                    "model_version": "diversified_v1",
                    "model_status": "Experimental",
                    "explanation": "Detected missing alt text ratios.",
                },
            },
        }

        # JSON report validation
        json_bytes = generate_json_report(sample_state)
        parsed = json.loads(json_bytes.decode("utf-8"))
        self.assertEqual(parsed["project"], "Right Access Check AI")
        self.assertEqual(parsed["scan_id"], "11111111-2222-3333-4444-555555555555")
        self.assertEqual(parsed["overall_score"], 50.0)
        self.assertEqual(parsed["summary"]["failed_checks"], 32)
        self.assertEqual(len(parsed["wcag_evaluation"]["failed"]), 1)
        self.assertEqual(len(parsed["wcag_evaluation"]["passed"]), 1)
        self.assertEqual(len(parsed["wcag_evaluation"]["manual_review"]), 1)
        self.assertEqual(len(parsed["wcag_evaluation"]["not_evaluated"]), 1)
        self.assertEqual(parsed["machine_learning"]["v1_prediction"]["fail_probability"], 87.5)
        self.assertEqual(parsed["machine_learning"]["v2_prediction"]["model_version"], "diversified_v1")
        self.assertIn("café", parsed["accessibility"]["checks"][0]["message"])

        # PDF report validation (valid PDF, multi-page with 64 issues, sections & title present)
        pdf_bytes = generate_pdf_report(sample_state)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        self.assertGreater(len(pdf_bytes), 4000)
        pdf_text = _extract_pdf_text_streams(pdf_bytes)
        for expected in (
            "RIGHT ACCESS CHECK AI",
            "1. Report Information",
            "2. Overall Audit Summary",
            "3. Accessibility Analysis",
            "4. Usability Analysis",
            "5. Performance Analysis",
            "6. WCAG 2.2 Evaluation",
            "7. Priority Issues",
            "8. AI-Assisted Recommendations",
            "9. Machine Learning Predictions",
            "10. Limitations and Disclaimer",
            "diversified_v1",
        ):
            self.assertIn(expected, pdf_text, f"PDF missing expected section/text: {expected}")

    def test_missing_optional_fields_handled_honestly(self):
        minimal_state = {
            "scan_id": "aaaa1111-bbbb-2222-cccc-333333333333",
            "scan_source": "supplied_html",
            "website_url": "Supplied HTML: export.html",
            "crawl_data": {},
            "prediction_result": {
                "scan_id": "aaaa1111-bbbb-2222-cccc-333333333333",
                "website_url": "Supplied HTML: export.html",
                "status": "PASS",
                "pass_probability": 90.0,
                "fail_probability": 10.0,
                "accessibility_results": [],
                "usability_results": [],
                "performance_results": [],
                "accessibility_summary": {"pass": 0, "fail": 0, "manual": 0},
                "usability_summary": {"pass": 0, "fail": 0, "manual": 0},
                "performance_summary": {"pass": 0, "fail": 0, "manual": 0},
                "ml_v2_prediction": None,
            },
        }
        data = prepare_report_data(minimal_state)
        self.assertIsNone(data["overall_score"])
        self.assertIsNone(data["performance"]["page_load_time_seconds"])
        self.assertEqual(data["ai_recommendations"], [])
        self.assertIsNone(data["machine_learning"]["v2_prediction"])
        pdf_bytes = generate_pdf_report(minimal_state)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        self.assertIn("Not available", _extract_pdf_text_streams(pdf_bytes))

    def test_flask_download_routes_scan_isolation_headers_and_error_handling(self):
        client = flask_app.app.test_client()

        html_one = "<!DOCTYPE html><html lang='en'><head><title>First Scan</title></head><body><main><h1>First</h1><img src='a.png'></main></body></html>"
        html_two = "<!DOCTYPE html><html lang='en'><head><title>Second Scan</title></head><body><main><h1>Second</h1><p>Clean page.</p></main></body></html>"

        r1 = client.post("/scan", data={"scan_mode": "supplied_html", "source_label": "First Export", "supplied_html": html_one})
        r2 = client.post("/scan", data={"scan_mode": "supplied_html", "source_label": "Second Export", "supplied_html": html_two})
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)

        scan_ids = list(flask_app.SCAN_STORE.keys())
        self.assertEqual(len(scan_ids), 2)
        sid1, sid2 = scan_ids[0], scan_ids[1]

        # Download buttons must point to current scan ID
        self.assertIn(f"/download-report/pdf/{sid2}", r2.get_data(as_text=True))
        self.assertIn(f"/download-report/json/{sid2}", r2.get_data(as_text=True))

        # Downloading sid1 JSON returns sid1 (never mixed with sid2)
        j1 = client.get(f"/download-report/json/{sid1}")
        self.assertEqual(j1.status_code, 200)
        self.assertEqual(j1.headers["Content-Type"], "application/json; charset=utf-8")
        self.assertIn("attachment; filename=", j1.headers["Content-Disposition"])
        self.assertIn(".json", j1.headers["Content-Disposition"])
        self.assertEqual(j1.headers.get("X-Content-Type-Options"), "nosniff")
        parsed_j1 = json.loads(j1.get_data(as_text=True))
        self.assertEqual(parsed_j1["scan_id"], sid1)
        self.assertIn("First Export", parsed_j1["website_url"])

        # Downloading sid2 PDF returns valid PDF attachment
        p2 = client.get(f"/download-report/pdf/{sid2}")
        self.assertEqual(p2.status_code, 200)
        self.assertEqual(p2.headers["Content-Type"], "application/pdf")
        self.assertIn("attachment; filename=", p2.headers["Content-Disposition"])
        self.assertIn(".pdf", p2.headers["Content-Disposition"])
        self.assertTrue(p2.get_data().startswith(b"%PDF-"))

        # Invalid & non-existent scan IDs
        self.assertEqual(client.get("/download-report/pdf/..bad..").status_code, 400)
        self.assertEqual(client.get("/download-report/json/00000000-0000-0000-0000-000000000000").status_code, 404)

        # Report generation failure returns safe 500 without leaking traceback/paths
        with patch("app.generate_pdf_report", side_effect=RuntimeError("C:\\secret\\path\\crash")):
            r_err = client.get(f"/download-report/pdf/{sid1}")
        self.assertEqual(r_err.status_code, 500)
        err_text = r_err.get_data(as_text=True)
        self.assertIn("Unable to generate the requested audit report", err_text)
        self.assertNotIn("C:\\secret\\path", err_text)


if __name__ == "__main__":
    unittest.main()
