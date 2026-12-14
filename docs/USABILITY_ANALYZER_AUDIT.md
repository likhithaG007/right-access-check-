# Usability Analyzer Audit Report — Right Access Check AI

**Audit Scope:** `modules/usability_analyzer.py`, crawler & Flask pipeline inputs (`modules/crawler.py`, `app.py`), UI score rendering (`templates/scan.html`), and live `https://example.com/` scan inspection.  
**Constraint Observed:** Zero modifications were made to `modules/usability_analyzer.py`, its detection thresholds, or scoring logic during this audit.

---

## 1. All Six Usability Checks in `modules/usability_analyzer.py`

`analyze_usability(crawl_data)` (`modules/usability_analyzer.py`, lines 2–140) runs six sequential checks and appends `{check, status, message, severity}` dictionaries using `PASS`, `FAIL`, or `MANUAL_REVIEW` (`NOT_EVALUATED` does not exist in this module).

| # | Check Name | Source Field Read | Pass Condition | Non-Pass Status(es) | Purpose |
|---|---|---|---|---|---|
| 1 | `Page Title` | `crawl_data.get("title", "").strip()` | Non-empty title string (`PASS`, Severity: `None`) | Empty string → `FAIL` (`High`: `"Website title is missing."`) | Verify the page exposes a non-empty `<title>` for browser tabs, bookmarks, and orientation. |
| 2 | `Navigation` | `crawl_data.get("navigation_found", False)` | Truthy boolean (`PASS`, Severity: `None`) | Falsy/missing → `MANUAL_REVIEW` (`Medium`: `"Navigation section was not detected. Check the page structure."`) | Intended to verify whether site navigation landmarks (`<nav>` / `role="navigation"`) are present. |
| 3 | `Main Content` | `crawl_data.get("main_found", False)` | Truthy boolean (`PASS`, Severity: `None`) | Falsy/missing → `MANUAL_REVIEW` (`Medium`: `"Main content section was not detected."`) | Intended to verify whether a primary `<main>` / `role="main"` region exists. |
| 4 | `Page Headings` | `crawl_data.get("headings", [])` | At least one `h1`–`h6` with non-empty `.get("text", "").strip()` (`PASS`, Severity: `None`) | None found → `FAIL` (`Medium`: `"No meaningful headings were found."`) | Verify visual and structural section headings exist for scannability. |
| 5 | `Links` / `Link Text` | `crawl_data.get("links", [])` | Links present and every link has `link.get("has_name", False) == True` (`PASS`, `"Link Text"`, Severity: `None`) | `links` empty → `MANUAL_REVIEW` (`"Links"`, `Low`: `"No links were found to evaluate."`)<br>Any link missing `has_name` → `FAIL` (`"Link Text"`, `Medium`) | Check whether links have visible text, `aria-label`, or `aria-labelledby`. |
| 6 | `Page Content` | `crawl_data.get("page_text", "").strip()` | Non-empty extracted text (`PASS`, Severity: `None`) | Empty string → `FAIL` (`High`: `"No page text was extracted."`) | Check whether textual content was extracted from the page DOM. |

---

## 2. Live `https://example.com/` Scan Audit (Observed Findings & Evidence)

When `crawl_website("https://example.com/")` was executed on `2026-12-14`, the live response returned minimalist HTML containing `<title>`, one `<p>`, and `<script src="/s.js">`, with **no** `<h1>`–`<h6>`, **no** `<nav>`, **no** `<main>`, and **no** `<a>` links:

```html
<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><link rel="icon" href="data:,"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Example Domain</title><style>...</style></head><body><p>This domain is for use in documentation examples without needing permission. This is not a service; avoid relying on it for testing and monitoring purposes.</p><script src="/s.js"></script>
</body></html>
```

### Extracted `crawl_data` Fields for `https://example.com/`

- `crawl_data.keys()`: `['url', 'html', 'title', 'language', 'headings', 'heading_warnings', 'images', 'buttons', 'links', 'forms', 'labels', 'page_text', 'color_data', 'screenshot', 'load_time', 'status_code', 'error']`
- `"navigation_found" in crawl_data`: **`False`** (not populated)
- `"main_found" in crawl_data`: **`False`** (not populated)
- `title`: `'Example Domain'`
- `headings`: `[]`
- `links`: `[]`
- `page_text`: `'Example Domain This domain is for use in documentation examples without needing permission. This is not a service; avoid relying on it for testing and monitoring purposes.'`

### Per-Check Results on Live `https://example.com/` (**2/6 Passed**, or **3/6** when a page adds links or headings)

| # | Check | Status on Live `example.com` | Actual Reason & Evidence |
|---|---|---|---|
| 1 | `Page Title` | **PASS** | `title` is `'Example Domain'` (`bool("Example Domain".strip()) == True`). |
| 2 | `Navigation` | **MANUAL_REVIEW** | `crawl_data` has **no `"navigation_found"` key**, so `crawl_data.get("navigation_found", False)` returns `False`. (`example.com` also has no `<nav>`, though the key is never populated for any site.) |
| 3 | `Main Content` | **MANUAL_REVIEW** | `crawl_data` has **no `"main_found"` key**, so `crawl_data.get("main_found", False)` returns `False`. (`example.com` also has no `<main>`, though the key is never populated for any site.) |
| 4 | `Page Headings` | **FAIL** | Live `example.com` contains zero `<h1>`–`<h6>` tags (`headings == []`); the visible text is wrapped only in `<p>`. |
| 5 | `Links` | **MANUAL_REVIEW** | Live `example.com` currently contains zero `<a>` elements (`links == []`), triggering the `if not links:` fallback (`"No links were found to evaluate."`). *(Note: Older/other pages that include `<a href="...">More information...</a>` pass Check #5 as `Link Text -> PASS`, yielding **3/6 Pass** when `headings` are absent, or **4/6 Pass** when both `headings` and named `links` exist — such as on earlier `example.com` versions or `test09.html`.)* |
| 6 | `Page Content` | **PASS** | `page_text` is non-empty (extracted from `<title>` and `<p>`). |

> **Why `3/6` vs `2/6` Occurs Across Scans:** In current live `https://example.com/` (also visible in `screenshots/phase_c_scan_results.png`), Usability shows **`2/6 Pass` (`2 passed · 1 failed · 3 manual`)**. On pages that contain either named `<a>` links or `<h1>` headings (e.g., `test09.html`, or earlier `example.com` markup that included links/headings), Check #5 (`Link Text`) or Check #4 (`Page Headings`) also passes, raising the score to **`3/6 Pass`** (or **`4/6 Pass`** maximum). No website can currently exceed **4/6** because Checks #2 and #3 never receive their input flags.

---

## 3. Distinguishing `FAIL`, `MANUAL_REVIEW`, and `NOT_EVALUATED`

1. **`FAIL` (Confirmed Rule Violation):**
   - Returned when extracted evidence directly triggers a failure rule: empty `title`, empty `headings`, `links` containing unnamed `<a>` tags, or empty `page_text`.
   - On live `example.com`, only **`Page Headings`** is `FAIL` (due to `headings == []`).
2. **`MANUAL_REVIEW` (Needs Human Verification or Missing Applicable Elements):**
   - Returned for `Links` when `links == []` (not a usability defect on a single-purpose informational notice without hyperlinks; simply nothing to test).
   - **Misused for Checks #2 (`Navigation`) and #3 (`Main Content`)** because those two keys are never extracted.
3. **`NOT_EVALUATED` (Not Implemented in Usability Analyzer):**
   - Neither `modules/usability_analyzer.py` nor `count_status()` in `app.py` tracks `NOT_EVALUATED`.
   - Furthermore, `templates/scan.html` (line 433) displays:
     ```jinja2
     {{ usa_sum.pass }}/{{ usa_sum.pass + usa_sum.fail + usa_sum.manual }} Pass
     ```
     Because `usa_sum.manual` is included in the denominator, checks marked `MANUAL_REVIEW` (or actually un-evaluated checks #2 and #3) pull down the headline pass fraction (`2/6`, `3/6`, or max `4/6`) identically to failed checks.

---

## 4. Root-Cause Findings: Broken, Missing, and Overly Strict / Weak Logic

### Finding A — Critical Integration Gap: `navigation_found` and `main_found` Are Never Computed (`CRITICAL`)
- A repo-wide search confirms `navigation_found` and `main_found` appear **only** in `modules/usability_analyzer.py` lines 34 and 52.
- Neither `modules/crawler.py` (`extract_crawl_data_from_html()` / `crawl_website()`) nor `app.py` (`_finalize_analysis_pipeline()` lines 664–668) sets `navigation_found` or `main_found`.
- **Empirical Proof:** Running `analyze_usability()` on a complete accessible HTML document containing `<header><nav aria-label="Primary">...</nav></header>` and `<main><h1>Welcome</h1>...</main>` still produced:
  - `Navigation`: **`MANUAL_REVIEW`** (`"Navigation section was not detected. Check the page structure."`)
  - `Main Content`: **`MANUAL_REVIEW`** (`"Main content section was not detected."`)
- Meanwhile, `modules/wcag_22.py` and `modules/ml_feature_extractor_v2.py` already parse `<main>`, `[role="main"]`, `<nav>`, and `[role="navigation"]` directly from `crawl_data["html"]`, proving the data is available in the pipeline but unconsumed by `usability_analyzer.py`.

### Finding B — Score Denominator Penalizes `MANUAL_REVIEW` & Non-Applicable Elements
- Counting `MANUAL_REVIEW` inside `usa_sum.pass + usa_sum.fail + usa_sum.manual` treats neutral/non-applicable checks (`Links` when a standalone page has zero links) and un-evaluated checks (`Navigation`, `Main Content`) as non-passing checks in the `X/6 Pass` badge.
- Additionally, Check #5 switches its check label between `"Links"` (when `not links`) and `"Link Text"` (when `links` exist), making trend/comparison aggregation inconsistent.

### Finding C — Heuristics Worth Refining Later (Low-Fidelity Checks)
- **Missing HTML elements ≠ automatically poor usability:** A minimal single-paragraph notice (like live `example.com`) legitimately needs neither a multi-link `<nav>` bar nor hyperlinks; treating 0 links as a penalty or missing landmark without inspecting `<body>` / `<main>` weakens signal quality. Conversely, single-card notice pages without `<h1>` fail Check #4 (`Page Headings`) mechanically even though `<h1>Example Domain</h1>` vs `<p>` differs mostly structurally here.
- **False-pass risk on `Page Content`:** `soup.get_text(" ", strip=True)` in `modules/crawler.py` extracts `<head><title>` text along with `<body>`, so even an empty `<body></body>` passes `Page Content` as long as `<title>` exists.
- **False-pass risk on `Link Text`:** `link.get("has_name")` passes generic text like `"click here"` or `"read more"`, even though its fail message references `"understandable names"`.
- **False-pass risk on `Page Title`:** Any single non-whitespace character passes as `"has a descriptive page title"`.

---

## 5. Recommended Next-Step Fixes (For Future Approval — Not Applied Yet)

1. **Populate or Parse Landmark Signals Directly (Fixes Checks #2 & #3):**
   - Either compute `navigation_found` (`<nav>` or `[role="navigation"]`) and `main_found` (`<main>` or `[role="main"]`) inside `crawler.py` / `app.py`'s `usability_input`, OR parse `crawl_data.get("html")` inside `usability_analyzer.py` (using BeautifulSoup with boolean flags as fallback) so `<nav>` and `<main>` actually pass.
   - Distinguish **missing landmark (`FAIL` or contextual `MANUAL_REVIEW` for navigation on single-page sites)** from **crawler missing `html` (`NOT_EVALUATED`)**.
2. **Standardize Check #5 Name & Non-Applicable Handling:**
   - Use `"Link Text"` consistently instead of `"Links"`/`"Link Text"`.
   - Separate evaluated checks (`PASS`/`FAIL`) from `MANUAL_REVIEW` / `NOT_EVALUATED` in the headline summary so unverified or non-applicable checks do not masquerade as failures.
3. **Tighten Content & Quality Signals Carefully:**
   - Extract body-only text (`soup.body.get_text(...)` if checking visible body content) for `Page Content`.
   - Keep minimal/single-paragraph informational pages from being misrepresented when navigation links genuinely do not apply.
