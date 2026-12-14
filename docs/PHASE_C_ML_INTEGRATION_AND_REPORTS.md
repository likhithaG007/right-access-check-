# Right Access Check AI — Phase C: ML V2 Integration & Downloadable Audit Reports

## 1. Architecture Flow

```text
User Submits URL or Supplied HTML (POST /scan)
  │
  ├── 1. URL / Input Safety Validation (SSRF, DNS, HTTP 401/403/404/429/5xx, CAPTCHA stop)
  ├── 2. Playwright Chromium Crawl OR extract_crawl_data_from_html()
  ├── 3. Rule-Based Analyzers (Primary Authority)
  │      ├── Accessibility Analyzer + WCAG 2.2 Level A & AA Evaluator (55 criteria)
  │      ├── Usability Analyzer
  │      └── Performance Analyzer
  ├── 4. Existing V1 ML Baseline (16 features -> models/random_forest_synthetic_model.pkl)
  ├── 5. Shadow / Experimental ML V2 (modules/ml_v2_integration.py)
  │      └── extract_features_v2() -> schema & 31-feature check -> models/ml_v2/diverse_v1/
  └── 6. SCAN_STORE[scan_id]
         ├── Scan Results UI (templates/scan.html)
         │     ├── Overall Audit Result (Rule-Based + V1 Baseline)
         │     ├── Experimental ML V2 Prediction card
         │     └── Download Your Audit Report (PDF + JSON buttons)
         ├── GET /download-report/pdf/<scan_id>  ──► ReportLab multi-page PDF
         └── GET /download-report/json/<scan_id> ──► UTF-8 structured JSON
```

---

## 2. ML V2 Integration & V1 vs. V2 Distinction

- **Module:** `modules/ml_v2_integration.py` loads `models/ml_v2/diverse_v1/{wcag_v2_model.pkl, wcag_v2_feature_columns.pkl, wcag_v2_metadata.json}`.
- **Schema Integrity:** Verifies `schema_version == "2.0.0"` and checks `list(acc_vector.keys()) == feature_columns == metadata["feature_columns"]` before calling `pipeline.predict()`. Any mismatch halts V2 prediction cleanly with `SCHEMA_MISMATCH` or `FEATURE_SCHEMA_MISMATCH`.
- **Non-Blocking Shadow Execution:** Wrapped in exception handling inside `_finalize_analysis_pipeline()` in `app.py` so ML V2 failures never abort website scanning or modify V1/WCAG results.
- **V1 vs. V2 Comparison:**
  - **V1 Baseline:** 16 raw count features + `load_time` trained on 500 single-template synthetic pages (`random_forest_synthetic_model.pkl`).
  - **Diversified V2 (`diversified_v1`):** 31 accessibility ratios, WCAG DOM signals, and availability flags (excluding `load_time` and `http_status_code`) trained on 720 diverse 12-template pages.
  - Neither ML model replaces Rule-Based WCAG 2.2 evaluation or represents WCAG certification.

---

## 3. PDF & JSON Audit Report Generation (`modules/report_generator.py`)

- **Shared Data Model (`prepare_report_data`):** Normalizes `scan_state` (`prediction_result`, `crawl_data`, `ai_suggestions`, `verification_result`, `ml_v2_prediction`) into one authoritative structure so PDF and JSON outputs always represent the exact same scan. Missing fields stay `None` / `"Not available"`.
- **JSON Report (`generate_json_report`):** UTF-8 indented JSON (`ensure_ascii=False`) with ISO 8601 UTC timestamps, summary counts, Accessibility/Usability/Performance blocks, mutually exclusive WCAG 2.2 `passed`/`failed`/`manual_review`/`not_evaluated` arrays, `priority_issues`, `ai_recommendations`, `remediation_status`, separated `v1_prediction` & `v2_prediction`, and explicit `limitations`.
- **PDF Report (`generate_pdf_report`):** Multi-page text-based ReportLab PDF titled **`RIGHT ACCESS CHECK AI — WEBSITE ACCESSIBILITY AUDIT REPORT`** with page headers, numbered footers (`Page N`), XML-escaped wrapped table cells, color-coded `PASS`/`FAIL`/`MANUAL_REVIEW` badges, and all 10 required sections.

---

## 4. Flask Routes & Download Controls

- `GET /download-report/pdf/<scan_id>` and `GET /download-report/json/<scan_id>` in `app.py` serve attachments for the exact `scan_id` in `SCAN_STORE`.
- `templates/scan.html` displays the **Download Your Audit Report** card with working **Download PDF Report** and **Download JSON Report** buttons linked directly to the current `prediction_result.scan_id`.

---

## 5. Security Safeguards

- `validate_scan_id()` enforces `^[a-zA-Z0-9_-]{4,64}$` and blocks `..`, `/`, `\` (returns HTTP `400` on invalid syntax, `404` on expired/unknown `scan_id`).
- `create_safe_report_filename()` strips URL paths/queries and restricts filenames to alphanumeric/underscore/hyphen segments.
- ReportLab `Paragraph` inputs are XML-escaped (`xml.sax.saxutils.escape`), preventing markup injection from scanned page titles or snippets.
- Response headers set `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, and `Content-Disposition: attachment`.
- Error handlers return safe generic messages on `500` without leaking `.env` keys or filesystem paths.

---

## 6. How to Run & Demonstrate

```powershell
cd "c:\Users\KEERTHI\Desktop\community project"
.\venv\Scripts\python.exe app.py
```

1. Open `http://127.0.0.1:5000/scan` and run a scan (e.g. `https://example.com/` or `http://127.0.0.1:8002/test09.html`).
2. Inspect **Overall Audit Result** (`V1 Baseline`), **Experimental ML V2 Prediction** (`diversified_v1`), and **WCAG 2.2 Evaluation**.
3. Click **Download PDF Report** and **Download JSON Report** in **Download Your Audit Report** to verify both files download with accurate current-scan contents.

Run all tests:
```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```
