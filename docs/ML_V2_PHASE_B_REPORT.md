# Right Access Check AI — ML V2 Phase B Report

**Status:** Experimental Phase B Completed (Offline / Standalone V2 Pipeline Only — Not Integrated into Live Flask UI)  
**Schema Version:** `2.0.0`  
**Criterion-Wise 55-Criteria ML Supported:** `False` *(Binary overall accessibility screening only; multi-label 55-criterion dataset unavailable)*

---

## 1. Architecture Overview

Phase B builds a standalone experimental V2 training, evaluation, and prediction pipeline separated from all V1 models, datasets, and Flask routes:

```text
crawl_data (HTML + optional Playwright runtime telemetry)
   └──► modules/ml_feature_extractor_v2.py (Schema 2.0.0: 31 accessibility + data-quality features; excludes load_time & http_status_code)
          ├──► modules/wcag_ml_trainer.py
          │      ├── dataset/wcag_ml_v2_dataset.csv (520 rows: 500 synthetic_html + 20 project_test_case)
          │      └── models/ml_v2/{wcag_v2_model.pkl, wcag_v2_feature_columns.pkl, wcag_v2_metadata.json}
          ├──► modules/wcag_ml_evaluator.py (binary metrics, confusion matrix, GroupKFold CV, held-out benchmark)
          └──► modules/wcag_ml_predictor.py (schema/order validation, SimpleImputer pipeline, honest unavailability/warnings)
```

---

## 2. Files Created

| File | Purpose |
|---|---|
| `modules/wcag_ml_trainer.py` | Extracts V2 dataset using shared Chromium DOM/computed-style inspection, validates readiness, trains grouped Random Forest pipeline, saves `models/ml_v2/` |
| `modules/wcag_ml_evaluator.py` | Implements accuracy, precision, recall, F1, confusion matrix, `GroupKFold` / `StratifiedKFold` CV, and source summaries |
| `modules/wcag_ml_predictor.py` | Validates schema version, exact feature column order, and artifact integrity before predicting |
| `dataset/wcag_ml_v2_dataset.csv` | Extracted V2 dataset (`520` rows, `NaN` preserved where measurements are absent) |
| `models/ml_v2/wcag_v2_model.pkl` | Fitted sklearn `Pipeline([SimpleImputer(median), RandomForestClassifier])` |
| `models/ml_v2/wcag_v2_feature_columns.pkl` | Saved ordered list of `31` accessibility & data-quality features |
| `models/ml_v2/wcag_v2_metadata.json` | Training parameters, split metadata, CV/holdout metrics, and explicit limitations |
| `tests/test_wcag_ml_v2.py` | Unit tests covering schema validation, missing measurements, readiness gate, mismatch guards, and V1 preservation |
| `docs/ML_V2_PHASE_B_REPORT.md` | This Phase B report |

---

## 3. Feature Flow

- Input features come exclusively from `extract_features_v2()` and `extract_accessibility_feature_vector_v2()` (`31` features):
  - **6 normalized ratios / bounds:** `missing_alt_ratio`, `unnamed_button_ratio`, `unnamed_link_ratio`, `unlabeled_field_ratio`, `low_contrast_ratio`, `min_contrast_ratio`
  - **20 WCAG DOM signals:** `has_title`, `has_language`, `has_h1`, `has_main_landmark`, `has_skip_link`, `has_nav_landmark`, `region_landmark_count`, `heading_skip_count`, `empty_heading_count`, `fake_heading_warning_count`, `tables_missing_th_count`, `viewport_zoom_locked`, `personal_inputs_missing_autocomplete`, `label_in_name_mismatch_count`, `iframes_missing_title_count`, `videos_missing_captions_count`, `positive_tabindex_count`, `clickable_non_interactive_count`, `focus_outline_hidden_count`, `small_target_count`
  - **5 data-quality & availability fields:** `contrast_checked_count`, `dom_measurement_available`, `contrast_measurement_available`, `missing_contrast_measurements`, `missing_dom`
- **Excluded features:** `load_time` and `http_status_code` (plus usability metrics) are never included in `V2_ACCESSIBILITY_FEATURES`.

---

## 4. Dataset Sources & Readiness

- **Total rows in `dataset/wcag_ml_v2_dataset.csv`:** `520`
  - `synthetic_html` (`dataset/synthetic_pages/` + `dataset/synthetic_labels.csv`): `500` rows (`250 PASS`, `250 FAIL`) across `10` `template_group` templates.
  - `project_test_case` (`dataset/test_pages/` + `dataset/test_cases.csv`): `20` rows (`11 FAIL`, `7 PASS`, `2 MANUAL_REVIEW` with `label=NaN` excluded from binary evaluation).
- **Dataset Readiness:**
  - **Experimental binary overall accessibility screening:** `Ready` (`500` synthetic binary rows across `10` template groups; `18` independent held-out benchmark test pages).
  - **55-criterion WCAG 2.2 multi-label classification:** **Not Ready** (`criterion_wise_supported: false`). Existing labels cover only binary `PASS`/`FAIL` and 7 single-flaw synthetic categories on one HTML template family.

---

## 5. Training Methodology & Evaluation Results

- **Preprocessing:** `SimpleImputer(strategy='median')` fitted strictly on the training split (no test-set leakage).
- **Classifier:** `RandomForestClassifier(n_estimators=150, max_depth=6, min_samples_leaf=2, class_weight='balanced', random_state=42)`.
- **Leakage Control:** `GroupShuffleSplit(test_size=0.20, random_state=42)` grouped by `template_group` (`404` train rows / 8 templates, `96` test rows / 2 templates), plus `GroupKFold(n_splits=5)` cross-validation. `project_test_case` (`18` rows) was held out completely from training.

| Evaluation Set | Support | Accuracy | Precision | Recall | F1-Score | Confusion Matrix `[[TN, FP], [FN, TP]]` |
|---|---:|---:|---:|---:|---:|---|
| **Synthetic Holdout** (`GroupShuffleSplit`) | `96` (`46 PASS / 50 FAIL`) | `100.00%` | `100.00%` | `100.00%` | `100.00%` | `[[46, 0], [0, 50]]` |
| **Synthetic 5-Fold CV** (`GroupKFold`) | `500` (`5 folds`) | `100.00%` *(std `0.0`)* | — | — | `100.00%` | Zero errors across all 5 template-grouped folds |
| **Held-Out `project_test_case`** (`dataset/test_pages/`) | `18` (`7 PASS / 11 FAIL`) | `72.22%` | `68.75%` | `100.00%` | `81.48%` | `[[2, 5], [0, 11]]` |

### Top V2 Feature Importances
`contrast_checked_count` (`0.1773`), `missing_alt_ratio` (`0.1748`), `has_title` (`0.1656`), `has_language` (`0.1552`), `min_contrast_ratio` (`0.0867`), `low_contrast_ratio` (`0.0703`), `unlabeled_field_ratio` (`0.0625`), `unnamed_button_ratio` (`0.0569`), `unnamed_link_ratio` (`0.0270`), `has_skip_link` (`0.0237`).

---

## 6. Limitations & Live Integration Readiness

1. **Synthetic Template Shortcut Remains:** Even with V2 normalized ratios, `contrast_checked_count` (`0.1773` importance) and `has_skip_link` act as template-size/boilerplate proxies on `synthetic_pages` (`contrast_checked_count` is `6` vs `7`), causing `5` false positives on smaller held-out `PASS` pages in `dataset/test_pages/` (`72.22%` accuracy on `project_test_case`).
2. **Not Ready for Live Production Replacement:** The experimental V2 model should **not** replace V1 or rule-based WCAG 2.2 checks yet. To generalize across varied real-world websites, training data needs multi-template pages where element count (`contrast_checked_count`), skip-link presence, and `PASS`/`FAIL` labels vary independently.
3. **Not WCAG Certification:** Binary ML screening outputs are experimental risk signals and never constitute WCAG 2.2 conformance.

---

## 7. Exact Commands

**Build V2 dataset and train/evaluate experimental V2 model:**
```powershell
cd "c:\Users\KEERTHI\Desktop\community project"
.\venv\Scripts\python.exe -m modules.wcag_ml_trainer
```

**Run V2 unit tests:**
```powershell
.\venv\Scripts\python.exe -m unittest tests/test_wcag_ml_v2.py -v
```

**Run complete regression test suite:**
```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```
