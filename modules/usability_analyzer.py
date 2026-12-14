
from bs4 import BeautifulSoup


def _has_aria_role(element, target_role):
    """Return True if element declares target_role in its role attribute."""

    role_attr = element.get("role")
    if not role_attr:
        return False
    tokens = role_attr if isinstance(role_attr, (list, tuple)) else str(role_attr).split()
    return any(str(tok).strip().lower() == target_role for tok in tokens)


def _detect_landmark_presence(crawl_data):
    """Determine navigation_found and main_found cleanly from crawl_data or raw HTML."""

    has_nav_flag = "navigation_found" in crawl_data and crawl_data.get("navigation_found") is not None
    has_main_flag = "main_found" in crawl_data and crawl_data.get("main_found") is not None
    raw_html = crawl_data.get("html")
    has_html = isinstance(raw_html, str) and bool(raw_html.strip())

    nav_val = bool(crawl_data["navigation_found"]) if has_nav_flag else None
    main_val = bool(crawl_data["main_found"]) if has_main_flag else None

    if (nav_val is None or main_val is None) and has_html:
        soup = BeautifulSoup(raw_html, "html.parser")
        role_elements = soup.find_all(attrs={"role": True})
        if nav_val is None:
            nav_val = bool(
                soup.find("nav")
                or any(_has_aria_role(el, "navigation") for el in role_elements)
            )
        if main_val is None:
            main_val = bool(
                soup.find("main")
                or any(_has_aria_role(el, "main") for el in role_elements)
            )

    return nav_val, main_val


def analyze_usability(crawl_data):
    """Run six core usability checks returning PASS, FAIL, MANUAL_REVIEW, or NOT_EVALUATED."""

    crawl_data = crawl_data if isinstance(crawl_data, dict) else {}
    results = []

    def add_result(check, status, message, severity):
        results.append({
            "check": check,
            "status": status,
            "message": message,
            "severity": severity,
        })

    nav_detected, main_detected = _detect_landmark_presence(crawl_data)

    # 1. Check website title
    title = (crawl_data.get("title") or "").strip()

    if title:
        add_result(
            "Page Title",
            "PASS",
            "Website has a descriptive page title.",
            "None",
        )
    else:
        add_result(
            "Page Title",
            "FAIL",
            "Website title is missing.",
            "High",
        )

    # 2. Check navigation landmark (<nav> or role="navigation")
    if nav_detected is True:
        add_result(
            "Navigation",
            "PASS",
            "Navigation landmark (<nav> or role=\"navigation\") was found.",
            "None",
        )
    elif nav_detected is False:
        add_result(
            "Navigation",
            "MANUAL_REVIEW",
            "Navigation section was not detected (<nav> or role=\"navigation\"). Check whether site navigation is needed or properly marked up.",
            "Medium",
        )
    else:
        add_result(
            "Navigation",
            "NOT_EVALUATED",
            "Navigation could not be evaluated because HTML structure was not available.",
            "None",
        )

    # 3. Check main content landmark (<main> or role="main")
    if main_detected is True:
        add_result(
            "Main Content",
            "PASS",
            "Main content landmark (<main> or role=\"main\") was found.",
            "None",
        )
    elif main_detected is False:
        add_result(
            "Main Content",
            "MANUAL_REVIEW",
            "Main content landmark (<main> or role=\"main\") was not detected. Verify primary content structure manually.",
            "Medium",
        )
    else:
        add_result(
            "Main Content",
            "NOT_EVALUATED",
            "Main content landmark could not be evaluated because HTML structure was not available.",
            "None",
        )

    # 4. Check headings
    headings = crawl_data.get("headings") or []

    meaningful_heading = any(
        (heading.get("text") or "").strip()
        for heading in headings
        if isinstance(heading, dict)
    )

    if meaningful_heading:
        add_result(
            "Page Headings",
            "PASS",
            "At least one non-empty heading was found.",
            "None",
        )
    else:
        add_result(
            "Page Headings",
            "FAIL",
            "No meaningful headings were found.",
            "Medium",
        )

    # 5. Check link text
    links = crawl_data.get("links") or []

    unnamed_links = [
        link for link in links
        if isinstance(link, dict) and not link.get("has_name", False)
    ]

    if not links:
        add_result(
            "Link Text",
            "NOT_EVALUATED",
            "No links were present on the page to evaluate; an empty link collection does not indicate a usability failure.",
            "None",
        )
    elif unnamed_links:
        add_result(
            "Link Text",
            "FAIL",
            f"{len(unnamed_links)} link(s) may not have understandable names.",
            "Medium",
        )
    else:
        add_result(
            "Link Text",
            "PASS",
            "All detected links have a visible or ARIA naming attribute.",
            "None",
        )

    # 6. Check whether page content exists
    page_text = (crawl_data.get("page_text") or "").strip()

    if page_text:
        add_result(
            "Page Content",
            "PASS",
            "Text content was found on the webpage.",
            "None",
        )
    else:
        add_result(
            "Page Content",
            "FAIL",
            "No page text was extracted.",
            "High",
        )

    return results
