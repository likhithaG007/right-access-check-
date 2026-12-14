"""Performance analyzer with accurate HTTP error status distinction."""


def analyze_performance(crawl_data):
    """Evaluate page load timing and target HTTP response without misrepresenting 4xx/5xx pages."""

    results = []

    def add_result(check, status, message, severity):
        results.append({
            "check": check,
            "status": status,
            "message": message,
            "severity": severity,
        })

    # Inspect HTTP response first so 4xx/5xx error pages are never marked as healthy page loads
    status_code = crawl_data.get("status_code")
    parsed_status = None
    http_error = False

    if status_code is not None:
        try:
            parsed_status = int(status_code)
            http_error = parsed_status >= 400
        except (ValueError, TypeError):
            parsed_status = None

    # 1. Page loading time
    load_time = crawl_data.get("load_time")

    if load_time is None:
        add_result(
            "Page Loading Time",
            "MANUAL_REVIEW",
            "Page loading time was not available.",
            "Medium",
        )
    else:
        try:
            load_time = float(load_time)

            if http_error:
                add_result(
                    "Page Loading Time",
                    "FAIL",
                    (
                        f"Target URL returned HTTP {parsed_status} error (error response received in "
                        f"{load_time:.2f} seconds); valid webpage loading failed."
                    ),
                    "High",
                )
            elif load_time <= 2:
                add_result(
                    "Page Loading Time",
                    "PASS",
                    f"Page loaded in {load_time:.2f} seconds.",
                    "None",
                )
            elif load_time <= 5:
                add_result(
                    "Page Loading Time",
                    "MANUAL_REVIEW",
                    (
                        f"Page loaded in {load_time:.2f} seconds. "
                        "Performance may need improvement."
                    ),
                    "Medium",
                )
            else:
                add_result(
                    "Page Loading Time",
                    "FAIL",
                    f"Page took {load_time:.2f} seconds to load.",
                    "High",
                )

        except (ValueError, TypeError):
            add_result(
                "Page Loading Time",
                "MANUAL_REVIEW",
                "Loading time could not be interpreted.",
                "Medium",
            )

    # 2. HTTP response status
    if status_code is None:
        add_result(
            "HTTP Response",
            "MANUAL_REVIEW",
            "HTTP response status was not available.",
            "Medium",
        )
    elif parsed_status is None:
        add_result(
            "HTTP Response",
            "MANUAL_REVIEW",
            "HTTP status code could not be interpreted.",
            "Medium",
        )
    elif 200 <= parsed_status < 400:
        add_result(
            "HTTP Response",
            "PASS",
            f"Website returned HTTP status {parsed_status}.",
            "None",
        )
    else:
        add_result(
            "HTTP Response",
            "FAIL",
            (
                f"Target website error: server returned HTTP status {parsed_status} "
                "(page not found or inaccessible)."
            ),
            "High",
        )

    return results
