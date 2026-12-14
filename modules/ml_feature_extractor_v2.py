"""Version 2 accessibility-first ML feature extractor (non-breaking, read-only on existing models).

Extracts scale-invariant defect ratios, WCAG 2.2 DOM telemetry, and explicit
data-availability/missing-measurement indicators from existing ``crawl_data``
dictionaries while keeping performance and usability features strictly separate
from the accessibility feature vector.
"""

import re
from bs4 import BeautifulSoup

from modules.contrast_checker import check_contrast
from modules.ml_feature_extractor import (
    count_accessible_form_fields,
    parse_rgb,
)
from modules.wcag_22 import _collect_dom_signals


SCHEMA_VERSION_V2 = "2.0.0"


FEATURE_DEFINITIONS_V2 = {
    # A. Normalized accessibility defect ratios
    "missing_alt_ratio": {
        "group": "accessibility_ratios",
        "type": "float | None",
        "range": "[0.0, 1.0]",
        "source": "DOM <img> inspection via _collect_dom_signals / crawl_data['images']",
        "wcag_criteria": ["1.1.1"],
        "description": "Fraction of <img> elements missing an alt attribute; None if DOM unavailable.",
    },
    "unnamed_button_ratio": {
        "group": "accessibility_ratios",
        "type": "float | None",
        "range": "[0.0, 1.0]",
        "source": "DOM <button> inspection via _collect_dom_signals / crawl_data['buttons']",
        "wcag_criteria": ["4.1.2"],
        "description": "Fraction of <button> elements lacking text, aria-label, or aria-labelledby; None if DOM unavailable.",
    },
    "unnamed_link_ratio": {
        "group": "accessibility_ratios",
        "type": "float | None",
        "range": "[0.0, 1.0]",
        "source": "DOM <a> inspection via _collect_dom_signals / crawl_data['links']",
        "wcag_criteria": ["2.4.4", "4.1.2"],
        "description": "Fraction of <a> links lacking accessible text or ARIA name; None if DOM unavailable.",
    },
    "unlabeled_field_ratio": {
        "group": "accessibility_ratios",
        "type": "float | None",
        "range": "[0.0, 1.0]",
        "source": "DOM form inputs (excluding hidden/submit/button/reset/image) via _collect_dom_signals / forms+labels",
        "wcag_criteria": ["1.3.1", "3.3.2", "4.1.2"],
        "description": "Fraction of interactive form controls lacking <label for>, wrapping <label>, or ARIA name; None if DOM unavailable.",
    },
    "low_contrast_ratio": {
        "group": "accessibility_ratios",
        "type": "float | None",
        "range": "[0.0, 1.0]",
        "source": "Playwright computed color_data evaluated with check_contrast()",
        "wcag_criteria": ["1.4.3"],
        "description": "Fraction of contrast-checked text elements failing WCAG 2.2 AA threshold; None when contrast was not measured.",
    },
    "min_contrast_ratio": {
        "group": "accessibility_ratios",
        "type": "float | None",
        "range": "[1.0, 21.0]",
        "source": "Playwright computed color_data evaluated with check_contrast()",
        "wcag_criteria": ["1.4.3"],
        "description": "Lowest measured text contrast ratio across checked elements; None when contrast was not measured.",
    },
    # B. WCAG-related DOM signals
    "has_title": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": "{0, 1}",
        "source": "crawl_data['title'] / DOM <title>",
        "wcag_criteria": ["2.4.2"],
        "description": "1 if a non-empty <title> element is present, 0 if missing, None if DOM unavailable.",
    },
    "has_language": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": "{0, 1}",
        "source": "crawl_data['language'] / DOM <html lang>",
        "wcag_criteria": ["3.1.1"],
        "description": "1 if <html lang> is declared, 0 if missing, None if DOM unavailable.",
    },
    "has_h1": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": "{0, 1}",
        "source": "DOM <h1> inspection via _collect_dom_signals / crawl_data['headings']",
        "wcag_criteria": ["1.3.1", "2.4.6"],
        "description": "1 if a non-empty <h1> heading is present.",
    },
    "has_main_landmark": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": "{0, 1}",
        "source": "DOM <main> or [role='main']",
        "wcag_criteria": ["2.4.1", "1.3.1"],
        "description": "1 if a <main> element or role='main' landmark exists.",
    },
    "has_skip_link": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": "{0, 1}",
        "source": "Early internal fragment anchor links (#target) in DOM",
        "wcag_criteria": ["2.4.1"],
        "description": "1 if an accessible skip navigation link targeting an in-page fragment was detected near document start.",
    },
    "has_nav_landmark": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": "{0, 1}",
        "source": "DOM <nav> or [role='navigation']",
        "wcag_criteria": ["1.3.1", "2.4.1"],
        "description": "1 if a <nav> element or role='navigation' landmark exists.",
    },
    "region_landmark_count": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": ">= 0",
        "source": "Semantic landmark elements & ARIA landmark roles in DOM",
        "wcag_criteria": ["1.3.1", "2.4.1"],
        "description": "Distinct count of HTML5 landmark regions (main, nav, header, footer, aside, labelled section/region roles).",
    },
    "heading_skip_count": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": ">= 0",
        "source": "Heading level transitions in _collect_dom_signals",
        "wcag_criteria": ["1.3.1", "2.4.6"],
        "description": "Number of skipped heading hierarchy jumps (e.g. h1 directly to h3).",
    },
    "empty_heading_count": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": ">= 0",
        "source": "Heading elements <h1>..<h6> without text in _collect_dom_signals",
        "wcag_criteria": ["1.3.1", "2.4.6"],
        "description": "Count of heading tags containing no text content.",
    },
    "fake_heading_warning_count": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": ">= 0",
        "source": "crawl_data['heading_warnings'] from Playwright computed font style",
        "wcag_criteria": ["1.3.1"],
        "description": "Count of visually large/bold non-heading text warnings; None if runtime style crawl unavailable.",
    },
    "tables_missing_th_count": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": ">= 0",
        "source": "Non-layout <table> elements containing <td> but no <th>",
        "wcag_criteria": ["1.3.1"],
        "description": "Count of data tables missing <th> header cells.",
    },
    "viewport_zoom_locked": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": "{0, 1}",
        "source": "<meta name='viewport'> attribute parsing",
        "wcag_criteria": ["1.4.4", "1.4.10"],
        "description": "1 if viewport meta restricts pinch-zoom (user-scalable=no/0 or maximum-scale=1); pre-check only.",
    },
    "personal_inputs_missing_autocomplete": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": ">= 0",
        "source": "Personal-data <input> fields missing autocomplete attribute",
        "wcag_criteria": ["1.3.5"],
        "description": "Count of common personal-info inputs lacking a valid autocomplete token.",
    },
    "label_in_name_mismatch_count": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": ">= 0",
        "source": "Buttons and links where visible label is omitted from aria-label",
        "wcag_criteria": ["2.5.3"],
        "description": "Count of controls whose aria-label does not contain their visible text.",
    },
    "iframes_missing_title_count": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": ">= 0",
        "source": "Non-hidden <iframe> elements lacking title or aria-label",
        "wcag_criteria": ["4.1.2", "2.4.1"],
        "description": "Count of visible <iframe> frames missing an accessible title.",
    },
    "videos_missing_captions_count": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": ">= 0",
        "source": "<video> elements lacking <track kind='captions|subtitles'>",
        "wcag_criteria": ["1.2.2"],
        "description": "Count of <video> tags missing a captions or subtitles track; does not verify caption accuracy.",
    },
    "positive_tabindex_count": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": ">= 0",
        "source": "Elements declaring tabindex > 0 in static DOM",
        "wcag_criteria": ["2.4.3"],
        "description": "Pre-check indicator of positive tabindex disruption; 0 does NOT prove runtime focus order.",
    },
    "clickable_non_interactive_count": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": ">= 0",
        "source": "Non-interactive elements (div/span/p/img/li/td) with onclick without keyboard handlers",
        "wcag_criteria": ["2.1.1", "4.1.2"],
        "description": "Pre-check indicator of mouse-only clickable markup; 0 does NOT prove keyboard operability.",
    },
    "focus_outline_hidden_count": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": ">= 0",
        "source": "Static CSS :focus outline:none/0 rules and inline outline suppression",
        "wcag_criteria": ["2.4.7"],
        "description": "Pre-check count of static focus-indicator suppression; 0 does NOT prove visible runtime focus.",
    },
    "small_target_count": {
        "group": "wcag_dom_signals",
        "type": "int | None",
        "range": ">= 0",
        "source": "Buttons/links with inline CSS width/height < 24px",
        "wcag_criteria": ["2.5.8"],
        "description": "Pre-check count of inline CSS target hints under 24px; does NOT measure computed layout boxes.",
    },
    # C. Data quality & availability
    "contrast_checked_count": {
        "group": "data_quality",
        "type": "int",
        "range": ">= 0",
        "source": "Valid parsed text/background RGB pairs from crawl_data['color_data']",
        "wcag_criteria": ["1.4.3"],
        "description": "Number of text nodes with measurable contrast; 0 means contrast was not measured.",
    },
}


def _safe_ratio(defect_count, total_count):
    """Compute a bounded defect ratio in [0.0, 1.0], or None if total_count is None."""

    if total_count is None or defect_count is None:
        return None
    if total_count <= 0:
        return 0.0
    ratio = float(defect_count) / float(total_count)
    return round(max(0.0, min(1.0, ratio)), 4)


def _compute_contrast_summary_v2(color_data):
    """Evaluate all valid color_data entries and return count, failures, and min ratio."""

    ratios = []
    low_contrast_count = 0

    for element in color_data or []:
        if not isinstance(element, dict):
            continue
        if not str(element.get("text") or "").strip():
            continue

        text_color = parse_rgb(element.get("color"))
        background_color = parse_rgb(element.get("background_color"))
        if text_color is None or background_color is None:
            continue

        try:
            font_size = float(str(element.get("font_size", "16px")).replace("px", "").strip())
            result = check_contrast(
                text_color,
                background_color,
                font_size=font_size,
                font_weight=str(element.get("font_weight", "400")),
            )
        except (ValueError, TypeError, AttributeError, KeyError):
            continue

        ratio = float(result["contrast_ratio"])
        ratios.append(ratio)
        if result["status"] == "FAIL":
            low_contrast_count += 1

    checked_count = len(ratios)
    if checked_count == 0:
        return {
            "contrast_checked_count": 0,
            "low_contrast_count": None,
            "low_contrast_ratio": None,
            "min_contrast_ratio": None,
        }

    return {
        "contrast_checked_count": checked_count,
        "low_contrast_count": low_contrast_count,
        "low_contrast_ratio": _safe_ratio(low_contrast_count, checked_count),
        "min_contrast_ratio": round(min(ratios), 2),
    }


def _count_landmarks(soup):
    """Count distinct semantic and ARIA landmark regions and return (has_nav, count)."""

    nav_elements = list(soup.find_all("nav")) + list(soup.select('[role="navigation"]'))
    has_nav = int(bool(nav_elements))

    landmark_els = (
        list(soup.find_all(["main", "nav", "header", "footer", "aside"]))
        + list(
            soup.select(
                '[role="main"], [role="navigation"], [role="banner"], '
                '[role="contentinfo"], [role="complementary"], [role="region"]'
            )
        )
        + list(soup.select("section[aria-label], section[aria-labelledby]"))
    )
    unique_count = len({id(el) for el in landmark_els})
    return has_nav, unique_count


def _count_focus_outline_suppressions(soup):
    """Count static CSS :focus outline:none/0 rules and inline outline suppression."""

    style_text = "\n".join(tag.get_text(" ", strip=True) for tag in soup.find_all("style"))
    css_rule_matches = 0
    for block in re.findall(r"[^}]*:focus\b[^}]*\{[^}]*\}", style_text, flags=re.IGNORECASE | re.DOTALL):
        if re.search(r"outline\s*:\s*(none|0)\b", block, flags=re.IGNORECASE) and not re.search(
            r"(box-shadow|border\s*:)", block, flags=re.IGNORECASE
        ):
            css_rule_matches += 1

    inline_matches = sum(
        1
        for el in soup.find_all(style=True)
        if (
            "outline:none" in (el.get("style") or "").replace(" ", "").lower()
            or "outline:0" in (el.get("style") or "").replace(" ", "").lower()
        )
    )
    return css_rule_matches + inline_matches


def extract_features_v2(page_data):
    """Extract normalized V2 accessibility ratios, WCAG DOM signals, availability flags, and separated UX/perf metrics.

    Handles empty or incomplete ``crawl_data`` gracefully without fabricating
    passing scores or dividing by zero, and never mixes ``load_time`` into
    the accessibility feature vector.
    """

    data = page_data if isinstance(page_data, dict) else {}
    raw_html = data.get("html")
    has_html = isinstance(raw_html, str) and bool(raw_html.strip())

    images_list = data.get("images") if isinstance(data.get("images"), list) else None
    buttons_list = data.get("buttons") if isinstance(data.get("buttons"), list) else None
    links_list = data.get("links") if isinstance(data.get("links"), list) else None
    forms_list = data.get("forms") if isinstance(data.get("forms"), list) else None
    labels_list = data.get("labels") if isinstance(data.get("labels"), list) else None
    headings_list = data.get("headings") if isinstance(data.get("headings"), list) else None
    color_data = data.get("color_data") if isinstance(data.get("color_data"), list) else []

    has_structured_lists = any(
        lst is not None for lst in (images_list, buttons_list, links_list, forms_list, headings_list)
    )
    dom_available = int(has_html or has_structured_lists)

    contrast_summary = _compute_contrast_summary_v2(color_data)
    contrast_available = int(contrast_summary["contrast_checked_count"] > 0)

    runtime_styles_available = int(
        contrast_available > 0 or bool(data.get("screenshot")) or bool(data.get("heading_warnings"))
    )

    if has_html:
        sig = _collect_dom_signals(data)
        soup = sig["soup"]

        total_images = len(sig["imgs"])
        missing_alt_count = len(sig["missing_alt_imgs"])

        total_buttons = len(sig["buttons"])
        unnamed_button_count = len(sig["unnamed_buttons"])

        total_links = len(sig["links"])
        unnamed_link_count = len(sig["empty_links"])

        total_interactive_fields = len(sig["interactive_fields"])
        unlabeled_field_count = len(sig["unlabelled_fields"])

        has_title = int(bool(str(sig["title"] or "").strip()) or bool(soup.title and soup.title.get_text(strip=True)))
        html_tag = soup.find("html")
        lang_val = sig["language"] if sig["language"] is not None else (html_tag.get("lang") if html_tag else None)
        has_language = int(bool(str(lang_val or "").strip()))
        has_h1 = int(bool(sig["h1_valid"]))

        has_nav_landmark, region_landmark_count = _count_landmarks(soup)
        focus_outline_hidden_count = _count_focus_outline_suppressions(soup)
        if sig["focus_outline_hidden"] and focus_outline_hidden_count == 0:
            focus_outline_hidden_count = 1

        wcag_dom_signals = {
            "has_title": has_title,
            "has_language": has_language,
            "has_h1": has_h1,
            "has_main_landmark": int(bool(sig["has_main_landmark"])),
            "has_skip_link": int(bool(sig["has_skip_link"])),
            "has_nav_landmark": has_nav_landmark,
            "region_landmark_count": region_landmark_count,
            "heading_skip_count": len(sig["heading_skips"]),
            "empty_heading_count": len(sig["empty_headings"]),
            "fake_heading_warning_count": len(data.get("heading_warnings") or []) if runtime_styles_available else None,
            "tables_missing_th_count": len(sig["tables_missing_th"]),
            "viewport_zoom_locked": int(sig["zoom_locked_meta"] is not None),
            "personal_inputs_missing_autocomplete": len(sig["personal_inputs_missing_ac"]),
            "label_in_name_mismatch_count": len(sig["label_in_name_mismatches"]),
            "iframes_missing_title_count": len(sig["iframes_missing_title"]),
            "videos_missing_captions_count": len(sig["videos_without_captions"]),
            "positive_tabindex_count": len(sig["positive_tabindex"]),
            "clickable_non_interactive_count": len(sig["clickable_non_interactive"]),
            "focus_outline_hidden_count": focus_outline_hidden_count,
            "small_target_count": len(sig["undersized_targets"]),
        }
        table_count = len(soup.find_all("table"))
        video_count = len(sig["videos"])
        iframe_count = len(soup.find_all("iframe"))
        personal_input_count = sig["personal_inputs_total"]
        meaningful_heading = int(any(h["text"] for h in sig["headings"]))
        has_page_text = int(bool(soup.get_text(" ", strip=True) or str(data.get("page_text") or "").strip()))
    elif has_structured_lists:
        # Partial crawl_data fallback (structured lists provided without raw HTML)
        total_images = len(images_list) if images_list is not None else None
        missing_alt_count = (
            sum(not img.get("has_alt", False) for img in images_list)
            if images_list is not None
            else None
        )
        total_buttons = len(buttons_list) if buttons_list is not None else None
        unnamed_button_count = (
            sum(not btn.get("has_name", False) for btn in buttons_list)
            if buttons_list is not None
            else None
        )
        total_links = len(links_list) if links_list is not None else None
        unnamed_link_count = (
            sum(not lnk.get("has_name", False) for lnk in links_list)
            if links_list is not None
            else None
        )
        if forms_list is not None:
            total_interactive_fields, accessible_fields = count_accessible_form_fields(
                forms_list, labels_list or []
            )
            unlabeled_field_count = total_interactive_fields - accessible_fields
        else:
            total_interactive_fields = None
            unlabeled_field_count = None

        has_title = int(bool(str(data.get("title") or "").strip())) if "title" in data else None
        has_language = int(bool(str(data.get("language") or "").strip())) if "language" in data else None
        has_h1 = (
            int(any((h.get("tag") or "").lower() == "h1" and str(h.get("text") or "").strip() for h in headings_list))
            if headings_list is not None
            else None
        )
        wcag_dom_signals = {
            "has_title": has_title,
            "has_language": has_language,
            "has_h1": has_h1,
            "has_main_landmark": None,
            "has_skip_link": None,
            "has_nav_landmark": None,
            "region_landmark_count": None,
            "heading_skip_count": None,
            "empty_heading_count": None,
            "fake_heading_warning_count": len(data.get("heading_warnings") or []) if runtime_styles_available else None,
            "tables_missing_th_count": None,
            "viewport_zoom_locked": None,
            "personal_inputs_missing_autocomplete": None,
            "label_in_name_mismatch_count": None,
            "iframes_missing_title_count": None,
            "videos_missing_captions_count": None,
            "positive_tabindex_count": None,
            "clickable_non_interactive_count": None,
            "focus_outline_hidden_count": None,
            "small_target_count": None,
        }
        table_count = video_count = iframe_count = personal_input_count = None
        meaningful_heading = (
            int(any(str(h.get("text") or "").strip() for h in headings_list))
            if headings_list is not None
            else None
        )
        has_page_text = int(bool(str(data.get("page_text") or "").strip())) if "page_text" in data else None
    else:
        # Empty / unparsed crawl_data: return None for unmeasured DOM features
        total_images = missing_alt_count = None
        total_buttons = unnamed_button_count = None
        total_links = unnamed_link_count = None
        total_interactive_fields = unlabeled_field_count = None
        wcag_dom_signals = {
            key: None
            for key, meta in FEATURE_DEFINITIONS_V2.items()
            if meta["group"] == "wcag_dom_signals"
        }
        table_count = video_count = iframe_count = personal_input_count = None
        meaningful_heading = None
        has_page_text = None

    accessibility_ratios = {
        "missing_alt_ratio": _safe_ratio(missing_alt_count, total_images),
        "unnamed_button_ratio": _safe_ratio(unnamed_button_count, total_buttons),
        "unnamed_link_ratio": _safe_ratio(unnamed_link_count, total_links),
        "unlabeled_field_ratio": _safe_ratio(unlabeled_field_count, total_interactive_fields),
        "low_contrast_ratio": contrast_summary["low_contrast_ratio"],
        "min_contrast_ratio": contrast_summary["min_contrast_ratio"],
    }

    availability = {
        "has_html_source": int(has_html),
        "dom_measurement_available": dom_available,
        "full_dom_signals_available": int(has_html),
        "contrast_measurement_available": contrast_available,
        "runtime_styles_available": runtime_styles_available,
        "has_images": int(bool(total_images and total_images > 0)) if total_images is not None else 0,
        "has_buttons": int(bool(total_buttons and total_buttons > 0)) if total_buttons is not None else 0,
        "has_links": int(bool(total_links and total_links > 0)) if total_links is not None else 0,
        "has_interactive_fields": int(bool(total_interactive_fields and total_interactive_fields > 0)) if total_interactive_fields is not None else 0,
        "has_tables": int(bool(table_count and table_count > 0)) if table_count is not None else 0,
        "has_videos": int(bool(video_count and video_count > 0)) if video_count is not None else 0,
        "has_iframes": int(bool(iframe_count and iframe_count > 0)) if iframe_count is not None else 0,
        "has_personal_inputs": int(bool(personal_input_count and personal_input_count > 0)) if personal_input_count is not None else 0,
    }

    load_time_val = data.get("load_time")
    try:
        parsed_load_time = round(float(load_time_val), 3) if load_time_val is not None else None
    except (TypeError, ValueError):
        parsed_load_time = None

    raw_status = data.get("status_code")
    try:
        parsed_status = int(raw_status) if raw_status is not None else None
    except (TypeError, ValueError):
        parsed_status = None

    missing_measurements = {
        "missing_html": int(not has_html),
        "missing_dom": int(not dom_available),
        "missing_contrast_measurements": int(contrast_summary["contrast_checked_count"] == 0),
        "missing_runtime_styles": int(not runtime_styles_available),
        "missing_load_time": int(parsed_load_time is None),
    }

    data_quality = {
        "contrast_checked_count": contrast_summary["contrast_checked_count"],
        "counts": {
            "total_images": total_images,
            "total_buttons": total_buttons,
            "total_links": total_links,
            "total_interactive_fields": total_interactive_fields,
        },
        "availability": availability,
        "missing_measurements": missing_measurements,
    }

    usability_features = {
        "has_title": wcag_dom_signals["has_title"],
        "has_nav_landmark": wcag_dom_signals["has_nav_landmark"],
        "has_main_landmark": wcag_dom_signals["has_main_landmark"],
        "has_meaningful_heading": meaningful_heading,
        "total_links": total_links,
        "unnamed_link_ratio": accessibility_ratios["unnamed_link_ratio"],
        "has_page_text": has_page_text,
    }

    performance_features = {
        "load_time": parsed_load_time,
        "http_status_code": parsed_status,
    }

    return {
        "schema_version": SCHEMA_VERSION_V2,
        "accessibility_ratios": accessibility_ratios,
        "wcag_dom_signals": wcag_dom_signals,
        "data_quality": data_quality,
        "usability_features": usability_features,
        "performance_features": performance_features,
        "caveats": (
            "Static DOM pre-checks (e.g. positive_tabindex_count, clickable_non_interactive_count, "
            "focus_outline_hidden_count, small_target_count) detect structural risk hints only and "
            "do not establish runtime keyboard, focus visibility, or manual WCAG 2.2 conformance."
        ),
    }


def extract_accessibility_feature_vector_v2(page_data):
    """Return a flat ordered accessibility-only feature dictionary (excluding usability/performance load_time).

    Unmeasured metrics (such as contrast ratios when contrast_checked_count == 0,
    or DOM features when crawl_data is empty) remain ``None`` rather than being
    silently converted into zero-violation PASS values; accompanying availability
    flags indicate explicitly which measurements are present.
    """

    bundle = extract_features_v2(page_data)
    avail = bundle["data_quality"]["availability"]
    missing = bundle["data_quality"]["missing_measurements"]

    vector = {}
    vector.update(bundle["accessibility_ratios"])
    vector.update(bundle["wcag_dom_signals"])
    vector["contrast_checked_count"] = bundle["data_quality"]["contrast_checked_count"]
    vector["dom_measurement_available"] = avail["dom_measurement_available"]
    vector["contrast_measurement_available"] = avail["contrast_measurement_available"]
    vector["missing_contrast_measurements"] = missing["missing_contrast_measurements"]
    vector["missing_dom"] = missing["missing_dom"]
    return vector


def get_feature_documentation_v2():
    """Return a shallow copy of V2 feature definitions, sources, and WCAG mappings."""

    return {key: dict(meta) for key, meta in FEATURE_DEFINITIONS_V2.items()}
