
from modules.crawler import crawl_website
from modules.usability_analyzer import analyze_usability

# Step 1: Crawl the website
url = "https://example.com"
crawl_data = crawl_website(url)

# Step 2: Check crawling result
if crawl_data["error"]:
    print("Crawler Error:", crawl_data["error"])

else:
    # Step 3: Analyze usability
    results = analyze_usability(crawl_data)

    print("\nUSABILITY ANALYSIS RESULTS")
    print("=" * 45)

    for item in results:
        print("\nCheck:", item["check"])
        print("Status:", item["status"])
        print("Message:", item["message"])
        print("Severity:", item["severity"])

    # Step 4: Display summary
    print("\n" + "=" * 45)
    print("USABILITY SUMMARY")

    for status in ["PASS", "FAIL", "MANUAL_REVIEW"]:
        count = sum(
            1 for item in results
            if item["status"] == status
        )
        print(status, ":", count)
