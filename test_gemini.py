"""Temporary test script to verify Google Gemini API connectivity."""

import sys
import requests

from modules.config import get_gemini_api_key


BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
TEST_PROMPT = "Reply with: Gemini connection successful."


def get_candidate_models(headers):
    """Query the Gemini API for currently supported generateContent models."""

    response = requests.get(
        f"{BASE_URL}/models",
        headers=headers,
        timeout=20,
    )
    if not response.ok:
        raise RuntimeError(extract_api_error(response))

    models = response.json().get("models", [])
    candidates = [
        model.get("name", "")
        for model in models
        if "generateContent" in model.get("supportedGenerationMethods", [])
        and model.get("name", "").startswith("models/gemini-")
    ]

    if not candidates:
        raise RuntimeError(
            "No Gemini models supporting generateContent were returned by the API."
        )

    excluded_tokens = (
        "tts",
        "image",
        "transcribe",
        "robotics",
        "computer-use",
        "customtools",
        "omni",
    )

    filtered = [
        name for name in candidates
        if not any(token in name.lower() for token in excluded_tokens)
    ]

    # Prefer active lightweight flash-lite/flash models returned by ListModels
    priority = [
        "models/gemini-3.5-flash-lite",
        "models/gemini-flash-lite-latest",
        "models/gemini-3.5-flash",
        "models/gemini-flash-latest",
    ]
    ordered = [name for name in priority if name in filtered]

    # Add remaining flash models (newest listed last -> reverse) then other text models
    remaining_flash = [
        name for name in reversed(filtered)
        if "flash" in name.lower() and name not in ordered
    ]
    remaining_other = [
        name for name in reversed(filtered)
        if name not in ordered and name not in remaining_flash
    ]
    ordered.extend(remaining_flash)
    ordered.extend(remaining_other)

    return ordered or candidates


def extract_api_error(response):
    """Extract a clean error message from a failed Gemini API HTTP response."""

    try:
        payload = response.json()
        err = payload.get("error", {})
        message = err.get("message")
        status = err.get("status")
        if message:
            return f"HTTP {response.status_code} ({status or 'ERROR'}): {message}"
    except ValueError:
        pass

    return f"HTTP {response.status_code}: {response.reason or 'Request failed'}"


def main():
    api_key = get_gemini_api_key()
    if not api_key:
        print(
            "Error: GEMINI_API_KEY is not configured. Add it to your .env file first.",
            file=sys.stderr,
        )
        return 1

    headers = {
        "Content-Type": "application/json",
        "X-goog-api-key": api_key,
    }

    try:
        candidate_models = get_candidate_models(headers)
    except requests.RequestException as exc:
        print(f"Network or request error calling Gemini API: {type(exc).__name__}", file=sys.stderr)
        return 1
    except RuntimeError as exc:
        print(f"Gemini API error while listing models: {exc}", file=sys.stderr)
        return 1

    response = None
    last_error = None
    for model_name in candidate_models:
        try:
            response = requests.post(
                f"{BASE_URL}/{model_name}:generateContent",
                headers=headers,
                json={
                    "contents": [
                        {
                            "parts": [
                                {"text": TEST_PROMPT}
                            ]
                        }
                    ]
                },
                timeout=45,
            )
        except requests.RequestException as exc:
            print(f"Network or request error calling Gemini API: {type(exc).__name__}", file=sys.stderr)
            return 1

        if response.ok:
            break

        last_error = extract_api_error(response)
        # Retry next supported model only if this model alias is not available (404)
        if response.status_code != 404:
            print(f"Gemini API error: {last_error}", file=sys.stderr)
            return 1

    if response is None or not response.ok:
        print(f"Gemini API error: {last_error or 'No supported model succeeded.'}", file=sys.stderr)
        return 1

    try:
        data = response.json()
        candidates = data.get("candidates", [])
        if not candidates:
            prompt_feedback = data.get("promptFeedback", {})
            block_reason = prompt_feedback.get("blockReason")
            if block_reason:
                print(f"Gemini API returned no candidates (blocked: {block_reason}).", file=sys.stderr)
            else:
                print("Gemini API returned no response candidates.", file=sys.stderr)
            return 1

        parts = candidates[0].get("content", {}).get("parts", [])
        text_parts = [part.get("text", "") for part in parts if "text" in part]
        reply = "\n".join(text_parts).strip()

        if not reply:
            print("Gemini API response did not contain text content.", file=sys.stderr)
            return 1

        print(reply)
        return 0
    except (ValueError, KeyError, TypeError) as exc:
        print(f"Failed to parse Gemini API response: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
