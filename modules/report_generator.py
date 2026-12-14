"""Structured JSON and multi-page PDF audit report generator for Right Access Check AI."""

import io
import json
import re
from datetime import datetime, timezone
from urllib.parse import urlparse
from xml.sax.saxutils import escape as xml_escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from modules.ml_v2_integration import PHASE_C_DISCLAIMER


SCAN_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{4,64}$")

STANDARD_LIMITATIONS = [
    "Automated scanning cannot verify every accessibility requirement (for example, keyboard interaction, media accuracy, or cognitive clarity).",
    "Criteria marked MANUAL_REVIEW or NOT_EVALUATED require human testing with assistive technologies and expert review.",
    "Machine learning predictions (V1 baseline and Experimental ML V2) are statistical risk indicators trained on synthetic and project-specific pages.",
    "Machine learning predictions and automated audit summaries do not constitute formal W3C WCAG 2.2 certification or legal compliance.",
    "Rule-based WCAG 2.2 evaluation results remain the primary technical assessment.",
]


def validate_scan_id(scan_id):
    """Validate scan_id format strictly to prevent path traversal or injection."""

    if not scan_id or not isinstance(scan_id, str):
        return False
    cleaned = scan_id.strip()
    if ".." in cleaned or "/" in cleaned or "\\" in cleaned:
        return False
    return bool(SCAN_ID_RE.match(cleaned))


def format_iso_timestamp(value=None):
    """Format an optional timestamp string/datetime into consistent ISO 8601 UTC."""

    if value is None or value == "":
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw = str(value).strip()
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return raw


def create_safe_report_filename(website_url, scan_id, ext, timestamp=None):
    """Build a sanitized, path-safe download filename for PDF or JSON reports."""

    extension = str(ext or "json").lower().lstrip(".")
    if extension not in ("pdf", "json"):
        raise ValueError(f"Unsupported report extension '{ext}'.")

    raw_url = str(website_url or "").strip()
    parsed = urlparse(raw_url)
    host_part = parsed.netloc or raw_url
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", host_part).strip("_").lower()
    if not slug:
        slug = "website_audit"
    slug = slug[:42].strip("_") or "website_audit"

    short_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(scan_id or ""))[:8] or "report"
    ts_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    if timestamp:
        try:
            parsed_dt = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
            ts_str = parsed_dt.astimezone(timezone.utc).strftime("%Y%m%d_%H%M%S")
        except ValueError:
            pass

    return f"right_access_check_{slug}_{short_id}_{ts_str}.{extension}"


def _safe_text(value, max_len=None, default=""):
    """Convert optional values safely to stripped text with optional truncation."""

    if value is None:
        return default
    text = str(value).strip()
    if not text:
        return default
    if max_len and len(text) > max_len:
        return text[: max_len - 3] + "..."
    return text


def _build_check_block(results, summary_dict):
    """Normalize analyzer results and counts into a structured dictionary."""

    items = [
        {
            "check": _safe_text(item.get("check")),
            "status": _safe_text(item.get("status"), default="UNKNOWN"),
            "severity": _safe_text(item.get("severity"), default="None"),
            "message": _safe_text(item.get("message")),
            "wcag_id": item.get("wcag_id") or None,
            "affected_element": item.get("affected_element") or None,
            "recommended_correction": item.get("recommended_correction") or None,
        }
        for item in (results or [])
        if isinstance(item, dict)
    ]
    passed = summary_dict.get("pass", 0) if isinstance(summary_dict, dict) else sum(1 for i in items if i["status"] == "PASS")
    failed = summary_dict.get("fail", 0) if isinstance(summary_dict, dict) else sum(1 for i in items if i["status"] == "FAIL")
    manual = summary_dict.get("manual", 0) if isinstance(summary_dict, dict) else sum(1 for i in items if i["status"] == "MANUAL_REVIEW")
    not_evaluated = (
        summary_dict.get("not_evaluated", 0)
        if isinstance(summary_dict, dict) and "not_evaluated" in summary_dict
        else sum(1 for i in items if i["status"] == "NOT_EVALUATED")
    )
    return {
        "summary": {
            "passed": int(passed),
            "failed": int(failed),
            "manual_review": int(manual),
            "not_evaluated": int(not_evaluated),
            "total_checks": int(passed + failed + manual + not_evaluated),
        },
        "checks": items,
    }


def _extract_wcag_section(prediction_result):
    """Build mutually exclusive WCAG 2.2 PASS, FAIL, MANUAL_REVIEW, and NOT_EVALUATED lists."""

    wcag_eval = (prediction_result or {}).get("wcag_evaluation") or {}
    summary = wcag_eval.get("summary") or {}
    criteria = wcag_eval.get("criteria_results") or []

    passed = []
    failed = []
    manual_review = []
    not_evaluated = []

    for crit in criteria:
        entry = {
            "wcag_id": _safe_text(crit.get("wcag_id")),
            "name": _safe_text(crit.get("name")),
            "principle": _safe_text(crit.get("principle")),
            "guideline": _safe_text(crit.get("guideline")),
            "level": _safe_text(crit.get("level")),
            "status": _safe_text(crit.get("status"), default="MANUAL_REVIEW"),
            "automated_coverage": _safe_text(crit.get("automated_coverage")),
            "tested_automatically": bool(crit.get("tested_automatically", False)),
            "evidence": _safe_text(crit.get("evidence")),
            "affected_element": _safe_text(crit.get("affected_element")) or None,
            "recommended_correction": _safe_text(crit.get("recommended_correction")) or None,
        }
        st = entry["status"]
        if st == "PASS":
            passed.append(entry)
        elif st == "FAIL":
            failed.append(entry)
        elif entry["tested_automatically"]:
            manual_review.append(entry)
        else:
            not_evaluated.append(entry)

    return {
        "standard": wcag_eval.get("standard") or "W3C WCAG 2.2",
        "levels": ["A", "AA"],
        "summary": summary,
        "principles": summary.get("principles") or {},
        "passed": passed,
        "failed": failed,
        "manual_review": manual_review,
        "not_evaluated": not_evaluated,
    }


def _extract_ai_recommendations_and_remediation(scan_state):
    """Collect real AI suggestions and verification statuses without fabricating missing data."""

    suggestions = scan_state.get("ai_suggestions") or []
    bypass_sug = scan_state.get("wcag_bypass_suggestion")
    verif = scan_state.get("verification_result") or {}
    bypass_verif = scan_state.get("wcag_bypass_verification") or {}

    verified_by_check = {}
    for item in verif.get("item_results") or []:
        if isinstance(item, dict) and item.get("check"):
            verified_by_check[item["check"]] = item.get("verification_status")
    if bypass_verif and bypass_verif.get("check"):
        verified_by_check[bypass_verif["check"]] = bypass_verif.get("verification_status")

    combined_suggestions = list(suggestions)
    if isinstance(bypass_sug, dict):
        combined_suggestions.append(bypass_sug)

    ai_recs = []
    for item in combined_suggestions:
        if not isinstance(item, dict):
            continue
        chk = _safe_text(item.get("check"))
        ai_recs.append({
            "check": chk,
            "wcag_id": item.get("wcag_id") or None,
            "target": _safe_text(item.get("target")) or None,
            "suggestion_status": _safe_text(item.get("suggestion_status")) or None,
            "explanation": _safe_text(item.get("explanation")) or None,
            "original_html": item.get("original_html") or None,
            "proposed_html": item.get("proposed_html") or None,
            "verification_status": verified_by_check.get(chk),
        })

    remediation_status = {
        "suggestions_generated": bool(ai_recs),
        "suggestion_count": len(ai_recs),
        "ai_model_used": scan_state.get("ai_model_used") or scan_state.get("wcag_bypass_model_used") or None,
        "ai_error": scan_state.get("ai_error") or scan_state.get("wcag_bypass_error") or None,
        "verification_performed": bool(verif or bypass_verif),
        "verified_summary": verif.get("summary") if isinstance(verif, dict) else None,
        "item_statuses": verified_by_check,
    }
    return ai_recs, remediation_status


def prepare_report_data(scan_state, report_summary=None):
    """Build the unified, validated report dictionary from a live SCAN_STORE scan_state."""

    if not isinstance(scan_state, dict) or not scan_state.get("prediction_result"):
        raise ValueError("Scan state is missing valid prediction_result data.")

    pred = scan_state["prediction_result"]
    crawl = scan_state.get("crawl_data") or {}

    scan_id = scan_state.get("scan_id") or pred.get("scan_id")
    website_url = _safe_text(
        pred.get("final_url") or pred.get("website_url") or scan_state.get("website_url"),
        default="Not available",
    )
    submitted_url = _safe_text(
        pred.get("submitted_url") or scan_state.get("submitted_url") or website_url,
        default=website_url,
    )
    scan_timestamp = format_iso_timestamp(pred.get("timestamp") or scan_state.get("timestamp"))
    report_generated_at = format_iso_timestamp(None)

    acc_block = _build_check_block(pred.get("accessibility_results"), pred.get("accessibility_summary"))
    usa_block = _build_check_block(pred.get("usability_results"), pred.get("usability_summary"))
    perf_block = _build_check_block(pred.get("performance_results"), pred.get("performance_summary"))

    total_acc = acc_block["summary"]["total_checks"]
    overall_score = (
        round((acc_block["summary"]["passed"] / total_acc) * 100.0, 1)
        if total_acc > 0
        else None
    )
    if isinstance(report_summary, dict) and report_summary.get("pass_rate") is not None:
        overall_score = report_summary["pass_rate"]

    acc_block["accessibility_score"] = overall_score

    load_time = crawl.get("load_time")
    try:
        parsed_load_time = round(float(load_time), 2) if load_time is not None else None
    except (TypeError, ValueError):
        parsed_load_time = None

    http_status = pred.get("http_status_code")
    if http_status is None:
        http_status = crawl.get("status_code")

    perf_block["page_load_time_seconds"] = parsed_load_time
    perf_block["http_status_code"] = http_status

    wcag_section = _extract_wcag_section(pred)
    ai_recs, remediation_status = _extract_ai_recommendations_and_remediation(scan_state)
    verified_map = remediation_status.get("item_statuses") or {}

    severity_rank = {"High": 0, "Critical": 0, "Medium": 1, "Low": 2, "None": 3}
    fail_items = [item for item in acc_block["checks"] if item["status"] == "FAIL"]
    fail_items.sort(key=lambda item: severity_rank.get(item.get("severity", "Medium"), 2))

    priority_issues = []
    for item in fail_items:
        chk = item["check"]
        priority_issues.append({
            "title": chk,
            "wcag_reference": item.get("wcag_id"),
            "severity": item.get("severity"),
            "description": item.get("message"),
            "affected_element": item.get("affected_element"),
            "recommended_correction": item.get("recommended_correction"),
            "remediation_status": verified_map.get(chk) or "NOT_VERIFIED",
        })

    scan_src = scan_state.get("scan_source") or pred.get("scan_source") or "live_url"
    src_meta = scan_state.get("source_code_meta") or pred.get("source_code_meta") or {}

    input_mode = src_meta.get("input_mode") or scan_src
    selected_language = (
        src_meta.get("selected_language_label")
        or src_meta.get("selected_language")
        or ("HTML" if scan_src == "supplied_html" else "Live HTML/DOM")
    )
    source_filename = src_meta.get("source_filename") or None
    analysis_type = (
        src_meta.get("analysis_type")
        or (
            "Static Source Code Analysis"
            if scan_src in ("supplied_html", "source_code")
            else "Live Browser Analysis"
        )
    )
    supported_checks = list(
        src_meta.get("supported_checks")
        or [c["check"] for c in acc_block["checks"] if c.get("status") != "NOT_EVALUATED"]
    )
    unsupported_checks = list(
        src_meta.get("unsupported_checks")
        or [c["check"] for c in acc_block["checks"] if c.get("status") == "NOT_EVALUATED"]
    )
    manual_review_requirements = list(
        src_meta.get("manual_review_requirements")
        or [
            f"{c['check']}: {c['message']}"
            for c in acc_block["checks"]
            if c.get("status") == "MANUAL_REVIEW"
        ]
    )
    recommendations = []
    seen_recs = set()
    for item in priority_issues + acc_block["checks"]:
        rec_text = _safe_text(item.get("recommended_correction"))
        if rec_text and rec_text not in seen_recs:
            seen_recs.add(rec_text)
            recommendations.append({
                "check": item.get("title") or item.get("check") or "",
                "wcag_reference": item.get("wcag_reference") or item.get("wcag_id"),
                "recommendation": rec_text,
            })

    combined_limitations = []
    for lim in list(src_meta.get("limitations") or []) + list(STANDARD_LIMITATIONS):
        if lim and lim not in combined_limitations:
            combined_limitations.append(lim)

    # Keep V1 and V2 predictions strictly separate and preserve unavailable / not-applicable states honestly
    v1_prediction = None
    if pred.get("status") in ("PASS", "FAIL"):
        v1_prediction = {
            "model_version": "v1_synthetic_16_features",
            "prediction": pred.get("status"),
            "pass_probability": pred.get("pass_probability"),
            "fail_probability": pred.get("fail_probability"),
            "disclaimer": "V1 synthetic 16-feature baseline model; not WCAG certification.",
        }
    elif pred.get("status") == "NOT_APPLICABLE":
        v1_prediction = {
            "model_version": "v1_synthetic_16_features",
            "prediction": None,
            "status": "NOT_APPLICABLE",
            "pass_probability": None,
            "fail_probability": None,
            "error": pred.get("ml_unavailable_reason") or "Not applicable for partial or non-HTML source code.",
            "disclaimer": "V1 webpage ML baseline is not run on standalone source code snippets without full DOM features.",
        }

    v2_raw = pred.get("ml_v2_prediction")
    v2_prediction = None
    if isinstance(v2_raw, dict):
        if v2_raw.get("available"):
            v2_prediction = {
                "model_version": v2_raw.get("model_version") or "diversified_v1",
                "model_status": v2_raw.get("model_status") or "Experimental",
                "schema_version": v2_raw.get("schema_version") or "2.0.0",
                "prediction": v2_raw.get("status"),
                "pass_probability": v2_raw.get("pass_probability"),
                "fail_probability": v2_raw.get("fail_probability"),
                "explanation": v2_raw.get("explanation"),
                "warnings": v2_raw.get("warnings") or [],
                "disclaimer": v2_raw.get("disclaimer") or PHASE_C_DISCLAIMER,
            }
        else:
            v2_prediction = {
                "model_version": v2_raw.get("model_version") or "diversified_v1",
                "model_status": v2_raw.get("model_status") or "Experimental",
                "prediction": None,
                "status": v2_raw.get("status") or "UNAVAILABLE",
                "pass_probability": None,
                "fail_probability": None,
                "error": v2_raw.get("error"),
                "disclaimer": v2_raw.get("disclaimer") or PHASE_C_DISCLAIMER,
            }

    scan_status_label = (
        f"Target HTTP {http_status} Error"
        if http_status is not None and int(http_status) >= 400
        else (
            "Static Source Code Analyzed"
            if scan_src == "source_code"
            else ("Supplied HTML Analyzed" if scan_src == "supplied_html" else "Completed")
        )
    )

    return {
        "project": "Right Access Check AI",
        "report_type": "Website Accessibility Audit",
        "report_version": "1.1",
        "website_url": website_url,
        "submitted_url": submitted_url,
        "scan_source": scan_src,
        "input_mode": input_mode,
        "selected_language": selected_language,
        "source_filename": source_filename,
        "analysis_type": analysis_type,
        "scan_method": scan_state.get("scan_method") or pred.get("scan_method") or "Playwright Chromium Browser",
        "scan_id": scan_id,
        "scan_timestamp": scan_timestamp,
        "report_generated_at": report_generated_at,
        "overall_score": overall_score,
        "summary": {
            "passed_checks": acc_block["summary"]["passed"],
            "failed_checks": acc_block["summary"]["failed"],
            "issues_detected": acc_block["summary"]["failed"] + acc_block["summary"]["manual_review"],
            "manual_review": acc_block["summary"]["manual_review"],
            "not_evaluated": acc_block["summary"].get("not_evaluated", 0),
            "scan_status": scan_status_label,
        },
        "coverage": {
            "supported_checks": supported_checks,
            "unsupported_checks": unsupported_checks,
            "manual_review_requirements": manual_review_requirements,
        },
        "accessibility": acc_block,
        "usability": usa_block,
        "performance": perf_block,
        "wcag_evaluation": wcag_section,
        "priority_issues": priority_issues,
        "recommendations": recommendations,
        "ai_recommendations": ai_recs,
        "remediation_status": remediation_status,
        "machine_learning": {
            "v1_prediction": v1_prediction,
            "v2_prediction": v2_prediction,
        },
        "limitations": combined_limitations,
    }


def generate_json_report(scan_state, report_summary=None):
    """Serialize prepared scan audit data to UTF-8 JSON bytes."""

    report_data = prepare_report_data(scan_state, report_summary=report_summary)
    return json.dumps(report_data, indent=2, ensure_ascii=False).encode("utf-8")


def _p(text, style):
    """Render XML-escaped text safely inside a ReportLab Paragraph."""

    return Paragraph(xml_escape(_safe_text(text, default="-")), style)


def _status_badge_color(status):
    st = str(status or "").upper()
    if st == "PASS" or st == "RESOLVED":
        return colors.HexColor("#065F46")
    if st == "FAIL" or st == "UNRESOLVED":
        return colors.HexColor("#991B1B")
    if st == "NOT_EVALUATED":
        return colors.HexColor("#1D4ED8")
    return colors.HexColor("#92400E")


def _make_styled_table(rows, col_widths, header_bg="#17144B"):
    table = Table(rows, colWidths=col_widths, repeatRows=1)
    table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(header_bg)),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 8.5),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ])
    )
    return table


def _draw_header_footer(canvas, doc, report_data):
    """Draw clean page header and numbered footer on every PDF page."""

    canvas.saveState()
    page_num = canvas.getPageNumber()
    width, height = A4

    canvas.setFont("Helvetica-Bold", 8.5)
    canvas.setFillColor(colors.HexColor("#312E81"))
    canvas.drawString(16 * mm, height - 11 * mm, "RIGHT ACCESS CHECK AI — WEBSITE ACCESSIBILITY AUDIT REPORT")

    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(colors.HexColor("#64748B"))
    url_short = _safe_text(report_data.get("website_url"), max_len=55)
    canvas.drawRightString(width - 16 * mm, height - 11 * mm, url_short)
    canvas.setStrokeColor(colors.HexColor("#CBD5E1"))
    canvas.line(16 * mm, height - 13 * mm, width - 16 * mm, height - 13 * mm)

    canvas.line(16 * mm, 13 * mm, width - 16 * mm, 13 * mm)
    canvas.drawString(16 * mm, 8.5 * mm, "Automated screening report — supports manual WCAG 2.2 review; not certification.")
    canvas.drawRightString(width - 16 * mm, 8.5 * mm, f"Page {page_num}")
    canvas.restoreState()


def generate_pdf_report(scan_state, report_summary=None):
    """Build a multi-page text-based PDF audit report using ReportLab and return bytes."""

    data = prepare_report_data(scan_state, report_summary=report_summary)
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=18 * mm,
        bottomMargin=17 * mm,
        title="Right Access Check AI - Website Accessibility Audit Report",
        author="Right Access Check AI",
    )
    avail_width = A4[0] - 32 * mm

    base_styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "AuditTitle",
        parent=base_styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=16,
        leading=20,
        textColor=colors.HexColor("#17144B"),
        spaceAfter=4,
    )
    subtitle_style = ParagraphStyle(
        "AuditSubtitle",
        parent=base_styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=13,
        textColor=colors.HexColor("#475569"),
        spaceAfter=10,
    )
    section_style = ParagraphStyle(
        "SectionHeading",
        parent=base_styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11.5,
        leading=15,
        textColor=colors.HexColor("#1E1B4B"),
        spaceBefore=10,
        spaceAfter=5,
    )
    body_style = ParagraphStyle(
        "BodyCell",
        parent=base_styles["Normal"],
        fontName="Helvetica",
        fontSize=8.2,
        leading=11,
        textColor=colors.HexColor("#0F172A"),
    )
    bold_cell = ParagraphStyle(
        "BoldCell",
        parent=body_style,
        fontName="Helvetica-Bold",
    )
    code_cell = ParagraphStyle(
        "CodeCell",
        parent=body_style,
        fontName="Courier",
        fontSize=7.4,
        leading=10,
    )

    story = []
    story.append(Paragraph("RIGHT ACCESS CHECK AI — WEBSITE ACCESSIBILITY AUDIT REPORT", title_style))
    story.append(
        Paragraph(
            f"Target: {xml_escape(_safe_text(data['website_url']))} | "
            f"Method: {xml_escape(_safe_text(data['scan_method']))}",
            subtitle_style,
        )
    )

    # Section 1: Report Information
    story.append(Paragraph("1. Report Information", section_style))
    info_rows = [
        [Paragraph("<b>Field</b>", bold_cell), Paragraph("<b>Value</b>", bold_cell)],
        [_p("Project Name", bold_cell), _p(data["project"], body_style)],
        [_p("Report Title", bold_cell), _p("RIGHT ACCESS CHECK AI — WEBSITE ACCESSIBILITY AUDIT REPORT", body_style)],
        [_p("Website URL / Source", bold_cell), _p(data["website_url"], body_style)],
        [_p("Input Mode", bold_cell), _p(data["input_mode"], body_style)],
        [_p("Analysis Type", bold_cell), _p(data["analysis_type"], body_style)],
        [_p("Selected Language", bold_cell), _p(data["selected_language"], body_style)],
        [_p("Source Filename", bold_cell), _p(data["source_filename"] or "Not applicable", body_style)],
        [_p("Scan Source & Method", bold_cell), _p(f"{data['scan_source']} ({data['scan_method']})", body_style)],
        [_p("Scan Date & Time (UTC)", bold_cell), _p(data["scan_timestamp"], body_style)],
        [_p("Report Generated At (UTC)", bold_cell), _p(data["report_generated_at"], body_style)],
        [_p("Scan ID", bold_cell), _p(data["scan_id"] or "Not available", body_style)],
    ]
    story.append(_make_styled_table(info_rows, [avail_width * 0.30, avail_width * 0.70]))

    # Coverage Scope Summary
    cov = data["coverage"]
    cov_rows = [
        [Paragraph("<b>Coverage Scope</b>", bold_cell), Paragraph("<b>Checks / Requirements</b>", bold_cell)],
        [_p("Supported Checks", bold_cell), _p(", ".join(cov["supported_checks"]) or "None", body_style)],
        [_p("Unsupported Checks (NOT_EVALUATED)", bold_cell), _p(", ".join(cov["unsupported_checks"]) or "None", body_style)],
        [_p("Manual Review Requirements", bold_cell), _p(" | ".join(cov["manual_review_requirements"][:8]) or "None flagged", body_style)],
    ]
    story.append(Spacer(1, 4))
    story.append(_make_styled_table(cov_rows, [avail_width * 0.30, avail_width * 0.70]))

    # Section 2: Overall Audit Summary
    story.append(Paragraph("2. Overall Audit Summary", section_style))
    s = data["summary"]
    score_txt = f"{data['overall_score']}%" if data["overall_score"] is not None else "Not available"
    sum_rows = [
        [
            Paragraph("<b>Overall Score</b>", bold_cell),
            Paragraph("<b>Passed Checks</b>", bold_cell),
            Paragraph("<b>Failed Checks</b>", bold_cell),
            Paragraph("<b>Issues Detected</b>", bold_cell),
            Paragraph("<b>Manual Review</b>", bold_cell),
            Paragraph("<b>Scan Status</b>", bold_cell),
        ],
        [
            _p(score_txt, body_style),
            _p(str(s["passed_checks"]), body_style),
            _p(str(s["failed_checks"]), body_style),
            _p(str(s["issues_detected"]), body_style),
            _p(str(s["manual_review"]), body_style),
            _p(s["scan_status"], body_style),
        ],
    ]
    story.append(_make_styled_table(sum_rows, [avail_width * w for w in (0.15, 0.14, 0.14, 0.16, 0.15, 0.26)]))

    # Section 3: Accessibility Analysis
    story.append(Paragraph("3. Accessibility Analysis", section_style))
    acc_sum = data["accessibility"]["summary"]
    story.append(
        _p(
            f"Accessibility Score: {score_txt} | Passed: {acc_sum['passed']} | "
            f"Failed: {acc_sum['failed']} | Manual Review: {acc_sum['manual_review']}",
            body_style,
        )
    )
    story.append(Spacer(1, 4))
    acc_rows = [[
        Paragraph("<b>Check</b>", bold_cell),
        Paragraph("<b>Status</b>", bold_cell),
        Paragraph("<b>Severity</b>", bold_cell),
        Paragraph("<b>Description &amp; Affected Element</b>", bold_cell),
    ]]
    for chk in data["accessibility"]["checks"]:
        desc_parts = [_safe_text(chk.get("message"), max_len=280)]
        if chk.get("affected_element"):
            desc_parts.append(f"Element: {_safe_text(chk['affected_element'], max_len=160)}")
        st_color = _status_badge_color(chk["status"])
        st_para = Paragraph(f"<b><font color='{st_color.hexval()}'>{xml_escape(chk['status'])}</font></b>", body_style)
        acc_rows.append([
            _p(_safe_text(chk["check"], max_len=70), body_style),
            st_para,
            _p(chk["severity"], body_style),
            _p(" | ".join(desc_parts), body_style),
        ])
    if len(acc_rows) == 1:
        acc_rows.append([_p("No checks recorded", body_style), _p("-", body_style), _p("-", body_style), _p("No accessibility check rows available.", body_style)])
    story.append(_make_styled_table(acc_rows, [avail_width * w for w in (0.24, 0.14, 0.11, 0.51)]))

    # Section 4: Usability Analysis
    story.append(Paragraph("4. Usability Analysis", section_style))
    usa_sum = data["usability"]["summary"]
    story.append(
        _p(
            f"Passed: {usa_sum['passed']} | Failed: {usa_sum['failed']} | "
            f"Manual Review: {usa_sum['manual_review']} | Not Evaluated: {usa_sum.get('not_evaluated', 0)}",
            body_style,
        )
    )
    story.append(Spacer(1, 4))
    usa_rows = [[
        Paragraph("<b>Check</b>", bold_cell),
        Paragraph("<b>Status</b>", bold_cell),
        Paragraph("<b>Severity</b>", bold_cell),
        Paragraph("<b>Description</b>", bold_cell),
    ]]
    for chk in data["usability"]["checks"]:
        st_color = _status_badge_color(chk["status"])
        usa_rows.append([
            _p(chk["check"], body_style),
            Paragraph(f"<b><font color='{st_color.hexval()}'>{xml_escape(chk['status'])}</font></b>", body_style),
            _p(chk["severity"], body_style),
            _p(_safe_text(chk["message"], max_len=260), body_style),
        ])
    story.append(_make_styled_table(usa_rows, [avail_width * w for w in (0.24, 0.16, 0.12, 0.48)]))

    # Section 5: Performance Analysis
    story.append(Paragraph("5. Performance Analysis", section_style))
    lt = data["performance"].get("page_load_time_seconds")
    hs = data["performance"].get("http_status_code")
    story.append(
        _p(
            f"Page Loading Time: {f'{lt}s' if lt is not None else 'Not available'} | "
            f"HTTP Response Status: {hs if hs is not None else 'Not available'}",
            body_style,
        )
    )
    story.append(Spacer(1, 4))
    perf_rows = [[
        Paragraph("<b>Check</b>", bold_cell),
        Paragraph("<b>Status</b>", bold_cell),
        Paragraph("<b>Severity</b>", bold_cell),
        Paragraph("<b>Description</b>", bold_cell),
    ]]
    for chk in data["performance"]["checks"]:
        st_color = _status_badge_color(chk["status"])
        perf_rows.append([
            _p(chk["check"], body_style),
            Paragraph(f"<b><font color='{st_color.hexval()}'>{xml_escape(chk['status'])}</font></b>", body_style),
            _p(chk["severity"], body_style),
            _p(_safe_text(chk["message"], max_len=260), body_style),
        ])
    story.append(_make_styled_table(perf_rows, [avail_width * w for w in (0.24, 0.16, 0.12, 0.48)]))

    # Section 6: WCAG 2.2 Evaluation
    story.append(PageBreak())
    story.append(Paragraph("6. WCAG 2.2 Evaluation (Level A & Level AA)", section_style))
    wcag = data["wcag_evaluation"]
    wsum = wcag.get("summary") or {}
    story.append(
        _p(
            f"Passed: {len(wcag['passed'])} | Failed: {len(wcag['failed'])} | "
            f"Manual Review: {len(wcag['manual_review'])} | Not Evaluated Automatically: {len(wcag['not_evaluated'])} "
            f"(Untested criteria are never counted as PASS.)",
            body_style,
        )
    )
    story.append(Spacer(1, 4))
    prin_rows = [[
        Paragraph("<b>Principle</b>", bold_cell),
        Paragraph("<b>Total</b>", bold_cell),
        Paragraph("<b>PASS</b>", bold_cell),
        Paragraph("<b>FAIL</b>", bold_cell),
        Paragraph("<b>MANUAL REVIEW</b>", bold_cell),
        Paragraph("<b>NOT EVALUATED</b>", bold_cell),
    ]]
    for pname in ("Perceivable", "Operable", "Understandable", "Robust"):
        pdata = (wcag.get("principles") or {}).get(pname) or {}
        prin_rows.append([
            _p(pname, bold_cell),
            _p(str(pdata.get("total", 0)), body_style),
            _p(str(pdata.get("pass", 0)), body_style),
            _p(str(pdata.get("fail", 0)), body_style),
            _p(str(pdata.get("manual_checked", 0)), body_style),
            _p(str(pdata.get("not_evaluated", 0)), body_style),
        ])
    story.append(_make_styled_table(prin_rows, [avail_width * w for w in (0.24, 0.12, 0.14, 0.14, 0.18, 0.18)]))
    story.append(Spacer(1, 5))

    def _crit_labels(items):
        return ", ".join(f"{c['wcag_id']} {c['name']} ({c['level']})" for c in items) or "None"

    bucket_rows = [
        [Paragraph("<b>WCAG Bucket</b>", bold_cell), Paragraph("<b>Criteria</b>", bold_cell)],
        [_p(f"FAIL ({len(wcag['failed'])})", bold_cell), _p(_crit_labels(wcag["failed"]), body_style)],
        [_p(f"PASS ({len(wcag['passed'])})", bold_cell), _p(_crit_labels(wcag["passed"]), body_style)],
        [_p(f"MANUAL REVIEW ({len(wcag['manual_review'])})", bold_cell), _p(_crit_labels(wcag["manual_review"]), body_style)],
        [_p(f"NOT EVALUATED ({len(wcag['not_evaluated'])})", bold_cell), _p(_crit_labels(wcag["not_evaluated"]), body_style)],
    ]
    story.append(_make_styled_table(bucket_rows, [avail_width * 0.25, avail_width * 0.75]))

    # Section 7: Priority Issues
    story.append(Paragraph("7. Priority Issues", section_style))
    prio_rows = [[
        Paragraph("<b>Issue &amp; WCAG</b>", bold_cell),
        Paragraph("<b>Severity / Status</b>", bold_cell),
        Paragraph("<b>Details &amp; Affected Element</b>", bold_cell),
        Paragraph("<b>Recommended Correction</b>", bold_cell),
    ]]
    for issue in data["priority_issues"]:
        title_txt = f"{issue['title']} ({issue['wcag_reference'] or 'N/A'})"
        sev_txt = f"{issue['severity']} | {issue['remediation_status']}"
        det_txt = _safe_text(issue.get("description"), max_len=200)
        if issue.get("affected_element"):
            det_txt += f" | Element: {_safe_text(issue['affected_element'], max_len=140)}"
        prio_rows.append([
            _p(title_txt, body_style),
            _p(sev_txt, body_style),
            _p(det_txt, body_style),
            _p(_safe_text(issue.get("recommended_correction"), max_len=200, default="Inspect manually"), body_style),
        ])
    if len(prio_rows) == 1:
        prio_rows.append([_p("None", body_style), _p("-", body_style), _p("No automated FAIL priority issues detected.", body_style), _p("-", body_style)])
    story.append(_make_styled_table(prio_rows, [avail_width * w for w in (0.22, 0.16, 0.34, 0.28)]))

    # Section 8: AI-Assisted Recommendations
    story.append(Paragraph("8. AI-Assisted Recommendations", section_style))
    if data["ai_recommendations"]:
        ai_rows = [[
            Paragraph("<b>Issue</b>", bold_cell),
            Paragraph("<b>Status / Verified</b>", bold_cell),
            Paragraph("<b>AI Explanation &amp; Proposed HTML</b>", bold_cell),
        ]]
        for rec in data["ai_recommendations"]:
            st_txt = f"Suggestion: {rec.get('suggestion_status') or 'N/A'} | Verification: {rec.get('verification_status') or 'Not yet verified'}"
            detail_txt = _safe_text(rec.get("explanation"), max_len=220)
            if rec.get("proposed_html"):
                detail_txt += f"\nProposed HTML: {_safe_text(rec['proposed_html'], max_len=220)}"
            ai_rows.append([
                _p(rec["check"], body_style),
                _p(st_txt, body_style),
                _p(detail_txt, code_cell),
            ])
        story.append(_make_styled_table(ai_rows, [avail_width * w for w in (0.22, 0.22, 0.56)]))
    else:
        story.append(_p("No Gemini AI remediation suggestions have been generated for this scan yet.", body_style))

    # Section 9: Machine Learning Predictions
    story.append(Paragraph("9. Machine Learning Predictions", section_style))
    v1 = data["machine_learning"].get("v1_prediction")
    v2 = data["machine_learning"].get("v2_prediction")
    v1_label = (v1.get("prediction") or v1.get("status") or "Not available") if v1 else "Not available"
    v2_label = (v2.get("prediction") or v2.get("status") or "Not available") if v2 else "Not available"
    v1_rows = [
        [Paragraph("<b>Model</b>", bold_cell), Paragraph("<b>Prediction</b>", bold_cell), Paragraph("<b>PASS Prob</b>", bold_cell), Paragraph("<b>FAIL Prob</b>", bold_cell), Paragraph("<b>Metadata / Status</b>", bold_cell)],
        [
            _p("Existing V1 Baseline", bold_cell),
            _p(v1_label, body_style),
            _p(f"{v1['pass_probability']}%" if v1 and v1.get("pass_probability") is not None else "Not available", body_style),
            _p(f"{v1['fail_probability']}%" if v1 and v1.get("fail_probability") is not None else "Not available", body_style),
            _p(v1.get("error") or "16-feature synthetic baseline" if v1 else "Not available", body_style),
        ],
        [
            _p("Diversified V2 Model", bold_cell),
            _p(v2_label, body_style),
            _p(f"{v2['pass_probability']}%" if v2 and v2.get("pass_probability") is not None else "Not available", body_style),
            _p(f"{v2['fail_probability']}%" if v2 and v2.get("fail_probability") is not None else "Not available", body_style),
            _p(
                v2.get("error")
                or f"Version: {v2.get('model_version', 'N/A')} | Status: {v2.get('model_status', 'Experimental')}"
                if v2 else "Not available",
                body_style,
            ),
        ],
    ]
    story.append(_make_styled_table(v1_rows, [avail_width * w for w in (0.20, 0.14, 0.14, 0.14, 0.38)]))

    # Section 10: Limitations & Disclaimer
    story.append(Paragraph("10. Limitations and Disclaimer", section_style))
    for item in data["limitations"]:
        story.append(_p(f"• {item}", body_style))

    doc.build(
        story,
        onFirstPage=lambda c, d: _draw_header_footer(c, d, data),
        onLaterPages=lambda c, d: _draw_header_footer(c, d, data),
    )
    return buffer.getvalue()
