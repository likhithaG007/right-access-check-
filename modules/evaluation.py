
import csv
from pathlib import Path

from modules.crawler import crawl_website
from modules.accessibility_analyzer import analyze_accessibility


BASE_URL = "http://localhost:8001/"

PROJECT_DIR = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_DIR / "dataset"

TEST_CASES_FILE = DATASET_DIR / "test_cases.csv"
RESULTS_FILE = DATASET_DIR / "evaluation_results_new.csv"


# Mapping for all 20 test cases
TARGET_CHECKS = {
    "TC001": "Image 1 Alternative Text",
    "TC002": "Form 1 Input 1",
    "TC003": "Color Contrast -",
    "TC004": "Button 1 Accessible Name",
    "TC005": "Page Title",
    "TC006": "Link 1 Accessible Name",
    "TC007": "Possible Fake Heading",
    "TC008": "Page Language",
    "TC009": "Page Title",
    "TC010": "Page Title",
    "TC011": "Button 1 Accessible Name",
    "TC012": "Image 1 Alternative Text",
    "TC013": "H1 Heading",
    "TC014": "Image 1 Alternative Text",
    "TC015": "Button 1 Accessible Name",
    "TC016": "Form 1 Input 1",
    "TC017": "Link 1 Accessible Name",
    "TC018": "Form 1 Input 1",
    "TC019": "Button 1 Accessible Name",
    "TC020": "Color Contrast -",
}


def evaluate_test_case(case):
    test_id = case["test_id"].strip()
    page_name = case["file_name"].strip()
    expected = case["expected_status"].strip().upper()

    crawl_data = crawl_website(BASE_URL + page_name)

    if crawl_data.get("error") or crawl_data.get("status_code") != 200:
        return {
            "test_id": test_id,
            "page": page_name,
            "expected": expected,
            "actual": "CRAWL_ERROR",
            "result": "CRAWL ERROR",
        }

    analysis_results = analyze_accessibility(crawl_data)

    target = TARGET_CHECKS.get(test_id)

    if not target:
        return {
            "test_id": test_id,
            "page": page_name,
            "expected": expected,
            "actual": "NOT_MAPPED",
            "result": "MAPPING ERROR",
        }

    matching_results = [
        item for item in analysis_results
        if item.get("check", "").startswith(target)
    ]

    if not matching_results:
        return {
            "test_id": test_id,
            "page": page_name,
            "expected": expected,
            "actual": "NOT_FOUND",
            "result": "CHECK NOT FOUND",
        }

    if expected == "PASS":
        has_failure = any(
            item.get("status") == "FAIL"
            for item in analysis_results
        )
        actual = "FAIL" if has_failure else "PASS"

    else:
        statuses = [
            item.get("status")
            for item in matching_results
        ]

        if "FAIL" in statuses:
            actual = "FAIL"
        elif "MANUAL_REVIEW" in statuses:
            actual = "MANUAL_REVIEW"
        else:
            actual = "PASS"

    if actual == "MANUAL_REVIEW":
        result = (
            "CORRECT REVIEW FLAG"
            if expected == "MANUAL_REVIEW"
            else "NEEDS REVIEW"
        )
    elif actual == expected:
        result = (
            "CORRECT CLEAN RESULT"
            if expected == "PASS"
            else "CORRECT DETECTION"
        )
    else:
        result = "INCORRECT RESULT"

    return {
        "test_id": test_id,
        "page": page_name,
        "expected": expected,
        "actual": actual,
        "result": result,
    }


def calculate_metrics(results):
    tp = tn = fp = fn = 0
    manual_review = 0
    errors = 0
    mapping_errors = 0

    for item in results:
        expected = item["expected"]
        actual = item["actual"]

        if actual in ["CRAWL_ERROR", "NOT_FOUND"]:
            errors += 1
            continue

        if actual == "NOT_MAPPED":
            mapping_errors += 1
            continue

        if actual == "MANUAL_REVIEW":
            manual_review += 1
            continue

        if expected == "FAIL" and actual == "FAIL":
            tp += 1
        elif expected == "PASS" and actual == "PASS":
            tn += 1
        elif expected == "PASS" and actual == "FAIL":
            fp += 1
        elif expected == "FAIL" and actual == "PASS":
            fn += 1

    total_binary = tp + tn + fp + fn

    accuracy = (tp + tn) / total_binary if total_binary else 0
    precision = tp / (tp + fp) if (tp + fp) else 0
    recall = tp / (tp + fn) if (tp + fn) else 0

    f1 = (
        2 * precision * recall / (precision + recall)
        if (precision + recall) else 0
    )

    return {
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "manual_review": manual_review,
        "errors": errors,
        "mapping_errors": mapping_errors,
        "total_binary": total_binary,
        "accuracy": accuracy,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def run_evaluation():
    with open(
        TEST_CASES_FILE,
        "r",
        newline="",
        encoding="utf-8"
    ) as file:
        test_cases = list(csv.DictReader(file))

    results = []

    print("\n========== ACCESSIBILITY EVALUATION ==========\n")

    for case in test_cases:
        result = evaluate_test_case(case)
        results.append(result)

        print(
            f'{result["test_id"]} | '
            f'{result["page"]} | '
            f'Expected: {result["expected"]} | '
            f'Actual: {result["actual"]} | '
            f'{result["result"]}'
        )

    fieldnames = [
        "test_id",
        "page",
        "expected",
        "actual",
        "result",
    ]

    with open(
        RESULTS_FILE,
        "w",
        newline="",
        encoding="utf-8"
    ) as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)

    metrics = calculate_metrics(results)

    print("\n========== EVALUATION SUMMARY ==========")
    print("Total test cases:", len(results))
    print("Manual review cases:", metrics["manual_review"])
    print("Crawling/evaluation errors:", metrics["errors"])
    print("Mapping errors:", metrics["mapping_errors"])

    print("\n========== BINARY CLASSIFICATION METRICS ==========")
    print("TP:", metrics["tp"])
    print("TN:", metrics["tn"])
    print("FP:", metrics["fp"])
    print("FN:", metrics["fn"])
    print("Total Binary Cases:", metrics["total_binary"])

    print(f'Accuracy: {metrics["accuracy"] * 100:.2f}%')
    print(f'Precision: {metrics["precision"] * 100:.2f}%')
    print(f'Recall: {metrics["recall"] * 100:.2f}%')
    print(f'F1 Score: {metrics["f1"] * 100:.2f}%')

    print("\nResults saved to:", RESULTS_FILE)


if __name__ == "__main__":
    run_evaluation()
