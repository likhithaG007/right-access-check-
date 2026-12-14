
import inspect
import io
import json
import os
import re
import time
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
import joblib
from bs4 import BeautifulSoup

from flask import Flask, jsonify, make_response, render_template, request, send_file

from modules.url_validator import (
    _format_http_status_error,
    detect_access_restriction,
    validate_navigation_destination,
    validate_url,
    verify_target_url,
)
from modules.crawler import crawl_website, extract_crawl_data_from_html
from modules.ml_feature_extractor import (
    extract_features,
    prepare_feature_dataframe,
)
from modules.ml_v2_integration import PHASE_C_DISCLAIMER, predict_shadow_v2
from modules.report_generator import (
    create_safe_report_filename,
    generate_json_report,
    generate_pdf_report,
    validate_scan_id,
)

from modules.accessibility_analyzer import (
    analyze_accessibility,
    analyze_wcag_22,
)
from modules.usability_analyzer import analyze_usability
from modules.performance_analyzer import analyze_performance
from modules.ai_accessibility_fixer import (
    DEFAULT_HISTORY_PATH,
    extract_supported_issues,
    generate_ai_suggestions,
    generate_rule_based_fallback_suggestions,
    verify_remediation,
)
from modules.ai_chatbot import (
    MAX_HISTORY_MESSAGES,
    MAX_USER_MESSAGE_LENGTH,
    ask_access_ai,
    build_scan_html_context,
)
from modules.wcag_remediation import (
    extract_unremediable_failures,
    extract_wcag_bypass_issue,
    generate_rule_based_bypass_fallback,
    generate_wcag_bypass_suggestion,
    verify_wcag_bypass_remediation,
)
from modules.source_code_analyzer import (
    MAX_SOURCE_CODE_BYTES,
    SUPPORTED_LANGUAGES,
    analyze_non_html_source_code,
    get_supported_languages_meta,
    validate_source_code_input,
)


app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

MODEL_PATH = os.path.join(
    BASE_DIR, "models", "random_forest_synthetic_model.pkl"
)

FEATURE_PATH = os.path.join(
    BASE_DIR, "models", "synthetic_feature_columns.pkl"
)

MAX_SCAN_STORE_SIZE = 20
SCAN_STORE = OrderedDict()
GENERAL_CHAT_HISTORY = []
SCAN_RATE_TIMESTAMPS = {}
SCAN_RATE_LIMIT_PER_MIN = int(os.getenv("SCAN_RATE_LIMIT_PER_MIN", "30"))


def _check_scan_rate_limit():
    """Apply a basic per-IP sliding-window scan rate limit in non-testing mode."""

    if app.testing or SCAN_RATE_LIMIT_PER_MIN <= 0:
        return True, ""

    forwarded = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    client_ip = forwarded or request.remote_addr or "unknown"
    now = time.monotonic()
    recent = [ts for ts in SCAN_RATE_TIMESTAMPS.get(client_ip, []) if now - ts < 60.0]
    if len(recent) >= SCAN_RATE_LIMIT_PER_MIN:
        SCAN_RATE_TIMESTAMPS[client_ip] = recent
        return False, "Rate limit exceeded. Please wait a minute before scanning another website."
    recent.append(now)
    SCAN_RATE_TIMESTAMPS[client_ip] = recent
    return True, ""


def save_scan_state(scan_state):
    """Store a bounded number of recent scan states in memory."""

    scan_id = scan_state["scan_id"]
    if scan_id in SCAN_STORE:
        SCAN_STORE.move_to_end(scan_id)
    SCAN_STORE[scan_id] = scan_state
    while len(SCAN_STORE) > MAX_SCAN_STORE_SIZE:
        SCAN_STORE.popitem(last=False)


def get_recent_scans(limit=6):
    """Return recent scan summaries from SCAN_STORE in reverse chronological order."""

    summaries = []
    for state in reversed(list(SCAN_STORE.values())):
        pred = state.get("prediction_result")
        if not pred:
            continue
        acc = pred.get("accessibility_summary", {})
        fail_count = acc.get("fail", 0)
        manual_count = acc.get("manual", 0)
        summaries.append({
            "scan_id": state.get("scan_id", ""),
            "website_url": state.get("website_url", ""),
            "scan_source": state.get("scan_source", "live_url"),
            "scan_method": state.get("scan_method", "Playwright Chromium Browser"),
            "status": pred.get("status", "UNKNOWN"),
            "pass_count": acc.get("pass", 0),
            "fail_count": fail_count,
            "manual_count": manual_count,
            "issue_count": fail_count + manual_count,
            "scan_date": state.get("scan_date", datetime.now().strftime("%b %d, %Y")),
        })
        if len(summaries) >= limit:
            break
    return summaries


def _latest_scan_url():
    """Return the most recent scanned URL if available."""

    for state in reversed(list(SCAN_STORE.values())):
        if state.get("website_url"):
            return state["website_url"]
    return ""


def _short_domain(url):
    """Return a concise readable host or path label for chart axes."""

    text = str(url or "").replace("https://", "").replace("http://", "").strip("/")
    if len(text) <= 22:
        return text or "Scan"
    return text[:20] + "…"


def _categorize_issue_label(check_name):
    """Map an accessibility check name to a compact distribution category."""

    name = str(check_name or "")
    if "Image" in name:
        return "Missing Alt Text"
    if "Button" in name or "Link" in name:
        return "Buttons & Links"
    if "Form" in name:
        return "Form Labels"
    if name in ("Page Title", "Page Language"):
        return "Page Metadata"
    if "Color Contrast" in name:
        return "Color Contrast"
    return "Headings & Manual"


def _build_scan_report_summary(prediction_result, crawl_data):
    """Derive uncluttered audit highlights and priority issues from real scan data."""

    if not prediction_result:
        return None

    acc_results = prediction_result.get("accessibility_results", [])
    usa_results = prediction_result.get("usability_results", [])
    perf_results = prediction_result.get("performance_results", [])
    acc_sum = prediction_result.get("accessibility_summary", {})
    total_acc = acc_sum.get("pass", 0) + acc_sum.get("fail", 0) + acc_sum.get("manual", 0)
    pass_rate = round((acc_sum.get("pass", 0) / total_acc) * 100, 1) if total_acc > 0 else None

    supported_by_check = {
        item["check"]: item.get("original_html", "")
        for item in extract_supported_issues(crawl_data, acc_results)
    }
    bypass_issue = extract_wcag_bypass_issue(crawl_data, acc_results)
    if bypass_issue:
        supported_by_check[bypass_issue["check"]] = bypass_issue.get("original_html", "")

    severity_rank = {"High": 0, "Medium": 1, "Low": 2, "None": 3}

    priority_candidates = [
        item for item in acc_results
        if item.get("status") == "FAIL"
    ]
    priority_candidates.sort(
        key=lambda item: severity_rank.get(item.get("severity", "Medium"), 2)
    )

    priority_issues = [
        {
            "check": item.get("check", ""),
            "wcag_id": item.get("wcag_id", ""),
            "wcag_name": item.get("wcag_name", ""),
            "wcag_level": item.get("wcag_level", ""),
            "severity": item.get("severity", ""),
            "message": item.get("message", ""),
            "element_html": supported_by_check.get(item.get("check", ""), "") or item.get("affected_element", ""),
            "recommended_correction": item.get("recommended_correction", ""),
            "remediable": item.get("check", "") in supported_by_check,
        }
        for item in priority_candidates[:6]
    ]

    acc_highlights = [
        item.get("message", "")
        for item in acc_results
        if item.get("status") == "FAIL"
    ][:2] or ["No automated accessibility failures detected."]

    usa_priority = (
        [item.get("message", "") for item in usa_results if item.get("status") == "FAIL"]
        + [item.get("message", "") for item in usa_results if item.get("status") == "MANUAL_REVIEW"]
        + [item.get("message", "") for item in usa_results if item.get("status") == "NOT_EVALUATED"]
    )
    usa_highlights = usa_priority[:2] or ["All usability checks passed."]

    perf_highlights = [
        item.get("message", "")
        for item in perf_results
    ][:2]

    load_time = (crawl_data or {}).get("load_time")
    status_code = (crawl_data or {}).get("status_code")
    http_error_status = None
    if status_code is not None:
        try:
            code_int = int(status_code)
            if code_int >= 400:
                http_error_status = code_int
        except (ValueError, TypeError):
            http_error_status = None

    return {
        "pass_rate": pass_rate,
        "total_acc_checks": total_acc,
        "total_issues": acc_sum.get("fail", 0) + acc_sum.get("manual", 0),
        "priority_issues": priority_issues,
        "total_fail_count": len(priority_candidates),
        "acc_highlights": acc_highlights,
        "usa_highlights": usa_highlights,
        "perf_highlights": perf_highlights,
        "load_time": load_time,
        "status_code": status_code,
        "http_error_status": http_error_status,
        "target_load_failed": http_error_status is not None,
        "source_code_meta": prediction_result.get("source_code_meta"),
    }


def _explain_why_issue_matters(item):
    """Build a short real-data reason explaining who an accessibility failure affects."""

    affected = item.get("affected_users") or []
    message = (item.get("message") or "").strip()
    if affected:
        users_text = ", ".join(affected)
        return f"Impacts {users_text}. {message}".strip()
    return message or "Barrier prevents assistive technologies or users from interpreting this element."


def _build_dashboard_analytics(active_scan_state):
    """Build real-data Dashboard overview health metrics, Top 5 corrections, charts, and attention summary."""

    scans_chrono = [
        state for state in SCAN_STORE.values()
        if state.get("prediction_result")
    ]

    total_passed = 0
    total_failed = 0
    total_manual = 0

    category_counts = OrderedDict([
        ("Missing Alt Text", 0),
        ("Buttons & Links", 0),
        ("Form Labels", 0),
        ("Page Metadata", 0),
        ("Color Contrast", 0),
        ("Headings & Manual", 0),
    ])

    priority_counts = {"Critical": 0, "High": 0, "Medium": 0}
    all_fail_candidates = []
    severity_rank = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}

    for st in scans_chrono:
        pred = st["prediction_result"]
        acc = pred.get("accessibility_summary", {})
        total_passed += acc.get("pass", 0)
        total_failed += acc.get("fail", 0)
        total_manual += acc.get("manual", 0)

        scan_id = st["scan_id"]
        short_host = _short_domain(st.get("website_url"))
        supported_checks = {
            supp["check"]
            for supp in extract_supported_issues(
                st.get("crawl_data"),
                pred.get("accessibility_results", []),
            )
        }

        for item in pred.get("accessibility_results", []):
            status = item.get("status")
            sev = (item.get("severity") or "Medium").title()
            if status in ("FAIL", "MANUAL_REVIEW"):
                cat = _categorize_issue_label(item.get("check", ""))
                category_counts[cat] = category_counts.get(cat, 0) + 1
                if sev in priority_counts:
                    priority_counts[sev] += 1

            if status == "FAIL":
                chk = item.get("check", "")
                is_remediable = chk in supported_checks
                all_fail_candidates.append({
                    "scan_id": scan_id,
                    "website_host": short_host,
                    "check": chk,
                    "wcag_id": item.get("wcag_id", ""),
                    "wcag_name": item.get("wcag_name", ""),
                    "wcag_level": item.get("wcag_level", ""),
                    "severity": sev if sev in ("Critical", "High", "Medium") else "Medium",
                    "rank": severity_rank.get(sev, 3),
                    "message": item.get("message", ""),
                    "why_it_matters": _explain_why_issue_matters(item),
                    "recommended_correction": item.get("recommended_correction", ""),
                    "remediable": is_remediable,
                    "remediation_url": f"/remediation?scan_id={scan_id}",
                    "assistant_url": f"/assistant?scan_id={scan_id}",
                })

    total_checks_overall = total_passed + total_failed + total_manual
    health_score = (
        round((total_passed / total_checks_overall) * 100, 1)
        if total_checks_overall > 0
        else None
    )

    # Prioritize active scan failures first if present, then overall failures by Critical -> High -> Medium
    active_id = active_scan_state.get("scan_id") if active_scan_state else None
    all_fail_candidates.sort(
        key=lambda c: (0 if c["scan_id"] == active_id else 1, c["rank"], c["check"])
    )

    # Deduplicate identical check+scan pairs for the Top 5 Corrections Needed list
    top_corrections = all_fail_candidates[:5]

    issue_distribution = [
        {"label": label, "count": count}
        for label, count in category_counts.items()
    ]

    scan_trends = []
    for idx, st in enumerate(scans_chrono[-8:], start=1):
        pred = st["prediction_result"]
        acc = pred.get("accessibility_summary", {})
        tot = acc.get("pass", 0) + acc.get("fail", 0) + acc.get("manual", 0)
        rate = round((acc.get("pass", 0) / tot) * 100, 1) if tot > 0 else 0
        scan_trends.append({
            "label": f"#{idx} {_short_domain(st.get('website_url'))}",
            "pass_rate": rate,
            "issues": acc.get("fail", 0) + acc.get("manual", 0),
        })

    attention_items = []
    if scans_chrono:
        if priority_counts["Critical"] > 0 or priority_counts["High"] > 0:
            attention_items.append(
                f"{priority_counts['Critical']} Critical and {priority_counts['High']} High priority accessibility items detected across {len(scans_chrono)} scan(s)."
            )
        else:
            attention_items.append(
                f"0 Critical/High failures recorded; {priority_counts['Medium']} Medium priority item(s) remain."
            )

        non_zero = [(k, v) for k, v in category_counts.items() if v > 0]
        if non_zero:
            top_cat, top_val = max(non_zero, key=lambda pair: pair[1])
            attention_items.append(
                f"Top recurring issue category: {top_cat} ({top_val} occurrence(s))."
            )

        if total_manual > 0:
            attention_items.append(
                f"{total_manual} check(s) require manual human verification (keyboard focus order, decorative images, or structure)."
            )

        if len(scan_trends) >= 2:
            prev_issues = scan_trends[-2]["issues"]
            curr_issues = scan_trends[-1]["issues"]
            if curr_issues < prev_issues:
                attention_items.append(
                    f"Positive trend: detected issues dropped from {prev_issues} to {curr_issues} in the latest scan."
                )
            elif curr_issues > prev_issues:
                attention_items.append(
                    f"Latest scan detected more issues ({curr_issues}) than the previous scan ({prev_issues})."
                )
        else:
            attention_items.append("Run at least 2 scans to track accessibility improvement trends over time.")

    wcag_source = active_scan_state if (active_scan_state and active_scan_state.get("prediction_result")) else (scans_chrono[-1] if scans_chrono else None)
    wcag_eval = (wcag_source.get("prediction_result") or {}).get("wcag_evaluation") if wcag_source else None
    wcag_summary = (wcag_eval or {}).get("summary")

    return {
        "health_score": health_score,
        "total_passed": total_passed,
        "total_failed": total_failed,
        "total_manual": total_manual,
        "total_issues": total_failed + total_manual,
        "priority_counts": priority_counts,
        "attention_items": attention_items,
        "top_corrections": top_corrections,
        "issue_distribution": issue_distribution,
        "scan_trends": scan_trends,
        "wcag_summary": wcag_summary,
    }


def _render_scan(
    message="",
    success=False,
    website_url="",
    prediction_result=None,
    scan_state=None,
    offer_supplied_html=False,
    supplied_html_text="",
    source_label="",
    active_input_tab="url",
    selected_language="html",
):
    """Render the dedicated Scan Website page consistently with no-store caching."""

    if scan_state and scan_state.get("website_url"):
        active_url = scan_state["website_url"]
    elif not success and message:
        # Never show a previous scan's URL in the top badge alongside a failed scan attempt
        active_url = ""
    else:
        active_url = _latest_scan_url()
    crawl_data = scan_state.get("crawl_data") if scan_state else None
    report_summary = _build_scan_report_summary(prediction_result, crawl_data)
    resolved_tab = "html" if (offer_supplied_html or active_input_tab == "html") else "url"
    lang_key = str(selected_language or "html").strip().lower()
    if lang_key not in SUPPORTED_LANGUAGES:
        lang_key = "html"
    response = make_response(
        render_template(
            "scan.html",
            active_page="scan",
            active_scan_url=active_url,
            message=message,
            success=success,
            website_url=website_url,
            prediction_result=prediction_result,
            scan_state=scan_state,
            report_summary=report_summary,
            offer_supplied_html=offer_supplied_html,
            supplied_html_text=supplied_html_text,
            source_label=source_label,
            active_input_tab=resolved_tab,
            selected_language=lang_key,
            supported_languages=get_supported_languages_meta(),
        )
    )
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


def _render_dashboard(
    message="",
    success=False,
    website_url="",
    prediction_result=None,
    scan_state=None,
):
    """Render the main analytics dashboard template consistently across routes."""

    if scan_state and scan_state.get("website_url"):
        active_url = scan_state["website_url"]
    elif not success and message:
        # Never show a previous scan's URL in the top badge alongside a failed scan attempt
        active_url = ""
    else:
        active_url = _latest_scan_url()
    all_scans = get_recent_scans(limit=MAX_SCAN_STORE_SIZE)
    analytics = _build_dashboard_analytics(scan_state)
    return render_template(
        "dashboard.html",
        active_page="dashboard",
        active_scan_url=active_url,
        message=message,
        success=success,
        website_url=website_url,
        prediction_result=prediction_result,
        scan_state=scan_state,
        recent_scans=all_scans,
        total_scans=len(all_scans),
        analytics=analytics,
    )


def _dev_scan_log(message):
    """Emit temporary non-secret URL scan diagnostics during local development."""

    if os.getenv("ALLOW_LOCAL_TARGETS", "").strip().lower() in {"1", "true", "yes"} or app.debug:
        print(f"[SCAN_TRACE] {message}", flush=True)


def _execute_scan_from_form(website_url, render_target="scan"):
    """Validate URL, verify HTTP reachability & SSRF safety, run full analysis, and render."""

    submitted_raw = str(website_url or "").strip()
    _dev_scan_log(f"Received form website_url='{submitted_raw}' render_target='{render_target}'")
    rate_ok, rate_err = _check_scan_rate_limit()
    if not rate_ok:
        renderer = _render_dashboard if render_target == "dashboard" else _render_scan
        return renderer(
            message=rate_err,
            success=False,
            website_url=submitted_raw,
            prediction_result=None,
            scan_state=None,
        )

    verification = verify_target_url(submitted_raw)
    success = bool(verification.get("ok"))
    browser_fallback = bool(verification.get("browser_fallback_allowed"))
    message = verification.get("error") or ""
    prediction_result = None
    scan_state = None
    display_url = verification.get("submitted_url") or submitted_raw
    _dev_scan_log(
        f"Verified submitted_url='{verification.get('submitted_url')}' ok={success} "
        f"http_status={verification.get('status_code')} browser_fallback={browser_fallback} "
        f"final_url='{verification.get('final_url')}'"
    )

    if success or browser_fallback:
        target_final_url = verification["final_url"]
        if browser_fallback and not success:
            _dev_scan_log(f"Requests returned 403; running single Playwright browser check for '{target_final_url}'")
        try:
            prediction_result = analyze_website(
                target_final_url,
                submitted_url=verification["submitted_url"],
                verification_meta=verification,
            )
            success = True
            scan_state = SCAN_STORE.get(prediction_result["scan_id"])
            display_url = prediction_result.get("final_url") or target_final_url
            message = "Website analysis completed successfully!"
            _dev_scan_log(
                f"Completed scan_id='{prediction_result['scan_id']}' final_url='{display_url}'"
            )
        except Exception as error:
            success = False
            err_text = str(error)
            if err_text.startswith(("HTTP ", "Access restricted", "Blocked ", "DNS ", "TLS/SSL", "Connection ", "Page load ")):
                message = err_text
            else:
                message = f"Analysis failed: {err_text}"
            prediction_result = None
            scan_state = None
            app.logger.exception("Website analysis failed")

    offer_supplied_html = (not success) and any(
        token in (message or "").lower()
        for token in ("403", "401", "429", "cloudflare", "captcha", "anti-bot", "bot protection", "aborted")
    )

    renderer = _render_dashboard if render_target == "dashboard" else _render_scan
    render_kwargs = {
        "message": message,
        "success": success,
        "website_url": display_url,
        "prediction_result": prediction_result,
        "scan_state": scan_state,
    }
    if render_target == "scan":
        render_kwargs["offer_supplied_html"] = offer_supplied_html
    return renderer(**render_kwargs)


def count_status(results):
    """Count mutually exclusive PASS, FAIL, MANUAL_REVIEW, and NOT_EVALUATED statuses."""

    passed = sum(1 for item in results if item.get("status") == "PASS")
    failed = sum(1 for item in results if item.get("status") == "FAIL")
    manual = sum(1 for item in results if item.get("status") == "MANUAL_REVIEW")
    not_evaluated = sum(1 for item in results if item.get("status") == "NOT_EVALUATED")
    return {
        "pass": passed,
        "fail": failed,
        "manual": manual,
        "not_evaluated": not_evaluated,
        "total": len(results),
    }


def _classify_crawler_error(raw_error, target_url):
    """Map low-level Playwright/network exceptions into understandable scan error messages."""

    text = str(raw_error or "").strip()
    lower = text.lower()
    if "blocked unsafe" in lower:
        return text
    if "err_cert_" in lower or "ssl" in lower or "certificate" in lower:
        return f"TLS/SSL certificate verification failed for '{target_url}'."
    if "timeout" in lower or "timed out" in lower:
        return f"Page load timed out while rendering '{target_url}'."
    if "err_name_not_resolved" in lower:
        return f"DNS resolution failed for '{target_url}'."
    if "err_connection_refused" in lower:
        return f"Connection refused by target server at '{target_url}'."
    if "err_aborted" in lower or "err_blocked_by_client" in lower:
        return f"Browser navigation was aborted or blocked while loading '{target_url}'."
    if "executable doesn't exist" in lower or "failed to launch" in lower or "browser" in lower and "launch" in lower:
        return f"Browser launch failure in Playwright Chromium runtime: {text}"
    return f"Page load failure for '{target_url}': {text}"


MAX_SUPPLIED_HTML_BYTES = 2_000_000


def _finalize_analysis_pipeline(
    page_data,
    submitted_label,
    final_label,
    scan_source="live_url",
    scan_method="Playwright Chromium Browser",
    http_status_code=200,
    redirected=False,
    redirect_chain=None,
):
    """Run accessibility, WCAG 2.2, usability, performance, ML, and remediation extraction on parsed page_data."""

    if not os.path.exists(MODEL_PATH):
        raise FileNotFoundError("Trained ML model not found.")

    if not os.path.exists(FEATURE_PATH):
        raise FileNotFoundError("Feature columns file not found.")

    # Accessibility analysis & WCAG 2.2 rule-by-rule evaluation
    print("Step 2: Accessibility analysis...")
    accessibility_results = analyze_accessibility(page_data)
    wcag_evaluation = analyze_wcag_22(page_data)

    # Usability analysis
    print("Step 3: Usability analysis...")
    usability_input = {
        **page_data,
        "title": page_data.get("title") or "",
        "page_text": page_data.get("page_text") or "",
    }
    usability_results = analyze_usability(usability_input)

    # Performance analysis
    print("Step 4: Performance analysis...")
    performance_results = analyze_performance(page_data)

    # Extract ML features
    print("Step 5: Extracting ML features...")
    features = extract_features(page_data)
    if not features:
        raise Exception("Feature extraction failed.")

    # Load model and validate input features
    print("Step 6: Loading Random Forest model...")
    model = joblib.load(MODEL_PATH)
    feature_columns = joblib.load(FEATURE_PATH)
    input_data = prepare_feature_dataframe(features, feature_columns)

    # ML prediction
    print("Step 7: Predicting accessibility status...")
    prediction = model.predict(input_data)[0]
    probabilities = model.predict_proba(input_data)[0]
    probability_dict = dict(zip(model.classes_, probabilities))

    pass_probability = probability_dict.get(0, 0) * 100
    fail_probability = probability_dict.get(1, 0) * 100
    prediction_status = "FAIL" if prediction == 1 else "PASS"

    accessibility_summary = count_status(accessibility_results)
    usability_summary = count_status(usability_results)
    performance_summary = count_status(performance_results)

    supported_issues = extract_supported_issues(page_data, accessibility_results)
    bypass_issue = extract_wcag_bypass_issue(page_data, accessibility_results)
    unremediable_failures = extract_unremediable_failures(page_data, accessibility_results)

    target_load_failed = bool(http_status_code is not None and http_status_code >= 400)
    scan_id = str(uuid.uuid4())
    scan_timestamp = datetime.now(timezone.utc).isoformat()
    analyzers_executed = [
        "Accessibility Analyzer",
        "WCAG 2.2 Level A & AA Evaluator",
        "Usability Analyzer",
        "Performance Analyzer",
        "ML Feature Extractor & Random Forest",
        "AI Remediation Issue Extractor",
    ]

    # Shadow / experimental ML V2 prediction (never overrides V1 or rule-based WCAG results)
    try:
        ml_v2_prediction = predict_shadow_v2(page_data)
    except Exception as v2_error:
        app.logger.warning("Experimental ML V2 shadow prediction failed safely: %s", v2_error)
        ml_v2_prediction = {
            "available": False,
            "status": "PREDICTION_ERROR",
            "pass_probability": None,
            "fail_probability": None,
            "model_version": "diversified_v1",
            "model_status": "Experimental",
            "explanation": f"Experimental ML V2 failed safely without interrupting scan results: {v2_error}",
            "warnings": [],
            "disclaimer": PHASE_C_DISCLAIMER,
            "error": str(v2_error),
        }

    print("Website analysis completed!")

    prediction_result = {
        "scan_id": scan_id,
        "scan_source": scan_source,
        "scan_method": scan_method,
        "submitted_url": submitted_label,
        "final_url": final_label,
        "website_url": final_label,
        "redirected": redirected,
        "redirect_chain": redirect_chain or [],
        "timestamp": scan_timestamp,
        "analyzers_executed": analyzers_executed,
        "status": prediction_status,
        "pass_probability": round(pass_probability, 2),
        "fail_probability": round(fail_probability, 2),
        "ml_v2_prediction": ml_v2_prediction,
        "features": features,
        "accessibility_results": accessibility_results,
        "usability_results": usability_results,
        "performance_results": performance_results,
        "accessibility_summary": accessibility_summary,
        "usability_summary": usability_summary,
        "performance_summary": performance_summary,
        "supported_issue_count": len(supported_issues) + (1 if bypass_issue else 0),
        "base_supported_issue_count": len(supported_issues),
        "unremediable_fail_count": len(unremediable_failures),
        "http_status_code": http_status_code,
        "target_load_failed": target_load_failed,
        "wcag_evaluation": wcag_evaluation,
    }

    save_scan_state({
        "scan_id": scan_id,
        "scan_source": scan_source,
        "scan_method": scan_method,
        "submitted_url": submitted_label,
        "final_url": final_label,
        "website_url": final_label,
        "redirected": redirected,
        "http_status_code": http_status_code,
        "timestamp": scan_timestamp,
        "scan_date": datetime.now().strftime("%b %d, %Y"),
        "crawl_data": page_data,
        "prediction_result": prediction_result,
        "ai_suggestions": None,
        "ai_model_used": None,
        "suggestion_source": None,
        "ai_error": None,
        "verification_result": None,
        "wcag_bypass_suggestion": None,
        "wcag_bypass_model_used": None,
        "wcag_bypass_source": None,
        "wcag_bypass_error": None,
        "wcag_bypass_verification": None,
        "chat_history": [],
    })

    return prediction_result


_KNOWN_HTML_TAGS = frozenset({
    "html", "head", "body", "title", "meta", "link", "style", "script", "noscript", "base",
    "main", "header", "nav", "footer", "section", "article", "aside", "address",
    "h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "span", "pre", "code", "blockquote",
    "a", "img", "picture", "source", "figure", "figcaption", "svg", "canvas", "iframe",
    "video", "audio", "track", "button", "form", "fieldset", "legend", "label", "input",
    "select", "option", "optgroup", "textarea", "datalist", "output", "progress", "meter",
    "ul", "ol", "li", "dl", "dt", "dd", "menu", "table", "caption", "thead", "tbody",
    "tfoot", "tr", "th", "td", "colgroup", "col", "strong", "em", "b", "i", "u", "s",
    "small", "sub", "sup", "mark", "abbr", "time", "br", "hr", "details", "summary", "dialog",
})

_HTML_CLOSED_TAG_RE = re.compile(r"<\s*([a-zA-Z][a-zA-Z0-9:-]*)(?:\s[^>]*)?/?>", re.DOTALL)
_HTML_DOCTYPE_RE = re.compile(r"<!doctype\s+html\b[^>]*>", re.IGNORECASE)


def validate_supplied_html(raw_html):
    """Validate that pasted or uploaded markup contains genuine HTML without binary noise."""

    html_text = "" if raw_html is None else str(raw_html).strip()
    if not html_text:
        raise ValueError("Please paste HTML markup or upload an .html/.htm file to analyze.")

    if len(html_text.encode("utf-8", errors="ignore")) > MAX_SUPPLIED_HTML_BYTES:
        raise ValueError("Supplied HTML exceeds the 2 MB maximum analysis size.")

    if "\x00" in html_text:
        raise ValueError("Supplied content contains invalid binary bytes and cannot be analyzed as HTML.")

    stripped_lower = html_text.lstrip().lower()
    has_doctype = bool(_HTML_DOCTYPE_RE.search(html_text))
    if stripped_lower.startswith(("{", "[")) and not has_doctype and "<html" not in stripped_lower:
        raise ValueError(
            "Supplied content appears to be JSON rather than HTML. "
            "Please paste a valid HTML document (for example, starting with <!DOCTYPE html> or <html>)."
        )

    matched_tags = [tag.lower() for tag in _HTML_CLOSED_TAG_RE.findall(html_text)]
    if not matched_tags:
        raise ValueError(
            "Supplied content does not appear to contain valid HTML tags. "
            "Please paste a valid HTML document (for example, starting with <!DOCTYPE html> or <html>)."
        )

    soup = BeautifulSoup(html_text, "html.parser")
    parsed_tag_names = {el.name.lower() for el in soup.find_all(True) if getattr(el, "name", None)}
    if not parsed_tag_names:
        raise ValueError(
            "Supplied content could not be parsed as valid HTML elements. "
            "Please paste a valid HTML document."
        )

    if not has_doctype and not (parsed_tag_names & _KNOWN_HTML_TAGS):
        raise ValueError(
            "Supplied content does not contain recognized HTML elements. "
            "Please paste a valid HTML document (for example, starting with <!DOCTYPE html> or <html>)."
        )

    return html_text


def analyze_supplied_html(raw_html, source_label="", filename="", source_filename=""):
    """Analyze user-provided HTML or an authorized HTML export without network crawling."""

    html_text = validate_supplied_html(raw_html)

    clean_label = (filename or source_label or "Authorized HTML Export").strip()[:120]
    display_label = f"Supplied HTML: {clean_label}"

    page_data = extract_crawl_data_from_html(
        html_text,
        url=display_label,
        base_data={"load_time": 0.0, "status_code": None},
    )
    if not (page_data.get("html") or "").strip():
        raise ValueError("Supplied HTML produced empty parsed content.")

    prediction_result = _finalize_analysis_pipeline(
        page_data,
        submitted_label=display_label,
        final_label=display_label,
        scan_source="supplied_html",
        scan_method="User-Supplied HTML / Authorized Export",
        http_status_code=None,
        redirected=False,
        redirect_chain=[],
    )
    html_meta = SUPPORTED_LANGUAGES["html"]
    acc_rows = prediction_result.get("accessibility_results", [])
    source_meta = {
        "input_mode": "supplied_html",
        "selected_language": "html",
        "selected_language_label": html_meta["label"],
        "source_filename": (source_filename or filename or None),
        "analysis_type": html_meta["analysis_type"],
        "parser_name": html_meta["parser_name"],
        "supported_checks": [r["check"] for r in acc_rows if r.get("status") != "NOT_EVALUATED"],
        "unsupported_checks": list(html_meta["unsupported_checks_meta"]),
        "manual_review_requirements": [
            f"{r['check']}: {r['message']}" for r in acc_rows if r.get("status") == "MANUAL_REVIEW"
        ],
        "limitations": [
            html_meta["coverage_summary"],
            "Offline HTML mode evaluates static markup only without browser CSS cascade rendering or performance timing.",
        ],
    }
    prediction_result["source_code_meta"] = source_meta
    scan_state = SCAN_STORE.get(prediction_result["scan_id"])
    if scan_state:
        scan_state["source_code_meta"] = source_meta
    return prediction_result


def analyze_website(website_url, submitted_url=None, verification_meta=None):

    # 1. Check model files and validate URL before launching Playwright
    if not os.path.exists(MODEL_PATH):
        raise FileNotFoundError("Trained ML model not found.")

    if not os.path.exists(FEATURE_PATH):
        raise FileNotFoundError("Feature columns file not found.")

    valid_syntax, normalized_target = validate_url(website_url)
    if not valid_syntax:
        raise ValueError(normalized_target)

    submitted = submitted_url or normalized_target

    # 2. Crawl the exact verified website URL via Playwright
    print(f"Step 1: Crawling website ({normalized_target})...")

    crawler_sig = inspect.signature(crawl_website)
    if "route_validator" in crawler_sig.parameters:
        page_data = crawl_website(
            normalized_target,
            route_validator=validate_navigation_destination,
        )
    else:
        page_data = crawl_website(normalized_target)

    if not page_data:
        raise RuntimeError(f"Page load failure: crawler returned no data for '{normalized_target}'.")

    if page_data.get("error"):
        raise RuntimeError(_classify_crawler_error(page_data.get("error"), normalized_target))

    raw_status_code = page_data.get("status_code")
    http_status_code = None
    if raw_status_code is not None:
        try:
            http_status_code = int(raw_status_code)
        except (ValueError, TypeError):
            http_status_code = None
    elif verification_meta and verification_meta.get("status_code") is not None:
        http_status_code = verification_meta["status_code"]

    effective_url = (page_data.get("url") or normalized_target).strip()
    rendered_html = (page_data.get("html") or "").strip()

    restriction_err = detect_access_restriction(
        rendered_html,
        status_code=http_status_code,
        title=page_data.get("title"),
        url=effective_url,
    )
    if restriction_err:
        raise RuntimeError(restriction_err)

    if not rendered_html:
        raise RuntimeError(f"Page load failure: '{normalized_target}' returned empty HTML content.")

    redirected = effective_url != submitted or bool((verification_meta or {}).get("redirected"))
    return _finalize_analysis_pipeline(
        page_data,
        submitted_label=submitted,
        final_label=effective_url,
        scan_source="live_url",
        scan_method="Playwright Chromium Browser",
        http_status_code=http_status_code,
        redirected=redirected,
        redirect_chain=(verification_meta or {}).get("redirect_chain", []),
    )


@app.route("/", methods=["GET", "POST"])
def home():
    """Render the SaaS home page on GET, and preserve legacy POST / scanning."""

    if request.method == "POST":
        website_url = request.form.get("website", "").strip()
        return _execute_scan_from_form(website_url, render_target="scan")

    return render_template(
        "home.html",
        active_page="home",
        active_scan_url=_latest_scan_url(),
    )


@app.route("/scan", methods=["GET", "POST"])
def scan():
    """Dedicated Scan Website page for live URLs and supplied HTML exports."""

    if request.method == "POST":
        scan_mode = request.form.get("scan_mode", "live_url").strip()
        if scan_mode in ("supplied_html", "source_code"):
            selected_language = (request.form.get("source_language") or "html").strip().lower()
            raw_html = request.form.get("supplied_html", "")
            source_label = request.form.get("source_label", "").strip()
            preserved_html = raw_html[:200_000] if isinstance(raw_html, str) else ""
            uploaded = request.files.get("html_file")
            filename = ""
            if uploaded and uploaded.filename:
                filename = os.path.basename(uploaded.filename)
                if ".." in uploaded.filename:
                    return _render_scan(
                        message="Invalid uploaded filename.",
                        success=False,
                        website_url="",
                        offer_supplied_html=True,
                        supplied_html_text=preserved_html,
                        source_label=source_label,
                        active_input_tab="html",
                        selected_language=selected_language,
                    )
                raw_bytes = uploaded.read(MAX_SUPPLIED_HTML_BYTES + 1)
                if len(raw_bytes) > MAX_SUPPLIED_HTML_BYTES:
                    return _render_scan(
                        message="Uploaded file exceeds the 2 MB maximum analysis size.",
                        success=False,
                        website_url="",
                        offer_supplied_html=True,
                        supplied_html_text=preserved_html,
                        source_label=source_label,
                        active_input_tab="html",
                        selected_language=selected_language,
                    )
                if not raw_html.strip():
                    raw_html = raw_bytes.decode("utf-8", errors="replace")
                    preserved_html = raw_html[:200_000]
            try:
                validate_source_code_input(
                    raw_html,
                    language=selected_language,
                    filename=filename,
                    html_validator=validate_supplied_html,
                )
                if selected_language == "html":
                    prediction_result = analyze_supplied_html(
                        raw_html,
                        source_label=source_label,
                        filename=filename,
                        source_filename=filename,
                    )
                    scan_state = SCAN_STORE.get(prediction_result["scan_id"])
                    success_msg = (
                        "Supplied HTML export analyzed successfully (offline HTML mode — not a live website fetch)."
                    )
                else:
                    prediction_result, page_data = analyze_non_html_source_code(
                        raw_html,
                        language=selected_language,
                        source_label=source_label,
                        filename=filename,
                        status_counter=count_status,
                    )
                    scan_state = {
                        "scan_id": prediction_result["scan_id"],
                        "scan_source": "source_code",
                        "scan_method": prediction_result["scan_method"],
                        "source_code_meta": prediction_result["source_code_meta"],
                        "submitted_url": prediction_result["submitted_url"],
                        "final_url": prediction_result["final_url"],
                        "website_url": prediction_result["website_url"],
                        "redirected": False,
                        "http_status_code": None,
                        "timestamp": prediction_result["timestamp"],
                        "scan_date": datetime.now().strftime("%b %d, %Y"),
                        "crawl_data": page_data,
                        "prediction_result": prediction_result,
                        "ai_suggestions": None,
                        "ai_model_used": None,
                        "ai_error": None,
                        "verification_result": None,
                        "wcag_bypass_suggestion": None,
                        "wcag_bypass_model_used": None,
                        "wcag_bypass_error": None,
                        "wcag_bypass_verification": None,
                        "chat_history": [],
                    }
                    save_scan_state(scan_state)
                    lang_label = SUPPORTED_LANGUAGES[selected_language]["label"]
                    success_msg = (
                        f"Static {lang_label} source code analyzed safely offline (zero code execution, zero external requests)."
                    )

                _dev_scan_log(
                    f"POST /scan {scan_mode} lang='{selected_language}' scan_id='{prediction_result['scan_id']}' label='{prediction_result['submitted_url']}'"
                )
                return _render_scan(
                    message=success_msg,
                    success=True,
                    website_url="",
                    prediction_result=prediction_result,
                    scan_state=scan_state,
                    offer_supplied_html=True,
                    supplied_html_text=preserved_html,
                    source_label=source_label,
                    active_input_tab="html",
                    selected_language=selected_language,
                )
            except ValueError as err:
                return _render_scan(
                    message=str(err),
                    success=False,
                    website_url="",
                    offer_supplied_html=True,
                    supplied_html_text=preserved_html,
                    source_label=source_label,
                    active_input_tab="html",
                    selected_language=selected_language,
                )
            except Exception as err:
                app.logger.exception("Source code analysis failed")
                return _render_scan(
                    message=f"Source code analysis failed: {err}",
                    success=False,
                    website_url="",
                    offer_supplied_html=True,
                    supplied_html_text=preserved_html,
                    source_label=source_label,
                    active_input_tab="html",
                    selected_language=selected_language,
                )

        website_url = request.form.get("website", "").strip()
        _dev_scan_log(f"POST /scan request.form['website']='{website_url}'")
        return _execute_scan_from_form(website_url, render_target="scan")

    requested_scan_id = request.args.get("scan_id", "").strip()
    if requested_scan_id:
        scan_state = SCAN_STORE.get(requested_scan_id)
        if not scan_state:
            return _render_scan(
                message="Selected scan session was not found or expired. Please run a new scan.",
                success=False,
            )
        SCAN_STORE.move_to_end(requested_scan_id)
        is_source_mode = scan_state.get("scan_source") in ("supplied_html", "source_code")
        meta = scan_state.get("source_code_meta") or {}
        return _render_scan(
            website_url="" if is_source_mode else scan_state["website_url"],
            prediction_result=scan_state["prediction_result"],
            scan_state=scan_state,
            offer_supplied_html=is_source_mode,
            active_input_tab="html" if is_source_mode else "url",
            selected_language=meta.get("selected_language", "html"),
        )

    return _render_scan()


def _serve_audit_report(scan_id, report_format):
    """Validate scan_id and stream a generated PDF or JSON report for that exact scan."""

    if not validate_scan_id(scan_id):
        return _render_scan(
            message="Invalid scan identifier provided for report download.",
            success=False,
        ), 400

    scan_state = SCAN_STORE.get(scan_id)
    if not scan_state or not scan_state.get("prediction_result"):
        return _render_scan(
            message="Selected scan session was not found or expired. Please run a new scan before downloading its report.",
            success=False,
        ), 404

    SCAN_STORE.move_to_end(scan_id)
    pred = scan_state["prediction_result"]
    crawl_data = scan_state.get("crawl_data")
    report_summary = _build_scan_report_summary(pred, crawl_data)

    try:
        if report_format == "pdf":
            payload = generate_pdf_report(scan_state, report_summary=report_summary)
            mimetype = "application/pdf"
        elif report_format == "json":
            payload = generate_json_report(scan_state, report_summary=report_summary)
            mimetype = "application/json; charset=utf-8"
        else:
            return _render_scan(message="Unsupported report download format.", success=False), 400
    except Exception:
        app.logger.exception("Audit report generation failed for scan_id=%s", scan_id)
        is_supplied = scan_state.get("scan_source") == "supplied_html"
        return _render_scan(
            message="Unable to generate the requested audit report at this time.",
            success=False,
            website_url="" if is_supplied else scan_state.get("website_url", ""),
            prediction_result=pred,
            scan_state=scan_state,
            offer_supplied_html=is_supplied,
        ), 500

    filename = create_safe_report_filename(
        pred.get("final_url") or pred.get("submitted_url") or scan_state.get("website_url"),
        scan_id,
        report_format,
        timestamp=pred.get("timestamp"),
    )
    resp = make_response(
        send_file(
            io.BytesIO(payload),
            mimetype=mimetype,
            as_attachment=True,
            download_name=filename,
        )
    )
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@app.route("/download-report/pdf/<scan_id>", methods=["GET"])
def download_pdf_report(scan_id):
    """Download the multi-page PDF accessibility audit report for the specified scan."""

    return _serve_audit_report(scan_id, "pdf")


@app.route("/download-report/json/<scan_id>", methods=["GET"])
def download_json_report(scan_id):
    """Download the structured JSON accessibility audit report for the specified scan."""

    return _serve_audit_report(scan_id, "json")


@app.route("/dashboard", methods=["GET", "POST"])
def dashboard():
    """Dedicated analytics Dashboard for completed scans, KPIs, charts, and scan history."""

    if request.method == "POST":
        website_url = request.form.get("website", "").strip()
        return _execute_scan_from_form(website_url, render_target="dashboard")

    requested_scan_id = request.args.get("scan_id", "").strip()
    if requested_scan_id:
        scan_state = SCAN_STORE.get(requested_scan_id)
        if not scan_state:
            return _render_dashboard(
                message="Selected scan session was not found or expired. Please run a new scan.",
                success=False,
            )
        SCAN_STORE.move_to_end(requested_scan_id)
        return _render_dashboard(
            message="Loaded scan results from recent history.",
            success=True,
            website_url=scan_state["website_url"],
            prediction_result=scan_state["prediction_result"],
            scan_state=scan_state,
        )

    latest_state = None
    for state in reversed(list(SCAN_STORE.values())):
        if state.get("prediction_result"):
            latest_state = state
            break

    if latest_state:
        return _render_dashboard(
            website_url=latest_state["website_url"],
            prediction_result=latest_state["prediction_result"],
            scan_state=latest_state,
        )

    return _render_dashboard()


@app.route("/assistant", methods=["GET", "POST"])
def assistant():
    """Dedicated standalone AccessAI Assistant workspace (scan-aware or general mode)."""

    global GENERAL_CHAT_HISTORY
    error_message = ""
    scan_state = None
    requested_mode = request.args.get("scan_id", "").strip()

    if request.method == "POST":
        scan_id = request.form.get("scan_id", "").strip()
        is_general = scan_id in ("", "general")

        if not is_general:
            scan_state = SCAN_STORE.get(scan_id)
            if not scan_state or not scan_state.get("prediction_result"):
                error_message = (
                    "Selected scan session was not found or expired. "
                    "Run a new scan from Scan Website to chat about its results."
                )
            else:
                SCAN_STORE.move_to_end(scan_id)

        if not error_message:
            chat_history = (
                GENERAL_CHAT_HISTORY
                if is_general
                else scan_state.setdefault("chat_history", [])
            )
            if request.form.get("action") == "clear":
                if is_general:
                    GENERAL_CHAT_HISTORY = []
                else:
                    scan_state["chat_history"] = []
            else:
                user_message = request.form.get("message", "").strip()
                if not user_message:
                    error_message = "Please enter a question for AccessAI Assistant."
                elif len(user_message) > MAX_USER_MESSAGE_LENGTH:
                    error_message = (
                        f"Message exceeds maximum length of {MAX_USER_MESSAGE_LENGTH} characters."
                    )
                else:
                    if is_general:
                        result = ask_access_ai(
                            scan_id="general",
                            accessibility_findings=[],
                            usability_findings=[],
                            performance_findings=[],
                            html_context={},
                            user_question=user_message,
                            conversation_history=chat_history,
                        )
                    else:
                        prediction = scan_state["prediction_result"]
                        html_context = build_scan_html_context(
                            scan_state.get("crawl_data"),
                            prediction.get("accessibility_results", []),
                        )
                        result = ask_access_ai(
                            scan_id=scan_id,
                            accessibility_findings=prediction.get("accessibility_results", []),
                            usability_findings=prediction.get("usability_results", []),
                            performance_findings=prediction.get("performance_results", []),
                            html_context=html_context,
                            user_question=user_message,
                            conversation_history=chat_history,
                        )

                    if result.get("ok"):
                        chat_history.append({"role": "user", "content": user_message})
                        chat_history.append({"role": "assistant", "content": result["reply"]})
                        trimmed = chat_history[-MAX_HISTORY_MESSAGES:]
                        if is_general:
                            GENERAL_CHAT_HISTORY = trimmed
                        else:
                            scan_state["chat_history"] = trimmed
                    else:
                        error_message = result.get("error", "Unable to reach AccessAI Assistant.")
    else:
        if requested_mode == "general":
            scan_state = None
        elif requested_mode:
            candidate = SCAN_STORE.get(requested_mode)
            if not candidate or not candidate.get("prediction_result"):
                error_message = (
                    "Selected scan session was not found or expired. "
                    "Run a new scan from Scan Website to chat about its results."
                )
            else:
                SCAN_STORE.move_to_end(requested_mode)
                scan_state = candidate
        else:
            for state in reversed(list(SCAN_STORE.values())):
                if state.get("prediction_result"):
                    scan_state = state
                    break

    if scan_state is not None:
        scan_state.setdefault("chat_history", [])
        active_chat_history = scan_state["chat_history"]
        active_chat_id = scan_state["scan_id"]
    else:
        active_chat_history = GENERAL_CHAT_HISTORY
        active_chat_id = "general"

    recent_questions = [
        item.get("content", "")
        for item in reversed(active_chat_history)
        if item.get("role") == "user"
    ][:6]

    active_url = (
        scan_state.get("website_url")
        if scan_state
        else _latest_scan_url()
    )

    return render_template(
        "assistant.html",
        active_page="assistant",
        active_scan_url=active_url,
        scan_state=scan_state,
        active_chat_id=active_chat_id,
        active_chat_history=active_chat_history,
        recent_questions=recent_questions,
        recent_scans=get_recent_scans(limit=MAX_SCAN_STORE_SIZE),
        error_message=error_message,
        max_message_length=MAX_USER_MESSAGE_LENGTH,
    )


@app.route("/api/chat", methods=["POST"])
def api_chat():
    """JSON chat endpoint for AccessAI Assistant (per-scan or general accessibility mode)."""

    global GENERAL_CHAT_HISTORY

    try:
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({
                "ok": False,
                "error": "Invalid JSON request payload.",
            }), 400

        scan_id = str(payload.get("scan_id") or "").strip()
        is_general = scan_id in ("", "general")
        scan_state = None

        if not is_general:
            scan_state = SCAN_STORE.get(scan_id)
            if not scan_state or not scan_state.get("prediction_result"):
                return jsonify({
                    "ok": False,
                    "error": "Scan session not found or expired. Please scan a website first.",
                }), 404
            SCAN_STORE.move_to_end(scan_id)
            chat_history = scan_state.setdefault("chat_history", [])
        else:
            scan_id = "general"
            chat_history = GENERAL_CHAT_HISTORY

        if str(payload.get("action") or "").strip().lower() == "clear":
            if is_general:
                GENERAL_CHAT_HISTORY = []
            else:
                scan_state["chat_history"] = []
            return jsonify({
                "ok": True,
                "scan_id": scan_id,
                "chat_history": [],
            }), 200

        user_message = str(payload.get("message") or "").strip()
        if not user_message:
            return jsonify({
                "ok": False,
                "error": "Please enter a question for AccessAI Assistant.",
            }), 400

        if len(user_message) > MAX_USER_MESSAGE_LENGTH:
            return jsonify({
                "ok": False,
                "error": (
                    f"Message exceeds maximum length of {MAX_USER_MESSAGE_LENGTH} characters."
                ),
            }), 400

        if is_general:
            result = ask_access_ai(
                scan_id="general",
                accessibility_findings=[],
                usability_findings=[],
                performance_findings=[],
                html_context={},
                user_question=user_message,
                conversation_history=chat_history,
            )
        else:
            prediction = scan_state["prediction_result"]
            html_context = build_scan_html_context(
                scan_state.get("crawl_data"),
                prediction.get("accessibility_results", []),
                wcag_evaluation=prediction.get("wcag_evaluation"),
            )
            result = ask_access_ai(
                scan_id=scan_id,
                accessibility_findings=prediction.get("accessibility_results", []),
                usability_findings=prediction.get("usability_results", []),
                performance_findings=prediction.get("performance_results", []),
                html_context=html_context,
                user_question=user_message,
                conversation_history=chat_history,
            )

        if not result.get("ok"):
            return jsonify({
                "ok": False,
                "error": result.get("error", "Unable to reach AccessAI Assistant."),
            }), 502

        chat_history.append({"role": "user", "content": user_message})
        chat_history.append({"role": "assistant", "content": result["reply"]})
        trimmed = chat_history[-MAX_HISTORY_MESSAGES:]
        if is_general:
            GENERAL_CHAT_HISTORY = trimmed
        else:
            scan_state["chat_history"] = trimmed

        return jsonify({
            "ok": True,
            "scan_id": scan_id,
            "reply": result["reply"],
            "model_used": result.get("model_used"),
            "chat_history": trimmed,
        }), 200
    except Exception:
        app.logger.exception("Unexpected error in /api/chat")
        return jsonify({
            "ok": False,
            "error": "An unexpected error occurred while processing your question. Please try again.",
        }), 500


_ISSUE_CATEGORIES = {
    "missing_title": "Page Metadata",
    "missing_language": "Page Metadata",
    "missing_image_alt": "Images",
    "unnamed_button": "Buttons & Links",
    "empty_link": "Buttons & Links",
    "missing_form_label": "Forms",
    "missing_bypass_blocks": "Navigation & Landmarks",
}


def load_remediation_history(limit=10, history_path=DEFAULT_HISTORY_PATH):
    """Load recent persisted remediation verification records safely."""

    path = Path(history_path)
    if not path.exists():
        return []
    try:
        raw = path.read_text(encoding="utf-8").strip()
        if not raw:
            return []
        records = json.loads(raw)
        if not isinstance(records, list):
            return []
        return list(reversed(records[-limit:]))
    except (OSError, ValueError):
        return []


def _group_issues_by_category(items, accessibility_results=None):
    """Group issues/suggestions by category and attach WCAG 2.2 metadata from accessibility_results."""

    by_check = {
        res.get("check"): res
        for res in (accessibility_results or [])
        if res.get("check")
    }
    grouped = {}
    for index, item in enumerate(items or []):
        category = _ISSUE_CATEGORIES.get(
            item.get("issue_type"),
            "Other Accessibility Checks",
        )
        matched = by_check.get(item.get("check"), {})
        enriched = {
            **item,
            "index": index,
            "wcag_id": item.get("wcag_id") or matched.get("wcag_id", ""),
            "wcag_name": item.get("wcag_name") or matched.get("wcag_name", ""),
            "wcag_level": item.get("wcag_level") or matched.get("wcag_level", ""),
            "principle": item.get("principle") or matched.get("principle", ""),
            "evidence": item.get("evidence") or matched.get("evidence", ""),
            "recommended_correction": item.get("recommended_correction") or matched.get("recommended_correction", ""),
        }
        grouped.setdefault(category, []).append(enriched)
    return grouped


def _render_remediation(
    message="",
    success=False,
    scan_state=None,
):
    """Render the dedicated Remediation Center page consistently."""

    active_url = (
        scan_state.get("website_url")
        if scan_state
        else _latest_scan_url()
    )
    grouped_suggestions = {}
    grouped_detected_issues = {}
    bypass_issue = None
    unremediable_failures = []
    has_base_supported = False
    has_any_failures = False

    if scan_state:
        acc_results = scan_state.get("prediction_result", {}).get("accessibility_results", [])
        has_any_failures = any(item.get("status") == "FAIL" for item in acc_results)
        detected = extract_supported_issues(
            scan_state.get("crawl_data"),
            acc_results,
        )
        has_base_supported = len(detected) > 0
        bypass_issue = extract_wcag_bypass_issue(
            scan_state.get("crawl_data"),
            acc_results,
        )
        unremediable_failures = extract_unremediable_failures(
            scan_state.get("crawl_data"),
            acc_results,
        )
        if scan_state.get("ai_suggestions") is not None:
            grouped_suggestions = _group_issues_by_category(
                scan_state.get("ai_suggestions"),
                accessibility_results=acc_results,
            )
        else:
            grouped_detected_issues = _group_issues_by_category(
                detected,
                accessibility_results=acc_results,
            )

    return render_template(
        "remediation.html",
        active_page="remediation",
        active_scan_url=active_url,
        message=message,
        success=success,
        scan_state=scan_state,
        recent_scans=get_recent_scans(limit=MAX_SCAN_STORE_SIZE),
        grouped_suggestions=grouped_suggestions,
        grouped_detected_issues=grouped_detected_issues,
        bypass_issue=bypass_issue,
        unremediable_failures=unremediable_failures,
        has_base_supported=has_base_supported,
        has_any_failures=has_any_failures,
        remediation_history=load_remediation_history(),
    )


@app.route("/remediation", methods=["GET"])
def remediation():
    """Dedicated Remediation Center page with category grouping and audit history."""

    requested_scan_id = request.args.get("scan_id", "").strip()
    message = ""
    success = False
    scan_state = None

    if requested_scan_id:
        candidate = SCAN_STORE.get(requested_scan_id)
        if not candidate or not candidate.get("prediction_result"):
            message = (
                "Selected scan session was not found or expired. "
                "Please run a new scan from the Dashboard."
            )
            success = False
        else:
            SCAN_STORE.move_to_end(requested_scan_id)
            scan_state = candidate
    else:
        for state in reversed(list(SCAN_STORE.values())):
            if state.get("prediction_result"):
                scan_state = state
                break

    return _render_remediation(
        message=message,
        success=success,
        scan_state=scan_state,
    )


@app.route("/generate-suggestions", methods=["POST"])
def generate_suggestions_route():
    """Generate Gemini accessibility fix suggestions for an existing scan."""

    scan_id = request.form.get("scan_id", "").strip()
    scan_state = SCAN_STORE.get(scan_id)

    if not scan_state:
        return _render_remediation(
            message="Scan session not found or expired. Please analyse the website again.",
            success=False,
        )

    SCAN_STORE.move_to_end(scan_id)
    acc_results = scan_state["prediction_result"]["accessibility_results"]
    base_detected = extract_supported_issues(scan_state["crawl_data"], acc_results)
    bypass_issue = extract_wcag_bypass_issue(scan_state["crawl_data"], acc_results)

    if base_detected:
        suggestion_response = generate_ai_suggestions(
            scan_state["crawl_data"],
            acc_results,
        )

        if suggestion_response.get("ok"):
            scan_state["ai_suggestions"] = suggestion_response["suggestions"]
            scan_state["ai_model_used"] = suggestion_response.get("model_used")
            scan_state["suggestion_source"] = "gemini_ai"
            scan_state["ai_error"] = None
            scan_state["verification_result"] = None
            banner_message = "AI suggestions generated successfully. Review and approve fixes before verification."
        else:
            fallback = (
                suggestion_response.get("fallback_suggestions")
                or generate_rule_based_fallback_suggestions(scan_state["crawl_data"], acc_results)
            )
            raw_error = suggestion_response.get(
                "error",
                "Unable to generate AI accessibility suggestions.",
            )
            err_category = suggestion_response.get("error_category", "")
            scan_state["ai_suggestions"] = fallback
            scan_state["ai_model_used"] = None
            scan_state["suggestion_source"] = "rule_based_fallback"
            scan_state["verification_result"] = None
            if err_category in ("auth_error", "missing_key", "bad_request"):
                scan_state["ai_error"] = (
                    f"{raw_error} Showing rule-based recommendations instead so you can review and apply fixes manually."
                )
            else:
                scan_state["ai_error"] = (
                    f"Gemini is temporarily unavailable. Showing rule-based recommendations instead. "
                    f"Please try AI suggestions again. ({raw_error})"
                )
            banner_message = "Gemini is temporarily unavailable. Showing rule-based recommendations instead."
    elif bypass_issue is not None:
        bypass_response = generate_wcag_bypass_suggestion(
            scan_state["crawl_data"],
            acc_results,
        )
        if bypass_response.get("ok"):
            scan_state["wcag_bypass_suggestion"] = bypass_response["suggestion"]
            scan_state["wcag_bypass_model_used"] = bypass_response.get("model_used")
            scan_state["wcag_bypass_source"] = "gemini_ai"
            scan_state["wcag_bypass_error"] = None
            scan_state["wcag_bypass_verification"] = None
            banner_message = "AI suggestions generated successfully for WCAG 2.4.1 Bypass Blocks / Main Landmark."
        else:
            fallback_bypass = (
                bypass_response.get("fallback_suggestion")
                or generate_rule_based_bypass_fallback(scan_state["crawl_data"], acc_results)
            )
            raw_error = bypass_response.get("error", "Unable to generate WCAG 2.4.1 suggestion.")
            scan_state["wcag_bypass_suggestion"] = fallback_bypass
            scan_state["wcag_bypass_model_used"] = None
            scan_state["wcag_bypass_source"] = "rule_based_fallback"
            scan_state["wcag_bypass_verification"] = None
            scan_state["wcag_bypass_error"] = (
                f"Gemini is temporarily unavailable. Showing rule-based WCAG 2.4.1 guidance instead. "
                f"Please try AI suggestions again. ({raw_error})"
            )
            banner_message = "Gemini is temporarily unavailable. Showing rule-based recommendations instead."
    else:
        banner_message = "No auto-patchable issues available; review manual/architectural failures below."

    return _render_remediation(
        message=banner_message,
        success=True,
        scan_state=scan_state,
    )


@app.route("/generate-wcag-bypass-suggestion", methods=["POST"])
def generate_wcag_bypass_suggestion_route():
    """Generate Gemini suggestion specifically for WCAG 2.4.1 Bypass Blocks / Main Landmark."""

    scan_id = request.form.get("scan_id", "").strip()
    scan_state = SCAN_STORE.get(scan_id)
    if not scan_state:
        return _render_remediation(
            message="Scan session not found or expired. Please analyse the website again.",
            success=False,
        )

    SCAN_STORE.move_to_end(scan_id)
    acc_results = scan_state["prediction_result"]["accessibility_results"]
    bypass_response = generate_wcag_bypass_suggestion(
        scan_state["crawl_data"],
        acc_results,
    )
    if bypass_response.get("ok"):
        scan_state["wcag_bypass_suggestion"] = bypass_response["suggestion"]
        scan_state["wcag_bypass_model_used"] = bypass_response.get("model_used")
        scan_state["wcag_bypass_source"] = "gemini_ai"
        scan_state["wcag_bypass_error"] = None
        scan_state["wcag_bypass_verification"] = None
        banner_message = "AI suggestions generated successfully for WCAG 2.4.1."
    else:
        fallback_bypass = (
            bypass_response.get("fallback_suggestion")
            or generate_rule_based_bypass_fallback(scan_state["crawl_data"], acc_results)
        )
        raw_error = bypass_response.get("error", "Unable to generate WCAG 2.4.1 suggestion.")
        scan_state["wcag_bypass_suggestion"] = fallback_bypass
        scan_state["wcag_bypass_model_used"] = None
        scan_state["wcag_bypass_source"] = "rule_based_fallback"
        scan_state["wcag_bypass_verification"] = None
        scan_state["wcag_bypass_error"] = (
            f"Gemini is temporarily unavailable. Showing rule-based WCAG 2.4.1 guidance instead. "
            f"Please try AI suggestions again. ({raw_error})"
        )
        banner_message = "Gemini is temporarily unavailable. Showing rule-based recommendations instead."

    return _render_remediation(
        message=banner_message,
        success=True,
        scan_state=scan_state,
    )


@app.route("/verify-wcag-bypass-fix", methods=["POST"])
def verify_wcag_bypass_fix_route():
    """Apply user-approved WCAG 2.4.1 skip-link & <main> landmark fix to isolated HTML preview."""

    scan_id = request.form.get("scan_id", "").strip()
    scan_state = SCAN_STORE.get(scan_id)
    if not scan_state:
        return _render_remediation(
            message="Scan session not found or expired. Please analyse the website again.",
            success=False,
        )

    SCAN_STORE.move_to_end(scan_id)
    is_approved = request.form.get("approve_bypass") in ("1", "on", "true")
    if not is_approved:
        scan_state["wcag_bypass_error"] = (
            "Approval checkbox must be selected before applying WCAG 2.4.1 fix to isolated preview."
        )
        scan_state["wcag_bypass_verification"] = None
        return _render_remediation(
            message="WCAG 2.4.1 fix was not approved. Original HTML was not modified.",
            success=True,
            scan_state=scan_state,
        )

    skip_label = request.form.get("bypass_fix_value", "").strip()
    suggestion = scan_state.get("wcag_bypass_suggestion") or {}
    human_input_used = (
        suggestion.get("suggestion_status") == "NEEDS_HUMAN_INPUT"
        or skip_label != (suggestion.get("fix_value") or "").strip()
    )
    ver_res = verify_wcag_bypass_remediation(
        scan_state["crawl_data"],
        scan_state["prediction_result"]["accessibility_results"],
        skip_label=skip_label,
        human_input_used=human_input_used,
    )
    scan_state["wcag_bypass_error"] = None
    scan_state["wcag_bypass_verification"] = ver_res
    return _render_remediation(
        message="Approved WCAG 2.4.1 landmark fix applied to isolated preview and verified!",
        success=True,
        scan_state=scan_state,
    )


@app.route("/verify-fixes", methods=["POST"])
def verify_fixes_route():
    """Apply user-approved fixes to an isolated HTML copy and verify the result."""

    scan_id = request.form.get("scan_id", "").strip()
    scan_state = SCAN_STORE.get(scan_id)

    if not scan_state:
        return _render_remediation(
            message="Scan session not found or expired. Please analyse the website again.",
            success=False,
        )

    SCAN_STORE.move_to_end(scan_id)
    suggestions = scan_state.get("ai_suggestions") or []

    if not suggestions:
        scan_state["ai_error"] = "Generate AI suggestions before verifying fixes."
        return _render_remediation(
            message="No AI suggestions available to verify.",
            success=False,
            scan_state=scan_state,
        )

    approved_fixes = []
    rejected_checks = []

    for index, suggestion in enumerate(suggestions):
        is_approved = request.form.get(f"approve_{index}") in ("1", "on", "true")
        if not is_approved:
            rejected_checks.append(suggestion["check"])
            continue

        submitted_value = request.form.get(f"fix_value_{index}", "").strip()
        mark_decorative = request.form.get(f"mark_decorative_{index}") in ("1", "on", "true")
        human_input_used = (
            suggestion.get("suggestion_status") == "NEEDS_HUMAN_INPUT"
            or submitted_value != (suggestion.get("fix_value") or "").strip()
            or mark_decorative
        )

        approved_fixes.append({
            "check": suggestion["check"],
            "target": suggestion["target"],
            "fix_value": submitted_value,
            "mark_decorative": mark_decorative,
            "human_input_used": human_input_used,
        })

    if not approved_fixes:
        scan_state["ai_error"] = (
            "No fixes were approved. Select at least one fix checkbox to apply and verify."
        )
        scan_state["verification_result"] = None
        return _render_remediation(
            message="No fixes selected for verification. Original HTML was not modified.",
            success=True,
            scan_state=scan_state,
        )

    verification_result = verify_remediation(
        scan_state["crawl_data"],
        scan_state["prediction_result"]["accessibility_results"],
        approved_fixes,
    )
    verification_result["approved_count"] = len(approved_fixes)
    verification_result["rejected_count"] = len(rejected_checks)
    verification_result["rejected_checks"] = rejected_checks

    scan_state["ai_error"] = None
    scan_state["verification_result"] = verification_result

    return _render_remediation(
        message="Approved fixes applied to isolated preview and verified!",
        success=True,
        scan_state=scan_state,
    )


if __name__ == "__main__":
    app.run(debug=True)
