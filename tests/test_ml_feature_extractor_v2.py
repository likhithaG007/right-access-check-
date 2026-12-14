"""Unit and regression tests for Phase A V2 ML feature extraction."""

import csv
import sys
import unittest
from pathlib import Path

import joblib

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from modules.crawler import extract_crawl_data_from_html
from modules.ml_feature_extractor import extract_features, prepare_feature_dataframe
from modules.ml_feature_extractor_v2 import (
    FEATURE_DEFINITIONS_V2,
    extract_accessibility_feature_vector_v2,
    extract_features_v2,
    get_feature_documentation_v2,
)


class TestMLFeatureExtractorV2(unittest.TestCase):
    """Tests for normalized ratios, WCAG DOM signals, availability tracking, and backward safety."""

    def test_synthetic_html_pages_pass_and_fail(self):
        labels_path = PROJECT_ROOT / "dataset" / "synthetic_labels.csv"
        pages_dir = PROJECT_ROOT / "dataset" / "synthetic_pages"
        with open(labels_path, "r", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))

        pass_row = next(r for r in rows if r["expected_status"] == "PASS")
        fail_alt_row = next(r for r in rows if r["primary_issue"] == "missing_image_alt")
        fail_btn_row = next(r for r in rows if r["primary_issue"] == "unnamed_button")

        pass_html = (pages_dir / pass_row["file_name"]).read_text(encoding="utf-8")
        fail_alt_html = (pages_dir / fail_alt_row["file_name"]).read_text(encoding="utf-8")
        fail_btn_html = (pages_dir / fail_btn_row["file_name"]).read_text(encoding="utf-8")

        pass_v2 = extract_features_v2(extract_crawl_data_from_html(pass_html))
        self.assertEqual(pass_v2["accessibility_ratios"]["missing_alt_ratio"], 0.0)
        self.assertEqual(pass_v2["accessibility_ratios"]["unnamed_button_ratio"], 0.0)
        self.assertEqual(pass_v2["wcag_dom_signals"]["has_main_landmark"], 1)
        self.assertEqual(pass_v2["wcag_dom_signals"]["has_title"], 1)
        self.assertEqual(pass_v2["wcag_dom_signals"]["has_language"], 1)

        alt_v2 = extract_features_v2(extract_crawl_data_from_html(fail_alt_html))
        self.assertEqual(alt_v2["accessibility_ratios"]["missing_alt_ratio"], 1.0)

        btn_v2 = extract_features_v2(extract_crawl_data_from_html(fail_btn_html))
        self.assertEqual(btn_v2["accessibility_ratios"]["unnamed_button_ratio"], 1.0)

    def test_local_test09_html_and_runtime_contrast(self):
        test09_path = PROJECT_ROOT / "test_sites" / "test09.html"
        html = test09_path.read_text(encoding="utf-8")
        crawl_data = extract_crawl_data_from_html(
            html,
            url="http://127.0.0.1:8002/test09.html",
            base_data={
                "load_time": 0.42,
                "status_code": 200,
                "heading_warnings": [{"tag": "div", "text": "Fake Heading"}],
                "color_data": [
                    {
                        "tag": "p",
                        "text": "Low contrast note",
                        "color": "rgb(153, 153, 153)",
                        "background_color": "rgb(255, 255, 255)",
                        "font_size": "16px",
                        "font_weight": "400",
                    },
                    {
                        "tag": "h2",
                        "text": "Accessible heading",
                        "color": "rgb(17, 24, 39)",
                        "background_color": "rgb(255, 255, 255)",
                        "font_size": "24px",
                        "font_weight": "700",
                    },
                ],
            },
        )
        res = extract_features_v2(crawl_data)
        ratios = res["accessibility_ratios"]
        dom = res["wcag_dom_signals"]
        dq = res["data_quality"]

        self.assertGreater(ratios["missing_alt_ratio"], 0.0)
        self.assertLessEqual(ratios["missing_alt_ratio"], 1.0)
        self.assertGreater(ratios["unnamed_button_ratio"], 0.0)
        self.assertGreater(ratios["unlabeled_field_ratio"], 0.0)
        self.assertEqual(ratios["low_contrast_ratio"], 0.5)
        self.assertLess(ratios["min_contrast_ratio"], 4.5)
        self.assertEqual(dq["contrast_checked_count"], 2)
        self.assertEqual(dq["availability"]["contrast_measurement_available"], 1)
        self.assertEqual(dq["missing_measurements"]["missing_contrast_measurements"], 0)
        self.assertEqual(dom["fake_heading_warning_count"], 1)
        self.assertEqual(res["performance_features"]["load_time"], 0.42)

        # Ensure load_time is excluded from the accessibility feature vector
        acc_vec = extract_accessibility_feature_vector_v2(crawl_data)
        self.assertNotIn("load_time", acc_vec)
        self.assertNotIn("http_status_code", acc_vec)

    def test_supplied_html_and_missing_contrast_distinguished_from_zero_violations(self):
        supplied_html = (
            "<!DOCTYPE html><html lang='en'><head><title>Export</title></head>"
            "<body><main><h1>Clean</h1><img src='a.png' alt='Desc'></main></body></html>"
        )
        crawl_data = extract_crawl_data_from_html(
            supplied_html,
            url="Supplied HTML: export.html",
            base_data={"load_time": 0.0, "status_code": None},
        )
        res = extract_features_v2(crawl_data)
        self.assertEqual(res["accessibility_ratios"]["missing_alt_ratio"], 0.0)
        self.assertIsNone(res["accessibility_ratios"]["low_contrast_ratio"])
        self.assertIsNone(res["accessibility_ratios"]["min_contrast_ratio"])
        self.assertEqual(res["data_quality"]["contrast_checked_count"], 0)
        self.assertEqual(res["data_quality"]["availability"]["contrast_measurement_available"], 0)
        self.assertEqual(res["data_quality"]["missing_measurements"]["missing_contrast_measurements"], 1)
        self.assertIsNone(res["wcag_dom_signals"]["fake_heading_warning_count"])

    def test_empty_and_incomplete_crawl_data(self):
        for payload in (None, {}, {"url": "https://example.test"}):
            res = extract_features_v2(payload)
            self.assertEqual(res["data_quality"]["availability"]["dom_measurement_available"], 0)
            self.assertEqual(res["data_quality"]["missing_measurements"]["missing_dom"], 1)
            self.assertEqual(res["data_quality"]["missing_measurements"]["missing_html"], 1)
            self.assertIsNone(res["accessibility_ratios"]["missing_alt_ratio"])
            self.assertIsNone(res["accessibility_ratios"]["low_contrast_ratio"])
            self.assertIsNone(res["wcag_dom_signals"]["has_main_landmark"])
            self.assertIsNone(res["performance_features"]["load_time"])

        # Partial structured lists without raw HTML string
        partial = {
            "images": [{"has_alt": True}, {"has_alt": False}],
            "buttons": [],
            "links": [{"has_name": False}],
            "title": "Partial Page",
        }
        res_partial = extract_features_v2(partial)
        self.assertEqual(res_partial["data_quality"]["availability"]["dom_measurement_available"], 1)
        self.assertEqual(res_partial["data_quality"]["availability"]["full_dom_signals_available"], 0)
        self.assertEqual(res_partial["accessibility_ratios"]["missing_alt_ratio"], 0.5)
        self.assertEqual(res_partial["accessibility_ratios"]["unnamed_button_ratio"], 0.0)
        self.assertEqual(res_partial["accessibility_ratios"]["unnamed_link_ratio"], 1.0)
        self.assertEqual(res_partial["wcag_dom_signals"]["has_title"], 1)
        self.assertIsNone(res_partial["wcag_dom_signals"]["has_main_landmark"])

    def test_zero_images_buttons_links_and_forms_safe_division(self):
        minimal_html = "<!DOCTYPE html><html lang='en'><head><title>Minimal</title></head><body><main><h1>Hello</h1><p>Text only.</p></main></body></html>"
        res = extract_features_v2(extract_crawl_data_from_html(minimal_html))
        ratios = res["accessibility_ratios"]
        avail = res["data_quality"]["availability"]

        for key in ("missing_alt_ratio", "unnamed_button_ratio", "unnamed_link_ratio", "unlabeled_field_ratio"):
            self.assertEqual(ratios[key], 0.0)
            self.assertGreaterEqual(ratios[key], 0.0)
            self.assertLessEqual(ratios[key], 1.0)
        self.assertEqual(avail["has_images"], 0)
        self.assertEqual(avail["has_buttons"], 0)
        self.assertEqual(avail["has_links"], 0)
        self.assertEqual(avail["has_interactive_fields"], 0)

    def test_all_rich_wcag_dom_signals_and_determinism(self):
        rich_html = """<!DOCTYPE html>
        <html lang="en">
        <head>
            <title>Rich Test</title>
            <meta name="viewport" content="width=device-width, initial-scale=1, user-scalable=no">
            <style>a:focus { outline: none; } button:focus { outline: 0; }</style>
        </head>
        <body>
            <a href="#main-content">Skip to main</a>
            <nav><a href="/home">Home</a></nav>
            <main id="main-content">
                <h1>Main Title</h1>
                <h3>Skipped Heading</h3>
                <h2></h2>
                <table border="1"><tr><td>Cell 1</td></tr></table>
                <form>
                    <input type="email" name="email" id="email">
                    <button aria-label="Go">Submit</button>
                    <a href="/small" style="width:16px;height:16px;">Tiny</a>
                </form>
                <iframe src="https://example.org/embed"></iframe>
                <video src="demo.mp4"></video>
                <div tabindex="3" onclick="doSomething()">Fake control</div>
            </main>
            <footer><p>Footer</p></footer>
        </body>
        </html>"""
        crawl = extract_crawl_data_from_html(rich_html)
        first = extract_features_v2(crawl)
        second = extract_features_v2(crawl)
        self.assertEqual(first, second)

        dom = first["wcag_dom_signals"]
        self.assertEqual(dom["has_main_landmark"], 1)
        self.assertEqual(dom["has_skip_link"], 1)
        self.assertEqual(dom["has_nav_landmark"], 1)
        self.assertGreaterEqual(dom["region_landmark_count"], 3)
        self.assertEqual(dom["heading_skip_count"], 1)
        self.assertEqual(dom["empty_heading_count"], 1)
        self.assertEqual(dom["tables_missing_th_count"], 1)
        self.assertEqual(dom["viewport_zoom_locked"], 1)
        self.assertEqual(dom["personal_inputs_missing_autocomplete"], 1)
        self.assertEqual(dom["label_in_name_mismatch_count"], 1)
        self.assertEqual(dom["iframes_missing_title_count"], 1)
        self.assertEqual(dom["videos_missing_captions_count"], 1)
        self.assertEqual(dom["positive_tabindex_count"], 1)
        self.assertEqual(dom["clickable_non_interactive_count"], 1)
        self.assertGreaterEqual(dom["focus_outline_hidden_count"], 2)
        self.assertEqual(dom["small_target_count"], 1)
        self.assertIn("do not establish runtime", first["caveats"])

        docs = get_feature_documentation_v2()
        for key in FEATURE_DEFINITIONS_V2:
            self.assertIn(key, docs)
            self.assertIn("wcag_criteria", docs[key])

    def test_existing_16_feature_ml_pipeline_preserved(self):
        html = (PROJECT_ROOT / "test_sites" / "test09.html").read_text(encoding="utf-8")
        crawl = extract_crawl_data_from_html(html, base_data={"load_time": 0.25})
        v1_features = extract_features(crawl)
        self.assertEqual(len(v1_features), 16)

        for model_name, col_name in (
            ("random_forest_synthetic_model.pkl", "synthetic_feature_columns.pkl"),
            ("random_forest_model.pkl", "feature_columns.pkl"),
        ):
            cols = joblib.load(PROJECT_ROOT / "models" / col_name)
            model = joblib.load(PROJECT_ROOT / "models" / model_name)
            self.assertEqual(len(cols), 16)
            df = prepare_feature_dataframe(v1_features, cols)
            pred = model.predict(df)[0]
            self.assertIn(int(pred), (0, 1))


if __name__ == "__main__":
    unittest.main()
