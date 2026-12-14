"""WCAG 2.2 bypass-block remediation & failure classification bridge.

Complements modules/ai_accessibility_fixer.py without modifying it, enabling:
- WCAG 2.4.1 Bypass Blocks / Main Landmark evidence inspection, AI fix generation,
  mandatory human approval, isolated BeautifulSoup preview patching, and verification.
- Explicit separation of non-auto-patchable WCAG failures so Remediation Center
  never discards detected failures or confuses them with "zero issues detected".
"""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from modules.accessibility_analyzer import analyze_accessibility
from modules.ai_accessibility_fixer import (
    DEFAULT_HISTORY_PATH,
    DEFAULT_RETRY_DELAYS,
    GEMINI_BASE_URL,
    _extract_gemini_error,
    _get_candidate_gemini_models,
    _parse_json_array,
    call_gemini_generate_with_retry,
    extract_supported_issues,
    record_verification_history,
)
from modules.config import get_gemini_api_key
from modules.crawler import extract_crawl_data_from_html


BYPASS_CHECK_NAME = "Bypass Blocks / Main Landmark (WCAG 2.4.1)"


def _inspect_body_context(raw_html):
    """Extract genuine opening body structure and primary target info without inventing HTML."""

    soup = BeautifulSoup(raw_html or "", "html.parser")
    body = soup.find("body")
    if body is None:
        return "", {
            "has_body": False,
            "has_h1": False,
            "h1_text": "",
            "child_tags": [],
            "body_excerpt": (raw_html or "")[:300],
        }

    h1 = body.find("h1")
    h1_text = h1.get_text(" ", strip=True) if h1 else ""
    child_tags = [
        child.name for child in body.children
        if getattr(child, "name", None)
    ][:8]

    # Show real body opening + top tags snippet (bounded)
    body_str = str(body)
    excerpt = body_str if len(body_str) <= 450 else body_str[:447] + "..."

    return excerpt, {
        "has_body": True,
        "has_h1": bool(h1_text),
        "h1_text": h1_text,
        "child_tags": child_tags,
        "body_excerpt": excerpt,
    }


def extract_wcag_bypass_issue(crawl_data, accessibility_results):
    """Return structured WCAG 2.4.1 Bypass Blocks FAIL details when present."""

    for item in accessibility_results or []:
        if item.get("status") != "FAIL":
            continue
        if item.get("check") != BYPASS_CHECK_NAME and item.get("wcag_id") != "2.4.1":
            continue

        raw_html = (crawl_data or {}).get("html") or ""
        original_html, body_ctx = _inspect_body_context(raw_html)
        return {
            "check": BYPASS_CHECK_NAME,
            "issue_type": "missing_bypass_blocks",
            "wcag_id": "2.4.1",
            "wcag_name": item.get("wcag_name") or "Bypass Blocks",
            "wcag_level": item.get("wcag_level") or "A",
            "principle": item.get("principle") or "Operable",
            "original_status": "FAIL",
            "severity": item.get("severity") or "Medium",
            "message": item.get("message") or "Neither a skip link nor a <main> landmark was detected.",
            "evidence": item.get("evidence") or item.get("message") or "",
            "affected_users": item.get("affected_users") or ["Keyboard users", "Screen reader users"],
            "original_html": original_html or "<body> (missing skip link and <main> landmark) </body>",
            "context": {
                "page_url": (crawl_data or {}).get("url") or "",
                "page_title": (crawl_data or {}).get("title") or "",
                "headings": [
                    h.get("text", "") for h in (crawl_data or {}).get("headings", []) if h.get("text")
                ][:5],
                **body_ctx,
            },
        }
    return None


def extract_unremediable_failures(crawl_data, accessibility_results):
    """Collect real FAIL items that require architectural or manual fixes outside auto-patching."""

    base_checks = {
        item.get("check")
        for item in extract_supported_issues(crawl_data, accessibility_results)
    }
    bypass = extract_wcag_bypass_issue(crawl_data, accessibility_results)
    bypass_check = bypass.get("check") if bypass else None

    unremediable = []
    for item in accessibility_results or []:
        if item.get("status") != "FAIL":
            continue
        chk = item.get("check", "")
        if chk in base_checks or chk == bypass_check:
            continue
        unremediable.append({
            "check": chk,
            "wcag_id": item.get("wcag_id", ""),
            "wcag_name": item.get("wcag_name", ""),
            "wcag_level": item.get("wcag_level", ""),
            "principle": item.get("principle", ""),
            "severity": item.get("severity", "Medium"),
            "message": item.get("message", ""),
            "evidence": item.get("evidence") or item.get("message", ""),
            "affected_element": item.get("affected_element", ""),
            "recommended_correction": item.get("recommended_correction", ""),
        })
    return unremediable


def _build_bypass_prompt(issue):
    """Build strict Gemini prompt for WCAG 2.4.1 using only observed page context."""

    payload = {
        "check": issue["check"],
        "wcag_id": "2.4.1",
        "evidence": issue["evidence"],
        "original_html": issue["original_html"],
        "context": issue["context"],
    }
    return (
        "You are an accessibility remediation assistant evaluating WCAG 2.4.1 (Bypass Blocks).\n"
        "Inspect the real scanned HTML structure below.\n\n"
        "RULES:\n"
        "1. NEVER invent webpage sections, navigation items, or copy that do not exist in original_html.\n"
        "2. If context has real body content (has_body=true and child_tags non-empty), recommend a clear skip link label "
        "(such as 'Skip to main content') and wrapping primary content in <main id=\"main-content\">.\n"
        "3. If body content is empty/missing or unclear, set status to \"NEEDS_HUMAN_INPUT\" and ask the user "
        "to confirm which block represents primary main content.\n"
        "4. Return ONLY a 1-element JSON array:\n"
        '[{"check": "Bypass Blocks / Main Landmark (WCAG 2.4.1)", "status": "SUGGESTION_READY" | "NEEDS_HUMAN_INPUT", '
        '"fix_value": "<skip link label, e.g. Skip to main content>", "explanation": "...", "human_prompt": "..."}]\n\n'
        f"Issue:\n{json.dumps(payload, ensure_ascii=False, indent=2)}"
    )


def apply_bypass_fix_to_html(original_html, skip_label="Skip to main content"):
    """Insert a skip-to-main link and wrap primary non-chrome body content in <main> in-memory."""

    clean_label = str(skip_label or "").strip()
    if not clean_label:
        return str(original_html or ""), False, str(original_html or "")

    soup = BeautifulSoup(original_html or "", "html.parser")
    body = soup.find("body")
    if body is None:
        return str(soup), False, str(original_html or "")

    # Avoid duplicating existing <main> or skip link
    main_tag = body.find("main")
    if main_tag is None:
        main_tag = soup.new_tag("main", id="main-content")
        nodes_to_wrap = []
        for child in list(body.children):
            tag_name = getattr(child, "name", None)
            if tag_name in ("header", "nav", "script", "style"):
                continue
            if getattr(child, "attrs", None) and child.get("id") == "skip-to-main-link":
                continue
            nodes_to_wrap.append(child)

        for node in nodes_to_wrap:
            main_tag.append(node.extract())

        # Insert <main> right after header/nav chrome or at end of body
        insert_pos = 0
        for idx, child in enumerate(list(body.children)):
            if getattr(child, "name", None) in ("header", "nav"):
                insert_pos = idx + 1
        body.insert(insert_pos, main_tag)
    elif not main_tag.get("id"):
        main_tag["id"] = "main-content"

    target_id = main_tag.get("id") or "main-content"
    existing_skip = body.find("a", attrs={"href": f"#{target_id}"})
    if existing_skip is None:
        skip_link = soup.new_tag(
            "a",
            attrs={"href": f"#{target_id}", "class": "skip-link"},
        )
        skip_link.string = clean_label
        body.insert(0, skip_link)

    body_preview = str(body)
    if len(body_preview) > 550:
        body_preview = body_preview[:547] + "..."
    return str(soup), True, body_preview


def generate_rule_based_bypass_fallback(crawl_data, accessibility_results):
    """Build deterministic rule-based WCAG 2.4.1 guidance without fabricating AI responses."""

    issue = extract_wcag_bypass_issue(crawl_data, accessibility_results)
    if issue is None:
        return None
    return {
        **issue,
        "suggestion_source": "rule_based_fallback",
        "suggestion_status": "NEEDS_HUMAN_INPUT",
        "fix_value": "",
        "proposed_html": "",
        "explanation": (
            "Rule-Based Fallback (Not AI-Generated): WCAG 2.4.1 Bypass Blocks recommends providing "
            "an in-page skip link (<a href=\"#main-content\">Skip to main content</a>) and wrapping "
            "primary page content inside a <main id=\"main-content\"> landmark."
        ),
        "example_pattern": '<a href="#main-content" class="skip-link">Skip to main content</a>\n<main id="main-content">...</main>',
        "human_prompt": "Enter or confirm the skip link label below (for example: Skip to main content) and approve to preview.",
    }


def generate_wcag_bypass_suggestion(
    crawl_data,
    accessibility_results,
    timeout=35,
    retry_delays=DEFAULT_RETRY_DELAYS,
):
    """Generate Gemini suggestion for WCAG 2.4.1 Bypass Blocks / Main Landmark."""

    issue = extract_wcag_bypass_issue(crawl_data, accessibility_results)
    if issue is None:
        return {
            "ok": True,
            "error": None,
            "error_category": None,
            "model_used": None,
            "suggestion": None,
            "fallback_suggestion": None,
        }

    fallback_suggestion = generate_rule_based_bypass_fallback(crawl_data, accessibility_results)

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
            "suggestion": None,
            "fallback_suggestion": fallback_suggestion,
        }

    headers = {"Content-Type": "application/json", "X-goog-api-key": api_key}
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
            "suggestion": None,
            "fallback_suggestion": fallback_suggestion,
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
            "suggestion": None,
            "fallback_suggestion": fallback_suggestion,
        }

    prompt = _build_bypass_prompt(issue)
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
            "error": call_result.get("error") or "Gemini API error.",
            "error_category": call_result.get("error_category") or "api_error",
            "model_used": None,
            "suggestion": None,
            "fallback_suggestion": fallback_suggestion,
        }

    response = call_result["response"]
    model_used = call_result["model_used"]

    try:
        payload = response.json()
        parts = (payload.get("candidates") or [])[0].get("content", {}).get("parts", [])
        text = "\n".join(p.get("text", "") for p in parts if "text" in p).strip()
        parsed = _parse_json_array(text)
        raw_item = parsed[0] if parsed and isinstance(parsed[0], dict) else {}
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        return {
            "ok": False,
            "error": f"Invalid response from Gemini API: {exc}",
            "error_category": "invalid_response",
            "model_used": model_used,
            "suggestion": None,
            "fallback_suggestion": fallback_suggestion,
        }

    raw_status = str(raw_item.get("status") or "").strip().upper()
    fix_value = str(raw_item.get("fix_value") or "").strip()
    explanation = str(raw_item.get("explanation") or "").strip()
    human_prompt = str(raw_item.get("human_prompt") or "").strip()

    if raw_status != "SUGGESTION_READY" or not fix_value or not issue["context"].get("has_body"):
        suggestion = {
            **issue,
            "suggestion_source": "gemini_ai",
            "suggestion_status": "NEEDS_HUMAN_INPUT",
            "fix_value": "",
            "proposed_html": "",
            "explanation": explanation or "Verify where primary page content begins before adding <main> and skip link.",
            "human_prompt": human_prompt or "Provide the skip link label (for example: Skip to main content).",
        }
    else:
        _, _, preview_html = apply_bypass_fix_to_html((crawl_data or {}).get("html") or "", fix_value)
        suggestion = {
            **issue,
            "suggestion_source": "gemini_ai",
            "suggestion_status": "SUGGESTION_READY",
            "fix_value": fix_value,
            "proposed_html": preview_html,
            "explanation": explanation or "Adds an accessible skip link and wraps main content inside <main id='main-content'>.",
            "human_prompt": "",
        }

    return {
        "ok": True,
        "error": None,
        "error_category": None,
        "model_used": model_used,
        "suggestion": suggestion,
        "fallback_suggestion": None,
    }


def verify_wcag_bypass_remediation(
    original_crawl_data,
    original_results,
    skip_label,
    human_input_used=False,
    history_path=DEFAULT_HISTORY_PATH,
):
    """Apply approved WCAG 2.4.1 fix to an isolated HTML copy, re-analyze, and record audit history."""

    original_html = (original_crawl_data or {}).get("html") or ""
    corrected_html, applied, after_snippet = apply_bypass_fix_to_html(original_html, skip_label)

    corrected_crawl_data = extract_crawl_data_from_html(
        corrected_html,
        url=(original_crawl_data or {}).get("url"),
        base_data=original_crawl_data,
    )
    after_results = analyze_accessibility(corrected_crawl_data)

    after_item = next(
        (item for item in after_results if item.get("check") == BYPASS_CHECK_NAME or item.get("wcag_id") == "2.4.1"),
        None,
    )
    orig_item = next(
        (item for item in (original_results or []) if item.get("check") == BYPASS_CHECK_NAME or item.get("wcag_id") == "2.4.1"),
        {},
    )
    orig_status = orig_item.get("status", "FAIL")
    # If bypass rule check passed (no FAIL entry emitted in after_results, or explicit PASS), classify RESOLVED
    if after_item is None or after_item.get("status") == "PASS":
        after_status = "PASS"
        ver_status = "RESOLVED"
        after_msg = "In-page skip link and <main id='main-content'> landmark verified on isolated preview."
    elif after_item.get("status") == "MANUAL_REVIEW":
        after_status = "MANUAL_REVIEW"
        ver_status = "MANUAL_REVIEW"
        after_msg = after_item.get("message", "")
    else:
        after_status = after_item.get("status", "FAIL")
        ver_status = "UNRESOLVED"
        after_msg = after_item.get("message", "")

    before_snippet, _ = _inspect_body_context(original_html)
    ver_item = {
        "check": BYPASS_CHECK_NAME,
        "wcag_id": "2.4.1",
        "issue_type": "missing_bypass_blocks",
        "original_status": orig_status,
        "original_message": orig_item.get("message", "Bypass link and <main> landmark missing."),
        "original_html": before_snippet,
        "applied_fix": str(skip_label or "").strip() if applied else "",
        "human_input_used": bool(human_input_used),
        "corrected_html": after_snippet if applied else before_snippet,
        "after_status": after_status,
        "after_message": after_msg,
        "verification_status": ver_status,
    }
    summary = {
        "resolved": 1 if ver_status == "RESOLVED" else 0,
        "unresolved": 1 if ver_status == "UNRESOLVED" else 0,
        "manual_review": 1 if ver_status == "MANUAL_REVIEW" else 0,
    }
    record = {
        "record_id": str(uuid.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "url": (original_crawl_data or {}).get("url") or "",
        "summary": summary,
        "items": [ver_item],
    }
    saved_path = record_verification_history(record, history_path=history_path)

    return {
        "original_html": original_html,
        "corrected_html": corrected_html,
        "after_results": after_results,
        "verification_items": [ver_item],
        "summary": summary,
        "record": record,
        "history_path": str(saved_path),
    }
