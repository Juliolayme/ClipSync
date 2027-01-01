"""Turn a failed sign-in into one of a few causes the user can act on.

While the server blocks a name after many wrong tries (30 per address by default),
its answer also says for how many minutes. Servers before v1 do not: there a block
looks like a wrong password and can only be guessed from repeated failures.
"""
import errno
import ipaddress
import re
import socket
import ssl
from urllib.parse import urlsplit

import requests

from i18n import t

BAD_CREDENTIALS = "bad_credentials"
REPEATED_FAILURES = "repeated_failures"
TOO_MANY_ATTEMPTS = "too_many_attempts"
LOCKED = "locked"
WAIT = "wait"  # Too many wrong proofs of an account with its own key.
EARLIER_PASSWORD = "earlier_password"  # A new one counts that was typed before the last one.
ASKED_TOO_OFTEN = "asked_too_often"
INVALID_ADDRESS = "invalid_address"
HOST_NOT_FOUND = "host_not_found"
OFFLINE = "offline"
REFUSED = "refused"
TIMEOUT = "timeout"
UNREACHABLE = "unreachable"
CERTIFICATE = "certificate"
NO_TLS = "no_tls"
TLS_REQUIRED = "tls_required"
CA_FILE = "ca_file"
NOT_CLIPCASCADE = "not_clipcascade"
MOVED = "moved"
OTHER_SERVER = "other_server"
SERVER_ERROR = "server_error"
SYNC_FAILED = "sync_failed"
UNKNOWN = "unknown"

KINDS = frozenset(value for name, value in list(globals().items()) if name.isupper() and isinstance(value, str))

# Tries in a row after which the message mentions a possible lock.
REPEATED_FAILURES_LIMIT = 5


# What web servers answer when plain HTTP reaches their HTTPS port.
_HTTPS_ONLY_REPLIES = (
    "sent to https port",  # nginx
    "http request to an https server",  # Caddy and others written in Go
    "host and port requires tls",  # Tomcat
    "plain http to an ssl-enabled server port",  # Apache
)


class LoginFailure(str):
    """The text for the user, with the cause in `kind`. Behaves like the plain message it replaces."""

    def __new__(cls, kind, **values):
        failure = super().__new__(cls, t(f"login_error.{kind}", **values))
        failure.kind = kind
        return failure


def _causes(error):
    """The error and everything it wraps; requests and urllib3 nest the real reason."""
    pending, seen = [error], []
    while pending:
        current = pending.pop(0)
        if not isinstance(current, BaseException) or any(current is known for known in seen):
            continue
        seen.append(current)
        pending += [current.__cause__, current.__context__, getattr(current, "reason", None), *current.args]
    return seen


def has_network():
    """Whether this computer has any route out. Connecting a UDP socket sends nothing."""
    for family, address in ((socket.AF_INET, "192.0.2.1"), (socket.AF_INET6, "2001:db8::1")):
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as probe:
                probe.connect((address, 9))
                return True
        except OSError:
            continue
    return False


def _is_this_computer(url):
    host = (urlsplit(url).hostname or "").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def classify_exception(error, server_url=""):
    causes = _causes(error)
    if isinstance(error, (requests.exceptions.InvalidURL, requests.exceptions.MissingSchema,
                          requests.exceptions.InvalidSchema, UnicodeError)):
        return INVALID_ADDRESS
    tls_errors = [cause for cause in causes if isinstance(cause, ssl.SSLError)]
    if tls_errors or isinstance(error, requests.exceptions.SSLError):
        if any(isinstance(cause, ssl.SSLCertVerificationError) for cause in tls_errors):
            return CERTIFICATE
        reasons = " ".join(str(cause) for cause in tls_errors or [error]).upper().replace(" ", "_")
        if any(mark in reasons for mark in (
            "WRONG_VERSION_NUMBER", "RECORD_LAYER_FAILURE", "UNKNOWN_PROTOCOL", "HTTP_REQUEST",
        )):
            return NO_TLS  # The server answered in plain HTTP.
        if any(mark in reasons for mark in ("NO_CERTIFICATE_OR_CRL_FOUND", "PEM_LIB", "BAD_BASE64")):
            return CA_FILE
        return CERTIFICATE if "CERTIFICATE" in reasons else UNREACHABLE
    if isinstance(error, (requests.exceptions.ConnectTimeout, requests.exceptions.ReadTimeout)):
        kind = TIMEOUT
    elif any(isinstance(cause, socket.gaierror) for cause in causes):
        kind = HOST_NOT_FOUND
    elif any(isinstance(cause, ConnectionRefusedError) for cause in causes):
        return REFUSED
    elif isinstance(error, requests.exceptions.RequestException):
        kind = UNREACHABLE
    elif isinstance(error, OSError) and not isinstance(error, (ConnectionError, TimeoutError)) and (
            error.errno in (None, errno.ENOENT)):
        return CA_FILE  # ssl_helper and requests report a missing bundle this way.
    else:
        return UNKNOWN
    if not _is_this_computer(server_url) and not has_network():
        return OFFLINE
    return kind


def lock_minutes(page):
    """How long the sign-in page (BeautifulSoup) says the name stays blocked, or None."""
    notice = page.find(attrs={"data-lock-minutes": True})
    minutes = notice["data-lock-minutes"] if notice else ""
    return int(minutes) if minutes.isascii() and minutes.isdigit() else None


def classify_response(status_code, text=""):
    if status_code == 429:
        return TOO_MANY_ATTEMPTS
    if status_code == 400 and any(reply in text.lower() for reply in _HTTPS_ONLY_REPLIES):
        return TLS_REQUIRED
    if status_code >= 500:
        return SERVER_ERROR
    return NOT_CLIPCASCADE


def normalize_server_url(text):
    """Accept what people type or paste: no scheme, a trailing slash, or the login page itself."""
    # The browser's address bar can add "?error", "#top" or ";jsessionid=…".
    url = re.split("[?#;]", text.strip(), maxsplit=1)[0].rstrip("/")
    if url.lower().endswith("/login"):
        url = url[:-len("/login")].rstrip("/")
    if url and "://" not in url:
        if _ip_version(url) == 6:
            url = f"[{url}]"
        try:
            host = urlsplit("//" + url).hostname or ""
        except ValueError:
            return url  # Not an address; signing in says so.
        if _ip_version(host):
            local = not ipaddress.ip_address(host).is_global
        else:
            local = "." not in host or host.endswith((".local", ".lan", ".home.arpa"))
        url = ("http://" if local else "https://") + url
    return url


def _ip_version(host):
    try:
        return ipaddress.ip_address(host).version
    except ValueError:
        return None
