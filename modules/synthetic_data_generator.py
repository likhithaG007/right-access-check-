
import csv
import random
from pathlib import Path
from html import escape

# ==================================================
# PROJECT PATHS
# ==================================================

PROJECT_ROOT = Path(__file__).resolve().parent.parent

OUTPUT_FOLDER = PROJECT_ROOT / "dataset" / "synthetic_pages"
LABEL_FILE = PROJECT_ROOT / "dataset" / "synthetic_labels.csv"

TOTAL_PAGES = 500
PASS_COUNT = TOTAL_PAGES // 2
FAIL_COUNT = TOTAL_PAGES - PASS_COUNT

random.seed(42)

# ==================================================
# SAMPLE CONTENT
# ==================================================

TITLES = [
    "Student Learning Portal",
    "Online Shopping Application",
    "Healthcare Information System",
    "Library Management Portal",
    "Travel Booking Platform",
    "Digital Banking Service",
    "Community Information Portal",
    "Employee Management System",
    "Online Course Platform",
    "Food Delivery Service"
]

HEADINGS = [
    "Welcome to Our Platform",
    "Explore Our Services",
    "Manage Your Account",
    "Discover New Opportunities",
    "Your Information Dashboard",
    "Learn Something New",
    "Our Latest Updates"
]

PARAGRAPHS = [
    "Our platform provides useful information and services.",
    "Explore the available features and learn more.",
    "We aim to provide a simple digital experience.",
    "Access information and manage your activities online.",
    "Discover resources designed to support our users."
]

# ==================================================
# ACCESSIBLE HTML PAGE GENERATOR
# ==================================================

def generate_page(title, heading, paragraph, page_number):

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">

    <title>{escape(title)}</title>

    <style>
        body {{
            font-family: Arial, sans-serif;
            color: #222222;
            background-color: #ffffff;
            padding: 25px;
            line-height: 1.6;
        }}

        button {{
            background-color: #174ea6;
            color: #ffffff;
            padding: 10px 18px;
        }}

        a {{
            color: #174ea6;
        }}
    </style>
</head>

<body>

    <header>
        <h1>{escape(heading)}</h1>
    </header>

    <main>

        <p>{escape(paragraph)}</p>

        <img
            src="https://placehold.co/300x150"
            alt="Illustration representing page {page_number}"
            width="300"
        >

        <form>

            <label for="username">Username</label>

            <input
                type="text"
                id="username"
                name="username"
            >

            <button type="submit">Submit information</button>

        </form>

        <p>
            <a href="#information">Read more information</a>
        </p>

        <section id="information">

            <h2>Additional Information</h2>

            <p>Find more details about our services here.</p>

        </section>

    </main>

</body>
</html>
"""


# ==================================================
# INTRODUCE ACCESSIBILITY ISSUES
# ==================================================

def introduce_issue(html, issue):

    # 1. Missing image alt attribute
    if issue == "missing_image_alt":

        html = html.replace(
            'alt="Illustration representing page',
            'data-original-alt="Illustration representing page'
        )

    # 2. Missing form label
    elif issue == "missing_form_label":

        html = html.replace(
            '<label for="username">Username</label>',
            ''
        )

    # 3. Unnamed button
    elif issue == "unnamed_button":

        html = html.replace(
            '<button type="submit">Submit information</button>',
            '<button type="submit"></button>'
        )

    # 4. Empty link
    elif issue == "empty_link":

        html = html.replace(
            'Read more information</a>',
            '</a>'
        )

    # 5. Low colour contrast
    elif issue == "low_contrast":

        html = html.replace(
            'color: #222222;',
            'color: #777777;'
        )

    # 6. Missing page title
    elif issue == "missing_page_title":

        html = html.replace(
            f'<title>',
            '<!-- <title>'
        )

        html = html.replace(
            '</title>',
            '</title> -->'
        )

    # 7. Missing language attribute
    elif issue == "missing_language":

        html = html.replace(
            '<html lang="en">',
            '<html>'
        )

    return html


# ==================================================
# GENERATE SYNTHETIC DATASET
# ==================================================

def build_dataset():

    OUTPUT_FOLDER.mkdir(
        parents=True,
        exist_ok=True
    )

    # Remove only previously generated files.
    for old_file in OUTPUT_FOLDER.glob("synthetic_*.html"):
        old_file.unlink()

    issue_types = [
        "missing_image_alt",
        "missing_form_label",
        "unnamed_button",
        "empty_link",
        "low_contrast",
        "missing_page_title",
        "missing_language"
    ]

    records = []

    # Create balanced PASS and FAIL examples.
    examples = (
        [("PASS", None)] * PASS_COUNT
        +
        [
            ("FAIL", random.choice(issue_types))
            for _ in range(FAIL_COUNT)
        ]
    )

    random.shuffle(examples)

    # Generate individual webpages.
    for index, (status, issue) in enumerate(
        examples,
        start=1
    ):

        title = random.choice(TITLES)
        heading = random.choice(HEADINGS)
        paragraph = random.choice(PARAGRAPHS)

        html = generate_page(
            title,
            heading,
            paragraph,
            index
        )

        if status == "FAIL":
            html = introduce_issue(
                html,
                issue
            )

        filename = f"synthetic_{index:04d}.html"

        file_path = OUTPUT_FOLDER / filename

        file_path.write_text(
            html,
            encoding="utf-8"
        )

        records.append({

            "synthetic_id": f"SYN{index:04d}",

            "file_name": filename,

            "expected_status": status,

            "primary_issue": (
                issue if issue else "none"
            ),

            "template_title": title

        })

        if index % 50 == 0:

            print(
                f"Generated {index}/{TOTAL_PAGES} pages"
            )

    # ==================================================
    # SAVE LABEL CSV
    # ==================================================

    with open(
        LABEL_FILE,
        "w",
        newline="",
        encoding="utf-8"
    ) as file:

        fieldnames = [
            "synthetic_id",
            "file_name",
            "expected_status",
            "primary_issue",
            "template_title"
        ]

        writer = csv.DictWriter(
            file,
            fieldnames=fieldnames
        )

        writer.writeheader()

        writer.writerows(records)

    # ==================================================
    # DISPLAY SUMMARY
    # ==================================================

    fail_count = sum(
        record["expected_status"] == "FAIL"
        for record in records
    )

    pass_count = sum(
        record["expected_status"] == "PASS"
        for record in records
    )

    print("\n" + "=" * 50)

    print("SYNTHETIC DATASET GENERATED SUCCESSFULLY")

    print("=" * 50)

    print(f"Total webpages: {len(records)}")

    print(f"PASS examples: {pass_count}")

    print(f"FAIL examples: {fail_count}")

    print(f"HTML folder: {OUTPUT_FOLDER}")

    print(f"Labels file: {LABEL_FILE}")


# ==================================================
# MAIN
# ==================================================

if __name__ == "__main__":

    build_dataset()
