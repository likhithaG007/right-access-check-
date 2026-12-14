"""Project configuration loader for Right Access Check AI."""

import os
from pathlib import Path
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"

# Load environment variables from .env without overriding existing system variables
load_dotenv(dotenv_path=ENV_FILE)


def get_gemini_api_key():
    """Return the configured Gemini API key from the environment, or None if unset."""

    load_dotenv(dotenv_path=ENV_FILE)
    api_key = os.getenv("GEMINI_API_KEY")
    if api_key is None:
        return None
    stripped = api_key.strip()
    return stripped if stripped else None


def is_gemini_configured():
    """Return True when GEMINI_API_KEY is non-empty without exposing its value."""

    return bool(get_gemini_api_key())


def is_local_scan_allowed():
    """Allow localhost/private test URLs only in explicit local development environments.

    Cloud runtimes (Render, Heroku, Cloud Run, Fly, or PUBLIC_DEPLOYMENT=true) always
    force this check to False so SSRF exceptions are never exposed publicly.
    """

    cloud_markers = ("RENDER", "RENDER_SERVICE_ID", "DYNO", "K_SERVICE", "FLY_APP_NAME")
    if any(os.getenv(var) for var in cloud_markers):
        return False
    if os.getenv("PUBLIC_DEPLOYMENT", "").strip().lower() in ("1", "true", "yes"):
        return False

    load_dotenv(dotenv_path=ENV_FILE)
    return os.getenv("ALLOW_LOCAL_TARGETS", "").strip().lower() in ("1", "true", "yes")
