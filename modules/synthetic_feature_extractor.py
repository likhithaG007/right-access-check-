
import csv
from pathlib import Path

from modules.crawler import crawl_website
from modules.ml_feature_extractor import extract_features

# ==========================================
# PROJECT PATHS
# ==========================================

PROJECT_ROOT = Path(__file__).resolve().parent.parent

LABEL_FILE = PROJECT_ROOT / "dataset" / "synthetic_labels.csv"

OUTPUT_FILE = PROJECT_ROOT / "dataset" / "synthetic_features.csv"

LOCAL_SERVER = "http://127.0.0.1:8001"


# ==========================================
# BUILD SYNTHETIC FEATURE DATASET
# ==========================================

def build_synthetic_features():

    if not LABEL_FILE.exists():
        print("ERROR: synthetic_labels.csv not found.")
        return

    rows = []

    with open(
        LABEL_FILE,
        "r",
        newline="",
        encoding="utf-8"
    ) as file:

        reader = csv.DictReader(file)

        for index, case in enumerate(reader, start=1):

            test_id = case["synthetic_id"].strip()
            filename = case["file_name"].strip()

            expected_status = case[
                "expected_status"
            ].strip().upper()

            page_url = f"{LOCAL_SERVER}/{filename}"

            print(
                f"\nScanning {index}/500: {filename}"
            )

            try:

                page_data = crawl_website(page_url)

                if page_data.get("error"):

                    print(
                        f"ERROR: {page_data['error']}"
                    )

                    continue

                features = extract_features(page_data)

                row = {
                    "test_id": test_id,
                    **features,
                    "label": (
                        1 if expected_status == "FAIL" else 0
                    )
                }

                rows.append(row)

                print(
                    f"Features extracted: {test_id}"
                )

            except Exception as error:

                print(
                    f"Failed to scan {filename}: {error}"
                )

    if not rows:

        print("No feature records generated.")
        return

    # ==========================================
    # SAVE FEATURES TO CSV
    # ==========================================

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

    pass_count = sum(
        row["label"] == 0
        for row in rows
    )

    fail_count = sum(
        row["label"] == 1
        for row in rows
    )

    print("\n" + "=" * 50)
    print("SYNTHETIC FEATURE EXTRACTION COMPLETED")
    print("=" * 50)

    print(f"Total records: {len(rows)}")
    print(f"PASS records: {pass_count}")
    print(f"FAIL records: {fail_count}")

    print(f"Saved to: {OUTPUT_FILE}")

    if len(rows) != 500:

        print(
            "\nWARNING: Not all 500 pages were processed."
        )


# ==========================================
# MAIN
# ==========================================

if __name__ == "__main__":

    build_synthetic_features()
