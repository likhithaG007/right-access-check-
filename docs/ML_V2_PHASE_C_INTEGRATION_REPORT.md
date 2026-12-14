# Right Access Check AI — ML V2 Phase C Integration Report

**Status:** Phase C Complete (Shadow / Experimental Mode Integrated Safely)  
**Model Integrated:** `models/ml_v2/diverse_v1/` (`diversified_v1`, Schema `2.0.0`)

---

## 1. Files Created and Modified

- **Created:**
  - `modules/ml_v2_integration.py` — Shadow/experimental V2 loader, schema/order guard, missing-value handler, concise evidence-grounded explainer, and non-blocking predictor (`predict_shadow_v2`).
  - `tests/test_ml_v2_phase_c.py` — Integration tests for artifact loading, schema checks, PASS/FAIL predictions, missing artifacts, invalid features, crash resilience, and non-interference with V1 and WCAG 2.2.
  - `docs/ML_V2_PHASE_C_INTEGRATION_REPORT.md` — This Phase C report.
- **Modified:**
  - `app.py` — Connected `predict_shadow_v2(page_data)` inside `_finalize_analysis_pipeline()` after V1 prediction and all analyzers complete, storing `prediction_result["ml_v2_prediction"]` cleanly.
  - `templates/scan.html` — Preserved `Overall Audit Result` with explicit V1 labeling (`ML Prediction: ... (V1 Baseline)`) and added the separate **"Experimental ML V2 Prediction"** card displaying predicted class, PASS/FAIL probability bars, `Model version: diversified_v1`, `Model status: Experimental`, explanation, warnings, and the required non-certification disclaimer.
- **Preserved Unchanged:**
  - All V1 models (`models/random_forest_model.pkl`, `models/random_forest_synthetic_model.pkl`, `feature_columns.pkl`, `synthetic_feature_columns.pkl`)
  - Original Phase B V2 artifacts (`models/ml_v2/wcag_v2_*`) and diversified artifacts (`models/ml_v2/diverse_v1/*`)
  - All datasets (`dataset/*.csv`), analyzers (`accessibility_analyzer.py`, `wcag_22.py`, `usability_analyzer.py`, `performance_analyzer.py`), `crawler.py`, AI Assistant, Remediation Center, and Dashboard.

---

## 2. Integration Architecture & Data Flow

```text
POST /scan (live URL or supplied HTML)
  ├── 1. Rule-Based WCAG 2.2 + Accessibility + Usability + Performance Analyzers  [Authoritative]
  ├── 2. V1 16-Feature Extractor + Synthetic Random Forest Baseline                [Preserved]
  └── 3. Shadow / Experimental ML V2 (modules/ml_v2_integration.py)                [Non-blocking]
        ├── load_diverse_v2_artifacts("models/ml_v2/diverse_v1")
        ├── extract_features_v2(page_data) & extract_accessibility_feature_vector_v2(page_data)
        ├── Strict verification: metadata schema == 2.0.0 & exact 31-feature key/order match
        ├── Missing DOM check -> INSUFFICIENT_EVIDENCE; missing contrast -> NaN -> SimpleImputer
        └── Stored separately under prediction_result["ml_v2_prediction"]
```

Any failure inside step 3 is caught and returned as a structured unavailable status without blocking or altering steps 1 or 2.

---

## 3. Scan Results Page Description

On `/scan` (`templates/scan.html`), Scan Results now displays three distinct, non-overlapping layers:
1. **Overall Audit Result:** Shows Rule-Based WCAG / Accessibility summary (`Passed Checks`, `Failed Checks`, `Issues Detected`, `Manual Review`, Pass Rate ring) alongside **`ML Prediction: PASS/FAIL (V1 Baseline)`** with `V1 Baseline ML PASS/FAIL probability` bars.
2. **Experimental ML V2 Prediction Card (`data-ml-v2-section`):** Rendered directly beneath Overall Audit Result with:
   - Badges: `Model version: diversified_v1`, `Model status: Experimental`, `Predicted class: PASS|FAIL` (or graceful error badge if unavailable).
   - Probability bars: `PASS probability` and `FAIL probability`.
   - `Explanation` line summarizing concrete extracted V2 defect signals and any contrast-imputation warnings.
   - Explicit disclaimer noting the prediction is based on a synthetic/project-specific dataset and is an experimental risk indicator, not WCAG certification.
3. **Rule-Based Detailed Sections:** Three analysis cards (`Accessibility`, `Usability`, `Performance`), Priority Issues, WCAG 2.2 Level A & AA breakdown, and expandable analyzer tables remain primary and unaltered.

---

## 4. Test Verification & Known Limitations

- Verified via `.\venv\Scripts\python.exe -m unittest tests/test_ml_v2_phase_c.py -v` and full regression run `.\venv\Scripts\python.exe -m unittest discover -s tests -v`.
- **Known Limitations:**
  - `diversified_v1` outputs binary overall `PASS`/`FAIL` screening only (it does not predict the 55 individual WCAG 2.2 criteria).
  - Training data consists of synthetic multi-template HTML pages; real-world web generalization is not yet measured against external real-world labels.
  - Offline / Supplied HTML inputs lack Playwright runtime contrast (`color_data`), which triggers median imputation and displays an explicit runtime-contrast warning.
