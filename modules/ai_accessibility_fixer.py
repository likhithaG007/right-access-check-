"""AI-assisted accessibility suggestion, isolated patching, and verification."""

import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from modules.accessibility_analyzer import analyze_accessibility
from modules.config import get_gemini_api_key
from modules.crawler import extract_crawl_data_from_html


BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_HISTORY_PATH = BASE_DIR / "reports" / "remediation_history.json"
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

_EXCLUDED_MODEL_TOKENS = (
    "tts",
    "image",
    "transcribe",
    "robotics",
    "computer-use",
    "customtools",
    "omni",
)

_PRIORITY_MODELS = (
    "models/gemini-2.5-flash-lite",
    "models/gemini-2.5-flash",
    "models/gemini-2.0-flash-lite",
    "models/gemini-2.0-flash",
    "models/gemini-3.5-flash-lite",
    "models/gemini-flash-lite-latest",
    "models/gemini-3.5-flash",
    "models/gemini-flash-latest",
)

TRANSIENT_GEMINI_STATUSES = frozenset({429, 500, 502, 503, 504})
NON_RETRYABLE_GEMINI_STATUSES = frozenset({400, 401, 403})
DEFAULT_RETRY_DELAYS = (0.75, 1.5)

_GENERIC_FILLER_VALUES = {
    "image",
    "photo",
    "picture",
    "icon",
    "logo",
    "button",
    "click here",
    "submit",
    "link",
    "read more",
    "input",
    "input field",
    "text field",
    "untitled",
    "page title",
}


def _format_opening_tag(tag):
    """Return a clean opening tag string (without inner children) for display."""

    if tag is None:
        return ""

    attrs = []
    for key, val in tag.attrs.items():
        if isinstance(val, list):
            val_str = " ".join(str(item) for item in val)
            attrs.append(f'{key}="{val_str}"')
        elif val is True or val == "":
            attrs.append(key)
        else:
            attrs.append(f'{key}="{val}"')

    attr_part = f" {' '.join(attrs)}" if attrs else ""
    return f"<{tag.name}{attr_part}>"


def _parse_check_target(check_name):
    """Map an accessibility check name to its issue_type and 1-based DOM indices."""

    if check_name == "Page Title":
        return {"issue_type": "missing_title"}
    if check_name == "Page Language":
        return {"issue_type": "missing_language"}

    match = re.fullmatch(r"Image (\d+) Alternative Text", check_name)
    if match:
        return {"issue_type": "missing_image_alt", "index": int(match.group(1))}

    match = re.fullmatch(r"Button (\d+) Accessible Name", check_name)
    if match:
        return {"issue_type": "unnamed_button", "index": int(match.group(1))}

    match = re.fullmatch(r"Link (\d+) Accessible Name", check_name)
    if match:
        return {"issue_type": "empty_link", "index": int(match.group(1))}

    match = re.fullmatch(r"Form (\d+) Input (\d+)", check_name)
    if match:
        return {
            "issue_type": "missing_form_label",
            "form_index": int(match.group(1)),
            "field_index": int(match.group(2)),
        }

    return None


def _locate_target_element(soup, target_info):
    """Locate the target BeautifulSoup element for a parsed check target."""

    issue_type = target_info["issue_type"]

    if issue_type == "missing_title":
        return soup.title or soup.head or soup.html

    if issue_type == "missing_language":
        return soup.find("html")

    if issue_type == "missing_image_alt":
        images = soup.find_all("img")
        idx = target_info["index"] - 1
        return images[idx] if 0 <= idx < len(images) else None

    if issue_type == "unnamed_button":
        buttons = soup.find_all("button")
        idx = target_info["index"] - 1
        return buttons[idx] if 0 <= idx < len(buttons) else None

    if issue_type == "empty_link":
        links = soup.find_all("a")
        idx = target_info["index"] - 1
        return links[idx] if 0 <= idx < len(links) else None

    if issue_type == "missing_form_label":
        forms = soup.find_all("form")
        form_idx = target_info["form_index"] - 1
        if not (0 <= form_idx < len(forms)):
            return None
        fields = forms[form_idx].find_all(["input", "textarea", "select"])
        field_idx = target_info["field_index"] - 1
        return fields[field_idx] if 0 <= field_idx < len(fields) else None

    return None


def _snippet_for_element(element, issue_type):
    """Return a concise HTML snippet representing the target element."""

    if element is None:
        return ""
    if issue_type == "missing_language":
        return _format_opening_tag(element)
    if issue_type == "missing_title" and element.name in ("head", "html"):
        return "<head> (missing <title>) </head>" if element.name == "head" else "<html> (missing <title>) </html>"
    return str(element)


def _extract_dom_context(soup, element, target_info, crawl_data):
    """Gather real, verifiable surrounding context without inventing details."""

    issue_type = target_info["issue_type"]
    headings = [
        h.get("text", "")
        for h in crawl_data.get("headings", [])
        if h.get("text")
    ][:5]
    page_text_sample = (crawl_data.get("page_text") or "")[:500]

    context = {
        "page_url": crawl_data.get("url") or "",
        "page_title": crawl_data.get("title") or "",
        "headings": headings,
        "page_text_sample": page_text_sample,
    }

    if element is not None and issue_type not in ("missing_language", "missing_title"):
        parent = element.parent
        parent_text = parent.get_text(" ", strip=True)[:250] if parent else ""
        context["element_attributes"] = {
            k: v for k, v in element.attrs.items()
            if k in ("src", "href", "id", "name", "type", "placeholder", "title", "value", "class")
        }
        context["surrounding_text"] = parent_text
        context["surrounding_html"] = str(parent)[:400] if parent else str(element)

    return context


def extract_supported_issues(crawl_data, accessibility_results):
    """Extract supported FAIL accessibility issues with original HTML and DOM context."""

    raw_html = (crawl_data or {}).get("html") or ""
    soup = BeautifulSoup(raw_html, "html.parser")
    issues = []

    for item in accessibility_results or []:
        if item.get("status") != "FAIL":
            continue

        check_name = item.get("check", "")
        target_info = _parse_check_target(check_name)
        if not target_info:
            continue

        issue_type = target_info["issue_type"]
        element = _locate_target_element(soup, target_info)
        original_html = _snippet_for_element(element, issue_type)
        context = _extract_dom_context(soup, element, target_info, crawl_data or {})

        issues.append({
            "check": check_name,
            "issue_type": issue_type,
            "target": target_info,
            "original_status": item.get("status"),
            "severity": item.get("severity", "High"),
            "message": item.get("message", ""),
            "affected_users": item.get("affected_users", []),
            "original_html": original_html,
            "context": context,
        })

    return issues


def _extract_gemini_error(response):
    """Extract a concise, key-free error message from a failed Gemini HTTP response."""

    try:
        payload = response.json()
        err = payload.get("error", {})
        message = err.get("message")
        status = err.get("status")
        if message:
            return f"HTTP {response.status_code} ({status or 'ERROR'}): {message}"
    except ValueError:
        pass

    return f"HTTP {response.status_code}: {response.reason or 'Request failed'}"


def classify_gemini_http_error(response):
    """Classify Gemini HTTP error status into category, retryability, and safe message."""

    status_code = getattr(response, "status_code", None)
    raw_detail = _extract_gemini_error(response)

    if status_code == 400:
        return {
            "status_code": 400,
            "category": "bad_request",
            "retryable": False,
            "switch_model": False,
            "message": f"Gemini API rejected the request ({raw_detail}).",
        }
    if status_code == 401:
        return {
            "status_code": 401,
            "category": "auth_error",
            "retryable": False,
            "switch_model": False,
            "message": (
                f"Gemini API authentication failed ({raw_detail}). "
                "Verify that GEMINI_API_KEY in your environment variables is valid."
            ),
        }
    if status_code == 403:
        return {
            "status_code": 403,
            "category": "auth_error",
            "retryable": False,
            "switch_model": False,
            "message": (
                f"Gemini API permission denied ({raw_detail}). "
                "Check that GEMINI_API_KEY has Gemini API access enabled."
            ),
        }
    if status_code == 404:
        return {
            "status_code": 404,
            "category": "model_not_found",
            "retryable": False,
            "switch_model": True,
            "message": f"Gemini model unavailable ({raw_detail}).",
        }
    if status_code == 429:
        return {
            "status_code": 429,
            "category": "rate_limited",
            "retryable": True,
            "switch_model": True,
            "message": (
                f"Gemini API rate limit or quota reached ({raw_detail}). "
                "Please wait briefly and retry."
            ),
        }
    if status_code in (500, 502, 503, 504):
        return {
            "status_code": status_code,
            "category": "transient_unavailable",
            "retryable": True,
            "switch_model": True,
            "message": (
                f"Gemini service is temporarily unavailable ({raw_detail}). "
                "Please try AI suggestions again shortly."
            ),
        }
    return {
        "status_code": status_code,
        "category": "api_error",
        "retryable": False,
        "switch_model": False,
        "message": f"Gemini API error: {raw_detail}",
    }


def _order_gemini_models(candidates):
    """Order discovered Gemini generateContent models prioritizing stable flash tiers."""

    filtered = [
        name for name in candidates
        if not any(token in name.lower() for token in _EXCLUDED_MODEL_TOKENS)
    ]

    ordered = [name for name in _PRIORITY_MODELS if name in filtered]
    remaining_flash = [
        name for name in reversed(filtered)
        if "flash" in name.lower() and name not in ordered
    ]
    remaining_other = [
        name for name in reversed(filtered)
        if name not in ordered and name not in remaining_flash
    ]
    ordered.extend(remaining_flash)
    ordered.extend(remaining_other)
    return ordered or candidates


def _get_candidate_gemini_models(headers, timeout=20, get_fn=None, retry_delays=(0.5,), sleep_fn=None):
    """Discover supported generateContent Gemini models with bounded transient retry."""

    getter = get_fn or requests.get
    sleeper = sleep_fn or time.sleep
    response = None

    for attempt in range(len(retry_delays) + 1):
        response = getter(
            f"{GEMINI_BASE_URL}/models",
            headers=headers,
            timeout=timeout,
        )
        if response.ok:
            break
        err_info = classify_gemini_http_error(response)
        if err_info["category"] in ("auth_error", "bad_request"):
            raise RuntimeError(err_info["message"])
        if response.status_code in TRANSIENT_GEMINI_STATUSES and attempt < len(retry_delays):
            sleeper(retry_delays[attempt])
            continue
        if response.status_code in TRANSIENT_GEMINI_STATUSES:
            return list(_PRIORITY_MODELS)
        raise RuntimeError(err_info["message"])

    models = response.json().get("models", [])
    candidates = [
        model.get("name", "")
        for model in models
        if "generateContent" in model.get("supportedGenerationMethods", [])
        and model.get("name", "").startswith("models/gemini-")
    ]

    if not candidates:
        raise RuntimeError("No Gemini models supporting generateContent were returned.")

    return _order_gemini_models(candidates)


def call_gemini_generate_with_retry(
    headers,
    payload_body,
    candidate_models,
    timeout=45,
    post_fn=None,
    retry_delays=DEFAULT_RETRY_DELAYS,
    max_models_to_try=3,
    sleep_fn=None,
):
    """Call Gemini :generateContent with exponential backoff and healthy model fallback."""

    poster = post_fn or requests.post
    sleeper = sleep_fn or time.sleep
    models_to_try = list(candidate_models or _PRIORITY_MODELS)[:max(1, max_models_to_try)]

    last_error_info = None

    for model_name in models_to_try:
        for attempt in range(len(retry_delays) + 1):
            try:
                response = poster(
                    f"{GEMINI_BASE_URL}/{model_name}:generateContent",
                    headers=headers,
                    json=payload_body,
                    timeout=timeout,
                )
            except requests.RequestException as exc:
                last_error_info = {
                    "category": "network_timeout",
                    "status_code": None,
                    "message": f"Network or timeout error calling Gemini API: {type(exc).__name__}.",
                }
                if attempt < len(retry_delays):
                    sleeper(retry_delays[attempt])
                    continue
                break

            if response.ok:
                return {
                    "ok": True,
                    "response": response,
                    "model_used": model_name,
                    "error": None,
                    "error_category": None,
                }

            err_info = classify_gemini_http_error(response)
            last_error_info = err_info

            if not err_info["retryable"] and not err_info["switch_model"]:
                return {
                    "ok": False,
                    "response": response,
                    "model_used": None,
                    "error": err_info["message"],
                    "error_category": err_info["category"],
                }

            if err_info["retryable"] and attempt < len(retry_delays):
                sleeper(retry_delays[attempt])
                continue

            # Exhausted retries for this model (or hit 404): advance to next healthy model
            break

    final_err = last_error_info or {
        "category": "api_error",
        "message": "Gemini API error: No supported Gemini model succeeded.",
    }
    return {
        "ok": False,
        "response": None,
        "model_used": None,
        "error": final_err["message"],
        "error_category": final_err["category"],
    }


def _build_remediation_prompt(issues):
    """Build a strict prompt instructing Gemini not to fabricate missing context."""

    issue_payload = [
        {
            "check": issue["check"],
            "issue_type": issue["issue_type"],
            "message": issue["message"],
            "original_html": issue["original_html"],
            "context": issue["context"],
        }
        for issue in issues
    ]

    instructions = (
        "You are an accessibility remediation assistant.\n"
        "Analyze each accessibility issue below using ONLY the provided HTML and context.\n\n"
        "CRITICAL RULES:\n"
        "1. NEVER invent image descriptions, button purposes, link destinations/purposes, "
        "or form field instructions when the provided HTML/context does not clearly supply them.\n"
        "2. If context is insufficient, set status to \"NEEDS_HUMAN_INPUT\", leave fix_value empty "
        "(\"\"), and provide a clear, specific question in human_prompt asking the site owner "
        "for the missing information.\n"
        "3. Only set status to \"SUGGESTION_READY\" when the provided context clearly supports "
        "an accurate fix (for example: page language is clear from page_text_sample, page title "
        "is clear from h1/headings, a form input has clear placeholder/surrounding text, or an "
        "image/link/button has descriptive filename/href/title/surrounding text).\n"
        "4. Return ONLY valid JSON (a JSON array, one object per input issue) with exact keys:\n"
        '   [{"check": "...", "status": "SUGGESTION_READY" | "NEEDS_HUMAN_INPUT", '
        '"fix_value": "...", "proposed_html": "...", "explanation": "...", "human_prompt": "..."}]\n\n'
        "Notes on fix_value:\n"
        "- missing_title: concise title text\n"
        "- missing_language: BCP-47 language code such as \"en\"\n"
        "- missing_image_alt: concise alt text string\n"
        "- unnamed_button: accessible button label text\n"
        "- empty_link: accessible link text/label\n"
        "- missing_form_label: concise human-readable field label\n\n"
        f"Issues:\n{json.dumps(issue_payload, ensure_ascii=False, indent=2)}"
    )
    return instructions


def _parse_json_array(raw_text):
    """Parse a JSON array from raw text, stripping optional markdown fences."""

    cleaned = (raw_text or "").strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    parsed = json.loads(cleaned)
    if not isinstance(parsed, list):
        raise ValueError("Expected a JSON array of issue suggestions.")
    return parsed


def _default_human_prompt(issue):
    """Return a targeted human prompt when context is insufficient."""

    issue_type = issue["issue_type"]
    prompts = {
        "missing_image_alt": "What does this image depict (or should it be marked decorative)?",
        "unnamed_button": "What action does this button perform for users?",
        "empty_link": "Where does this link navigate or what purpose does it serve?",
        "missing_form_label": "What label or instruction should screen readers announce for this input?",
        "missing_title": "What descriptive page title should appear in the browser tab?",
        "missing_language": "What primary language code (e.g., en, es, fr) does this page use?",
    }
    return prompts.get(issue_type, "Please provide the intended accessible text for this element.")


def _preview_proposed_html(original_html, issue, fix_value):
    """Deterministically build the proposed corrected HTML snippet for display."""

    if not fix_value:
        return ""

    issue_type = issue["issue_type"]
    temp_soup = BeautifulSoup(original_html or "", "html.parser")

    if issue_type == "missing_title":
        return f"<title>{fix_value}</title>"

    if issue_type == "missing_language":
        html_tag = temp_soup.find("html") or temp_soup.new_tag("html")
        html_tag["lang"] = fix_value
        return _format_opening_tag(html_tag)

    if issue_type == "missing_image_alt":
        img = temp_soup.find("img")
        if img is not None:
            img["alt"] = fix_value
            return str(img)

    if issue_type == "unnamed_button":
        btn = temp_soup.find("button")
        if btn is not None:
            btn["aria-label"] = fix_value
            return str(btn)

    if issue_type == "empty_link":
        link = temp_soup.find("a")
        if link is not None:
            link["aria-label"] = fix_value
            return str(link)

    if issue_type == "missing_form_label":
        field = temp_soup.find(["input", "textarea", "select"])
        if field is not None:
            target_info = issue["target"]
            field_id = field.get("id") or (
                f"a11y-form-{target_info.get('form_index', 1)}"
                f"-input-{target_info.get('field_index', 1)}"
            )
            field["id"] = field_id
            return f'<label for="{field_id}">{fix_value}</label>\n{field}'

    return ""


def _normalize_suggestion_item(issue, raw_item):
    """Validate and normalize one Gemini suggestion against guardrails."""

    raw_status = str(raw_item.get("status", "")).strip().upper()
    fix_value = str(raw_item.get("fix_value") or "").strip()
    explanation = str(raw_item.get("explanation") or "").strip()
    human_prompt = str(raw_item.get("human_prompt") or "").strip()

    is_generic = fix_value.lower() in _GENERIC_FILLER_VALUES

    if raw_status != "SUGGESTION_READY" or not fix_value or is_generic:
        return {
            **issue,
            "suggestion_status": "NEEDS_HUMAN_INPUT",
            "fix_value": "",
            "proposed_html": "",
            "explanation": explanation or "Insufficient page context to infer an accurate fix safely.",
            "human_prompt": human_prompt or _default_human_prompt(issue),
        }

    proposed_html = _preview_proposed_html(issue["original_html"], issue, fix_value)
    if not proposed_html:
        proposed_html = str(raw_item.get("proposed_html") or "").strip()

    return {
        **issue,
        "suggestion_status": "SUGGESTION_READY",
        "fix_value": fix_value,
        "proposed_html": proposed_html,
        "explanation": explanation or "Generated from verified element and page context.",
        "human_prompt": "",
    }


_RULE_BASED_GUIDANCE_TEMPLATES = {
    "missing_title": {
        "wcag_ref": "WCAG 2.4.2 Page Titled (Level A)",
        "explanation": (
            "Rule-Based Fallback (Not AI-Generated): Every HTML document requires a unique, non-empty "
            "<title> inside <head> so screen readers and browser tabs identify the page immediately."
        ),
        "example_pattern": "<head>\n  <title>Descriptive Page Title - Site Name</title>\n</head>",
    },
    "missing_language": {
        "wcag_ref": "WCAG 3.1.1 Language of Page (Level A)",
        "explanation": (
            "Rule-Based Fallback (Not AI-Generated): Set a valid BCP-47 lang attribute on the root <html> "
            "element so screen readers select the correct pronunciation profile."
        ),
        "example_pattern": '<html lang="en">',
    },
    "missing_image_alt": {
        "wcag_ref": "WCAG 1.1.1 Non-text Content (Level A)",
        "explanation": (
            "Rule-Based Fallback (Not AI-Generated): Informative <img> elements require a concise alt "
            "attribute conveying equivalent meaning; purely decorative images should use alt=\"\" with decorative markup."
        ),
        "example_pattern": '<img src="example.png" alt="Concise description of image">',
    },
    "unnamed_button": {
        "wcag_ref": "WCAG 4.1.2 Name, Role, Value (Level A)",
        "explanation": (
            "Rule-Based Fallback (Not AI-Generated): Interactive <button> controls need visible text, "
            "a descriptive aria-label, or aria-labelledby so assistive technologies announce their action."
        ),
        "example_pattern": '<button type="button" aria-label="Open navigation menu">...</button>',
    },
    "empty_link": {
        "wcag_ref": "WCAG 2.4.4 Link Purpose (In Context) (Level A)",
        "explanation": (
            "Rule-Based Fallback (Not AI-Generated): Every <a> link must expose descriptive link text "
            "or an aria-label communicating its destination or purpose."
        ),
        "example_pattern": '<a href="/contact" aria-label="Contact support">Contact support</a>',
    },
    "missing_form_label": {
        "wcag_ref": "WCAG 3.3.2 Labels or Instructions (Level A)",
        "explanation": (
            "Rule-Based Fallback (Not AI-Generated): Form inputs require a programmatically associated "
            "<label for=\"...\"> element or aria-label so users understand expected input."
        ),
        "example_pattern": '<label for="email-input">Email address</label>\n<input id="email-input" type="email">',
    },
}


def generate_rule_based_fallback_suggestions(crawl_data, accessibility_results):
    """Build deterministic, non-AI WCAG remediation guidance for detected FAIL issues.

    Never fabricates image descriptions, page titles, button labels, or fake AI text.
    """

    issues = extract_supported_issues(crawl_data, accessibility_results)
    fallback_items = []
    for issue in issues:
        issue_type = issue.get("issue_type", "")
        tmpl = _RULE_BASED_GUIDANCE_TEMPLATES.get(issue_type, {})
        wcag_ref = tmpl.get("wcag_ref") or "WCAG 2.2 Level A/AA"
        fallback_items.append({
            **issue,
            "suggestion_source": "rule_based_fallback",
            "suggestion_status": "NEEDS_HUMAN_INPUT",
            "fix_value": "",
            "proposed_html": "",
            "explanation": tmpl.get(
                "explanation",
                f"Rule-Based Fallback (Not AI-Generated): Review this element against {wcag_ref}.",
            ),
            "rule_based_guidance": f"{wcag_ref}: {tmpl.get('explanation', issue.get('message', ''))}",
            "example_pattern": tmpl.get("example_pattern", ""),
            "human_prompt": _default_human_prompt(issue),
        })
    return fallback_items


def generate_ai_suggestions(
    crawl_data,
    accessibility_results,
    timeout=35,
    retry_delays=DEFAULT_RETRY_DELAYS,
):
    """Generate Gemini accessibility remediation suggestions with retry and rule-based fallback metadata."""

    issues = extract_supported_issues(crawl_data, accessibility_results)
    if not issues:
        return {
            "ok": True,
            "error": None,
            "error_category": None,
            "model_used": None,
            "suggestions": [],
            "fallback_suggestions": [],
        }

    fallback_suggestions = generate_rule_based_fallback_suggestions(crawl_data, accessibility_results)

    api_key = get_gemini_api_key()
    if not api_key:
        return {
            "ok": False,
            "error": (
                "GEMINI_API_KEY is not configured. Add GEMINI_API_KEY to your .env "
                "or Render environment variables to enable AI-assisted accessibility suggestions."
            ),
            "error_category": "missing_key",
            "model_used": None,
            "suggestions": [],
            "fallback_suggestions": fallback_suggestions,
        }

    headers = {
        "Content-Type": "application/json",
        "X-goog-api-key": api_key,
    }

    try:
        candidate_models = _get_candidate_gemini_models(
            headers,
            timeout=min(timeout, 15),
            get_fn=requests.get,
        )
    except requests.RequestException as exc:
        return {
            "ok": False,
            "error": f"Network error connecting to Gemini API: {type(exc).__name__}.",
            "error_category": "network_timeout",
            "model_used": None,
            "suggestions": [],
            "fallback_suggestions": fallback_suggestions,
        }
    except RuntimeError as exc:
        err_msg = str(exc)
        err_cat = (
            "auth_error"
            if ("401" in err_msg or "403" in err_msg or "400" in err_msg)
            else "api_error"
        )
        return {
            "ok": False,
            "error": f"Gemini model lookup failed: {err_msg}",
            "error_category": err_cat,
            "model_used": None,
            "suggestions": [],
            "fallback_suggestions": fallback_suggestions,
        }

    prompt = _build_remediation_prompt(issues)
    call_result = call_gemini_generate_with_retry(
        headers=headers,
        payload_body={"contents": [{"parts": [{"text": prompt}]}]},
        candidate_models=candidate_models,
        timeout=timeout,
        post_fn=requests.post,
        retry_delays=retry_delays,
    )

    if not call_result.get("ok"):
        return {
            "ok": False,
            "error": call_result.get("error") or "Gemini API request failed.",
            "error_category": call_result.get("error_category") or "api_error",
            "model_used": None,
            "suggestions": [],
            "fallback_suggestions": fallback_suggestions,
        }

    response = call_result["response"]
    model_used = call_result["model_used"]

    try:
        payload = response.json()
        candidates = payload.get("candidates", [])
        if not candidates:
            block_reason = payload.get("promptFeedback", {}).get("blockReason")
            detail = f" (blocked: {block_reason})" if block_reason else ""
            raise ValueError(f"Gemini returned no response candidates{detail}.")

        parts = candidates[0].get("content", {}).get("parts", [])
        text = "\n".join(part.get("text", "") for part in parts if "text" in part).strip()
        if not text:
            raise ValueError("Gemini response contained no text content.")

        parsed_items = _parse_json_array(text)
    except (ValueError, KeyError, TypeError) as exc:
        return {
            "ok": False,
            "error": f"Invalid response from Gemini API: {exc}",
            "error_category": "invalid_response",
            "model_used": model_used,
            "suggestions": [],
            "fallback_suggestions": fallback_suggestions,
        }

    by_check = {
        str(item.get("check", "")).strip(): item
        for item in parsed_items
        if isinstance(item, dict)
    }

    suggestions = [
        {
            **_normalize_suggestion_item(issue, by_check.get(issue["check"], {})),
            "suggestion_source": "gemini_ai",
        }
        for issue in issues
    ]

    return {
        "ok": True,
        "error": None,
        "error_category": None,
        "model_used": model_used,
        "suggestions": suggestions,
        "fallback_suggestions": [],
    }


def apply_fixes_to_html(original_html, approved_fixes):
    """Apply approved remediation fixes to an in-memory BeautifulSoup HTML copy."""

    soup = BeautifulSoup(original_html or "", "html.parser")
    applied_details = []

    for fix in approved_fixes or []:
        check_name = fix.get("check", "")
        fix_value = str(fix.get("fix_value") if fix.get("fix_value") is not None else "").strip()
        target_info = fix.get("target") or _parse_check_target(check_name)

        if not target_info:
            continue

        issue_type = target_info["issue_type"]
        element = _locate_target_element(soup, target_info)
        before_html = _snippet_for_element(element, issue_type)
        applied = False

        if issue_type == "missing_image_alt" and fix.get("mark_decorative") and element is not None:
            element["alt"] = ""
            applied_details.append({
                "check": check_name,
                "issue_type": issue_type,
                "applied": True,
                "fix_value": '"" (decorative)',
                "before_html": before_html,
                "after_html": str(element),
                "human_input_used": bool(fix.get("human_input_used", False)),
            })
            continue

        if not fix_value:
            applied_details.append({
                "check": check_name,
                "issue_type": issue_type,
                "applied": False,
                "fix_value": "",
                "before_html": before_html,
                "after_html": before_html,
                "note": "No fix value provided.",
            })
            continue

        if issue_type == "missing_title":
            if soup.head is None:
                head_tag = soup.new_tag("head")
                if soup.html is not None:
                    soup.html.insert(0, head_tag)
                else:
                    soup.insert(0, head_tag)
            if soup.title is not None:
                soup.title.string = fix_value
            else:
                title_tag = soup.new_tag("title")
                title_tag.string = fix_value
                soup.head.append(title_tag)
            after_html = str(soup.title)
            applied = True

        elif issue_type == "missing_language":
            html_tag = soup.find("html")
            if html_tag is None:
                html_tag = soup.new_tag("html")
                for child in list(soup.contents):
                    html_tag.append(child.extract())
                soup.append(html_tag)
            html_tag["lang"] = fix_value
            after_html = _format_opening_tag(html_tag)
            applied = True

        elif issue_type == "missing_image_alt" and element is not None:
            element["alt"] = fix_value
            after_html = str(element)
            applied = True

        elif issue_type == "unnamed_button" and element is not None:
            element["aria-label"] = fix_value
            after_html = str(element)
            applied = True

        elif issue_type == "empty_link" and element is not None:
            element["aria-label"] = fix_value
            after_html = str(element)
            applied = True

        elif issue_type == "missing_form_label" and element is not None:
            field_id = element.get("id")
            if not field_id:
                field_id = (
                    f"a11y-form-{target_info.get('form_index', 1)}"
                    f"-input-{target_info.get('field_index', 1)}"
                )
                element["id"] = field_id

            existing_label = soup.find("label", attrs={"for": field_id})
            if existing_label is not None:
                existing_label.string = fix_value
                label_tag = existing_label
            else:
                label_tag = soup.new_tag("label", attrs={"for": field_id})
                label_tag.string = fix_value
                element.insert_before(label_tag)

            after_html = f"{label_tag}\n{element}"
            applied = True

        else:
            after_html = before_html

        applied_details.append({
            "check": check_name,
            "issue_type": issue_type,
            "applied": applied,
            "fix_value": fix_value,
            "before_html": before_html,
            "after_html": after_html,
            "human_input_used": bool(fix.get("human_input_used", False)),
        })

    return str(soup), applied_details


def _classify_verification_status(original_status, after_status):
    """Map post-fix analyzer status to RESOLVED, UNRESOLVED, or MANUAL_REVIEW."""

    if after_status == "PASS":
        return "RESOLVED"
    if after_status == "MANUAL_REVIEW":
        return "MANUAL_REVIEW"
    if original_status == "PASS" and after_status == "PASS":
        return "RESOLVED"
    return "UNRESOLVED"


def record_verification_history(record, history_path=DEFAULT_HISTORY_PATH):
    """Append a remediation verification record to JSON history outside dataset/ and models/."""

    path = Path(history_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    history = []
    if path.exists():
        try:
            content = path.read_text(encoding="utf-8").strip()
            if content:
                loaded = json.loads(content)
                if isinstance(loaded, list):
                    history = loaded
        except (OSError, ValueError):
            history = []

    history.append(record)
    path.write_text(json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def verify_remediation(
    original_crawl_data,
    original_results,
    approved_fixes,
    history_path=DEFAULT_HISTORY_PATH,
):
    """Patch HTML preview in memory, re-run analyze_accessibility, and record verification."""

    original_html = (original_crawl_data or {}).get("html") or ""
    corrected_html, applied_details = apply_fixes_to_html(original_html, approved_fixes)

    corrected_crawl_data = extract_crawl_data_from_html(
        corrected_html,
        url=(original_crawl_data or {}).get("url"),
        base_data=original_crawl_data,
    )
    after_results = analyze_accessibility(corrected_crawl_data)

    original_by_check = {
        item.get("check"): item for item in (original_results or [])
    }
    after_by_check = {
        item.get("check"): item for item in after_results
    }

    verification_items = []
    for detail in applied_details:
        check_name = detail["check"]
        orig_item = original_by_check.get(check_name, {})
        after_item = after_by_check.get(check_name)

        orig_status = orig_item.get("status", "FAIL")
        after_status = after_item.get("status") if after_item else "MISSING"
        verification_status = _classify_verification_status(orig_status, after_status)

        verification_items.append({
            "check": check_name,
            "issue_type": detail["issue_type"],
            "original_status": orig_status,
            "original_message": orig_item.get("message", ""),
            "original_html": detail["before_html"],
            "applied_fix": detail["fix_value"],
            "human_input_used": detail.get("human_input_used", False),
            "corrected_html": detail["after_html"],
            "after_status": after_status,
            "after_message": after_item.get("message", "") if after_item else "",
            "verification_status": verification_status,
        })

    summary = {
        "resolved": sum(1 for v in verification_items if v["verification_status"] == "RESOLVED"),
        "unresolved": sum(1 for v in verification_items if v["verification_status"] == "UNRESOLVED"),
        "manual_review": sum(1 for v in verification_items if v["verification_status"] == "MANUAL_REVIEW"),
    }

    record = {
        "record_id": str(uuid.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "url": (original_crawl_data or {}).get("url") or "",
        "summary": summary,
        "items": verification_items,
    }
    saved_path = record_verification_history(record, history_path=history_path)

    return {
        "original_html": original_html,
        "corrected_html": corrected_html,
        "after_results": after_results,
        "verification_items": verification_items,
        "summary": summary,
        "record": record,
        "history_path": str(saved_path),
    }
