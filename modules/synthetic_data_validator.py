
import csv
import re
from pathlib import Path
from bs4 import BeautifulSoup

from modules.contrast_checker import check_contrast

# ==================================================
# PROJECT PATHS
# ==================================================

PROJECT_ROOT = Path(__file__).resolve().parent.parent

HTML_FOLDER = PROJECT_ROOT / "dataset" / "synthetic_pages"
LABEL_FILE = PROJECT_ROOT / "dataset" / "synthetic_labels.csv"
OUTPUT_FILE = PROJECT_ROOT / "dataset" / "synthetic_validation_results.csv"


# ==================================================
# HELPER FUNCTIONS
# ==================================================

def has_accessible_name(element):
    """Check common accessible-name sources."""

    if element.get("aria-label", "").strip():
        return True

    if element.get("aria-labelledby", "").strip():
        return True

    if element.name == "button":
        return bool(element.get_text(strip=True))

    if element.name == "a":
        if element.get_text(strip=True):
            return True

        return element.find("img", alt=True) is not None

    return False


def has_associated_label(field, soup):
    """Check HTML label association and ARIA naming."""

    if field.get("aria-label", "").strip():
        return True

    if field.get("aria-labelledby", "").strip():
        return True

    field_id = field.get("id")

    if field_id:
        label = soup.find("label", attrs={"for": field_id})
        if label:
            return True

    parent_label = field.find_parent("label")

    return parent_label is not None


def parse_hex_color(value):
    """Convert a six-digit hexadecimal colour into RGB."""

    if not value:
        return None

    match = re.search(r"#([0-9a-fA-F]{6})", value)

    if not match:
        return None

    hex_value = match.group(1)

    return tuple(
        int(hex_value[i:i + 2], 16)
        for i in (0, 2, 4)
    )


# ==================================================
# ACCESSIBILITY ISSUE CHECKS
# ==================================================

def inspect_page(html):

    soup = BeautifulSoup(html, "html.parser")

    findings = {}

    # 1. Missing image alt attribute
    images = soup.find_all("img")

    findings["missing_image_alt"] = any(
        image.get("alt") is None
        for image in images
    )

    # 2. Missing form label
    fields = soup.find_all([
        "input", "select", "textarea"
    ])

    findings["missing_form_label"] = any(
        not has_associated_label(field, soup)
        for field in fields
        if field.get("type", "").lower() not in (
            "hidden", "submit", "button", "reset"
        )
    )

    # 3. Unnamed button
    buttons = soup.find_all("button")

    findings["unnamed_button"] = any(
        not has_accessible_name(button)
        for button in buttons
    )

    # 4. Empty link
    links = soup.find_all("a", href=True)

    findings["empty_link"] = any(
        not has_accessible_name(link)
        for link in links
    )

    # 5. Low contrast
    body_style = soup.find("style")

    findings["low_contrast"] = False

    if body_style:
        css = body_style.get_text()

        color_match = re.search(
            r"color\s*:\s*(#[0-9a-fA-F]{6})",
            css
        )

        background_match = re.search(
            r"background-color\s*:\s*(#[0-9a-fA-F]{6})",
            css
        )

        if color_match and background_match:

            text_color = parse_hex_color(
                color_match.group(1)
            )

            background_color = parse_hex_color(
                background_match.group(1)
            )

            if text_color and background_color:

                result = check_contrast(
                    text_color,
                    background_color,
                    font_size=16,
                    font_weight="400"
                )

                findings["low_contrast"] = (
                    result["status"] == "FAIL"
                )

    # 6. Missing page title
    title = soup.find("title")

    findings["missing_page_title"] = (
        title is None or not title.get_text(strip=True)
    )

    # 7. Missing language
    html_tag = soup.find("html")

    findings["missing_language"] = (
        html_tag is None
        or not html_tag.get("lang", "").strip()
    )

    return findings


# ==================================================
# VALIDATE DATASET
# ==================================================

def validate_dataset():

    if not LABEL_FILE.exists():
        print("ERROR: Synthetic label file not found.")
        return

    results = []

    with open(
        LABEL_FILE,
        "r",
        newline="",
        encoding="utf-8"
    ) as file:

        reader = csv.DictReader(file)

        for row in reader:

            filename = row["file_name"]
            expected = row["expected_status"]
            primary_issue = row["primary_issue"]

            html_path = HTML_FOLDER / filename

            if not html_path.exists():

                results.append({
                    **row,
                    "issue_verified": False,
                    "validation_result": "MISSING_FILE"
                })

                continue

            html = html_path.read_text(
                encoding="utf-8"
            )

            findings = inspect_page(html)

            if expected == "FAIL":

                issue_verified = findings.get(
                    primary_issue,
                    False
                )

            else:

                issue_verified = not any(
                    findings.values()
                )

            results.append({
                **row,
                "issue_verified": issue_verified,
                "validation_result": (
                    "VERIFIED" if issue_verified
                    else "NOT_VERIFIED"
                ),
                "detected_issues": ";".join(
                    issue for issue, detected
                    in findings.items()
                    if detected
                )
            })

    # Save validation results
    fieldnames = [
        "synthetic_id",
        "file_name",
        "expected_status",
        "primary_issue",
        "template_title",
        "issue_verified",
        "validation_result",
        "detected_issues"
    ]

    with open(
        OUTPUT_FILE,
        "w",
        newline="",
        encoding="utf-8"
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=fieldnames
        )

        writer.writeheader()
        writer.writerows(results)

    verified = sum(
        row["issue_verified"] is True
        for row in results
    )

    not_verified = len(results) - verified

    print("\n" + "=" * 50)
    print("SYNTHETIC DATASET VALIDATION")
    print("=" * 50)

    print(f"Total pages: {len(results)}")
    print(f"Verified: {verified}")
    print(f"Not verified: {not_verified}")

    print(f"\nResults saved to:\n{OUTPUT_FILE}")

    print("\nValidation by issue category:")

    categories = sorted(set(
        row["primary_issue"] for row in results
    ))

    for category in categories:

        category_rows = [
            row for row in results
            if row["primary_issue"] == category
        ]

        category_verified = sum(
            row["issue_verified"] is True
            for row in category_rows
        )

        print(
            f"{category}: "
            f"{category_verified}/{len(category_rows)} verified"
        )


if __name__ == "__main__":
    validate_dataset()
