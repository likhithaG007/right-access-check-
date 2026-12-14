
import csv
import re
from pathlib import Path

import pandas as pd

from modules.crawler import crawl_website
from modules.contrast_checker import check_contrast


# ==================================================
# PROJECT PATHS
# ==================================================

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DATASET_FILE = PROJECT_ROOT / "dataset" / "test_cases.csv"
TEST_PAGES_FOLDER = PROJECT_ROOT / "dataset" / "test_pages"
OUTPUT_FILE = PROJECT_ROOT / "dataset" / "ml_features.csv"

LOCAL_SERVER = "http://127.0.0.1:8001"


# ==================================================
# FORM FIELD ACCESSIBILITY
# ==================================================

def count_accessible_form_fields(forms, labels):

    label_ids = {
        label.get("for")
        for label in labels
        if label.get("for")
    }

    accessible_count = 0
    total_count = 0

    for form in forms:

        for field in form:

            total_count += 1

            field_id = field.get("id")

            has_html_label = (
                field_id is not None
                and field_id in label_ids
            )

            has_aria_label = bool(
                field.get("aria_label")
                or field.get("aria_labelledby")
            )

            if has_html_label or has_aria_label:
                accessible_count += 1

    return total_count, accessible_count


# ==================================================
# RGB COLOUR EXTRACTION
# ==================================================

def parse_rgb(color):

    if not color:
        return None

    match = re.search(
        r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)",
        color
    )

    if not match:
        return None

    return tuple(
        int(value)
        for value in match.groups()
    )


# ==================================================
# CONTRAST FEATURE EXTRACTION
# ==================================================

def extract_contrast_features(color_data):

    ratios = []
    low_contrast_count = 0
    checked_elements = 0

    for element in color_data:

        text_color = parse_rgb(
            element.get("color")
        )

        background_color = parse_rgb(
            element.get("background_color")
        )

        if text_color is None or background_color is None:
            continue

        try:

            font_size = float(
                str(element.get("font_size", "16px"))
                .replace("px", "")
            )

            result = check_contrast(
                text_color,
                background_color,
                font_size=font_size,
                font_weight=str(
                    element.get("font_weight", "400")
                )
            )

            ratio = result["contrast_ratio"]

            ratios.append(ratio)
            checked_elements += 1

            if result["status"] == "FAIL":
                low_contrast_count += 1

        except (ValueError, TypeError, AttributeError, KeyError):
            continue

    average_ratio = (
        round(sum(ratios) / len(ratios), 2)
        if ratios else 0
    )

    return {
        "total_text_elements": checked_elements,
        "low_contrast_elements": low_contrast_count,
        "average_contrast_ratio": average_ratio
    }


# ==================================================
# MAIN FEATURE EXTRACTION FUNCTION
# ==================================================

def extract_features(page_data):

    images = page_data.get("images", [])
    buttons = page_data.get("buttons", [])
    links = page_data.get("links", [])
    forms = page_data.get("forms", [])
    headings = page_data.get("headings", [])
    labels = page_data.get("labels", [])

    total_fields, accessible_fields = (
        count_accessible_form_fields(
            forms,
            labels
        )
    )

    contrast_features = extract_contrast_features(
        page_data.get("color_data", [])
    )

    features = {

        "has_title": int(
            bool(page_data.get("title"))
        ),

        "has_language": int(
            bool(page_data.get("language"))
        ),

        "heading_count": len(headings),

        "has_h1": int(
            any(
                heading.get("tag") == "h1"
                for heading in headings
            )
        ),

        "total_images": len(images),

        "images_missing_alt": sum(
            not image.get("has_alt", False)
            for image in images
        ),

        "total_buttons": len(buttons),

        "buttons_without_name": sum(
            not button.get("has_name", False)
            for button in buttons
        ),

        "total_links": len(links),

        "links_without_name": sum(
            not link.get("has_name", False)
            for link in links
        ),

        "total_form_fields": total_fields,

        "fields_without_accessible_name": (
            total_fields - accessible_fields
        ),

        "total_text_elements": contrast_features[
            "total_text_elements"
        ],

        "low_contrast_elements": contrast_features[
            "low_contrast_elements"
        ],

        "average_contrast_ratio": contrast_features[
            "average_contrast_ratio"
        ],

        "load_time": page_data.get("load_time") or 0

    }

    return features


def prepare_feature_dataframe(features, feature_columns):
    """Validate that all required ML features are present and return an ordered DataFrame."""

    if not isinstance(features, dict) or not features:
        raise ValueError("Extracted features must be a non-empty dictionary.")

    if not feature_columns or len(feature_columns) != 16:
        raise ValueError(
            f"Expected 16 model feature columns, found {len(feature_columns) if feature_columns else 0}."
        )

    missing_features = [
        col for col in feature_columns
        if col not in features or features[col] is None or pd.isna(features[col])
    ]

    if missing_features:
        raise ValueError(
            f"Missing required ML features: {', '.join(missing_features)}"
        )

    ordered_row = {col: features[col] for col in feature_columns}
    return pd.DataFrame([ordered_row], columns=feature_columns)


# ==================================================
# ORIGINAL DATASET FEATURE GENERATION
# ==================================================

def build_feature_dataset():

    rows = []

    if not DATASET_FILE.exists():
        print("ERROR: test_cases.csv not found.")
        return

    with open(
        DATASET_FILE,
        "r",
        newline="",
        encoding="utf-8-sig"
    ) as file:

        reader = csv.DictReader(file)

        required_columns = {
            "test_id",
            "file_name",
            "expected_status"
        }

        if not required_columns.issubset(
            reader.fieldnames or []
        ):

            print("ERROR: Required CSV columns are missing.")
            return

        for case in reader:

            test_id = case["test_id"].strip()
            file_name = case["file_name"].strip()
            status = case["expected_status"].strip().upper()

            if status not in ("PASS", "FAIL"):

                print(
                    f"Skipping {test_id}: Manual review"
                )

                continue

            page_path = TEST_PAGES_FOLDER / file_name

            if not page_path.exists():

                print(
                    f"Missing HTML file: {file_name}"
                )

                continue

            page_url = f"{LOCAL_SERVER}/{file_name}"

            print(
                f"\nScanning {test_id}: {file_name}"
            )

            page_data = crawl_website(page_url)

            if page_data.get("error"):

                print(
                    f"ERROR scanning {test_id}: "
                    f"{page_data['error']}"
                )

                continue

            features = extract_features(page_data)

            row = {
                "test_id": test_id,
                **features,
                "label": 1 if status == "FAIL" else 0
            }

            rows.append(row)

            print(
                f"Features extracted: {test_id}"
            )

    if not rows:

        print("No feature records generated.")
        return

    with open(
        OUTPUT_FILE,
        "w",
        newline="",
        encoding="utf-8"
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=rows[0].keys()
        )

        writer.writeheader()
        writer.writerows(rows)

    fail_count = sum(
        row["label"] == 1
        for row in rows
    )

    pass_count = sum(
        row["label"] == 0
        for row in rows
    )

    print("\n" + "=" * 45)
    print("UPDATED FEATURE EXTRACTION COMPLETED")
    print("=" * 45)

    print(f"Total records: {len(rows)}")
    print(f"FAIL records: {fail_count}")
    print(f"PASS records: {pass_count}")
    print(f"Saved to: {OUTPUT_FILE}")


# ==================================================
# MAIN
# ==================================================

if __name__ == "__main__":

    build_feature_dataset()
