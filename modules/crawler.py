
from playwright.sync_api import sync_playwright
from bs4 import BeautifulSoup
from pathlib import Path
from urllib.parse import urlparse
import time

from modules.url_validator import (
    STANDARD_BROWSER_EXTRA_HEADERS,
    STANDARD_BROWSER_USER_AGENT,
)


def _has_aria_role(element, target_role):
    """Return True if a BeautifulSoup element explicitly declares target_role."""

    role_attr = element.get("role")
    if not role_attr:
        return False
    tokens = role_attr if isinstance(role_attr, (list, tuple)) else str(role_attr).split()
    return any(str(tok).strip().lower() == target_role for tok in tokens)


def extract_crawl_data_from_html(html, url=None, base_data=None):
    """Parse raw HTML into the standard crawl_data dictionary structure."""

    base = base_data if isinstance(base_data, dict) else {}
    raw_html = "" if html is None else str(html)
    soup = BeautifulSoup(raw_html, "html.parser")

    role_elements = soup.find_all(attrs={"role": True})
    navigation_found = bool(
        soup.find("nav")
        or any(_has_aria_role(el, "navigation") for el in role_elements)
    )
    main_found = bool(
        soup.find("main")
        or any(_has_aria_role(el, "main") for el in role_elements)
    )

    results = {
        "url": url if url is not None else base.get("url"),
        "html": raw_html,
        "title": None,
        "language": None,
        "navigation_found": navigation_found,
        "main_found": main_found,
        "headings": [],
        "heading_warnings": list(base.get("heading_warnings", [])),
        "images": [],
        "buttons": [],
        "links": [],
        "forms": [],
        "labels": [],
        "page_text": "",
        "color_data": list(base.get("color_data", [])),
        "screenshot": base.get("screenshot"),
        "load_time": base.get("load_time"),
        "status_code": base.get("status_code"),
        "error": base.get("error"),
    }

    # 1. Page title
    if soup.title:
        results["title"] = soup.title.get_text(strip=True)

    # 2. Page language
    html_tag = soup.find("html")

    if html_tag:
        results["language"] = html_tag.get("lang")

    # 3. Semantic headings
    for heading in soup.find_all(
        ["h1", "h2", "h3", "h4", "h5", "h6"]
    ):
        results["headings"].append({
            "tag": heading.name,
            "text": heading.get_text(" ", strip=True)
        })

    # 5. Images
    for image in soup.find_all("img"):
        results["images"].append({
            "src": image.get("src"),
            "alt": image.get("alt"),
            "has_alt": image.has_attr("alt")
        })

    # 6. Buttons
    for button in soup.find_all("button"):

        visible_button = BeautifulSoup(
            str(button), "html.parser"
        ).button

        for hidden_element in visible_button.select(
            '[aria-hidden="true"]'
        ):
            hidden_element.decompose()

        button_text = visible_button.get_text(
            " ", strip=True
        )

        aria_label = button.get("aria-label")
        aria_labelledby = button.get("aria-labelledby")

        has_name = bool(
            button_text
            or (aria_label and aria_label.strip())
            or (aria_labelledby and aria_labelledby.strip())
        )

        results["buttons"].append({
            "text": button.get_text(" ", strip=True),
            "accessible_text": button_text,
            "aria_label": aria_label,
            "aria_labelledby": aria_labelledby,
            "has_name": has_name
        })

    # 7. Links
    for link in soup.find_all("a"):

        link_text = link.get_text(" ", strip=True)

        aria_label = link.get("aria-label")
        aria_labelledby = link.get("aria-labelledby")

        has_name = bool(
            link_text
            or (aria_label and aria_label.strip())
            or (aria_labelledby and aria_labelledby.strip())
        )

        results["links"].append({
            "text": link_text,
            "href": link.get("href"),
            "aria_label": aria_label,
            "aria_labelledby": aria_labelledby,
            "has_name": has_name
        })

    # 8. Form inputs
    for form in soup.find_all("form"):

        form_data = []

        for field in form.find_all(
            ["input", "textarea", "select"]
        ):

            form_data.append({
                "type": field.get("type", field.name),
                "name": field.get("name"),
                "id": field.get("id"),
                "aria_label": field.get("aria-label"),
                "aria_labelledby": field.get(
                    "aria-labelledby"
                )
            })

        results["forms"].append(form_data)

    # 9. Labels
    for label in soup.find_all("label"):
        results["labels"].append({
            "for": label.get("for"),
            "text": label.get_text(" ", strip=True)
        })

    # 10. Page text
    results["page_text"] = soup.get_text(
        " ", strip=True
    )

    return results


def crawl_website(url, route_validator=None):

    results = {
        "url": url,
        "html": None,
        "title": None,
        "language": None,
        "navigation_found": False,
        "main_found": False,
        "headings": [],
        "heading_warnings": [],
        "images": [],
        "buttons": [],
        "links": [],
        "forms": [],
        "labels": [],
        "page_text": "",
        "color_data": [],
        "screenshot": None,
        "load_time": None,
        "status_code": None,
        "error": None
    }

    ssrf_blocked_error = None
    try:
        parsed_url = urlparse(url)

        if parsed_url.scheme not in ["http", "https"]:
            results["error"] = "Invalid URL scheme."
            return results

        if not parsed_url.hostname:
            results["error"] = "Invalid website URL."
            return results

        if route_validator is not None:
            safe_initial, initial_err = route_validator(url)
            if not safe_initial:
                results["error"] = f"Blocked unsafe navigation target: {initial_err}"
                return results

        with sync_playwright() as p:

            browser = p.chromium.launch(headless=True)
            context = None
            try:
                context = browser.new_context(
                    user_agent=STANDARD_BROWSER_USER_AGENT,
                    locale="en-US",
                    viewport={"width": 1366, "height": 768},
                    extra_http_headers=STANDARD_BROWSER_EXTRA_HEADERS,
                )
                page = context.new_page()

                if route_validator is not None:
                    def _guard_navigation(route):
                        nonlocal ssrf_blocked_error
                        req = route.request
                        req_url = req.url
                        req_scheme = urlparse(req_url).scheme.lower()
                        if (
                            (req.is_navigation_request() or req.resource_type in ("document", "frame", "iframe"))
                            and req_scheme in ("http", "https")
                        ):
                            ok_dest, dest_err = route_validator(req_url)
                            if not ok_dest:
                                ssrf_blocked_error = f"Blocked unsafe redirect destination: {dest_err}"
                                route.abort("blockedbyclient")
                                return
                        route.continue_()

                    page.route("**/*", _guard_navigation)

                start_time = time.time()

                response = page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=30000
                )

                results["load_time"] = round(
                    time.time() - start_time, 2
                )

                if ssrf_blocked_error:
                    results["error"] = ssrf_blocked_error
                    return results

                final_page_url = page.url or url
                final_parsed = urlparse(final_page_url)
                effective_url = (
                    final_page_url
                    if final_parsed.scheme in ("http", "https") and final_parsed.hostname
                    else url
                )

                if route_validator is not None:
                    ok_final, final_err = route_validator(effective_url)
                    if not ok_final:
                        results["error"] = f"Blocked unsafe redirect destination: {final_err}"
                        return results

                if response:
                    results["status_code"] = response.status

                html = page.content()

                # 4. Possible fake headings
                results["heading_warnings"] = page.evaluate("""
                    () => {
                        const warnings = [];

                        const elements = document.querySelectorAll(
                            'p, div, span'
                        );

                        elements.forEach(element => {

                            const style = window.getComputedStyle(element);

                            const fontSize = parseFloat(style.fontSize);
                            const fontWeight = style.fontWeight;
                            const text = element.innerText.trim();

                            const isBold =
                                fontWeight === 'bold' ||
                                parseInt(fontWeight) >= 600;

                            if (
                                text &&
                                fontSize >= 20 &&
                                isBold
                            ) {
                                warnings.push({
                                    tag: element.tagName.toLowerCase(),
                                    text: text.substring(0, 200),
                                    font_size: style.fontSize,
                                    font_weight: fontWeight
                                });
                            }
                        });

                        return warnings;
                    }
                """)

                # 11. Improved colour extraction
                results["color_data"] = page.evaluate("""
                    () => {

                        const elements = document.querySelectorAll(
                            'body, body *'
                        );

                        const data = [];

                        elements.forEach(element => {

                            const style = window.getComputedStyle(element);

                            // Ignore hidden elements
                            if (
                                style.display === 'none' ||
                                style.visibility === 'hidden' ||
                                Number(style.opacity) === 0
                            ) {
                                return;
                            }

                            // Collect direct text nodes
                            const text = Array.from(element.childNodes)
                                .filter(node =>
                                    node.nodeType === Node.TEXT_NODE
                                )
                                .map(node => node.textContent.trim())
                                .filter(Boolean)
                                .join(' ');

                            if (!text || !style.color) {
                                return;
                            }

                            // Find the nearest non-transparent background
                            let background = null;
                            let current = element;

                            while (current) {

                                const currentStyle =
                                    window.getComputedStyle(current);

                                const bg = currentStyle.backgroundColor;

                                if (
                                    bg &&
                                    bg !== 'rgba(0, 0, 0, 0)' &&
                                    bg !== 'transparent'
                                ) {
                                    background = bg;
                                    break;
                                }

                                current = current.parentElement;
                            }

                            // Use white as the default canvas
                            // for pages without an explicit background
                            if (!background) {
                                background = 'rgb(255, 255, 255)';
                            }

                            data.push({
                                tag: element.tagName.toLowerCase(),
                                text: text.substring(0, 500),
                                color: style.color,
                                background_color: background,
                                font_size: style.fontSize,
                                font_weight: style.fontWeight
                            });
                        });

                        return data.slice(0, 300);
                    }
                """)

                # 12. Screenshot
                screenshot_folder = Path("screenshots")
                screenshot_folder.mkdir(exist_ok=True)

                screenshot_path = screenshot_folder / "website.png"

                page.screenshot(
                    path=str(screenshot_path),
                    full_page=True
                )

                results["screenshot"] = str(screenshot_path)

                results = extract_crawl_data_from_html(
                    html,
                    url=effective_url,
                    base_data=results
                )
            finally:
                if context is not None:
                    try:
                        context.close()
                    except Exception:
                        pass
                try:
                    browser.close()
                except Exception:
                    pass

    except Exception as error:
        results["error"] = ssrf_blocked_error or str(error)

    return results
