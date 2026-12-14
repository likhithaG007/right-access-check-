
from modules.crawler import crawl_website

url = "https://example.com"

result = crawl_website(url)

if result["error"]:
    print("ERROR:", result["error"])
else:
    print("\nWEBSITE CRAWLING SUCCESSFUL")
    print("Website Title:", result["title"])
    print("Headings:", result["headings"])
    print("Images:", result["images"])
    print("Buttons:", result["buttons"])
    print("Links:", result["links"])
    print("Loading Time:", result["load_time"], "seconds")
    print("HTTP Status:", result["status_code"])
    print("Screenshot:", result["screenshot"])
