"""Accessibility analyzer grounded in W3C WCAG 2.2 Level A & Level AA rules."""

import re

from bs4 import BeautifulSoup

from modules.contrast_checker import check_contrast
from modules.wcag_22 import evaluate_wcag_22, get_wcag_rule


_RGB_FUNC_RE = re.compile(r"^\s*rgba?\(\s*(.+?)\s*\)\s*$", re.IGNORECASE)
_NUMBER_OR_PCT_RE = re.compile(r"^([+-]?(?:\d+(?:\.\d+)?|\.\d+))(%?)$")


def _parse_rgb_channel(token):
    """Convert a single numeric or percentage RGB channel token into an integer 0..255."""

    match = _NUMBER_OR_PCT_RE.match(token.strip())
    if not match:
        return None

    try:
        numeric = float(match.group(1))
    except (ValueError, TypeError):
        return None

    is_percent = bool(match.group(2))
    if is_percent:
        if numeric < 0.0 or numeric > 100.0:
            return None
        return int(round((numeric / 100.0) * 255.0))

    if numeric < 0.0 or numeric > 255.0:
        return None
    return int(round(numeric))


def _is_valid_alpha(token):
    """Validate optional CSS alpha value as a number [0, 1] or percentage [0%, 100%]."""

    match = _NUMBER_OR_PCT_RE.match(token.strip())
    if not match:
        return False
    try:
        numeric = float(match.group(1))
    except (ValueError, TypeError):
        return False
    if match.group(2):
        return 0.0 <= numeric <= 100.0
    return 0.0 <= numeric <= 1.0


def parse_rgb(color):
    """Parse comma-separated, space-separated, or percentage rgb()/rgba() CSS strings."""

    if not isinstance(color, str):
        return None

    match = _RGB_FUNC_RE.match(color)
    if not match:
        return None

    inner = match.group(1).strip()
    if not inner:
        return None

    if "/" in inner:
        rgb_part, alpha_part = inner.split("/", 1)
        if not alpha_part.strip() or not _is_valid_alpha(alpha_part):
            return None
    else:
        rgb_part = inner

    rgb_part = rgb_part.strip()
    if "," in rgb_part:
        raw_tokens = [tok.strip() for tok in rgb_part.split(",")]
        if len(raw_tokens) == 4:
            if "/" in inner or not _is_valid_alpha(raw_tokens[3]):
                return None
            channel_tokens = raw_tokens[:3]
        elif len(raw_tokens) == 3:
            channel_tokens = raw_tokens
        else:
            return None
    else:
        channel_tokens = rgb_part.split()
        if len(channel_tokens) != 3:
            return None

    channels = []
    for tok in channel_tokens:
        if not tok:
            return None
        parsed = _parse_rgb_channel(tok)
        if parsed is None:
            return None
        channels.append(parsed)

    return tuple(channels)


def _is_explicitly_decorative(image_dict, img_tag=None):
    """Return True if an image declares role='presentation', role='none', or aria-hidden='true'."""

    role_tokens = []
    aria_hidden = ""

    if isinstance(image_dict, dict):
        raw_role = image_dict.get("role")
        if raw_role:
            role_tokens.extend(str(raw_role).lower().split())
        raw_hidden = image_dict.get("aria_hidden")
        if raw_hidden is None:
            raw_hidden = image_dict.get("aria-hidden")
        if raw_hidden is not None:
            aria_hidden = str(raw_hidden).strip().lower()

    if img_tag is not None:
        tag_role = img_tag.get("role")
        if tag_role:
            vals = tag_role if isinstance(tag_role, (list, tuple)) else str(tag_role).split()
            role_tokens.extend(str(val).strip().lower() for val in vals)
        tag_hidden = img_tag.get("aria-hidden")
        if tag_hidden is not None and not aria_hidden:
            aria_hidden = str(tag_hidden).strip().lower()

    return "presentation" in role_tokens or "none" in role_tokens or aria_hidden == "true"


def _tag_snippet(tag, max_len=160):
    if tag is None:
        return ""
    raw = " ".join(str(tag).split())
    return raw[:max_len] + ("..." if len(raw) > max_len else "")


def analyze_wcag_22(crawl_data):
    """Run complete 55-criterion W3C WCAG 2.2 Level A & AA rule-by-rule evaluation."""

    return evaluate_wcag_22(crawl_data)


def analyze_accessibility(crawl_data):
    """Run element-level accessibility checks enriched with WCAG 2.2 rule metadata."""

    data = crawl_data or {}
    page_url = data.get("url") or ""
    raw_html = data.get("html") or ""
    soup = BeautifulSoup(raw_html, "html.parser") if raw_html else None

    soup_imgs = soup.find_all("img") if soup else []
    soup_btns = soup.find_all("button") if soup else []
    soup_links = soup.find_all("a") if soup else []
    soup_forms = soup.find_all("form") if soup else []

    results = []

    def add_result(
        check,
        status,
        message,
        severity,
        affected_users,
        wcag_id="",
        evaluation_method="Automated DOM Inspection",
        affected_element="",
        recommended_correction="",
    ):
        rule = get_wcag_rule(wcag_id)
        results.append({
            "check": check,
            "status": status,
            "message": message,
            "severity": severity,
            "affected_users": affected_users,
            "wcag_id": wcag_id,
            "wcag_name": rule.get("name", ""),
            "wcag_level": rule.get("level", ""),
            "principle": rule.get("principle", ""),
            "guideline": rule.get("guideline", ""),
            "description": rule.get("description", ""),
            "evaluation_method": evaluation_method,
            "evidence": message,
            "affected_element": affected_element,
            "page_url": page_url,
            "recommended_correction": recommended_correction or rule.get("recommended_correction", ""),
        })

    # 1. Page title (WCAG 2.4.2 Level A)
    title = data.get("title") or ""
    if title.strip():
        add_result(
            "Page Title",
            "PASS",
            "Website has a page title.",
            "None",
            [],
            wcag_id="2.4.2",
            affected_element=f"<title>{title.strip()[:80]}</title>",
        )
    else:
        add_result(
            "Page Title",
            "FAIL",
            "Website is missing a page title.",
            "High",
            ["Screen reader users"],
            wcag_id="2.4.2",
            affected_element="<head> (missing <title>)",
        )

    # 2. H1 heading (WCAG 1.3.1 Level A)
    headings = data.get("headings", [])
    h1_found = any(
        heading.get("tag") == "h1" and (heading.get("text") or "").strip()
        for heading in headings
    )
    if h1_found:
        add_result(
            "H1 Heading",
            "PASS",
            "A non-empty H1 heading is present.",
            "None",
            [],
            wcag_id="1.3.1",
        )
    else:
        add_result(
            "H1 Heading",
            "FAIL",
            "No non-empty H1 heading was found.",
            "Medium",
            ["Screen reader users", "Cognitive disability users"],
            wcag_id="1.3.1",
            affected_element="<body> (missing <h1>)",
        )

    # 3. Possible fake headings (WCAG 1.3.1 Level A)
    for index, warning in enumerate(data.get("heading_warnings", []), start=1):
        warning_text = warning.get("text", "")
        add_result(
            f"Possible Fake Heading {index}",
            "MANUAL_REVIEW",
            (
                f"'{warning_text}' looks like a heading but uses "
                "a non-heading HTML element. Check whether a "
                "semantic heading should be used."
            ),
            "Medium",
            ["Screen reader users"],
            wcag_id="1.3.1",
            evaluation_method="Playwright Computed Font Heuristic + Manual Review",
            affected_element=f"<{warning.get('tag', 'div')}>",
        )

    # 4. Images and alternative text (WCAG 1.1.1 Level A)
    for index, image in enumerate(data.get("images", []), start=1):
        img_dict = image if isinstance(image, dict) else {}
        alt_text = img_dict.get("alt")
        img_tag = soup_imgs[index - 1] if index - 1 < len(soup_imgs) else None
        el_snippet = _tag_snippet(img_tag)

        if isinstance(alt_text, str) and alt_text.strip():
            add_result(
                f"Image {index} Alternative Text",
                "PASS",
                "Image has non-empty alternative text.",
                "None",
                [],
                wcag_id="1.1.1",
                affected_element=el_snippet,
            )
        elif isinstance(alt_text, str) and alt_text.strip() == "":
            if _is_explicitly_decorative(img_dict, img_tag):
                add_result(
                    f"Image {index} Alternative Text",
                    "PASS",
                    "Decorative image has empty alt text and explicit decorative semantics (role='presentation'/'none' or aria-hidden='true').",
                    "None",
                    [],
                    wcag_id="1.1.1",
                    affected_element=el_snippet,
                )
            else:
                add_result(
                    f"Image {index} Alternative Text",
                    "MANUAL_REVIEW",
                    "Empty alt text found without explicit decorative semantics (role='presentation', role='none', or aria-hidden='true'). Check whether the image is decorative.",
                    "Medium",
                    ["Visually impaired users"],
                    wcag_id="1.1.1",
                    evaluation_method="Automated DOM Check + Manual Decorative Confirmation",
                    affected_element=el_snippet,
                )
        else:
            add_result(
                f"Image {index} Alternative Text",
                "FAIL",
                "Image is missing its alt attribute.",
                "High",
                ["Visually impaired users"],
                wcag_id="1.1.1",
                affected_element=el_snippet,
            )

    # 5. Buttons (WCAG 4.1.2 Level A)
    for index, button in enumerate(data.get("buttons", []), start=1):
        el_snippet = _tag_snippet(soup_btns[index - 1]) if index - 1 < len(soup_btns) else ""
        if button.get("has_name"):
            add_result(
                f"Button {index} Accessible Name",
                "PASS",
                "Button has a text or ARIA naming attribute.",
                "None",
                [],
                wcag_id="4.1.2",
                affected_element=el_snippet,
            )
        else:
            add_result(
                f"Button {index} Accessible Name",
                "FAIL",
                "Button may not have an accessible name.",
                "High",
                ["Screen reader users"],
                wcag_id="4.1.2",
                affected_element=el_snippet,
            )

    # 6. Links (WCAG 2.4.4 Level A)
    for index, link in enumerate(data.get("links", []), start=1):
        el_snippet = _tag_snippet(soup_links[index - 1]) if index - 1 < len(soup_links) else ""
        if link.get("has_name"):
            add_result(
                f"Link {index} Accessible Name",
                "PASS",
                "Link has visible text or an ARIA naming attribute.",
                "None",
                [],
                wcag_id="2.4.4",
                affected_element=el_snippet,
            )
        else:
            add_result(
                f"Link {index} Accessible Name",
                "FAIL",
                "Link may not have an accessible name.",
                "High",
                ["Screen reader users"],
                wcag_id="2.4.4",
                affected_element=el_snippet,
            )

    # 7. Form labels (WCAG 3.3.2 Level A)
    labels = data.get("labels", [])
    for form_index, form in enumerate(data.get("forms", []), start=1):
        form_fields_soup = (
            soup_forms[form_index - 1].find_all(["input", "textarea", "select"])
            if form_index - 1 < len(soup_forms)
            else []
        )
        for field_index, field in enumerate(form, start=1):
            el_snippet = (
                _tag_snippet(form_fields_soup[field_index - 1])
                if field_index - 1 < len(form_fields_soup)
                else ""
            )
            field_id = field.get("id")
            aria_label = field.get("aria_label")
            aria_labelledby = field.get("aria_labelledby")

            has_associated_label = any(
                label.get("for") == field_id and field_id
                for label in labels
            )
            has_aria_name = bool(
                isinstance(aria_label, str) and aria_label.strip()
            ) or bool(
                isinstance(aria_labelledby, str) and aria_labelledby.strip()
            )

            if has_associated_label or has_aria_name:
                add_result(
                    f"Form {form_index} Input {field_index}",
                    "PASS",
                    "An associated label or ARIA naming attribute was found.",
                    "None",
                    [],
                    wcag_id="3.3.2",
                    affected_element=el_snippet,
                )
            else:
                add_result(
                    f"Form {form_index} Input {field_index}",
                    "FAIL",
                    "Form input is missing an associated label or ARIA naming attribute.",
                    "High",
                    ["Screen reader users"],
                    wcag_id="3.3.2",
                    affected_element=el_snippet,
                )

    # 8. Keyboard accessibility (WCAG 2.1.1 Level A)
    add_result(
        "Keyboard Accessibility",
        "MANUAL_REVIEW",
        "Keyboard navigation and focus order require manual testing.",
        "Medium",
        ["Motor disability users"],
        wcag_id="2.1.1",
        evaluation_method="Manual Keyboard Navigation Walkthrough",
    )

    # 9. Colour contrast (WCAG 1.4.3 Level AA)
    contrast_checks = 0
    for item in (data.get("color_data") or []):
        if not isinstance(item, dict):
            continue
        text = item.get("text") or ""
        if not isinstance(text, str) or not text.strip():
            continue

        text_rgb = parse_rgb(item.get("color"))
        background_rgb = parse_rgb(item.get("background_color"))
        if text_rgb is None or background_rgb is None or text_rgb == background_rgb:
            continue

        contrast = check_contrast(text_rgb, background_rgb)
        contrast_checks += 1
        ratio = contrast["contrast_ratio"]

        if ratio >= 4.5:
            status = "PASS"
            severity = "None"
            message = f"Text contrast ratio is {ratio}:1."
        else:
            status = "FAIL"
            severity = "High"
            message = (
                f"Low text contrast: {ratio}:1. "
                "WCAG AA requires at least 4.5:1 for normal text."
            )

        tag_name = item.get("tag", "element")
        add_result(
            f"Color Contrast - {tag_name}",
            status,
            message,
            severity,
            [] if status == "PASS" else ["Visually impaired users"],
            wcag_id="1.4.3",
            evaluation_method="Playwright Computed RGB Contrast Inspection",
            affected_element=f"<{tag_name}>",
        )

    if contrast_checks == 0:
        add_result(
            "Color Contrast",
            "NOT_EVALUATED",
            "Color contrast could not be evaluated because insufficient usable foreground and background color data was collected.",
            "None",
            [],
            wcag_id="1.4.3",
            evaluation_method="Computed Color Contrast Data Unavailable",
        )

    # 10. Page language (WCAG 3.1.1 Level A)
    language = data.get("language")
    if isinstance(language, str) and language.strip():
        add_result(
            "Page Language",
            "PASS",
            f"Page language is declared as '{language}'.",
            "None",
            [],
            wcag_id="3.1.1",
            affected_element=f'<html lang="{language.strip()}">',
        )
    else:
        add_result(
            "Page Language",
            "FAIL",
            "HTML page is missing its language attribute.",
            "High",
            ["Screen reader users"],
            wcag_id="3.1.1",
            affected_element="<html>",
        )

    # 11. Additional Automated WCAG 2.2 DOM Checks (distinct check names; never collide with 6 AI remediation checks)
    wcag_eval = evaluate_wcag_22(data)
    _additional_rule_checks = {
        "1.3.5": ("Personal Input Autocomplete (WCAG 1.3.5)", "Medium", ["Cognitive disability users", "Motor disability users"]),
        "1.4.4": ("Viewport Zoom Restriction (WCAG 1.4.4)", "High", ["Low vision users"]),
        "2.1.1": ("Non-Interactive Click Handler (WCAG 2.1.1)", "High", ["Keyboard users", "Screen reader users"]),
        "2.2.1": ("Timed Meta Refresh Redirect (WCAG 2.2.1)", "Medium", ["Cognitive disability users", "Screen reader users"]),
        "2.2.2": ("Deprecated Scrolling/Blinking Element (WCAG 2.2.2)", "Medium", ["Cognitive disability users", "Low vision users"]),
        "2.4.1": ("Bypass Blocks / Main Landmark (WCAG 2.4.1)", "Medium", ["Keyboard users", "Screen reader users"]),
        "2.4.3": ("Positive Tabindex Focus Order (WCAG 2.4.3)", "Medium", ["Keyboard users"]),
        "2.4.7": ("Focus Indicator Suppression (WCAG 2.4.7)", "High", ["Keyboard users", "Low vision users"]),
        "2.5.3": ("Label in Name Mismatch (WCAG 2.5.3)", "High", ["Voice control users", "Screen reader users"]),
        "2.5.8": ("Minimum Pointer Target Size (WCAG 2.5.8)", "Medium", ["Motor disability users"]),
        "3.3.8": ("Accessible Authentication Blocker (WCAG 3.3.8)", "High", ["Cognitive disability users"]),
    }

    criteria_by_id = {item["wcag_id"]: item for item in wcag_eval["criteria_results"]}
    for wid, (label, sev, users) in _additional_rule_checks.items():
        crit = criteria_by_id.get(wid)
        if not crit or crit["status"] != "FAIL":
            continue
        add_result(
            label,
            "FAIL",
            crit["evidence"],
            sev,
            users,
            wcag_id=wid,
            evaluation_method=crit["evaluation_method"],
            affected_element=crit["affected_element"],
            recommended_correction=crit["recommended_correction"],
        )

    # Also surface structural 1.3.1 / 4.1.2 DOM failures beyond H1/button/link when present
    signals = wcag_eval.get("dom_signals", {})
    if signals.get("heading_skips"):
        skip_desc, skip_el = signals["heading_skips"][0]
        add_result(
            "Heading Hierarchy Order (WCAG 1.3.1)",
            "FAIL",
            f"Heading level skip detected ({skip_desc}).",
            "Medium",
            ["Screen reader users"],
            wcag_id="1.3.1",
            affected_element=skip_el,
        )
    if signals.get("tables_missing_th"):
        add_result(
            "Data Table Headers (WCAG 1.3.1)",
            "FAIL",
            f"{len(signals['tables_missing_th'])} data table(s) lack <th> header cells.",
            "High",
            ["Screen reader users"],
            wcag_id="1.3.1",
            affected_element=signals["tables_missing_th"][0],
        )
    if signals.get("iframes_missing_title"):
        add_result(
            "Iframe Accessible Title (WCAG 4.1.2)",
            "FAIL",
            f"{len(signals['iframes_missing_title'])} <iframe> element(s) lack a descriptive title attribute.",
            "High",
            ["Screen reader users"],
            wcag_id="4.1.2",
            affected_element=signals["iframes_missing_title"][0],
        )
    if signals.get("duplicate_ids"):
        dup_id, dup_el = signals["duplicate_ids"][0]
        add_result(
            "Duplicate Element IDs (WCAG 4.1.2)",
            "FAIL",
            f"{len(signals['duplicate_ids'])} duplicate id attribute(s) detected (e.g., id='{dup_id}').",
            "Medium",
            ["Screen reader users"],
            wcag_id="4.1.2",
            affected_element=dup_el,
        )

    return results
