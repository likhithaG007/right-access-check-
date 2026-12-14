"""Structurally diverse multi-template HTML generator for ML V2 Phase B.1+B.2.

Generates accessible (PASS) and intentionally flawed (FAIL, single and
multi-defect) HTML pages across 12 distinct structural website templates without
encoding labels into filenames, HTML IDs, or artificial boilerplate shortcuts.
"""

import csv
import hashlib
import random
from html import escape
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DIVERSE_PAGES_DIR = PROJECT_ROOT / "dataset" / "ml_v2_diverse_pages"
DIVERSE_MANIFEST_PATH = PROJECT_ROOT / "dataset" / "ml_v2_diverse_manifest.csv"


TEMPLATE_FAMILIES = [
    {"id": "informational_gov", "title": "Civic Public Services Portal", "h1": "Municipal Services Overview", "has_form_default": False},
    {"id": "university_info", "title": "Department of Computer Science", "h1": "Academic Programs and Advising", "has_form_default": False},
    {"id": "tech_blog", "title": "Engineering Architecture Notes", "h1": "Designing Resilient Web Interfaces", "has_form_default": False},
    {"id": "news_article", "title": "Daily Regional Dispatch", "h1": "Community Transit Expansion Update", "has_form_default": False},
    {"id": "ecommerce_catalog", "title": "Campus Bookshop Catalog", "h1": "Featured Study Supplies", "has_form_default": True},
    {"id": "ecommerce_checkout", "title": "Order Summary and Shipping", "h1": "Complete Your Purchase", "has_form_default": True},
    {"id": "registration_portal", "title": "Student Enrollment Portal", "h1": "Create Student Account", "has_form_default": True},
    {"id": "contact_support", "title": "Help Desk Inquiry Form", "h1": "Contact Support Team", "has_form_default": True},
    {"id": "nav_portal", "title": "Campus Resource Directory", "h1": "Quick Links and Services", "has_form_default": False},
    {"id": "media_showcase", "title": "Lecture Recordings Archive", "h1": "Recorded Seminar Sessions", "has_form_default": False},
    {"id": "minimal_component", "title": "Focused Utility Widget", "h1": "Quick Status Check", "has_form_default": True},
    {"id": "data_report", "title": "Annual Accessibility Metrics Report", "h1": "Quarterly Summary Tables", "has_form_default": False},
]


SAMPLE_SENTENCES = [
    "Review available campus schedules, policy updates, and digital handbooks online.",
    "Public resources are updated every week for students, staff, and visitors.",
    "Clear headings and descriptive labels help visitors navigate complex pages quickly.",
    "Use the directory below to locate regional offices, hours, and documentation.",
    "Each submission generates a confirmation receipt for your personal records.",
    "Archived seminar materials include downloadable notes and reference guides.",
]

ACCESSIBLE_COLOR_PAIRS = [
    ("#111827", "#ffffff"),
    ("#1f2937", "#f8fafc"),
    ("#0f172a", "#f1f5f9"),
    ("#1e293b", "#ffffff"),
]

LOW_CONTRAST_PAIRS = [
    ("#8a8a8a", "#ffffff"),
    ("#9ca3af", "#ffffff"),
    ("#7b818a", "#f8fafc"),
    ("#94a3b8", "#f1f5f9"),
]

ISSUE_POOL = [
    "missing_image_alt",
    "unnamed_button",
    "empty_link",
    "missing_form_label",
    "low_contrast",
    "missing_page_title",
    "missing_language",
    "missing_h1",
    "heading_skip",
    "empty_heading",
    "tables_missing_th",
    "viewport_zoom_locked",
    "personal_inputs_missing_autocomplete",
    "label_in_name_mismatch",
    "iframes_missing_title",
    "videos_missing_captions",
    "positive_tabindex",
    "clickable_non_interactive",
    "focus_outline_hidden",
    "small_target",
]


def _pick_applicable_issues(rng, counts, target_flaw_count):
    """Select 1..3 realistic accessibility faults compatible with the generated page layout."""

    candidates = [
        "low_contrast",
        "missing_page_title",
        "missing_language",
        "missing_h1",
        "heading_skip",
        "empty_heading",
        "viewport_zoom_locked",
        "positive_tabindex",
        "clickable_non_interactive",
        "focus_outline_hidden",
    ]
    if counts["images"] > 0:
        candidates.append("missing_image_alt")
    if counts["buttons"] > 0:
        candidates.extend(["unnamed_button", "label_in_name_mismatch", "small_target"])
    if counts["links"] > 0:
        candidates.append("empty_link")
    if counts["fields"] > 0:
        candidates.extend(["missing_form_label", "personal_inputs_missing_autocomplete"])
    if counts["has_table"]:
        candidates.append("tables_missing_th")
    if counts["has_iframe"]:
        candidates.append("iframes_missing_title")
    if counts["has_video"]:
        candidates.append("videos_missing_captions")

    # Avoid pairing mutually obscuring heading issues when missing_h1 is chosen
    rng.shuffle(candidates)
    chosen = []
    for item in candidates:
        if item == "heading_skip" and "missing_h1" in chosen:
            continue
        if item == "missing_h1" and "heading_skip" in chosen:
            continue
        chosen.append(item)
        if len(chosen) >= target_flaw_count:
            break
    return chosen


def _render_diverse_page(template, page_idx, expected_status, rng):
    """Render one structurally varied HTML document and return (html, metadata_dict)."""

    t_id = template["id"]
    is_minimal = t_id == "minimal_component"

    # Independent structural layout counts across BOTH PASS and FAIL
    if is_minimal:
        num_paragraphs = rng.randint(1, 2)
        num_images = rng.choice([0, 1])
        num_buttons = rng.choice([0, 1])
        num_links = rng.choice([0, 1])
        num_fields = rng.choice([0, 1])
        has_nav = False
        has_main = rng.choice([True, False])
        has_skip = False
        has_table = False
        has_video = False
        has_iframe = False
    else:
        num_paragraphs = rng.randint(2, 4)
        num_images = rng.randint(0, 4)
        num_buttons = rng.randint(1, 4)
        num_links = rng.randint(1, 6)
        num_fields = rng.randint(1, 3) if template["has_form_default"] else rng.randint(0, 2)
        has_nav = rng.choice([True, False]) or t_id == "nav_portal"
        has_main = rng.choice([True, True, False])
        has_skip = has_main and rng.choice([True, False])
        has_table = (t_id == "data_report") or rng.random() < 0.25
        has_video = (t_id == "media_showcase") or rng.random() < 0.20
        has_iframe = (t_id == "media_showcase") or rng.random() < 0.20

    counts = {
        "images": num_images,
        "buttons": num_buttons,
        "links": num_links,
        "fields": num_fields,
        "has_table": has_table,
        "has_video": has_video,
        "has_iframe": has_iframe,
    }

    if expected_status == "FAIL":
        flaw_count = rng.choice([1, 1, 2, 2, 3])
        injected = _pick_applicable_issues(rng, counts, flaw_count)
    else:
        injected = []

    injected_set = set(injected)

    # Document metadata & CSS
    lang_attr = "" if "missing_language" in injected_set else ' lang="en"'
    title_html = "" if "missing_page_title" in injected_set else f"<title>{escape(template['title'])} - Section {page_idx}</title>"
    viewport_meta = (
        '<meta name="viewport" content="width=device-width, initial-scale=1.0, user-scalable=no">'
        if "viewport_zoom_locked" in injected_set
        else '<meta name="viewport" content="width=device-width, initial-scale=1.0">'
    )

    fg_color, bg_color = rng.choice(ACCESSIBLE_COLOR_PAIRS)
    if "low_contrast" in injected_set:
        bad_fg, bad_bg = rng.choice(LOW_CONTRAST_PAIRS)
        body_fg, body_bg = bad_fg, bad_bg
    else:
        body_fg, body_bg = fg_color, bg_color

    focus_css = "a:focus, button:focus { outline: none; }" if "focus_outline_hidden" in injected_set else "a:focus, button:focus { outline: 2px solid #2563eb; }"

    # Header / Navigation / Skip link
    parts = []
    if has_skip:
        parts.append('<a href="#primary-section">Skip to primary content</a>')

    if has_nav:
        nav_links = [
            f'<a href="/section-{i}">{escape(["Overview", "Services", "Guides", "Directory", "Updates", "Help"][i % 6])}</a>'
            for i in range(max(1, min(3, num_links)))
        ]
        parts.append(f'<header><nav aria-label="Primary navigation">{" ".join(nav_links)}</nav></header>')

    container_open = '<main id="primary-section">' if has_main else '<div id="primary-section">'
    container_close = "</main>" if has_main else "</div>"
    parts.append(container_open)

    # Headings
    if "missing_h1" in injected_set:
        parts.append(f'<h2>{escape(template["h1"])}</h2>')
    else:
        parts.append(f'<h1>{escape(template["h1"])}</h1>')

    if "empty_heading" in injected_set:
        parts.append("<h2></h2>")

    if "heading_skip" in injected_set:
        parts.append("<h4>Detailed Subsection</h4>")
    elif not is_minimal:
        parts.append("<h2>Details and Overview</h2>")

    # Paragraphs
    chosen_sentences = rng.sample(SAMPLE_SENTENCES, k=min(num_paragraphs, len(SAMPLE_SENTENCES)))
    for sent in chosen_sentences:
        parts.append(f"<p>{escape(sent)}</p>")

    # Images (partial or full missing_alt)
    if num_images > 0:
        bad_img_count = rng.randint(1, num_images) if "missing_image_alt" in injected_set else 0
        for idx_img in range(num_images):
            src = f"assets/graphic_{idx_img + 1}.png"
            if idx_img < bad_img_count:
                parts.append(f'<img src="{src}" width="280" height="120">')
            else:
                parts.append(f'<img src="{src}" alt="Diagram {idx_img + 1} for {escape(template["title"])}" width="280" height="120">')

    # Links (partial or full empty_link)
    remaining_links = max(0, num_links - (max(1, min(3, num_links)) if has_nav else 0))
    if remaining_links == 0 and num_links > 0 and not has_nav:
        remaining_links = num_links
    if num_links > 0:
        body_links = max(1, remaining_links) if "empty_link" in injected_set and remaining_links == 0 else remaining_links
        bad_link_count = rng.randint(1, max(1, body_links)) if ("empty_link" in injected_set and body_links > 0) else 0
        for idx_lnk in range(body_links):
            href = f"/resource/{idx_lnk + 1}"
            if idx_lnk < bad_link_count:
                parts.append(f'<p><a href="{href}"></a></p>')
            else:
                label = ["Read policy documentation", "View detailed schedule", "Download brochure", "Browse directory"][idx_lnk % 4]
                parts.append(f'<p><a href="{href}">{label}</a></p>')

    # Forms & Fields (partial or full missing_form_label / autocomplete)
    if num_fields > 0:
        field_specs = [
            ("fullname", "text", "Full Name", "name"),
            ("email", "email", "Email Address", "email"),
            ("phone", "tel", "Phone Number", "tel"),
            ("topic", "text", "Inquiry Topic", "on"),
        ]
        bad_field_count = rng.randint(1, num_fields) if "missing_form_label" in injected_set else 0
        bad_ac_count = rng.randint(1, num_fields) if "personal_inputs_missing_autocomplete" in injected_set else 0
        parts.append("<form>")
        for idx_f in range(num_fields):
            fname, ftype, flabel, fac = field_specs[idx_f % len(field_specs)]
            fid = f"field_{t_id}_{idx_f + 1}"
            ac_attr = "" if idx_f < bad_ac_count else f' autocomplete="{fac}"'
            if idx_f < bad_field_count:
                parts.append(f'<input type="{ftype}" id="{fid}" name="{fname}"{ac_attr}>')
            else:
                parts.append(f'<label for="{fid}">{flabel}</label><input type="{ftype}" id="{fid}" name="{fname}"{ac_attr}>')
        parts.append("</form>")

    # Buttons (unnamed_button, label_in_name_mismatch, small_target)
    if num_buttons > 0:
        bad_btn_count = rng.randint(1, num_buttons) if "unnamed_button" in injected_set else 0
        mismatch_done = False
        small_done = False
        for idx_b in range(num_buttons):
            style_attr = ""
            if "small_target" in injected_set and not small_done:
                style_attr = ' style="width:16px;height:16px;"'
                small_done = True
            if idx_b < bad_btn_count:
                parts.append(f'<button type="button"{style_attr}></button>')
            elif "label_in_name_mismatch" in injected_set and not mismatch_done:
                parts.append(f'<button type="button" aria-label="Execute Action"{style_attr}>Submit Request</button>')
                mismatch_done = True
            else:
                btext = ["Continue", "Save Preferences", "Apply Filter", "Download Summary"][idx_b % 4]
                parts.append(f'<button type="button"{style_attr}>{btext}</button>')

    # Optional table, video, iframe, tabindex, clickable div
    if has_table:
        if "tables_missing_th" in injected_set:
            parts.append("<table><tr><td>Category</td><td>Count</td></tr><tr><td>Pages</td><td>12</td></tr></table>")
        else:
            parts.append("<table><tr><th>Category</th><th>Count</th></tr><tr><td>Pages</td><td>12</td></tr></table>")

    if has_video:
        if "videos_missing_captions" in injected_set:
            parts.append('<video controls src="media/briefing.mp4"></video>')
        else:
            parts.append('<video controls src="media/briefing.mp4"><track kind="captions" src="media/captions.vtt" srclang="en" label="English"></video>')

    if has_iframe:
        if "iframes_missing_title" in injected_set:
            parts.append('<iframe src="about:blank"></iframe>')
        else:
            parts.append('<iframe src="about:blank" title="Embedded schedule summary"></iframe>')

    if "positive_tabindex" in injected_set:
        parts.append('<a href="/priority" tabindex="3">Priority notice</a>')

    if "clickable_non_interactive" in injected_set:
        parts.append('<div onclick="return false;">Interactive panel action</div>')

    parts.append(container_close)
    if not is_minimal and rng.choice([True, False]):
        parts.append("<footer><p>Published for informational verification.</p></footer>")

    html = f"""<!DOCTYPE html>
<html{lang_attr}>
<head>
    <meta charset="UTF-8">
    {viewport_meta}
    {title_html}
    <style>
        body {{ font-family: Arial, sans-serif; color: {body_fg}; background-color: {body_bg}; margin: 20px; }}
        button {{ background-color: #1e40af; color: #ffffff; padding: 8px 14px; border: 0; }}
        a {{ color: {body_fg if 'low_contrast' in injected_set else '#1d4ed8'}; }}
        {focus_css}
    </style>
</head>
<body>
    {"".join(parts)}
</body>
</html>
"""
    return html, {
        "template_group": t_id,
        "expected_status": expected_status,
        "injected_issue_categories": ";".join(injected) if injected else "none",
    }


def generate_diverse_dataset(pages_per_template=60, seed=42):
    """Generate 12 * pages_per_template structurally varied HTML pages and write manifest CSV."""

    rng = random.Random(seed)
    DIVERSE_PAGES_DIR.mkdir(parents=True, exist_ok=True)
    for existing in DIVERSE_PAGES_DIR.glob("page_*.html"):
        existing.unlink()

    half = pages_per_template // 2
    records = []
    seen_hashes = set()
    page_counter = 0

    for template in TEMPLATE_FAMILIES:
        statuses = (["PASS"] * half) + (["FAIL"] * (pages_per_template - half))
        rng.shuffle(statuses)
        for status in statuses:
            page_counter += 1
            # Regenerate with a tiny deterministic variation if a hash collides
            for _attempt in range(10):
                html, meta = _render_diverse_page(template, page_counter + _attempt * 1000, status, rng)
                digest = hashlib.sha256(html.encode("utf-8")).hexdigest()
                if digest not in seen_hashes:
                    seen_hashes.add(digest)
                    break

            filename = f"page_{page_counter:04d}.html"
            (DIVERSE_PAGES_DIR / filename).write_text(html, encoding="utf-8")
            records.append({
                "scenario_id": f"DIV{page_counter:04d}",
                "file_name": filename,
                "source_type": "synthetic_diverse_html",
                "template_group": meta["template_group"],
                "expected_status": meta["expected_status"],
                "injected_issue_categories": meta["injected_issue_categories"],
                "html_sha256": digest,
            })

    with open(DIVERSE_MANIFEST_PATH, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(records[0].keys()))
        writer.writeheader()
        writer.writerows(records)

    return records


if __name__ == "__main__":
    recs = generate_diverse_dataset(pages_per_template=60, seed=42)
    print(f"Generated {len(recs)} diverse pages across {len(TEMPLATE_FAMILIES)} template families -> {DIVERSE_MANIFEST_PATH}")
