
from modules.crawler import crawl_website
from modules.accessibility_analyzer import analyze_accessibility

# Step 1: Crawl the website
url = "https://example.com"
crawl_data = crawl_website(url)

# Step 2: Check whether crawling succeeded
if crawl_data["error"]:
    print("Crawler Error:", crawl_data["error"])

else:
    # Step 3: Analyze accessibility
    results = analyze_accessibility(crawl_data)

    print("\nACCESSIBILITY ANALYSIS RESULTS")
    print("=" * 45)

    for item in results:
        print("\nCheck:", item["check"])
        print("Status:", item["status"])
        print("Message:", item["message"])
        print("Severity:", item["severity"])
        print("Affected Users:", item["affected_users"])

    # Step 4: Count results
    print("\n" + "=" * 45)
    print("ACCESSIBILITY SUMMARY")

    for status in ["PASS", "FAIL", "MANUAL_REVIEW"]:
        count = sum(
            1 for item in results
            if item["status"] == status
        )
        print(status, ":", count)
