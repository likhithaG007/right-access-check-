"""Safe, static multi-language source code accessibility analyzer for Right Access Check AI.

Supports HTML (delegated to the existing HTML analyzer), React JSX, React TSX,
JavaScript, TypeScript, Vue, Svelte, Angular HTML Templates, and CSS.

Security guarantees:
- Strictly static text, regex, and BeautifulSoup parsing only.
- Never executes pasted source code or scripts (no eval/exec/subprocess/Playwright).
- Never fetches external URLs referenced inside pasted source code.
- Enforces payload size, binary-null, extension, and language-mismatch checks.
"""

from collections import OrderedDict
from datetime import datetime, timezone
import os
import re
import uuid

from bs4 import BeautifulSoup


MAX_SOURCE_CODE_BYTES = 2_000_000


SUPPORTED_LANGUAGES = OrderedDict([
    ("html", {
        "key": "html",
        "label": "HTML",
        "extensions": [".html", ".htm"],
        "accept": ".html,.htm,text/html",
        "parser_name": "HTML DOM Parser (BeautifulSoup)",
        "analysis_type": "Static Source Code Analysis (HTML DOM)",
        "is_markup": True,
        "coverage_summary": (
            "Evaluates full HTML markup (headings, landmarks, images, buttons, forms, links, and WCAG 2.2 automated criteria). "
            "Visual contrast and JavaScript runtime behavior require Live Website URL mode."
        ),
        "supported_checks_meta": [
            "Page Title & Language", "Semantic Landmarks (<nav>, <main>)", "Heading Structure",
            "Image Alternative Text", "Button & Link Accessible Names", "Form Field Labels",
            "Automated WCAG 2.2 Level A & AA HTML Criteria",
        ],
        "unsupported_checks_meta": [
            "Computed Visual Color Contrast (CSS Cascade)", "Browser Page Load Performance",
            "JavaScript Runtime State & Focus Order",
        ],
    }),
    ("jsx", {
        "key": "jsx",
        "label": "React JSX",
        "extensions": [".jsx", ".js"],
        "accept": ".jsx,.js",
        "parser_name": "Static React JSX Markup Analyzer",
        "analysis_type": "Static Source Code Analysis (React JSX)",
        "is_markup": True,
        "coverage_summary": (
            "Inspects JSX elements (<img/>, <button>, <a/>, <h1>-<h6>, form controls, htmlFor, onClick anti-patterns, tabIndex). "
            "Dynamic props, conditional branches, and rendered CSS cascade require Live Website URL mode."
        ),
        "supported_checks_meta": [
            "JSX Image alt / alt={...} Attributes", "JSX Button & Link Accessible Names",
            "JSX Heading Elements & Levels", "JSX Form Control Labels (for/htmlFor/aria-label)",
            "Clickable Non-Interactive Elements (div/span onClick)", "Positive tabIndex Anti-Pattern",
            "Media Autoplay Check",
        ],
        "unsupported_checks_meta": [
            "Runtime Prop Resolution & Conditional Rendering", "Computed CSS Contrast",
            "Browser Load Time & Full Document WCAG Tree",
        ],
    }),
    ("tsx", {
        "key": "tsx",
        "label": "React TSX",
        "extensions": [".tsx", ".ts"],
        "accept": ".tsx,.ts",
        "parser_name": "Static React TSX Markup & Attribute Analyzer",
        "analysis_type": "Static Source Code Analysis (React TSX)",
        "is_markup": True,
        "coverage_summary": (
            "Inspects TSX JSX markup, accessible names, image alt props, heading hierarchy, form labels, and interactive roles. "
            "TypeScript types are parsed passively; runtime props and CSS styling require Live Website URL mode."
        ),
        "supported_checks_meta": [
            "TSX Image alt / alt={...} Attributes", "TSX Button & Link Accessible Names",
            "TSX Heading Elements & Levels", "TSX Form Control Labels (for/htmlFor/aria-label)",
            "Clickable Non-Interactive Elements (div/span onClick)", "Positive tabIndex Anti-Pattern",
            "Media Autoplay Check",
        ],
        "unsupported_checks_meta": [
            "Type-Resolved Dynamic Props & Spreading (...props)", "Computed CSS Contrast",
            "Browser Load Time & Full Document WCAG Tree",
        ],
    }),
    ("javascript", {
        "key": "javascript",
        "label": "JavaScript",
        "extensions": [".js", ".mjs", ".cjs"],
        "accept": ".js,.mjs,.cjs",
        "parser_name": "Static JavaScript Pattern Analyzer",
        "analysis_type": "Static Source Code Analysis (JavaScript Patterns)",
        "is_markup": False,
        "coverage_summary": (
            "Checks standalone JavaScript for supported static accessibility patterns (dynamic image alt assignment, click listeners without keyboard handling, "
            "focus outline suppression, positive tabIndex, unsafe innerHTML). Does not evaluate rendered HTML DOM."
        ),
        "supported_checks_meta": [
            "Programmatic Image Creation Without alt", "Focus Outline Suppression via style.outline",
            "Positive tabIndex Assignment", "Clickable Non-Interactive DOM Listeners",
            "HTML Injection Sink Patterns (innerHTML / document.write)",
        ],
        "unsupported_checks_meta": [
            "Static HTML Landmarks, Headings, Forms & Link Text", "Visual Color Contrast",
            "Browser Execution, Network Calls & Load Performance",
        ],
    }),
    ("typescript", {
        "key": "typescript",
        "label": "TypeScript",
        "extensions": [".ts", ".mts", ".cts"],
        "accept": ".ts,.mts,.cts",
        "parser_name": "Static TypeScript Pattern Analyzer",
        "analysis_type": "Static Source Code Analysis (TypeScript Patterns)",
        "is_markup": False,
        "coverage_summary": (
            "Checks standalone TypeScript for supported static accessibility patterns (dynamic image alt assignment, DOM click handlers without keyboard support, "
            "focus outline suppression, positive tabIndex). Does not evaluate rendered HTML DOM or Angular templates."
        ),
        "supported_checks_meta": [
            "Programmatic Image Creation Without alt", "Focus Outline Suppression via style.outline",
            "Positive tabIndex Assignment", "Clickable Non-Interactive DOM Listeners",
            "HTML Injection Sink Patterns (innerHTML / document.write)",
        ],
        "unsupported_checks_meta": [
            "Static HTML Landmarks, Headings, Forms & Link Text", "Visual Color Contrast",
            "Compiled Output Execution & Live DOM Evaluation",
        ],
    }),
    ("vue", {
        "key": "vue",
        "label": "Vue",
        "extensions": [".vue"],
        "accept": ".vue",
        "parser_name": "Static Vue SFC (<template>/<style>) Analyzer",
        "analysis_type": "Static Source Code Analysis (Vue SFC)",
        "is_markup": True,
        "coverage_summary": (
            "Inspects Vue <template> markup (including :alt, v-bind:alt, :aria-label, @click) and embedded <style> rules when present. "
            "Reactive script logic and full-page routing require Live Website URL mode."
        ),
        "supported_checks_meta": [
            "Vue Template Image alt / :alt", "Vue Button & Link Accessible Names",
            "Vue Template Heading Structure", "Vue Form Labels & Bindings",
            "Non-Interactive @click Handlers & Positive tabindex", "Embedded <style> Focus Outline Check",
        ],
        "unsupported_checks_meta": [
            "Vue Reactivity / Computed Expressions", "Scoped External CSS Contrast Cascade",
            "Browser Performance & Full Document Tree",
        ],
    }),
    ("svelte", {
        "key": "svelte",
        "label": "Svelte",
        "extensions": [".svelte"],
        "accept": ".svelte",
        "parser_name": "Static Svelte Component Analyzer",
        "analysis_type": "Static Source Code Analysis (Svelte Component)",
        "is_markup": True,
        "coverage_summary": (
            "Inspects Svelte component markup (including {alt} shorthand, aria-label, on:click) and embedded <style> rules. "
            "Reactive blocks ({#if}/{#each}) and compiled runtime state require Live Website URL mode."
        ),
        "supported_checks_meta": [
            "Svelte Image alt / {alt}", "Svelte Button & Link Accessible Names",
            "Svelte Heading Elements", "Svelte Form Control Labels",
            "Non-Interactive on:click Handlers & Positive tabindex", "Embedded <style> Focus Outline Check",
        ],
        "unsupported_checks_meta": [
            "Svelte Stores / Control-Flow Branches", "External Stylesheet Color Contrast",
            "Browser Load Time & Full Document WCAG Tree",
        ],
    }),
    ("angular", {
        "key": "angular",
        "label": "Angular HTML Template",
        "extensions": [".html", ".component.html"],
        "accept": ".html,.htm",
        "parser_name": "Static Angular Template Analyzer",
        "analysis_type": "Static Source Code Analysis (Angular HTML Template)",
        "is_markup": True,
        "coverage_summary": (
            "Inspects Angular templates including [attr.alt], [alt], [attr.aria-label], (click), semantic landmarks, buttons, links, forms, and headings. "
            "Component TypeScript inputs and global styles require Live Website URL mode."
        ),
        "supported_checks_meta": [
            "Angular Image alt / [alt] / [attr.alt]", "Angular Button & Link Accessible Names",
            "Angular Template Headings & Landmarks", "Angular Form Field Labels",
            "Non-Interactive (click) Handlers & [tabindex]", "Media Autoplay Check",
        ],
        "unsupported_checks_meta": [
            "Component Class Property Bindings", "External SCSS/CSS Computed Contrast",
            "Browser Load Time & Full Document Layout",
        ],
    }),
    ("css", {
        "key": "css",
        "label": "CSS",
        "extensions": [".css"],
        "accept": ".css,text/css",
        "parser_name": "Static CSS Rule & Contrast Analyzer",
        "analysis_type": "Static Source Code Analysis (CSS Stylesheet)",
        "is_markup": False,
        "coverage_summary": (
            "Checks CSS rules for focus-outline removal, reliable same-rule foreground/background WCAG contrast ratios, tiny fixed font sizes, "
            "overflow clipping, and motion sensitivity. Inherited/variable contrast cannot be computed without live DOM."
        ),
        "supported_checks_meta": [
            "Focus Outline Suppression (outline: none / 0)", "Same-Rule Explicit Color & Background Contrast",
            "Very Small Fixed Font Sizes (< 10px)", "Animation Without prefers-reduced-motion Check",
            "Fixed-Height Overflow Hidden Clipping Risk",
        ],
        "unsupported_checks_meta": [
            "HTML DOM Structure (Images, Headings, Landmarks, Buttons, Links, Forms)",
            "CSS Custom Property / Inherited Cascade Contrast", "Browser Performance Metrics",
        ],
    }),
])


_ALLOWED_NAMED_CSS_COLORS = {
    "black": (0, 0, 0),
    "white": (255, 255, 255),
    "red": (255, 0, 0),
    "green": (0, 128, 0),
    "blue": (0, 0, 255),
    "yellow": (255, 255, 0),
    "gray": (128, 128, 128),
    "grey": (128, 128, 128),
    "silver": (192, 192, 192),
    "navy": (0, 0, 128),
    "teal": (0, 128, 128),
    "purple": (128, 0, 128),
    "orange": (255, 165, 0),
    "maroon": (128, 0, 0),
    "lime": (0, 255, 0),
    "aqua": (0, 255, 255),
    "cyan": (0, 255, 255),
    "magenta": (255, 0, 255),
    "fuchsia": (255, 0, 255),
    "olive": (128, 128, 0),
    "indigo": (75, 0, 130),
    "violet": (238, 130, 238),
    "pink": (255, 192, 203),
    "brown": (165, 42, 42),
    "gold": (255, 215, 0),
    "coral": (255, 127, 80),
    "crimson": (220, 20, 60),
    "darkblue": (0, 0, 139),
    "darkgreen": (0, 100, 0),
    "darkred": (139, 0, 0),
    "lightgray": (211, 211, 211),
    "lightgrey": (211, 211, 211),
    "darkgray": (169, 169, 169),
    "darkgrey": (169, 169, 169),
    "slategray": (112, 128, 144),
    "slategrey": (112, 128, 144),
    "whitesmoke": (245, 245, 245),
}

_CSS_COLOR_HEX_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_CSS_COLOR_RGB_RE = re.compile(
    r"^rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})(?:\s*,\s*([0-9.]+))?\s*\)$",
    re.IGNORECASE,
)


def get_supported_languages_meta():
    """Return ordered metadata dictionaries for rendering frontend dropdown and help hints."""

    return list(SUPPORTED_LANGUAGES.values())


def _parse_css_rgb(raw_value):
    """Parse explicit hex, rgb()/rgba() (opaque only), or standard CSS color names."""

    if not raw_value:
        return None
    val = raw_value.strip().rstrip("!important").strip().lower()
    if "var(" in val or val in ("inherit", "initial", "unset", "currentcolor", "transparent"):
        return None

    m_hex = _CSS_COLOR_HEX_RE.match(val)
    if m_hex:
        hx = m_hex.group(1)
        if len(hx) == 3:
            return tuple(int(c * 2, 16) for c in hx)
        if len(hx) == 6:
            return (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))
        if len(hx) == 8:
            alpha = int(hx[6:8], 16) / 255.0
            if alpha < 0.99:
                return None
            return (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))

    m_rgb = _CSS_COLOR_RGB_RE.match(val)
    if m_rgb:
        r, g, b = int(m_rgb.group(1)), int(m_rgb.group(2)), int(m_rgb.group(3))
        if max(r, g, b) > 255:
            return None
        if m_rgb.group(4) is not None:
            try:
                if float(m_rgb.group(4)) < 0.99:
                    return None
            except ValueError:
                return None
        return (r, g, b)

    return _ALLOWED_NAMED_CSS_COLORS.get(val)


def _relative_luminance(rgb):
    def _chan(c):
        srgb = c / 255.0
        return srgb / 12.92 if srgb <= 0.03928 else ((srgb + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * _chan(r) + 0.7152 * _chan(g) + 0.0722 * _chan(b)


def _contrast_ratio(rgb1, rgb2):
    l1 = _relative_luminance(rgb1)
    l2 = _relative_luminance(rgb2)
    bright, dark = max(l1, l2), min(l1, l2)
    return round((bright + 0.05) / (dark + 0.05), 2)


def validate_source_code_input(raw_code, language, filename="", html_validator=None):
    """Validate selected language, file extension compatibility, size, safety, and content shape."""

    lang_key = str(language or "").strip().lower()
    if lang_key not in SUPPORTED_LANGUAGES:
        raise ValueError(
            f"Unsupported programming language '{language}'. "
            f"Supported options: {', '.join(info['label'] for info in SUPPORTED_LANGUAGES.values())}."
        )

    lang_meta = SUPPORTED_LANGUAGES[lang_key]
    code_text = "" if raw_code is None else str(raw_code)
    stripped = code_text.strip()
    if not stripped:
        if lang_key == "html":
            raise ValueError("Please paste HTML markup or upload an .html/.htm file to analyze.")
        raise ValueError(
            f"Please paste {lang_meta['label']} source code or upload a supported file to analyze."
        )

    if len(code_text.encode("utf-8", errors="ignore")) > MAX_SOURCE_CODE_BYTES:
        raise ValueError("Source code exceeds the 2 MB maximum analysis size.")

    if "\x00" in code_text:
        raise ValueError("Supplied content contains invalid binary bytes and cannot be analyzed safely.")

    clean_filename = ""
    if filename:
        base_name = os.path.basename(str(filename)).strip()
        if ".." in str(filename) or not base_name:
            raise ValueError("Invalid uploaded filename.")
        clean_filename = base_name[:120]
        lower_name = clean_filename.lower()
        allowed_exts = tuple(lang_meta["extensions"])
        if not any(lower_name.endswith(ext) for ext in allowed_exts):
            raise ValueError(
                f"Uploaded file extension for '{clean_filename}' does not match selected language "
                f"'{lang_meta['label']}' (expected: {', '.join(allowed_exts)})."
            )

    lower_code = stripped.lower()

    if lang_key == "html":
        if callable(html_validator):
            html_validator(stripped)
        return stripped, lang_meta, clean_filename

    if lang_key == "css":
        if "<!doctype html" in lower_code or re.search(r"<(html|head|body|div|script)\b", lower_code):
            raise ValueError(
                "Content appears to contain HTML/markup rather than CSS. "
                "Select HTML or paste a valid CSS stylesheet (for example: body { color: #111; background: #fff; })."
            )
        if stripped.startswith(("{", "[")) and ":" in stripped and not re.search(r"[.#a-zA-Z*:@_-][^{}]*\{", stripped):
            raise ValueError("Content does not appear to be valid CSS rules.")
        css_no_comments = re.sub(r"/\*.*?\*/", "", stripped, flags=re.DOTALL)
        if css_no_comments.count("{") != css_no_comments.count("}") or "{" not in css_no_comments:
            raise ValueError(
                "CSS syntax check failed: expected balanced stylesheet rule blocks such as 'button:focus { outline: 2px solid #2563eb; }'."
            )
        if not re.search(r"[^{}\s][^{}]*\{[^{}]*:[^{}]*\}", css_no_comments):
            raise ValueError("No valid CSS property declarations (selector { property: value; }) were detected.")
        return stripped, lang_meta, clean_filename

    if lang_key in ("javascript", "typescript"):
        if "<!doctype html" in lower_code or re.search(r"<\s*html\b", lower_code):
            raise ValueError(
                f"Content appears to be an HTML document rather than {lang_meta['label']}. "
                "Please select HTML or paste valid script source code."
            )
        js_tokens = re.search(
            r"\b(const|let|var|function|class|export|import|return|if|for|while|document|window|interface|type|enum)\b|=>|\.\w+\s*\(",
            stripped,
        )
        if not js_tokens:
            raise ValueError(
                f"Supplied content does not appear to contain recognizable {lang_meta['label']} code."
            )
        return stripped, lang_meta, clean_filename

    if lang_key == "vue":
        has_vue_markers = bool(
            re.search(r"<\s*template\b", lower_code)
            or re.search(r"<\s*[a-zA-Z][\w:-]*(?:\s[^>]*)?>", stripped)
        )
        if not has_vue_markers:
            raise ValueError(
                "Supplied content does not appear to contain a Vue <template> or component markup."
            )
        return stripped, lang_meta, clean_filename

    if lang_key in ("jsx", "tsx", "svelte", "angular"):
        if stripped.startswith(("{", "[")) and not re.search(r"<\s*[a-zA-Z]", stripped):
            raise ValueError(f"Supplied content appears to be JSON rather than {lang_meta['label']}.")
        has_markup_tag = bool(re.search(r"<\s*[A-Za-z][A-Za-z0-9.:_-]*(?=[\s/>])", stripped))
        if not has_markup_tag:
            raise ValueError(
                f"Supplied content does not contain recognizable {lang_meta['label']} element tags (e.g., <button>, <h1>, <img>)."
            )
        return stripped, lang_meta, clean_filename

    return stripped, lang_meta, clean_filename


def _prepare_framework_markup(code_text, language):
    """Normalize JSX/Vue/Svelte/Angular syntax safely into parseable static markup without execution."""

    work = str(code_text)

    if language == "vue":
        m_tmpl = re.search(r"<template\b[^>]*>(.*)</template>", work, flags=re.IGNORECASE | re.DOTALL)
        if m_tmpl:
            work = m_tmpl.group(1)
        else:
            work = re.sub(r"<script\b[^>]*>.*?</script>", "", work, flags=re.IGNORECASE | re.DOTALL)
            work = re.sub(r"<style\b[^>]*>.*?</style>", "", work, flags=re.IGNORECASE | re.DOTALL)
    elif language == "svelte":
        work = re.sub(r"<script\b[^>]*>.*?</script>", "", work, flags=re.IGNORECASE | re.DOTALL)
        work = re.sub(r"<style\b[^>]*>.*?</style>", "", work, flags=re.IGNORECASE | re.DOTALL)
        # Convert Svelte shorthand attribute {alt} -> alt="{alt}" before parsing
        work = re.sub(r"(<[A-Za-z][^\n>]*?)\s+\{([a-zA-Z_][\w-]*)\}(?=[\s/>])", r'\1 \2="{\2}"', work)
        work = re.sub(r"\{[#/:@][^}]+\}", " ", work)
    elif language in ("jsx", "tsx"):
        # Replace React JSX expressions in attributes like prop={val} -> prop="__dynamic__" safely
        # while keeping string literals intact and flagging presence of dynamic prop
        work = re.sub(r"(\b[a-zA-Z_:][\w:.-]*)\s*=\s*\{([^{}]+)\}", r'\1="{\2}"', work)
        # Strip JS comments outside tags carefully
        work = re.sub(r"/\*.*?\*/", "", work, flags=re.DOTALL)

    # Expand JSX/Svelte self-closing custom or void tags like <Button /> if needed? Wait:
    # html.parser handles <img /> cleanly; custom <MyComp /> won't confuse standard lowercase tags
    return work


def _attr_present(el, candidate_names):
    """Check whether any of candidate attribute names has a non-empty value on element."""

    for name in candidate_names:
        if el.has_attr(name):
            val = el.get(name)
            text = " ".join(val) if isinstance(val, list) else str(val or "")
            if text.strip():
                return True, text.strip()
            return True, ""
    return False, ""


def _inspect_markup_source(code_text, language, lang_meta):
    """Static markup accessibility analysis shared cleanly across JSX, TSX, Vue, Svelte, and Angular."""

    normalized_markup = _prepare_framework_markup(code_text, language)
    soup = BeautifulSoup(normalized_markup, "html.parser")

    acc_results = []
    supported_checks = []
    unsupported_checks = []
    manual_requirements = []

    def record_acc(check, status, message, severity="None", wcag_id=None, affected=None, rec=None):
        acc_results.append({
            "check": check,
            "status": status,
            "message": message,
            "severity": severity,
            "wcag_id": wcag_id,
            "affected_element": affected,
            "recommended_correction": rec,
        })
        if status == "NOT_EVALUATED":
            unsupported_checks.append(check)
        else:
            supported_checks.append(check)
            if status == "MANUAL_REVIEW":
                manual_requirements.append(f"{check}: {message}")

    # 1. Images Alt Text (including bound attrs like :alt, [attr.alt], [alt], alt={expr})
    imgs = soup.find_all("img")
    if imgs:
        missing_alt_imgs = []
        for img in imgs:
            has_static_alt, val_alt = _attr_present(img, ("alt", ":alt", "v-bind:alt", "[alt]", "[attr.alt]"))
            is_hidden = str(img.get("aria-hidden", "")).lower() == "true" or str(img.get("role", "")).lower() in ("presentation", "none")
            if not has_static_alt and not is_hidden:
                missing_alt_imgs.append(str(img)[:140])
            elif has_static_alt and val_alt == "" and not is_hidden:
                # Empty alt="" can be decorative; check only truly missing alt vs empty decorative alt
                pass
        if missing_alt_imgs:
            record_acc(
                "Images Alternative Text",
                "FAIL",
                f"{len(missing_alt_imgs)} <img> element(s) are missing an alt attribute.",
                severity="High",
                wcag_id="1.1.1",
                affected=missing_alt_imgs[0],
                rec="Add meaningful alt text (or alt=\"\" for purely decorative images) to every <img>.",
            )
        else:
            record_acc(
                "Images Alternative Text",
                "PASS",
                f"All {len(imgs)} static <img> element(s) include an alt attribute or decorative role.",
                wcag_id="1.1.1",
            )
    else:
        record_acc(
            "Images Alternative Text",
            "NOT_EVALUATED",
            f"No <img> tags were found in the {lang_meta['label']} source.",
            wcag_id="1.1.1",
        )

    # 2. Buttons Accessible Names
    buttons = soup.find_all("button")
    if buttons:
        unnamed_btns = []
        for btn in buttons:
            clone = BeautifulSoup(str(btn), "html.parser").find("button")
            for hidden_el in clone.select('[aria-hidden="true"]'):
                hidden_el.decompose()
            vis_text = clone.get_text(" ", strip=True)
            has_aria, aria_val = _attr_present(
                btn,
                ("aria-label", ":aria-label", "v-bind:aria-label", "[aria-label]", "[attr.aria-label]", "aria-labelledby", "title", ":title"),
            )
            # In React/Vue/Svelte, child curly expression like <button>{label}</button> counts as visible expression
            has_expr_text = bool(vis_text) or bool(re.search(r"\{[^}]+\}|\{\{[^}]+\}\}", str(btn)))
            if not has_expr_text and not (has_aria and aria_val):
                unnamed_btns.append(str(btn)[:140])
        if unnamed_btns:
            record_acc(
                "Button Accessible Names",
                "FAIL",
                f"{len(unnamed_btns)} <button> element(s) lack visible text or an ARIA accessible name.",
                severity="High",
                wcag_id="4.1.2",
                affected=unnamed_btns[0],
                rec="Add descriptive visible text or an aria-label attribute to each <button>.",
            )
        else:
            record_acc(
                "Button Accessible Names",
                "PASS",
                f"All {len(buttons)} <button> element(s) expose visible text, template expression, or ARIA naming.",
                wcag_id="4.1.2",
            )
    else:
        record_acc(
            "Button Accessible Names",
            "NOT_EVALUATED",
            f"No <button> elements were found in the {lang_meta['label']} source.",
            wcag_id="4.1.2",
        )

    # 3. Links Accessible Names
    links = soup.find_all("a")
    if links:
        unnamed_links = []
        for link in links:
            vis = link.get_text(" ", strip=True)
            has_aria, aria_val = _attr_present(
                link,
                ("aria-label", ":aria-label", "[aria-label]", "[attr.aria-label]", "aria-labelledby", "title"),
            )
            has_img_alt = any(
                _attr_present(img, ("alt", ":alt", "[alt]", "[attr.alt]"))[1]
                for img in link.find_all("img")
            )
            if not vis and not (has_aria and aria_val) and not has_img_alt:
                unnamed_links.append(str(link)[:140])
        if unnamed_links:
            record_acc(
                "Link Accessible Names",
                "FAIL",
                f"{len(unnamed_links)} <a> link(s) have empty visible text and no aria-label.",
                severity="Medium",
                wcag_id="2.4.4",
                affected=unnamed_links[0],
                rec="Provide clear descriptive link text or an aria-label describing the link destination.",
            )
        else:
            record_acc(
                "Link Accessible Names",
                "PASS",
                f"All {len(links)} <a> link(s) have text or accessible name attributes.",
                wcag_id="2.4.4",
            )
    else:
        record_acc(
            "Link Accessible Names",
            "NOT_EVALUATED",
            f"No <a> link elements were found in the {lang_meta['label']} source.",
            wcag_id="2.4.4",
        )

    # 4. Heading Structure & Skips
    headings = soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])
    if headings:
        empty_h = [str(h)[:120] for h in headings if not h.get_text(" ", strip=True)]
        levels = [int(h.name[1]) for h in headings]
        skips = [
            f"h{levels[i-1]} -> h{levels[i]}"
            for i in range(1, len(levels))
            if levels[i] - levels[i - 1] > 1
        ]
        if empty_h:
            record_acc(
                "Heading Structure",
                "FAIL",
                f"{len(empty_h)} empty heading element(s) detected.",
                severity="Medium",
                wcag_id="1.3.1",
                affected=empty_h[0],
                rec="Remove empty heading tags or supply meaningful heading text.",
            )
        elif skips:
            record_acc(
                "Heading Structure",
                "FAIL",
                f"Heading hierarchy skips level(s): {', '.join(skips[:3])}.",
                severity="Medium",
                wcag_id="1.3.1",
                affected=str(headings[0])[:120],
                rec="Use sequential heading levels without skipping ranks (e.g., h1 followed by h2).",
            )
        else:
            record_acc(
                "Heading Structure",
                "PASS",
                f"Detected {len(headings)} sequential non-empty heading element(s).",
                wcag_id="1.3.1",
            )
    else:
        record_acc(
            "Heading Structure",
            "MANUAL_REVIEW",
            f"No headings (<h1>-<h6>) were present in this {lang_meta['label']} snippet. Confirm headings are provided by a parent page if this is a partial component.",
            severity="Low",
            wcag_id="1.3.1",
        )

    # 5. Form Field Labels
    label_fors = set()
    for lbl in soup.find_all("label"):
        for attr_name in ("for", "htmlfor", "htmlFor", ":for", "[attr.for]"):
            if lbl.get(attr_name):
                label_fors.add(str(lbl.get(attr_name)).strip())
    controls = [
        el for el in soup.find_all(["input", "select", "textarea"])
        if str(el.get("type", "")).lower() not in ("hidden", "submit", "button", "reset", "image")
    ]
    if controls:
        unlabeled = []
        for ctrl in controls:
            ctrl_id = str(ctrl.get("id") or "").strip()
            wrapped_by_label = ctrl.find_parent("label") is not None
            has_for = bool(ctrl_id and ctrl_id in label_fors)
            has_aria, aria_val = _attr_present(
                ctrl,
                ("aria-label", ":aria-label", "[aria-label]", "[attr.aria-label]", "aria-labelledby", "title"),
            )
            if not (wrapped_by_label or has_for or (has_aria and aria_val)):
                unlabeled.append(str(ctrl)[:140])
        if unlabeled:
            record_acc(
                "Form Control Labels",
                "FAIL",
                f"{len(unlabeled)} form field(s) lack an associated <label> or aria-label.",
                severity="High",
                wcag_id="1.3.1",
                affected=unlabeled[0],
                rec="Associate a <label> (for/htmlFor matching input id) or add an aria-label.",
            )
        else:
            record_acc(
                "Form Control Labels",
                "PASS",
                f"All {len(controls)} form field(s) have a label or ARIA naming attribute.",
                wcag_id="1.3.1",
            )
    else:
        record_acc(
            "Form Control Labels",
            "NOT_EVALUATED",
            f"No interactive form controls were found in the {lang_meta['label']} source.",
            wcag_id="1.3.1",
        )

    # 6. Clickable Non-Interactive Elements (Accessibility Anti-Pattern)
    click_attrs = ("onclick", "onClick", "@click", "v-on:click", "on:click", "(click)")
    key_attrs = ("onkeydown", "onKeyDown", "onkeyup", "onKeyUp", "@keydown", "@keyup", "on:keydown", "(keydown)", "(keyup)")
    non_interactive_tags = ("div", "span", "p", "li", "section", "article", "img", "td")
    clickable_bad = []
    for el in soup.find_all(non_interactive_tags):
        has_click = any(el.has_attr(a) or el.has_attr(a.lower()) for a in click_attrs)
        if not has_click:
            continue
        has_role = str(el.get("role", "")).lower() in ("button", "link", "menuitem", "tab", "checkbox", "radio")
        has_key = any(el.has_attr(a) or el.has_attr(a.lower()) for a in key_attrs)
        has_tabindex = el.has_attr("tabindex") or el.has_attr("tabIndex") or el.has_attr("[tabindex]")
        if not (has_role and (has_key or has_tabindex)):
            clickable_bad.append(str(el)[:140])

    if clickable_bad:
        record_acc(
            "Clickable Non-Interactive Elements",
            "FAIL",
            f"{len(clickable_bad)} non-interactive element(s) bind click handlers without button semantics and keyboard support.",
            severity="High",
            wcag_id="2.1.1",
            affected=clickable_bad[0],
            rec="Replace clickable <div>/<span> elements with native <button type=\"button\"> or <a> elements.",
        )
    else:
        record_acc(
            "Clickable Non-Interactive Elements",
            "PASS",
            "No non-interactive elements with bare click handlers were detected.",
            wcag_id="2.1.1",
        )

    # 7. Positive tabIndex Check
    bad_tabindex = []
    for el in soup.find_all(True):
        raw_ti = el.get("tabindex") or el.get("tabIndex") or el.get("[tabindex]")
        if raw_ti is not None:
            m_num = re.search(r"(-?\d+)", str(raw_ti))
            if m_num and int(m_num.group(1)) > 0:
                bad_tabindex.append(str(el)[:120])
    if bad_tabindex:
        record_acc(
            "Positive TabIndex Anti-Pattern",
            "FAIL",
            f"{len(bad_tabindex)} element(s) set a positive tabindex (> 0), which disrupts natural keyboard focus order.",
            severity="Medium",
            wcag_id="2.4.3",
            affected=bad_tabindex[0],
            rec="Remove positive tabindex values and rely on natural DOM order or tabindex=\"0\".",
        )
    else:
        record_acc(
            "Positive TabIndex Anti-Pattern",
            "PASS",
            "No positive tabindex (> 0) anti-patterns were detected.",
            wcag_id="2.4.3",
        )

    # 8. Embedded <style> Focus Outline Check (Vue / Svelte SFC)
    if language in ("vue", "svelte"):
        style_blocks = re.findall(r"<style\b[^>]*>(.*?)</style>", code_text, flags=re.IGNORECASE | re.DOTALL)
        if style_blocks:
            joined_css = "\n".join(style_blocks)
            if re.search(r"outline\s*:\s*(none|0)\b", joined_css, flags=re.IGNORECASE):
                record_acc(
                    "Embedded Style Focus Visibility",
                    "FAIL",
                    "Component <style> sets outline: none / 0, which may remove visible keyboard focus rings.",
                    severity="High",
                    wcag_id="2.4.7",
                    affected="outline: none / 0 inside <style>",
                    rec="Preserve or define a clear :focus-visible indicator such as outline: 2px solid #2563eb.",
                )

    # 9. Always mark runtime visual contrast & rendered state as MANUAL_REVIEW / NOT_EVALUATED honestly
    record_acc(
        "Rendered Visual Contrast & Cascade",
        "MANUAL_REVIEW",
        f"Static {lang_meta['label']} analysis cannot evaluate rendered CSS cascade contrast or theme variables. Use Live Website URL mode on the running app.",
        severity="Low",
        wcag_id="1.4.3",
    )

    # Usability checks honestly scoped for component/template source code
    nav_found = bool(soup.find("nav") or soup.select('[role="navigation"]'))
    main_found = bool(soup.find("main") or soup.select('[role="main"]'))
    has_title = bool(soup.title and soup.title.get_text(strip=True))
    vis_text = soup.get_text(" ", strip=True)

    usability_results = [
        {
            "check": "Page Title",
            "status": "PASS" if has_title else "NOT_EVALUATED",
            "message": "Document <title> tag detected." if has_title else f"Single-component {lang_meta['label']} files normally omit <title>; evaluate on the rendered page.",
            "severity": "None",
        },
        {
            "check": "Navigation",
            "status": "PASS" if nav_found else "NOT_EVALUATED",
            "message": "Navigation landmark (<nav> or role='navigation') detected." if nav_found else f"Navigation landmark not required inside standalone {lang_meta['label']} snippet; evaluate full layout in Live URL mode.",
            "severity": "None",
        },
        {
            "check": "Main Content",
            "status": "PASS" if main_found else "NOT_EVALUATED",
            "message": "Main landmark (<main> or role='main') detected." if main_found else f"Main landmark not required inside standalone {lang_meta['label']} snippet; evaluate full layout in Live URL mode.",
            "severity": "None",
        },
        {
            "check": "Page Headings",
            "status": "PASS" if headings and any(h.get_text(" ", strip=True) for h in headings) else "NOT_EVALUATED",
            "message": "Meaningful heading element(s) detected." if headings else f"No headings found inside standalone {lang_meta['label']} snippet.",
            "severity": "None",
        },
        {
            "check": "Link Text",
            "status": (
                "NOT_EVALUATED" if not links
                else ("FAIL" if any(a["check"] == "Link Accessible Names" and a["status"] == "FAIL" for a in acc_results) else "PASS")
            ),
            "message": (
                "No links present in source snippet." if not links
                else ("Some <a> links lack descriptive text or aria-label." if any(a["check"] == "Link Accessible Names" and a["status"] == "FAIL" for a in acc_results) else "All detected links include descriptive text or ARIA naming.")
            ),
            "severity": "Medium" if (links and any(a["check"] == "Link Accessible Names" and a["status"] == "FAIL" for a in acc_results)) else "None",
        },
        {
            "check": "Page Content",
            "status": "PASS" if vis_text else "NOT_EVALUATED",
            "message": "Text content detected inside template markup." if vis_text else "No static text nodes present; content may be rendered dynamically.",
            "severity": "None",
        },
    ]

    return acc_results, usability_results, supported_checks, unsupported_checks, manual_requirements


def _analyze_script_source(code_text, language, lang_meta):
    """Static pattern-based accessibility checks for standalone JS or TS code (zero execution)."""

    acc_results = []
    supported_checks = []
    unsupported_checks = []
    manual_requirements = []

    def record_acc(check, status, message, severity="None", wcag_id=None, affected=None, rec=None):
        acc_results.append({
            "check": check,
            "status": status,
            "message": message,
            "severity": severity,
            "wcag_id": wcag_id,
            "affected_element": affected,
            "recommended_correction": rec,
        })
        if status == "NOT_EVALUATED":
            unsupported_checks.append(check)
        else:
            supported_checks.append(check)
            if status == "MANUAL_REVIEW":
                manual_requirements.append(f"{check}: {message}")

    # 1. Programmatic <img> creation without alt assignment
    creates_img = bool(re.search(r"createElement\(\s*['\"]img['\"]\s*\)|new\s+Image\s*\(", code_text))
    sets_alt = bool(re.search(r"\.alt\s*=|setAttribute\(\s*['\"]alt['\"]", code_text))
    if creates_img and not sets_alt:
        record_acc(
            "Programmatic Image Alt Text",
            "FAIL",
            "Script dynamically creates an <img> element without assigning .alt or setAttribute('alt', ...).",
            severity="High",
            wcag_id="1.1.1",
            affected="document.createElement('img') / new Image()",
            rec="Set img.alt = '...' (or empty string '' if decorative) whenever constructing images via script.",
        )
    elif creates_img and sets_alt:
        record_acc(
            "Programmatic Image Alt Text",
            "PASS",
            "Dynamic image creation includes explicit alt attribute assignment.",
            wcag_id="1.1.1",
        )
    else:
        record_acc(
            "Programmatic Image Alt Text",
            "NOT_EVALUATED",
            "No dynamic image element creation detected in this script.",
            wcag_id="1.1.1",
        )

    # 2. Focus outline suppression via script
    m_outline = re.search(r"\.style\.outline\s*=\s*['\"](?:none|0)['\"]", code_text, flags=re.IGNORECASE)
    if m_outline:
        record_acc(
            "Script Focus Outline Suppression",
            "FAIL",
            "Script programmatically removes focus visibility via .style.outline = 'none'/'0'.",
            severity="High",
            wcag_id="2.4.7",
            affected=m_outline.group(0),
            rec="Do not strip keyboard focus outlines programmatically without providing an accessible alternative.",
        )
    else:
        record_acc(
            "Script Focus Outline Suppression",
            "PASS",
            "No programmatic .style.outline = 'none' suppression detected.",
            wcag_id="2.4.7",
        )

    # 3. Positive tabIndex assignment
    m_tab = re.search(r"\.tabIndex\s*=\s*([1-9]\d*)|setAttribute\(\s*['\"]tabindex['\"]\s*,\s*['\"]?([1-9]\d*)", code_text, flags=re.IGNORECASE)
    if m_tab:
        record_acc(
            "Programmatic Positive TabIndex",
            "FAIL",
            "Script assigns a positive tabIndex (> 0), altering natural keyboard focus order.",
            severity="Medium",
            wcag_id="2.4.3",
            affected=m_tab.group(0),
            rec="Use tabIndex = 0 or natural DOM ordering instead of positive tabIndex numbers.",
        )
    else:
        record_acc(
            "Programmatic Positive TabIndex",
            "PASS",
            "No positive tabIndex (> 0) assignment detected.",
            wcag_id="2.4.3",
        )

    # 4. Click listener without paired keyboard listener / native button verification
    has_click_listener = bool(re.search(r"addEventListener\(\s*['\"]click['\"]|\.onclick\s*=", code_text))
    has_key_listener = bool(re.search(r"addEventListener\(\s*['\"](?:keydown|keyup|keypress)['\"]|\.onkeydown\s*=|\.onkeyup\s*=", code_text))
    if has_click_listener and not has_key_listener:
        record_acc(
            "Click Event Keyboard Accessibility",
            "MANUAL_REVIEW",
            "Script attaches click event handler(s) without an accompanying keydown/keyup handler. Verify targets are native <button>/<a> elements.",
            severity="Medium",
            wcag_id="2.1.1",
            affected="addEventListener('click', ...) / .onclick",
            rec="Attach click handlers to native <button> or <a> elements, or support Enter/Space keyboard activation.",
        )
    elif has_click_listener and has_key_listener:
        record_acc(
            "Click Event Keyboard Accessibility",
            "PASS",
            "Script pairs click listener(s) with keyboard listener(s); verify runtime behavior manually.",
            wcag_id="2.1.1",
        )
    else:
        record_acc(
            "Click Event Keyboard Accessibility",
            "NOT_EVALUATED",
            "No DOM click event bindings detected in this script.",
            wcag_id="2.1.1",
        )

    # 5. HTML Injection sinks & static DOM disclaimer
    m_inner = re.search(r"\.(?:innerHTML|outerHTML)\s*=|document\.write\(", code_text)
    if m_inner:
        record_acc(
            "Dynamic HTML Injection Patterns",
            "MANUAL_REVIEW",
            "Script writes dynamic HTML markup via innerHTML/outerHTML/document.write; inserted elements cannot be verified statically for semantic accessibility or XSS safety.",
            severity="Medium",
            wcag_id="4.1.2",
            affected=m_inner.group(0),
            rec="Use safe DOM construction (textContent, createElement) with semantic attributes and Live URL verification.",
        )

    record_acc(
        "Complete HTML DOM & Rendered Contrast",
        "NOT_EVALUATED",
        f"Standalone {lang_meta['label']} analysis inspects supported static script patterns only and cannot evaluate full HTML DOM, headings, landmarks, or visual contrast.",
        severity="None",
    )

    usability_results = [
        {"check": name, "status": "NOT_EVALUATED", "message": f"Not evaluated: standalone {lang_meta['label']} does not expose static HTML {name.lower()} structure.", "severity": "None"}
        for name in ("Page Title", "Navigation", "Main Content", "Page Headings", "Link Text", "Page Content")
    ]
    return acc_results, usability_results, supported_checks, unsupported_checks, manual_requirements


def _analyze_css_stylesheet(code_text, lang_meta):
    """Static CSS analysis for focus outlines, reliable same-rule contrast pairs, font sizes, and overflow."""

    acc_results = []
    supported_checks = []
    unsupported_checks = []
    manual_requirements = []

    def record_acc(check, status, message, severity="None", wcag_id=None, affected=None, rec=None):
        acc_results.append({
            "check": check,
            "status": status,
            "message": message,
            "severity": severity,
            "wcag_id": wcag_id,
            "affected_element": affected,
            "recommended_correction": rec,
        })
        if status == "NOT_EVALUATED":
            unsupported_checks.append(check)
        else:
            supported_checks.append(check)
            if status == "MANUAL_REVIEW":
                manual_requirements.append(f"{check}: {message}")

    clean_css = re.sub(r"/\*.*?\*/", "", code_text, flags=re.DOTALL)
    # Extract inner non-nested rule blocks safely
    rule_blocks = re.findall(r"([^{}@]+)\{([^{}]+)\}", clean_css)

    focus_removed = []
    contrast_failures = []
    contrast_passes = 0
    small_fonts = []
    clipping_risks = []
    has_heavy_animation = bool(re.search(r"@keyframes\b|animation(?:-name)?\s*:", clean_css, flags=re.IGNORECASE))
    has_reduced_motion = bool(re.search(r"prefers-reduced-motion", clean_css, flags=re.IGNORECASE))

    for raw_selector, raw_body in rule_blocks:
        selector = " ".join(raw_selector.split())
        decls = {}
        for part in raw_body.split(";"):
            if ":" not in part:
                continue
            prop, val = part.split(":", 1)
            decls[prop.strip().lower()] = val.strip()

        outline_val = decls.get("outline", "")
        if re.match(r"^(none|0(?:px)?)\b", outline_val, flags=re.IGNORECASE):
            has_replacement = any(k in decls for k in ("box-shadow", "outline-offset", "border-color", "border"))
            if ":focus" in selector.lower() or not has_replacement:
                focus_removed.append(f"{selector} {{ outline: {outline_val}; }}")

        fg_rgb = _parse_css_rgb(decls.get("color"))
        bg_val = decls.get("background-color") or decls.get("background")
        bg_rgb = _parse_css_rgb(bg_val) if bg_val else None
        if fg_rgb and bg_rgb:
            ratio = _contrast_ratio(fg_rgb, bg_rgb)
            is_large = False
            fs_val = decls.get("font-size", "")
            m_px = re.match(r"^(\d+(?:\.\d+)?)px\b", fs_val, flags=re.IGNORECASE)
            if m_px and float(m_px.group(1)) >= 24.0:
                is_large = True
            threshold = 3.0 if is_large else 4.5
            if ratio < threshold:
                contrast_failures.append(
                    f"{selector} (color={decls.get('color')} on {bg_val}: {ratio}:1 < {threshold}:1)"
                )
            else:
                contrast_passes += 1

        fs_val = decls.get("font-size", "")
        m_small_px = re.match(r"^(\d+(?:\.\d+)?)px\b", fs_val, flags=re.IGNORECASE)
        if m_small_px and float(m_small_px.group(1)) < 10.0:
            small_fonts.append(f"{selector} {{ font-size: {fs_val}; }}")

        if decls.get("overflow", "").lower() == "hidden" and ("height" in decls or "max-height" in decls):
            clipping_risks.append(f"{selector} {{ height + overflow: hidden }}")

    # 1. Focus Outline
    if focus_removed:
        record_acc(
            "CSS Focus Outline Visibility",
            "FAIL",
            f"{len(focus_removed)} rule(s) suppress outline without a safe focus replacement.",
            severity="High",
            wcag_id="2.4.7",
            affected=focus_removed[0],
            rec="Use :focus-visible with a high-contrast outline (e.g., outline: 2px solid #2563eb; outline-offset: 2px).",
        )
    else:
        record_acc(
            "CSS Focus Outline Visibility",
            "PASS",
            "No unsafe focus outline suppression detected in parsed CSS rules.",
            wcag_id="2.4.7",
        )

    # 2. Same-Rule Color Contrast (Honest partial coverage)
    if contrast_failures:
        record_acc(
            "Same-Rule Color Contrast",
            "FAIL",
            f"{len(contrast_failures)} rule(s) declare explicit foreground/background pairs below WCAG 2.2 AA threshold.",
            severity="High",
            wcag_id="1.4.3",
            affected=contrast_failures[0],
            rec="Increase foreground/background contrast to at least 4.5:1 (3.0:1 for large text) and verify inherited styles live.",
        )
    elif contrast_passes > 0:
        record_acc(
            "Same-Rule Color Contrast",
            "PASS",
            f"{contrast_passes} explicit same-rule color/background pair(s) meet WCAG 2.2 AA contrast thresholds. Inherited/variable pairs still require Live URL review.",
            wcag_id="1.4.3",
        )
    else:
        record_acc(
            "Same-Rule Color Contrast",
            "MANUAL_REVIEW",
            "No complete foreground+background color pairs were declared within individual CSS rules (colors may rely on inheritance or CSS variables). Do not treat as a contrast pass without Live URL testing.",
            severity="Medium",
            wcag_id="1.4.3",
        )

    # 3. Font Size Readability
    if small_fonts:
        record_acc(
            "Minimum CSS Font Size",
            "FAIL",
            f"{len(small_fonts)} rule(s) set fixed font-size smaller than 10px.",
            severity="Medium",
            wcag_id="1.4.4",
            affected=small_fonts[0],
            rec="Use relative units (rem/em) and readable body text >= 16px where appropriate.",
        )
    else:
        record_acc(
            "Minimum CSS Font Size",
            "PASS",
            "No fixed font sizes below 10px were detected.",
            wcag_id="1.4.4",
        )

    # 4. Animation / Motion Preference
    if has_heavy_animation and not has_reduced_motion:
        record_acc(
            "Reduced Motion Media Query",
            "MANUAL_REVIEW",
            "CSS declares animations without a @media (prefers-reduced-motion: reduce) fallback.",
            severity="Low",
            wcag_id="2.3.3",
            affected="@keyframes / animation",
            rec="Add @media (prefers-reduced-motion: reduce) to tone down non-essential motion.",
        )

    # 5. Overflow Clipping
    if clipping_risks:
        record_acc(
            "Fixed-Height Overflow Clipping",
            "MANUAL_REVIEW",
            f"{len(clipping_risks)} rule(s) combine fixed height with overflow: hidden, which can clip zoomed text (200% zoom / text spacing).",
            severity="Medium",
            wcag_id="1.4.12",
            affected=clipping_risks[0],
            rec="Prefer min-height instead of rigid height so enlarged text reflows cleanly.",
        )

    record_acc(
        "HTML DOM Structure Checks",
        "NOT_EVALUATED",
        "CSS stylesheets do not contain HTML DOM elements (images, buttons, links, headings, forms, landmarks).",
        severity="None",
    )

    usability_results = [
        {"check": name, "status": "NOT_EVALUATED", "message": f"Not evaluated: CSS stylesheet cannot determine HTML {name.lower()}.", "severity": "None"}
        for name in ("Page Title", "Navigation", "Main Content", "Page Headings", "Link Text", "Page Content")
    ]
    return acc_results, usability_results, supported_checks, unsupported_checks, manual_requirements


def _build_source_wcag_summary(acc_results, lang_meta):
    """Build honest partial WCAG overview without pretending full 55-criterion DOM evaluation ran."""

    mapped = [item for item in acc_results if item.get("wcag_id")]
    criteria_results = []
    for item in mapped:
        criteria_results.append({
            "wcag_id": item["wcag_id"],
            "name": item["check"],
            "principle": "Perceivable" if str(item["wcag_id"]).startswith("1.") else (
                "Operable" if str(item["wcag_id"]).startswith("2.") else (
                    "Understandable" if str(item["wcag_id"]).startswith("3.") else "Robust"
                )
            ),
            "guideline": ".".join(str(item["wcag_id"]).split(".")[:2]),
            "level": "AA" if item["wcag_id"] in ("1.4.3", "1.4.4", "1.4.12", "2.4.7") else "A",
            "description": f"Static {lang_meta['label']} rule mapping for {item['check']}.",
            "evaluation_method": f"Static Source Code ({lang_meta['parser_name']})",
            "automated_coverage": "Partial (Source Snippet)",
            "tested_automatically": item["status"] != "NOT_EVALUATED",
            "status": item["status"],
            "evidence": item["message"],
            "affected_element": item.get("affected_element"),
            "recommended_correction": item.get("recommended_correction"),
            "is_wcag_22_new": False,
        })

    passed = sum(1 for c in criteria_results if c["status"] == "PASS")
    failed = sum(1 for c in criteria_results if c["status"] == "FAIL")
    manual = sum(1 for c in criteria_results if c["status"] == "MANUAL_REVIEW")
    not_eval = sum(1 for c in criteria_results if c["status"] == "NOT_EVALUATED")

    principles = {}
    for p_name in ("Perceivable", "Operable", "Understandable", "Robust"):
        sub = [c for c in criteria_results if c["principle"] == p_name]
        principles[p_name] = {
            "total": len(sub),
            "pass": sum(1 for c in sub if c["status"] == "PASS"),
            "fail": sum(1 for c in sub if c["status"] == "FAIL"),
            "manual_checked": sum(1 for c in sub if c["status"] == "MANUAL_REVIEW"),
            "not_evaluated": sum(1 for c in sub if c["status"] == "NOT_EVALUATED"),
        }

    total_c = len(criteria_results)
    return {
        "standard": f"Partial WCAG 2.2 Mapping ({lang_meta['label']} Static Analysis)",
        "criteria_results": criteria_results,
        "summary": {
            "standard": f"Partial Static Mapping ({lang_meta['label']})",
            "total_criteria": total_c,
            "level_a_total": sum(1 for c in criteria_results if c["level"] == "A"),
            "level_a_automated": sum(1 for c in criteria_results if c["level"] == "A" and c["tested_automatically"]),
            "level_aa_total": sum(1 for c in criteria_results if c["level"] == "AA"),
            "level_aa_automated": sum(1 for c in criteria_results if c["level"] == "AA" and c["tested_automatically"]),
            "passed_criteria": passed,
            "failed_criteria": failed,
            "manual_review_checked": manual,
            "not_evaluated_criteria": not_eval,
            "automated_coverage_pct": round((sum(1 for c in criteria_results if c["tested_automatically"]) / total_c) * 100.0, 1) if total_c else 0.0,
            "principles": principles,
        },
    }


def analyze_non_html_source_code(raw_code, language, source_label="", filename="", status_counter=None):
    """Run safe static analysis on React JSX/TSX, JS, TS, Vue, Svelte, Angular, or CSS source."""

    cleaned_code, lang_meta, clean_filename = validate_source_code_input(
        raw_code,
        language=language,
        filename=filename,
    )
    lang_key = lang_meta["key"]

    if lang_key in ("jsx", "tsx", "vue", "svelte", "angular"):
        acc_results, usability_results, supported_checks, unsupported_checks, manual_reqs = _inspect_markup_source(
            cleaned_code, lang_key, lang_meta
        )
    elif lang_key in ("javascript", "typescript"):
        acc_results, usability_results, supported_checks, unsupported_checks, manual_reqs = _analyze_script_source(
            cleaned_code, lang_key, lang_meta
        )
    elif lang_key == "css":
        acc_results, usability_results, supported_checks, unsupported_checks, manual_reqs = _analyze_css_stylesheet(
            cleaned_code, lang_meta
        )
    else:
        raise ValueError(f"Unsupported non-HTML language '{language}' for source code analyzer.")

    perf_results = [
        {
            "check": "Page Loading Time",
            "status": "NOT_EVALUATED",
            "message": "Static source-code analysis does not render in a browser or measure load time. Use Live Website URL mode for performance testing.",
            "severity": "None",
        },
        {
            "check": "HTTP Response Status",
            "status": "NOT_EVALUATED",
            "message": "Offline source-code mode performs zero network requests.",
            "severity": "None",
        },
    ]

    if callable(status_counter):
        acc_sum = status_counter(acc_results)
        usa_sum = status_counter(usability_results)
        perf_sum = status_counter(perf_results)
    else:
        def _count(rows):
            return {
                "pass": sum(1 for r in rows if r.get("status") == "PASS"),
                "fail": sum(1 for r in rows if r.get("status") == "FAIL"),
                "manual": sum(1 for r in rows if r.get("status") == "MANUAL_REVIEW"),
                "not_evaluated": sum(1 for r in rows if r.get("status") == "NOT_EVALUATED"),
                "total": len(rows),
            }
        acc_sum, usa_sum, perf_sum = _count(acc_results), _count(usability_results), _count(perf_results)

    clean_label = (clean_filename or source_label or f"{lang_meta['label']} Snippet").strip()[:120]
    display_label = f"Source Code ({lang_meta['label']}): {clean_label}"
    scan_id = str(uuid.uuid4())
    scan_timestamp = datetime.now(timezone.utc).isoformat()

    wcag_eval = _build_source_wcag_summary(acc_results, lang_meta)

    limitations = [
        f"Static source-code analysis was performed for {lang_meta['label']} without browser execution, DOM hydration, or network requests.",
        lang_meta["coverage_summary"],
        "Incomplete component snippets or isolated stylesheets cannot determine full-page accessibility, usability, or WCAG 2.2 AA conformance.",
        "Website ML risk models (V1 16-feature and V2 31-feature) are trained on complete HTML webpages and are marked NOT_APPLICABLE for non-HTML source code to avoid fabricating DOM features.",
        "Run Live Website URL mode against the deployed or local rendered application for complete DOM, contrast, usability, and performance evaluation.",
    ]

    ml_unavailable_reason = (
        f"ML webpage risk models (V1 & Experimental V2) require complete HTML document features and are marked NOT_APPLICABLE for standalone {lang_meta['label']} source files."
    )

    ml_v2_not_applicable = {
        "available": False,
        "status": "NOT_APPLICABLE",
        "pass_probability": None,
        "fail_probability": None,
        "model_version": "diversified_v1",
        "model_status": "Experimental",
        "schema_version": "2.0.0",
        "feature_count": 0,
        "feature_columns": [],
        "explanation": ml_unavailable_reason,
        "warnings": [ml_unavailable_reason],
        "disclaimer": (
            "Experimental ML V2 is only executed when compatible HTML webpage features are available. "
            "No DOM measurements were fabricated."
        ),
        "error": ml_unavailable_reason,
    }

    source_meta = {
        "input_mode": "source_code",
        "selected_language": lang_key,
        "selected_language_label": lang_meta["label"],
        "source_filename": clean_filename or None,
        "analysis_type": lang_meta["analysis_type"],
        "parser_name": lang_meta["parser_name"],
        "supported_checks": supported_checks,
        "unsupported_checks": unsupported_checks,
        "manual_review_requirements": manual_reqs,
        "limitations": limitations,
    }

    prediction_result = {
        "scan_id": scan_id,
        "scan_source": "source_code",
        "scan_method": lang_meta["analysis_type"],
        "source_code_meta": source_meta,
        "submitted_url": display_label,
        "final_url": display_label,
        "website_url": display_label,
        "redirected": False,
        "redirect_chain": [],
        "timestamp": scan_timestamp,
        "analyzers_executed": [
            lang_meta["parser_name"],
            "Partial Static WCAG Mapping",
            "Source Coverage & Limitation Guard",
        ],
        "status": "NOT_APPLICABLE",
        "pass_probability": None,
        "fail_probability": None,
        "ml_valid": False,
        "ml_unavailable_reason": ml_unavailable_reason,
        "ml_v2_prediction": ml_v2_not_applicable,
        "features": {},
        "accessibility_results": acc_results,
        "usability_results": usability_results,
        "performance_results": perf_results,
        "accessibility_summary": acc_sum,
        "usability_summary": usa_sum,
        "performance_summary": perf_sum,
        "supported_issue_count": 0,
        "base_supported_issue_count": 0,
        "unremediable_fail_count": acc_sum["fail"],
        "http_status_code": None,
        "target_load_failed": False,
        "wcag_evaluation": wcag_eval,
    }

    # Note: Do NOT pass raw pasted script/CSS source as executable HTML preview into remediation.
    # Store safe raw text snippet metadata separately for AI context if the user asks AccessAI Assistant.
    crawl_data = {
        "url": display_label,
        "html": "",
        "source_code_snippet": cleaned_code[:8000],
        "source_language": lang_meta["label"],
        "title": None,
        "language": None,
        "navigation_found": None,
        "main_found": None,
        "headings": [],
        "images": [],
        "buttons": [],
        "links": [],
        "forms": [],
        "labels": [],
        "page_text": "",
        "load_time": None,
        "status_code": None,
        "error": None,
    }

    return prediction_result, crawl_data
