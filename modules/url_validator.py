"""URL normalization, SSRF guard, DNS validation, and HTTP reachability verifier."""

import ipaddress
import socket
from urllib.parse import urljoin, urlparse, urlunparse

import requests

from modules.config import is_local_scan_allowed


MAX_URL_LENGTH = 2048
VERIFY_TIMEOUT_SECONDS = 12
MAX_REDIRECT_HOPS = 5

STANDARD_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

STANDARD_BROWSER_EXTRA_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}

_BROWSER_HEADERS = {
    "User-Agent": STANDARD_BROWSER_USER_AGENT,
    **STANDARD_BROWSER_EXTRA_HEADERS,
}

_METADATA_HOSTNAMES = {
    "metadata.google.internal",
    "metadata.goog",
    "169.254.169.254",
    "100.100.100.200",
}


def _check_ip_safety(ip_obj, allow_local=False):
    """Return (True, '') if IP is permitted, else (False, error_message)."""

    # Always block link-local / cloud metadata / multicast / unspecified even in local dev
    if ip_obj.is_link_local:
        return False, "Blocked link-local or cloud metadata IP address."
    if ip_obj.is_multicast or ip_obj.is_unspecified:
        return False, "Blocked reserved multicast or unspecified IP address."
    if ip_obj.is_reserved and not allow_local:
        return False, "Blocked reserved internal IP address."

    if ip_obj.is_loopback or ip_obj.is_private:
        if allow_local:
            return True, ""
        return False, "Blocked private or loopback network target for security (SSRF protection)."

    return True, ""


def _resolve_and_check_host(hostname, port, allow_local=False):
    """Resolve hostname via DNS and verify every returned IP passes SSRF safety."""

    lowered = hostname.lower().rstrip(".")
    if lowered in _METADATA_HOSTNAMES:
        return False, f"Blocked restricted metadata host '{hostname}'."

    if lowered == "localhost" and not allow_local:
        return False, "Blocked localhost target in public mode (SSRF protection)."

    # Direct IP literal check before DNS
    try:
        ip_literal = ipaddress.ip_address(lowered.strip("[]"))
        ok, err = _check_ip_safety(ip_literal, allow_local=allow_local)
        if not ok:
            return False, err
        return True, ""
    except ValueError:
        pass

    try:
        addr_info = socket.getaddrinfo(lowered, port or 80, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return False, f"DNS resolution failed for '{hostname}'. Please check that the domain exists."

    if not addr_info:
        return False, f"DNS resolution returned no addresses for '{hostname}'."

    for entry in addr_info:
        sockaddr = entry[4]
        raw_ip = sockaddr[0].split("%")[0]
        try:
            ip_obj = ipaddress.ip_address(raw_ip)
        except ValueError:
            return False, f"Invalid resolved IP address '{raw_ip}' for '{hostname}'."

        ok, err = _check_ip_safety(ip_obj, allow_local=allow_local)
        if not ok:
            return False, f"{err} (resolved {hostname} -> {raw_ip})"

    return True, ""


def validate_url(url, allow_local=None):
    """Validate URL syntax and host format. Returns (is_valid, normalized_or_error)."""

    if not url or not str(url).strip():
        return False, "Please enter a website URL."

    raw = str(url).strip()
    if len(raw) > MAX_URL_LENGTH:
        return False, f"URL exceeds maximum length of {MAX_URL_LENGTH} characters."

    if any(ch in raw for ch in ("\r", "\n", "\x00", "\t")):
        return False, "URL contains invalid control characters."

    parsed = urlparse(raw)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        return False, "URL must start with http:// or https://"

    if parsed.username or parsed.password:
        return False, "URLs containing embedded usernames or passwords are not permitted."

    hostname = (parsed.hostname or "").strip()
    if not hostname:
        return False, "Please enter a valid domain name."

    try:
        port = parsed.port
        if port is not None and not (1 <= port <= 65535):
            return False, "URL port number is out of valid range."
    except ValueError:
        return False, "URL contains an invalid port."

    local_ok = is_local_scan_allowed() if allow_local is None else bool(allow_local)
    is_ip_or_local = hostname.lower() == "localhost"
    if not is_ip_or_local:
        try:
            ipaddress.ip_address(hostname.strip("[]"))
            is_ip_or_local = True
        except ValueError:
            is_ip_or_local = False

    if not is_ip_or_local and "." not in hostname:
        return False, "Please enter a valid domain name."

    if is_ip_or_local and not local_ok:
        # Public mode still checks IP safety if literal IP / localhost
        try:
            if hostname.lower() == "localhost":
                return False, "Localhost targets are disabled in public deployment mode."
            ip_obj = ipaddress.ip_address(hostname.strip("[]"))
            ok_ip, err_ip = _check_ip_safety(ip_obj, allow_local=False)
            if not ok_ip:
                return False, err_ip
        except ValueError:
            pass

    normalized_netloc = hostname.lower()
    if port is not None:
        normalized_netloc = f"{normalized_netloc}:{port}"

    normalized = urlunparse((
        scheme,
        normalized_netloc,
        parsed.path or ("/" if parsed.query else ""),
        parsed.params,
        parsed.query,
        "",
    ))
    return True, normalized


def validate_navigation_destination(url, allow_local=None):
    """Validate URL syntax, DNS resolution, and SSRF IP safety for browser navigation/redirects."""

    valid, normalized_or_err = validate_url(url, allow_local=allow_local)
    if not valid:
        return False, normalized_or_err

    parsed = urlparse(normalized_or_err)
    host = parsed.hostname or ""
    try:
        port = parsed.port
    except ValueError:
        port = None

    local_ok = is_local_scan_allowed() if allow_local is None else bool(allow_local)
    safe_host, host_err = _resolve_and_check_host(host, port, allow_local=local_ok)
    if not safe_host:
        return False, host_err

    return True, normalized_or_err


def detect_access_restriction(html, status_code=None, title=None, url=""):
    """Return a clear error message if response status or HTML shows CAPTCHA/anti-bot/auth gating."""

    if status_code is not None and status_code >= 400:
        return _format_http_status_error(status_code, url)

    title_lower = (title or "").strip().lower()
    html_lower = (html or "").lower()

    if title_lower in ("just a moment...", "attention required! | cloudflare"):
        return (
            f"Access restricted at '{url}': Cloudflare anti-bot verification challenge detected. "
            "Automated scanning does not bypass bot protection; use Supplied HTML mode with an authorized export."
        )

    challenge_markers = (
        "cf-turnstile",
        "challenge-platform",
        "/cdn-cgi/challenge-platform/",
        "checking your browser before accessing",
        "attention required! | cloudflare",
        "g-recaptcha",
        "h-captcha",
        "captcha-delivery",
    )
    if any(marker in html_lower for marker in challenge_markers) and len(html or "") < 40000:
        return (
            f"Access restricted at '{url}': CAPTCHA or anti-bot verification page detected. "
            "Automated scanning does not bypass challenges; use Supplied HTML mode with an authorized export."
        )

    return None


def _format_http_status_error(status_code, url):
    """Build clear human-readable errors for non-2xx HTTP status codes."""

    if status_code == 401:
        return (
            f"HTTP 401 Unauthorized: '{url}' requires login or authentication credentials "
            "and cannot be scanned automatically."
        )
    if status_code == 403:
        return (
            f"HTTP 403 Forbidden: Access to '{url}' was denied or blocked by automated bot protection."
        )
    if status_code == 404:
        return f"HTTP 404 Not Found: The requested page at '{url}' does not exist."
    if status_code == 407:
        return f"HTTP 407 Proxy Authentication Required: Proxy credentials are required to reach '{url}'."
    if status_code == 429:
        return f"HTTP 429 Too Many Requests: '{url}' is rate-limiting requests. Try again later."
    if status_code in (502, 503, 504):
        return (
            f"HTTP {status_code} Temporarily Unavailable: '{url}' is currently unavailable or "
            "overloaded. Please try again later."
        )
    if 500 <= status_code <= 599:
        return f"HTTP {status_code} Server Error: The target website returned an upstream server failure."
    return f"HTTP {status_code} Error: Unable to load '{url}'."


def verify_target_url(url, timeout=VERIFY_TIMEOUT_SECONDS, max_redirects=MAX_REDIRECT_HOPS, allow_local=None):
    """Validate syntax, SSRF DNS safety, redirect chain, and HTTP reachability before crawling."""

    valid, result = validate_url(url, allow_local=allow_local)
    if not valid:
        return {
            "ok": False,
            "submitted_url": str(url or "").strip(),
            "final_url": "",
            "redirected": False,
            "redirect_chain": [],
            "status_code": None,
            "error": result,
        }

    submitted_url = result
    current_url = submitted_url
    local_ok = is_local_scan_allowed() if allow_local is None else bool(allow_local)
    redirect_chain = []

    for hop in range(max_redirects + 1):
        parsed = urlparse(current_url)
        host = parsed.hostname or ""
        try:
            port = parsed.port
        except ValueError:
            port = None

        safe_host, host_err = _resolve_and_check_host(host, port, allow_local=local_ok)
        if not safe_host:
            return {
                "ok": False,
                "submitted_url": submitted_url,
                "final_url": current_url,
                "redirected": current_url != submitted_url,
                "redirect_chain": redirect_chain,
                "status_code": None,
                "error": host_err,
            }

        try:
            resp = requests.get(
                current_url,
                headers=_BROWSER_HEADERS,
                timeout=timeout,
                allow_redirects=False,
                stream=True,
            )
            status_code = resp.status_code
            location = resp.headers.get("Location")
            content_type = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            resp.close()
        except requests.exceptions.Timeout:
            return {
                "ok": False,
                "submitted_url": submitted_url,
                "final_url": current_url,
                "redirected": current_url != submitted_url,
                "redirect_chain": redirect_chain,
                "status_code": None,
                "error": f"Connection timed out while verifying '{current_url}'.",
            }
        except requests.exceptions.SSLError:
            return {
                "ok": False,
                "submitted_url": submitted_url,
                "final_url": current_url,
                "redirected": current_url != submitted_url,
                "redirect_chain": redirect_chain,
                "status_code": None,
                "error": f"TLS/SSL certificate verification failed for '{current_url}'.",
            }
        except requests.exceptions.ConnectionError as exc:
            err_str = str(exc)
            if "NameResolutionError" in err_str or "getaddrinfo failed" in err_str or "Failed to resolve" in err_str:
                msg = f"DNS resolution failed for '{host}'. Please verify the domain name."
            elif "ConnectionRefusedError" in err_str or "10061" in err_str or "refused" in err_str.lower():
                msg = f"Connection refused by '{host}'. Ensure the target server is running."
            else:
                msg = f"Unable to connect to '{current_url}'. Please verify the website is online."
            return {
                "ok": False,
                "submitted_url": submitted_url,
                "final_url": current_url,
                "redirected": current_url != submitted_url,
                "redirect_chain": redirect_chain,
                "status_code": None,
                "error": msg,
            }
        except requests.exceptions.RequestException as exc:
            return {
                "ok": False,
                "submitted_url": submitted_url,
                "final_url": current_url,
                "redirected": current_url != submitted_url,
                "redirect_chain": redirect_chain,
                "status_code": None,
                "error": f"Failed to verify '{current_url}': {type(exc).__name__}.",
            }

        if status_code in (301, 302, 303, 307, 308) and location:
            if hop >= max_redirects:
                return {
                    "ok": False,
                    "submitted_url": submitted_url,
                    "final_url": current_url,
                    "redirected": True,
                    "redirect_chain": redirect_chain,
                    "status_code": status_code,
                    "error": f"Too many redirects (more than {max_redirects}) from '{submitted_url}'.",
                }
            next_raw = urljoin(current_url, location)
            ok_next, norm_next = validate_url(next_raw, allow_local=local_ok)
            if not ok_next:
                return {
                    "ok": False,
                    "submitted_url": submitted_url,
                    "final_url": next_raw,
                    "redirected": True,
                    "redirect_chain": redirect_chain,
                    "status_code": status_code,
                    "error": f"Blocked unsafe redirect destination: {norm_next}",
                }
            redirect_chain.append({"from": current_url, "to": norm_next, "status": status_code})
            current_url = norm_next
            continue

        if 200 <= status_code < 300:
            if content_type and not (
                content_type.startswith("text/html")
                or content_type.startswith("application/xhtml")
                or content_type == "text/plain"
            ):
                return {
                    "ok": False,
                    "submitted_url": submitted_url,
                    "final_url": current_url,
                    "redirected": current_url != submitted_url,
                    "redirect_chain": redirect_chain,
                    "status_code": status_code,
                    "error": (
                        f"Unsupported content type '{content_type}' at '{current_url}'. "
                        "Only HTML webpages can be analyzed."
                    ),
                }
            return {
                "ok": True,
                "submitted_url": submitted_url,
                "final_url": current_url,
                "redirected": current_url != submitted_url,
                "redirect_chain": redirect_chain,
                "status_code": status_code,
                "error": None,
            }

        return {
            "ok": False,
            "submitted_url": submitted_url,
            "final_url": current_url,
            "redirected": current_url != submitted_url,
            "redirect_chain": redirect_chain,
            "status_code": status_code,
            "browser_fallback_allowed": status_code == 403,
            "error": _format_http_status_error(status_code, current_url),
        }

    return {
        "ok": False,
        "submitted_url": submitted_url,
        "final_url": current_url,
        "redirected": current_url != submitted_url,
        "redirect_chain": redirect_chain,
        "status_code": None,
        "error": "Redirect loop exceeded safety limit.",
    }
