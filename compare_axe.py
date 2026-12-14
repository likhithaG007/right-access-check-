
import csv
from pathlib import Path
from playwright.sync_api import sync_playwright

PROJECT_DIR = Path(__file__).resolve().parent
DATASET_DIR = PROJECT_DIR / "dataset"

TEST_CASES_FILE = DATASET_DIR / "test_cases.csv"
AXE_SCRIPT = PROJECT_DIR / "node_modules" / "axe-core" / "axe.min.js"
OUTPUT_FILE = DATASET_DIR / "axe_results.csv"

BASE_URL = "http://localhost:8001/"


def run_axe_test(page, test_id, page_name):
    try:
        response = page.goto(
            BASE_URL + page_name,
            wait_until="domcontentloaded",
            timeout=30000
        )

        if response is None or response.status != 200:
            return {
                "test_id": test_id,
                "page": page_name,
                "violations": 0,
                "passes": 0,
                "incomplete": 0,
                "result": "PAGE_LOAD_ERROR",
                "details": []
            }

        page.add_script_tag(path=str(AXE_SCRIPT))

        results = page.evaluate("""
            async () => {
                const result = await axe.run(document);

                return {
                    violations: result.violations.map(v => ({
                        id: v.id,
                        impact: v.impact || "unknown",
                        description: v.description,
                        help: v.help,
                        helpUrl: v.helpUrl,
                        nodes: v.nodes.map(n => ({
                            target: n.target.join(", "),
                            html: n.html,
                            failureSummary: n.failureSummary || ""
                        }))
                    })),
                    passes: result.passes.length,
                    incomplete: result.incomplete.length
                };
            }
        """)

        return {
            "test_id": test_id,
            "page": page_name,
            "violations": len(results["violations"]),
            "passes": results["passes"],
            "incomplete": results["incomplete"],
            "result": "SUCCESS",
            "details": results["violations"]
        }

    except Exception as error:
        return {
            "test_id": test_id,
            "page": page_name,
            "violations": 0,
            "passes": 0,
            "incomplete": 0,
            "result": "ERROR: " + str(error),
            "details": []
        }


def main():
    if not TEST_CASES_FILE.exists():
        print("ERROR: test_cases.csv not found.")
        return

    if not AXE_SCRIPT.exists():
        print("ERROR: axe-core JavaScript file not found.")
        return

    with open(
        TEST_CASES_FILE,
        "r",
        newline="",
        encoding="utf-8-sig"
    ) as file:
        test_cases = list(csv.DictReader(file))

    all_rows = []

    successful = 0
    failed = 0
    total_violations = 0

    print("\n========== AXE-CORE EVALUATION ==========\n")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()

        for case in test_cases:
            test_id = case["test_id"].strip()
            page_name = case["file_name"].strip()

            result = run_axe_test(page, test_id, page_name)

            if result["result"] == "SUCCESS":
                successful += 1
            else:
                failed += 1

            total_violations += result["violations"]

            print(
                f'{test_id} | {page_name} | '
                f'Violations: {result["violations"]} | '
                f'Passes: {result["passes"]} | '
                f'Incomplete: {result["incomplete"]} | '
                f'{result["result"]}'
            )

            if result["details"]:
                for violation in result["details"]:
                    for node in violation["nodes"]:
                        all_rows.append({
                            "test_id": test_id,
                            "page": page_name,
                            "violation_id": violation["id"],
                            "impact": violation["impact"],
                            "description": violation["description"],
                            "help": violation["help"],
                            "help_url": violation["helpUrl"],
                            "affected_element": node["target"],
                            "html": node["html"],
                            "failure_summary": node["failureSummary"],
                            "page_result": result["result"]
                        })
            else:
                all_rows.append({
                    "test_id": test_id,
                    "page": page_name,
                    "violation_id": "",
                    "impact": "",
                    "description": "",
                    "help": "",
                    "help_url": "",
                    "affected_element": "",
                    "html": "",
                    "failure_summary": "",
                    "page_result": result["result"]
                })

        browser.close()

    fieldnames = [
        "test_id",
        "page",
        "violation_id",
        "impact",
        "description",
        "help",
        "help_url",
        "affected_element",
        "html",
        "failure_summary",
        "page_result"
    ]

    with open(
        OUTPUT_FILE,
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_rows)

    print("\n========== AXE-CORE SUMMARY ==========")
    print("Total pages:", len(test_cases))
    print("Successfully scanned:", successful)
    print("Failed pages:", failed)
    print("Total violation count:", total_violations)
    print("Results saved to:", OUTPUT_FILE)


if __name__ == "__main__":
    main()
