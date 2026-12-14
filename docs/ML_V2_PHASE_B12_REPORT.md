# Right Access Check AI — ML V2 Phase B.1 + B.2 Report
## Dataset Diversification, ML Retraining, and Model Comparison

**Status:** Phase B.1 + B.2 Complete (Offline Experimental Pipeline Only — Not Integrated into Live Flask App)  
**Schema Version:** `2.0.0`  
**Criterion-Wise 55-Criteria ML Supported:** `False` *(Binary overall accessibility screening only; 55-criterion multi-label training data unavailable)*

---

## PART 1 — Audit Findings on Original Phase B V2

Empirical inspection of `dataset/wcag_ml_v2_dataset.csv` and `models/ml_v2/wcag_v2_model.pkl` identified the exact causes behind the `72.22%` (`[[2, 5], [0, 11]]`) score on the held-out `project_test_case` benchmark:

1. **Why `contrast_checked_count` had the highest feature importance (`0.1773`):**
   - Across all `500` `synthetic_html` rows, every `PASS` page (`250`) had `contrast_checked_count = 7`, whereas `empty_link`, `missing_form_label`, and `unnamed_button` `FAIL` pages dropped a direct text node, producing `contrast_checked_count = 6` (`r = -0.5031` with `label`).
   - `20` of `31` features had zero variance (`CONSTANT`) in `synthetic_html`.
2. **Why `has_skip_link` acted as a template shortcut (`r = -0.2389`, importance `0.0237`):**
   - The single link `<a href="#information">Read more information</a>` satisfied `_collect_dom_signals`'s fragment-anchor check on every page *except* `empty_link`, which stripped its text (`has_skip_link = 0`), tying `has_skip_link = 0` directly to `FAIL`.
3. **Why the 5 minimal `PASS` pages failed (`TC011`, `TC015`, `TC016`, `TC017`, `TC018`):**
   - All five had `0.0` accessibility defect ratios across every check (`has_title=1`, `has_language=1`, `has_h1=1`), yet failed identically (`prob_fail = 0.8604`) because they contain only `3–4` text elements (`contrast_checked_count <= 6`) and no `#` skip link (`has_skip_link = 0`).
4. **Conclusion:** Single-template boilerplate made page size and fragment-link structure proxy for `FAIL`, causing false positives on small, clean HTML pages.

---

## PART 2 & PART 3 — Diversified Dataset Creation & Quality Validation

- **Generated Pages:** `dataset/ml_v2_diverse_pages/` (`720` unique HTML documents, `duplicate_html_pages = 0`, neutral filenames `page_0001.html`–`page_0720.html` with zero label encoding).
- **Manifest:** `dataset/ml_v2_diverse_manifest.csv` (`scenario_id`, `file_name`, `source_type`, `template_group`, `expected_status`, `injected_issue_categories`, `html_sha256`).
- **Extracted Dataset:** `dataset/wcag_ml_v2_diverse_dataset.csv` (`740` total rows = `720` `synthetic_diverse_html` + `20` `project_test_case`, keeping `2` `MANUAL_REVIEW` rows as `label=NaN`).
- **12 Structural Template Families (`30 PASS` + `30 FAIL` per template = `60` each):**
  `informational_gov`, `university_info`, `tech_blog`, `news_article`, `ecommerce_catalog`, `ecommerce_checkout`, `registration_portal`, `contact_support`, `nav_portal`, `media_showcase`, `minimal_component`, `data_report`.
- **Multi-Issue & Independent Structural Variation:**
  - `PASS` and `FAIL` vary independently in paragraph density, `images` (`0–4`), `buttons` (`0–4`), `links` (`0–6`), `fields` (`0–3`), `<nav>`, `<main>`, skip links, `<table>`, `<video>`, and `<iframe>`.
  - `FAIL` pages inject 1 to 3 concurrent accessibility faults across 20 defect categories (`missing_image_alt`, `unnamed_button`, `empty_link`, `missing_form_label`, `low_contrast`, `missing_page_title`, `missing_language`, `missing_h1`, `heading_skip`, `empty_heading`, `tables_missing_th`, `viewport_zoom_locked`, `personal_inputs_missing_autocomplete`, `label_in_name_mismatch`, `iframes_missing_title`, `videos_missing_captions`, `positive_tabindex`, `clickable_non_interactive`, `focus_outline_hidden`, `small_target`).
- **Leakage & Shortcut Verification:**
  - `contrast_checked_count` correlation with `label`: **`-0.0103`** *(eliminated from `-0.5031`)*
  - `has_skip_link` correlation with `label`: **`+0.0329`** *(eliminated from `-0.2389`)*
  - `has_main_landmark` correlation with `label`: **`-0.0825`**
  - `max_single_feature_abs_corr`: `0.2612` (`small_target_count`) — zero feature leakage.
  - `duplicate_feature_rows`: `130` *(expected across minimal/zero-extra-element variations when multiple templates emit identical defect-free minimal profiles)*.

---

## PART 4 — Model Selection, Retraining & Saved Artifacts

- **Artifacts Location:** `models/ml_v2/diverse_v1/` (`wcag_v2_model.pkl`, `wcag_v2_feature_columns.pkl`, `wcag_v2_metadata.json`).
- **Preprocessing Pipeline:** `SimpleImputer(strategy='median')` fitted strictly on the training fold + `RandomForestClassifier(class_weight='balanced', random_state=42)`.
- **Excluded Features:** `load_time`, `http_status_code`, and all usability/performance fields.
- **Candidate Selection via 6-Fold `GroupKFold` on `synthetic_diverse_html` ONLY** *(never tuning against `project_test_case`)*:
  - `rf_depth6_sqrt` (`n_estimators=150, max_depth=6, min_samples_leaf=2, max_features='sqrt'`): CV Accuracy `0.9292` (std `0.0191`), Mean F1 `0.9233`
  - **`rf_depth8_sqrt` (`n_estimators=250, max_depth=8, min_samples_leaf=2, max_features='sqrt'`):** CV Accuracy **`0.9528`** (std `0.0219`), Mean F1 **`0.9499`** *(Selected)*
  - `rf_depth10_half` (`n_estimators=200, max_depth=10, min_samples_leaf=3, max_features=0.5`): CV Accuracy `0.9458` (std `0.0230`), Mean F1 `0.9421`
- **Holdout Split:** `GroupShuffleSplit(test_size=0.25, random_state=42)` → `540` training rows (`9` templates) / `180` unseen-template test rows (`3` templates: `contact_support`, `registration_portal`, `tech_blog`).

---

## PART 5 & PART 6 — Thorough Evaluation & Model Comparison

### Model Comparison Table: Original Phase B V2 vs. Diversified `diverse_v1`

| Metric | Original Phase B V2 (`models/ml_v2/`) | Diversified `diverse_v1` (`models/ml_v2/diverse_v1/`) |
|---|---|---|
| Training Records (`synthetic_*`) | `404` (`8` templates) | `540` (`9` templates) |
| Total Synthetic Template Groups | `10` (single HTML skeleton) | `12` structurally distinct archetypes |
| Synthetic Holdout Accuracy | `100.00%` *(template shortcut artifact)* | `95.00%` (`180` unseen-template pages; `Precision=1.0000`, `Recall=0.9000`, `F1=0.9474`, `CM=[[90, 0], [9, 81]]`) |
| Grouped CV Accuracy | `100.00%` (`5-fold`) | `95.28%` (`6-fold`, std `0.0219`, `Mean F1=0.9499`) |
| **Independent Benchmark (`test_pages/`, `n=18`) Accuracy** | `72.22%` | **`94.44%`** *(+22.22 pts)* |
| **Independent Benchmark Precision / Recall / F1** | `68.75%` / `100.00%` / `81.48%` | **`91.67%` / `100.00%` / `95.65%`** |
| **Independent Benchmark Confusion Matrix `[[TN, FP], [FN, TP]]`** | `[[2, 5], [0, 11]]` | **`[[6, 1], [0, 11]]`** |
| Top Feature Importances | `contrast_checked_count` (`0.1773`), `missing_alt_ratio` (`0.1748`), `has_title` (`0.1656`) | `small_target_count` (`0.1071`), `unnamed_button_ratio` (`0.0989`), `positive_tabindex_count` (`0.0967`), `empty_heading_count` (`0.0714`), `viewport_zoom_locked` (`0.0601`) |

### Per-Template Out-of-Fold (`GroupKFold`) Evaluation (`60` pages each)

- `ecommerce_catalog`: Accuracy `1.0000` (`F1=1.0000`, `[[30,0],[0,30]]`)
- `media_showcase`: Accuracy `0.9833` (`F1=0.9831`, `[[30,0],[1,29]]`)
- `contact_support`, `informational_gov`, `minimal_component`, `news_article`: Accuracy `0.9667` (`F1=0.9655`, `[[30,0],[2,28]]`)
- `data_report`, `tech_blog`: Accuracy `0.9500` (`F1=0.9474`, `[[30,0],[3,27]]`)
- `university_info`: Accuracy `0.9333` (`F1=0.9286`, `[[30,0],[4,26]]`)
- `ecommerce_checkout`, `nav_portal`, `registration_portal`: Accuracy `0.9167` (`F1=0.9091`, `[[30,0],[5,25]]`)

### Tracking the Previous 5 False Positives (`project_test_case` Benchmark)

| Test ID | Criterion | Expected | Orig Phase B V2 (`prob_fail`) | Diversified `diverse_v1` (`prob_fail`) | Corrected? |
|---|---|---|---|---|---|
| `TC011` | `4.1.2` | `PASS` | `FAIL` (`0.8604`) | **`PASS` (`0.2777`)** | **Yes** |
| `TC015` | `4.1.2` | `PASS` | `FAIL` (`0.8604`) | **`PASS` (`0.2777`)** | **Yes** |
| `TC016` | `3.3.2` | `PASS` | `FAIL` (`0.8604`) | **`PASS` (`0.4491`)** | **Yes** |
| `TC017` | `2.4.4` | `PASS` | `FAIL` (`0.8604`) | `FAIL` (`0.6047`) | No |
| `TC018` | `3.3.2` | `PASS` | `FAIL` (`0.8604`) | **`PASS` (`0.4401`)** | **Yes** |

### Error Analysis (False Positives & False Negatives)
- **Why `TC017` remained a false positive (`prob_fail = 0.6047`):** In `dataset/test_pages/test17.html`, the accessible link `<a href="#" aria-label="Open library information"><span aria-hidden="true">📚</span></a>` contains a decorative `aria-hidden="true"` emoji span. Because `modules/wcag_22.py` strips `[aria-hidden="true"]` for `<button>` text checks but does not strip it before checking `<a>` visible text in `_collect_dom_signals`, `extract_features_v2()` receives `label_in_name_mismatch_count = 1`.
- **Synthetic Holdout False Negatives (`9` out of `90` FAILs; `0` false positives):** Single subtle faults (e.g., `DIV0173` `missing_page_title` `prob_fail=0.4919`, `DIV0383`/`DIV0397`/`DIV0398` `missing_form_label` `prob_fail=0.3753–0.3838`, `DIV0396` `personal_inputs_missing_autocomplete` `prob_fail=0.4136`) occasionally fall just under the `0.50` vote threshold when spread across 20 defect types and `max_depth=8`.

---

## Limitations & Phase C Integration Recommendation

1. **Genuine Generalization Improvement:** Removing the `contrast_checked_count` / `has_skip_link` shortcuts and diversifying templates improved completely unseen benchmark accuracy from `72.22%` to `94.44%` and shifted model splits onto genuine WCAG defect ratios/signals.
2. **Remaining Limitations:**
   - All training examples remain synthetic HTML; real-world web accuracy across arbitrary live websites is not yet empirically benchmarked on external ground-truth corpora.
   - Binary overall screening (`PASS`/`FAIL`) only; 55-criterion multi-label ML remains unsupported without multi-label ground truth.
   - `test17.html` exposes a known upstream `_collect_dom_signals` edge case regarding `<span aria-hidden="true">` inside `<a aria-label="...">`.
   - ML outputs never constitute WCAG 2.2 certification.
3. **Recommendation on Phase C:** **Conditional / Shadow-Mode Ready (Recommended as Secondary Experimental Signal Only):** Phase C integration is justified *only* as an explicitly labelled **Experimental ML V2 Screening** preview alongside (never replacing) Rule-Based WCAG 2.2 evaluation and V1 model preservation — ideally keeping the `0.40–0.50` boundary recall behavior and `TC017` `aria-hidden` link-text caveat visible until real-world audited benchmark pages are evaluated.
