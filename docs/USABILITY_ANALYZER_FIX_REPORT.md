# Usability Analyzer Correction Report — Right Access Check AI

**Reference Audit:** `docs/USABILITY_ANALYZER_AUDIT.md`  
**Preserved Modules:** ML V1 & V2 models/datasets, Rule-Based WCAG 2.2 evaluator (`modules/wcag_22.py`), `modules/accessibility_analyzer.py`, and `modules/performance_analyzer.py` remain unchanged.

---

## 1. Summary of Changes Implemented

### 1.1 Crawler Landmark Extraction (`modules/crawler.py`)
- Added `_has_aria_role(element, target_role)` helper and updated `extract_crawl_data_from_html()` (used by both live Playwright crawls in `crawl_website()` and offline supplied HTML scans) and `crawl_website()` default dictionary to populate:
  - `navigation_found`: `True` when `<nav>` or any element with `role="navigation"` is present; `False` otherwise.
  - `main_found`: `True` when `<main>` or any element with `role="main"` is present; `False` otherwise.

### 1.2 Empty-Links & Landmark Detection Logic (`modules/usability_analyzer.py`)
- Added `_detect_landmark_presence(crawl_data)` which reads `navigation_found` / `main_found` flags when present, falls back to inspecting `crawl_data.get("html")` via BeautifulSoup if a caller omits those flags, and returns `None` (`NOT_EVALUATED`) when neither landmark flags nor HTML source are supplied.
- **Checks #2 (`Navigation`) and #3 (`Main Content`):**
  - `True` → `PASS`
  - `False` → `MANUAL_REVIEW` (with clear `<nav>` / `role="navigation"` or `<main>` / `role="main"` guidance)
  - `None` (no HTML/flags supplied) → `NOT_EVALUATED`
- **Check #5 (`Link Text`):**
  - Standardized check name to `"Link Text"` across all branches (previously split between `"Links"` and `"Link Text"`).
  - When `links == []`: changed from `MANUAL_REVIEW` to **`NOT_EVALUATED`** (`severity: "None"`) with the message: *"No links were present on the page to evaluate; an empty link collection does not indicate a usability failure."* This avoids falsely passing unchecked pages while also avoiding penalizing single-purpose pages with zero hyperlinks.
  - Handled `None` values cleanly in `title`, `headings`, `links`, and `page_text`.

### 1.3 Separate 4-Status Summary Counts, UI Display, & Audit Reports
- **`app.py` (`count_status()` and `_build_scan_report_summary()`):**
  - Updated `count_status(results)` to compute mutually exclusive `pass`, `fail`, `manual`, `not_evaluated`, and `total` counts.
  - Prioritized `FAIL`, then `MANUAL_REVIEW`, then `NOT_EVALUATED` in `usa_highlights`.
- **`templates/scan.html` & `templates/index.html`:**
  - Updated the Usability summary badge to display **`"{{ usa_sum.pass }} of {{ usa_total }} checks passed"`** alongside all four mutually exclusive counts:
    `{{ usa_sum.pass }} passed · {{ usa_sum.fail }} failed · {{ usa_sum.manual }} manual review · {{ usa_not_eval }} not evaluated`
  - Added distinct `NOT EVALUATED` badge styling in both Scan Results and legacy view tables.
- **`modules/report_generator.py`:**
  - Updated `_build_check_block()` and PDF Section 4 (`4. Usability Analysis`) to report `passed`, `failed`, `manual_review`, `not_evaluated`, and `total_checks` accurately in both JSON and PDF downloads, with dedicated color badge styling for `NOT_EVALUATED`.

### 1.4 Denominator & Scoring Formula Reasoning
- The headline fraction retains all `6` usability checks as the denominator (`X of 6 checks passed`) rather than shrinking the denominator dynamically when items are `MANUAL_REVIEW` or `NOT_EVALUATED`.
- **Reasoning:** A shrinking denominator would distort cross-site comparisons (for example, displaying `100%` / `3 of 3` on a page whose navigation and main landmarks were absent or unverified), whereas keeping the fixed 6-check denominator *paired directly* with separate `passed`, `failed`, `manual review`, and `not evaluated` counts clearly shows coverage vs. confirmed defects without treating `MANUAL_REVIEW` or `NOT_EVALUATED` as `FAIL`.

---

## 2. Before-and-After Results Comparison

| Target / Scenario | Before Fix | After Fix |
|---|---|---|
| Accessible page with `<nav>` + `<main>` + headings + named links | `4 of 6` (`Navigation` & `Main Content` stuck on `MANUAL_REVIEW`) | **`6 of 6 checks passed`** (`6 passed · 0 failed · 0 manual review · 0 not evaluated`) |
| Page with ARIA `role="navigation"` + `role="main"` | `4 of 6` (`MANUAL_REVIEW` on both landmarks) | **`6 of 6 checks passed`** (`Navigation -> PASS`, `Main Content -> PASS`) |
| `https://www.python.org/` (live scan) | `3 of 6` (`Navigation` & `Main Content` wrongly `MANUAL_REVIEW`, 1 unnamed link `FAIL`) | **`5 of 6 checks passed`** (`5 passed · 1 failed · 0 manual review · 0 not evaluated`) — both `<nav>` & `<main>` detected (`nav=True, main=True`) |
| `https://example.com/` (live HTTP 200 minimalist notice; no `<nav>`, `<main>`, headings, or links) | `2 of 6` (`2 passed · 1 failed · 3 manual`) — zero links conflated with `MANUAL_REVIEW` | **`2 of 6 checks passed`** (`2 passed · 1 failed · 2 manual review · 1 not evaluated`) — `Link Text` accurately marked **`NOT_EVALUATED`**; landmarks stay honest (`MANUAL_REVIEW`) |
| Supplied HTML with semantic landmarks (`POST /scan`) | `4 of 6` | **`6 of 6 checks passed`** across UI, JSON report, and PDF report |
| Minimal standalone page (`<p>` only, no landmarks/headings/links) | `2 passed · 1 failed · 3 manual` | **`2 of 6 checks passed`** (`2 passed · 1 failed · 2 manual review · 1 not evaluated`) — does not artificially reach `6/6` |

---

## 3. Test Outcomes

- **New Usability Test Suite (`tests/test_usability_analyzer.py`):** **5 / 5 passed** (covers semantic `<nav>`/`<main>`, ARIA `role="navigation"`/`role="main"`, independent missing `nav`/`main`, empty links -> `NOT_EVALUATED`, unnamed links -> `FAIL`, missing HTML fallback -> `NOT_EVALUATED`, supplied HTML reports, and live HTTP server scans without artificially forcing 6/6).
- **Full Project Regression Suite (`.\venv\Scripts\python.exe -m unittest discover -s tests -v`):** **62 / 62 passed** (`OK` in `44.247s`, exit code `0`, 0 failures, 0 skipped assertions).
- **Live Website Verification:** Confirmed real Playwright crawls against `https://example.com/` (`nav=False, main=False, 2 passed · 1 failed · 2 manual review · 1 not evaluated`) and `https://www.python.org/` (`nav=True, main=True, 5 passed · 1 failed · 0 manual review · 0 not evaluated`).
