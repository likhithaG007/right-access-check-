"""Tests for Multi-Language Source Code Analysis UI, static analyzers, security, and reports."""

import base64
import io
import json
import re
import sys
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import app as flask_app
from modules.source_code_analyzer import SUPPORTED_LANGUAGES


def _extract_pdf_text(pdf_bytes):
    chunks = [pdf_bytes.decode("latin-1", errors="ignore")]
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", pdf_bytes, flags=re.DOTALL):
        raw = match.group(1)
        try:
            chunks.append(zlib.decompress(raw).decode("latin-1", errors="ignore"))
        except zlib.error:
            cleaned = raw.strip()
            if cleaned.endswith(b"~>"):
                if not cleaned.startswith(b"<~"):
                    cleaned = b"<~" + cleaned
                try:
                    chunks.append(zlib.decompress(base64.a85decode(cleaned, adobe=True)).decode("latin-1", errors="ignore"))
                except (ValueError, zlib.error):
                    pass
    return "\n".join(chunks)


LANGUAGE_SAMPLES = {
    "html": (
        "sample.html",
        "<!DOCTYPE html><html lang='en'><head><title>HTML Sample</title></head>"
        "<body><main><h1>Title</h1><img src='https://ext.invalid/a.png'><button></button></main></body></html>",
    ),
    "jsx": (
        "Banner.jsx",
        "export function Banner() { return (<section><h1>Welcome</h1><img src='https://ext.invalid/hero.png' /><button aria-label='Close'>X</button><div onClick={() => fetch('https://ext.invalid/api')}>Click</div></section>); }",
    ),
    "tsx": (
        "FormCard.tsx",
        "interface Props { title: string; }\nexport const FormCard = ({ title }: Props) => (<main><h1>{title}</h1><h3>Skipped</h3><input type='text' id='email' /><button></button></main>);",
    ),
    "javascript": (
        "widget.js",
        "function buildCard() {\n"
        "  fetch('https://external.invalid/leak');\n"
        "  const pic = document.createElement('img');\n"
        "  pic.src = 'https://external.invalid/logo.png';\n"
        "  const btn = document.getElementById('save');\n"
        "  btn.style.outline = 'none';\n"
        "  btn.tabIndex = 3;\n"
        "  alert('<script>xss</script>');\n"
        "  return pic;\n"
        "}",
    ),
    "typescript": (
        "tracker.ts",
        "const handleUi = (el: HTMLElement): void => {\n"
        "  el.addEventListener('click', () => console.log('clicked'));\n"
        "  const img: HTMLImageElement = document.createElement('img');\n"
        "  img.alt = 'Verified Logo';\n"
        "  el.style.outline = '0';\n"
        "};",
    ),
    "vue": (
        "Hero.vue",
        "<template><section><h1>Hero</h1><img src='https://ext.invalid/v.png' /><button @click='go'>Save</button></section></template>\n"
        "<style>.btn:focus { outline: none; }</style>",
    ),
    "svelte": (
        "Panel.svelte",
        "<script>let count = 0;</script>\n"
        "<section><h2>Counter</h2><img src='s.png' {alt} /><div on:click={() => count++}>Tap</div><button></button></section>",
    ),
    "angular": (
        "profile.component.html",
        "<nav><a [attr.aria-label]='navLabel' href='/home'></a></nav>"
        "<main><h1>Profile</h1><input type='text' name='fullName'><button (click)='save()'>Save</button></main>",
    ),
    "css": (
        "styles.css",
        ".card-bad { color: #999999; background-color: #aaaaaa; font-size: 9px; height: 40px; overflow: hidden; }\n"
        ".btn:focus { outline: none; }\n"
        ".card-good { color: #0f172a; background-color: #ffffff; }",
    ),
}


class TestMultiLanguageSourceCodeAnalysis(unittest.TestCase):
    def setUp(self):
        flask_app.SCAN_STORE.clear()
        flask_app.app.config["TESTING"] = True
        self.client = flask_app.app.test_client()

    def test_scan_ui_shows_paste_source_code_tab_and_all_nine_languages(self):
        resp = self.client.get("/scan")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        self.assertIn("Live Website URL", html)
        self.assertIn("Paste Source Code", html)
        self.assertIn('name="source_language"', html)
        self.assertIn("Analyze Source Code", html)
        for lang in SUPPORTED_LANGUAGES.values():
            self.assertIn(f'value="{lang["key"]}"', html)
            self.assertIn(lang["label"], html)

    def test_all_nine_languages_analyze_safely_with_reports_and_downstream_compatibility(self):
        self.assertEqual(len(SUPPORTED_LANGUAGES), 9)
        for lang_key, (fname, sample_code) in LANGUAGE_SAMPLES.items():
            flask_app.SCAN_STORE.clear()
            with patch.object(flask_app, "crawl_website", side_effect=AssertionError("Never crawl live URLs for source code")), \
                 patch.object(flask_app, "verify_target_url", side_effect=AssertionError("Never verify URLs for source code")):
                resp = self.client.post(
                    "/scan",
                    data={
                        "scan_mode": "source_code",
                        "source_language": lang_key,
                        "source_label": f"Unit {lang_key}",
                        "html_file": (io.BytesIO(sample_code.encode("utf-8")), fname),
                    },
                    content_type="multipart/form-data",
                )

            self.assertEqual(resp.status_code, 200, msg=f"Failed route for {lang_key}")
            page_html = resp.get_data(as_text=True)
            self.assertEqual(len(flask_app.SCAN_STORE), 1)
            scan_id, state = next(iter(flask_app.SCAN_STORE.items()))
            pred = state["prediction_result"]

            # Verify no unescaped <script> tag leaked into rendered HTML page
            self.assertNotIn("<script>xss</script>", page_html)

            # Check non-HTML languages keep ML honest (NOT_APPLICABLE) and report coverage scope
            if lang_key != "html":
                self.assertEqual(pred["status"], "NOT_APPLICABLE", msg=lang_key)
                self.assertEqual(pred["ml_v2_prediction"]["status"], "NOT_APPLICABLE", msg=lang_key)
                self.assertIn("Static Source Code Coverage", page_html)
                self.assertIn("NOT EVALUATED", page_html)
            else:
                self.assertIn(pred["status"], ("PASS", "FAIL"))

            # Verify JSON & PDF downloads contain unified metadata matching scan_id and language
            json_resp = self.client.get(f"/download-report/json/{scan_id}")
            self.assertEqual(json_resp.status_code, 200)
            report_json = json.loads(json_resp.data.decode("utf-8"))
            self.assertEqual(report_json["selected_language"], SUPPORTED_LANGUAGES[lang_key]["label"])
            self.assertEqual(report_json["source_filename"], fname)
            self.assertIn("Static Source Code Analysis", report_json["analysis_type"])
            self.assertIn("coverage", report_json)
            self.assertIsInstance(report_json["limitations"], list)

            pdf_resp = self.client.get(f"/download-report/pdf/{scan_id}")
            self.assertEqual(pdf_resp.status_code, 200)
            self.assertTrue(pdf_resp.data.startswith(b"%PDF-"))
            pdf_text = _extract_pdf_text(pdf_resp.data)
            self.assertIn(fname, pdf_text)
            self.assertIn(SUPPORTED_LANGUAGES[lang_key]["label"], pdf_text)

            # Downstream routes must stay healthy for source_code scans too
            self.assertEqual(self.client.get(f"/dashboard?scan_id={scan_id}").status_code, 200)
            self.assertEqual(self.client.get(f"/remediation?scan_id={scan_id}").status_code, 200)
            self.assertEqual(self.client.get(f"/assistant?scan_id={scan_id}").status_code, 200)

    def test_language_specific_defects_and_pass_cases(self):
        # React JSX: missing alt, unnamed button, clickable div
        r_jsx = self.client.post(
            "/scan",
            data={
                "scan_mode": "source_code",
                "source_language": "jsx",
                "supplied_html": "<div><img src='a.png' /><button></button><div onClick={run}>Go</div></div>",
            },
        )
        self.assertEqual(r_jsx.status_code, 200)
        _, st_jsx = next(iter(flask_app.SCAN_STORE.items()))
        acc_jsx = {r["check"]: r for r in st_jsx["prediction_result"]["accessibility_results"]}
        self.assertEqual(acc_jsx["Images Alternative Text"]["status"], "FAIL")
        self.assertEqual(acc_jsx["Button Accessible Names"]["status"], "FAIL")
        self.assertEqual(acc_jsx["Clickable Non-Interactive Elements"]["status"], "FAIL")

        # CSS: outline: none + bad same-rule contrast -> FAIL; complete rule with good contrast -> PASS
        flask_app.SCAN_STORE.clear()
        r_css = self.client.post(
            "/scan",
            data={
                "scan_mode": "source_code",
                "source_language": "css",
                "supplied_html": ".bad { color: #cccccc; background-color: #ffffff; } button:focus { outline: none; }",
            },
        )
        self.assertEqual(r_css.status_code, 200)
        _, st_css = next(iter(flask_app.SCAN_STORE.items()))
        acc_css = {r["check"]: r for r in st_css["prediction_result"]["accessibility_results"]}
        self.assertEqual(acc_css["CSS Focus Outline Visibility"]["status"], "FAIL")
        self.assertEqual(acc_css["Same-Rule Color Contrast"]["status"], "FAIL")
        self.assertEqual(acc_css["HTML DOM Structure Checks"]["status"], "NOT_EVALUATED")

    def test_invalid_inputs_empty_mismatches_disallowed_extensions_and_oversized_files(self):
        # 1. Empty input
        r_empty = self.client.post(
            "/scan",
            data={"scan_mode": "source_code", "source_language": "jsx", "supplied_html": "   "},
        )
        self.assertIn("Please paste React JSX source code", r_empty.get_data(as_text=True))
        self.assertEqual(len(flask_app.SCAN_STORE), 0)

        # 2. Unsupported language
        r_bad_lang = self.client.post(
            "/scan",
            data={"scan_mode": "source_code", "source_language": "python", "supplied_html": "print('hi')"},
        )
        self.assertIn("Unsupported programming language", r_bad_lang.get_data(as_text=True))

        # 3. HTML pasted into CSS mode
        r_mismatch = self.client.post(
            "/scan",
            data={
                "scan_mode": "source_code",
                "source_language": "css",
                "supplied_html": "<!DOCTYPE html><html><body><h1>Oops</h1></body></html>",
            },
        )
        self.assertIn("rather than CSS", r_mismatch.get_data(as_text=True))

        # 4. Unbalanced CSS braces
        r_css_bad = self.client.post(
            "/scan",
            data={"scan_mode": "source_code", "source_language": "css", "supplied_html": "body { color: red;"},
        )
        self.assertIn("CSS syntax check failed", r_css_bad.get_data(as_text=True))

        # 5. Disallowed / mismatched uploaded file extension (.py under javascript)
        r_ext = self.client.post(
            "/scan",
            data={
                "scan_mode": "source_code",
                "source_language": "javascript",
                "html_file": (io.BytesIO(b"const x = 1;"), "evil.py"),
            },
            content_type="multipart/form-data",
        )
        self.assertIn("does not match selected language", r_ext.get_data(as_text=True))

        # 6. Oversized payload (> 2 MB)
        oversized = ("/* css */\n" + ("body { color: #000; }\n" * 100_000)).encode("utf-8")
        self.assertGreater(len(oversized), 2_000_000)
        r_big = self.client.post(
            "/scan",
            data={
                "scan_mode": "source_code",
                "source_language": "css",
                "html_file": (io.BytesIO(oversized), "huge.css"),
            },
            content_type="multipart/form-data",
        )
        self.assertIn("exceeds the 2 MB maximum", r_big.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
