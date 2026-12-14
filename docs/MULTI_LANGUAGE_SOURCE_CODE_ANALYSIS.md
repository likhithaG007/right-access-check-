# Multi-Language Source Code Accessibility Analysis — Right Access Check AI

**Module:** `modules/source_code_analyzer.py`  
**UI Integration:** `templates/scan.html`, `static/js/app.js`, `static/css/style.css`  
**Backend & Reports:** `app.py`, `modules/report_generator.py`

---

## 1. Architecture Overview

The **Scan Website** page now separates user inputs cleanly into two accessible `role="tablist"` modes while keeping Live Website URL scanning and existing HTML analysis fully intact:

```text
Scan Website (/scan)
  ├── Tab 1: Live Website URL
  │     └── Playwright Chromium Crawl -> Accessibility + WCAG 2.2 (55 criteria) + Usability + Performance + V1/V2 ML
  │
  └── Tab 2: Paste Source Code (Language Dropdown + Editor + Optional File Upload)
        ├── HTML (.html, .htm) ──► validate_supplied_html() -> Existing HTML workflow + V1/V2 ML
        └── Component / Script / Style (JSX, TSX, JS, TS, Vue, Svelte, Angular, CSS)
              └── validate_source_code_input() -> modules/source_code_analyzer.py (Static Parse Only)
                    ├── Markup Analyzers (JSX, TSX, Vue, Svelte, Angular)
                    ├── Script Pattern Analyzer (JavaScript, TypeScript)
                    └── Stylesheet Rule & Contrast Analyzer (CSS)
                    └── Output -> SCAN_STORE[scan_id]
                          ├── Partial Static Accessibility & WCAG Mapping
                          ├── Scoped Usability & Performance (NOT_EVALUATED where runtime/DOM unavailable)
                          ├── ML V1 & V2 Marked NOT_APPLICABLE (No fabricated DOM features)
                          └── PDF & JSON Audit Reports (Section 1 Metadata + Coverage Scope)
```

---

## 2. Supported Languages & Allowed File Extensions

| Key | Display Name | Accepted File Extensions | Analysis Method / Parser |
|---|---|---|---|
| `html` | HTML | `.html`, `.htm` | Delegated to existing `extract_crawl_data_from_html()` (`BeautifulSoup`) & WCAG 2.2 pipeline |
| `jsx` | React JSX | `.jsx`, `.js` | `_inspect_markup_source()` with JSX prop expression normalization (`prop={expr}`) |
| `tsx` | React TSX | `.tsx`, `.ts` | `_inspect_markup_source()` with passive TypeScript handling & JSX prop normalization |
| `javascript` | JavaScript | `.js`, `.mjs`, `.cjs` | `_analyze_script_source()` static regex/token pattern analysis |
| `typescript` | TypeScript | `.ts`, `.mts`, `.cts` | `_analyze_script_source()` static regex/token pattern analysis |
| `vue` | Vue | `.vue` | `_inspect_markup_source()` extracting `<template>` markup & scanning embedded `<style>` focus rules |
| `svelte` | Svelte | `.svelte` | `_inspect_markup_source()` handling `{alt}` shorthand, `on:click`, and embedded `<style>` focus rules |
| `angular` | Angular HTML Template | `.html`, `.component.html` | `_inspect_markup_source()` supporting `[alt]`, `[attr.alt]`, `[attr.aria-label]`, `(click)`, `[tabindex]` |
| `css` | CSS | `.css` | `_analyze_css_stylesheet()` rule-block parser with WCAG 2.2 relative luminance calculation |

---

## 3. Supported vs. Unsupported Checks by Language Category

### 3.1 HTML (`html`)
- **Supported:** Page title/language, `<nav>`/`<main>` semantic and ARIA landmarks, headings, images `alt`, button/link names, form labels, automated WCAG 2.2 HTML rules, V1 & Experimental V2 ML screening.
- **Unsupported (`NOT_EVALUATED`) / Manual (`MANUAL_REVIEW`):** Computed CSS contrast cascade, browser load timing, keyboard/focus runtime interaction.

### 3.2 Component & Template Markup (`jsx`, `tsx`, `vue`, `svelte`, `angular`)
- **Supported:**
  - Missing `<img>` `alt` / bound `alt` (`FAIL`, WCAG `1.1.1`) or `NOT_EVALUATED` when zero `<img>` tags exist
  - Missing `<button>` visible text / child expressions / `aria-label` (`FAIL`, WCAG `4.1.2`)
  - Empty `<a>` links without `aria-label` (`FAIL`, WCAG `2.4.4`)
  - Heading element presence, empty headings, skipped heading ranks (`h1 -> h3`) (`FAIL` / `MANUAL_REVIEW`, WCAG `1.3.1`)
  - Form field label associations (`for`, `htmlFor`, `:for`, `[attr.for]`, wrapping `<label>`, `aria-label`) (`FAIL`, WCAG `1.3.1`)
  - Clickable non-interactive elements (`div`/`span` with `onClick`/`@click`/`on:click`/`(click)` lacking button role & keyboard/tabindex support) (`FAIL`, WCAG `2.1.1`)
  - Positive `tabindex` / `tabIndex` (`> 0`) (`FAIL`, WCAG `2.4.3`)
  - Embedded `<style>` focus outline removal in Vue/Svelte (`outline: none` / `0`) (`FAIL`, WCAG `2.4.7`)
- **Unsupported (`NOT_EVALUATED`):** Dynamic prop propagation (`...props`), CSS cascade contrast, runtime DOM hydration, full document title/landmark layout (unless explicitly included), browser performance metrics, and ML webpage classification (`NOT_APPLICABLE`).
- **Manual Review (`MANUAL_REVIEW`):** Runtime color contrast & visual focus states; heading completeness if scanning a sub-component snippet.

### 3.3 Standalone Script Source (`javascript`, `typescript`)
- **Supported Static Patterns:**
  - `document.createElement('img')` / `new Image()` without `.alt =` or `setAttribute('alt', ...)` (`FAIL`, WCAG `1.1.1`)
  - Programmatic `.style.outline = 'none'` / `'0'` (`FAIL`, WCAG `2.4.7`)
  - Positive `.tabIndex = N` / `setAttribute('tabindex', N)` (`FAIL`, WCAG `2.4.3`)
  - Click listeners (`addEventListener('click', ...)` / `.onclick`) without paired keyboard listener (`MANUAL_REVIEW`, WCAG `2.1.1`)
  - Dynamic `.innerHTML` / `.outerHTML` / `document.write()` sinks (`MANUAL_REVIEW`, WCAG `4.1.2`)
- **Unsupported (`NOT_EVALUATED`):** Static HTML DOM checks (headings, landmarks, forms, buttons, images, link text), visual contrast, performance metrics, and ML webpage models (`NOT_APPLICABLE`).

### 3.4 CSS Stylesheets (`css`)
- **Supported Static Rules:**
  - Focus outline suppression (`outline: none` / `0` on `:focus` or rules lacking safe replacement focus rings) (`FAIL`, WCAG `2.4.7`)
  - **Reliable Same-Rule Color Contrast:** Calculated using exact WCAG 2.2 relative luminance ONLY when an explicit opaque foreground `color` and `background-color`/`background` appear in the **same** rule block (`< 4.5:1` normal / `< 3.0:1` >= 24px -> `FAIL`, WCAG `1.4.3`); otherwise explicitly flagged `MANUAL_REVIEW`
  - Fixed font sizes `< 10px` (`FAIL`, WCAG `1.4.4`)
  - Keyframe/animation declarations lacking `@media (prefers-reduced-motion)` (`MANUAL_REVIEW`, WCAG `2.3.3`)
  - Fixed `height` / `max-height` paired with `overflow: hidden` clipping risk (`MANUAL_REVIEW`, WCAG `1.4.12`)
- **Unsupported (`NOT_EVALUATED`):** All HTML DOM checks, CSS custom-property (`var(...)`) / inherited cascade contrast, browser load metrics, and ML webpage models (`NOT_APPLICABLE`).

---

## 4. Security Controls Implemented

1. **Zero Code Execution:** Pasted source files and uploaded files are never passed to `eval()`, `exec()`, `subprocess`, Node.js, or Playwright.
2. **Zero External Network Fetching:** Source-code mode never resolves URLs or fetches `<script src>`, `<img src>`, `fetch(...)`, or `@import` URLs found inside pasted code.
3. **Strict Upload & Input Validation (`validate_source_code_input()`):**
   - Rejects empty input, unsupported language keys, `..` path traversal in filenames, binary null bytes (`\x00`), and payloads exceeding 2 MB (`MAX_SOURCE_CODE_BYTES`).
   - Validates uploaded file extensions against the selected language (`html`, `jsx`, `tsx`, `javascript`, `typescript`, `vue`, `svelte`, `angular`, `css`).
   - Detects mismatched content shapes (e.g., HTML submitted under CSS or JS, unbalanced CSS braces, or plain text lacking valid code/tags).
4. **Output Escaping:** Rendered templates rely on Jinja2 autoescaping (`{{ ... }}` without `|safe`), and PDF exports escape all strings with `xml.sax.saxutils.escape()`.

---

## 5. Verification & Regression Results

- **New Multi-Language Test Suite (`tests/test_multi_language_source_code.py`):** **4 / 4 passed**, verifying all 9 supported languages end-to-end, language-specific defect detection (`FAIL`/`PASS`/`MANUAL_REVIEW`/`NOT_EVALUATED`), invalid/empty/mismatched/oversized/binary rejections, zero network/Playwright execution, XSS escaping, unified PDF & JSON report metadata, and downstream Dashboard/Assistant/Remediation route health.
- **Live Headless Chromium Verification (`http://127.0.0.1:5058/scan`):** Verified dynamic dropdown synchronization for React JSX, safe static submission (`ALERTS: []`, `EXTERNAL_REQUESTS: []`, `CONSOLE_ERRORS: []`), visual layout (`screenshots/multi_lang_source_scan.png`), and PDF/JSON downloads.
- **Full Regression Suite (`.\venv\Scripts\python.exe -m unittest discover -s tests -v`):** **66 / 66 passed** (`OK` in `57.613s`, exit code `0`).

---

## 6. Known Limitations

- Static pattern analysis for React JSX/TSX, Vue, Svelte, Angular, JavaScript, TypeScript, and CSS cannot resolve dynamic runtime expressions, conditional component branches, spread attributes (`...props`), or full inherited CSS cascade styles.
- Standalone partial snippets omit surrounding document context (`<title>`, `<html lang>`, parent landmarks); automated static checks must not be interpreted as full W3C WCAG 2.2 Level AA conformance.
- Machine learning webpage risk models (V1 16-feature and Experimental V2 31-feature) remain `NOT_APPLICABLE` for non-HTML source code to prevent fabricating missing DOM measurements. Use **Live Website URL** mode on the running site for complete evaluation.
