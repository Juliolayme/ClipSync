"""Makes sure that a server is the one this app knows, before anything else goes there.

The proof is for the address the app itself uses. A false server can pass the question on to the real one,
but gets the proof for the real one's address. See docs/v1/GROUP3.md, "Trying to break it".
"""
import base64
import binascii
import hashlib
import json
import re
import threading
import time
from urllib.parse import urlsplit

import requests

from finding.search import home_networks, is_home_address, new_nonce

URL = "/server-identity"
TIMEOUT_SEC = 3
TRUST_SEC = 15  # A proof counts for this long, so that not every request asks again.
_MAX_ANSWER_BYTES = 4096
_HOME_SERVER = re.compile(r"http://(\d{1,3}(?:\.\d{1,3}){3})(?::([1-9]\d{0,4}))?")


class NotProven(ConnectionError):
    """Something answers at the address of the server, but does not prove to be it. It gets nothing."""


class Unreachable(ConnectionError):
    """Nobody answers there."""


def is_home_server(url):
    """Whether the address can change by itself: a number at home, without https, a name or a path."""
    match = _HOME_SERVER.fullmatch(url.rstrip("/"))
    return bool(match) and is_home_address(match[1]) and int(match[2] or 80) <= 65535


def _decode(text):
    if not re.fullmatch("[A-Za-z0-9_-]+", text):
        raise ValueError("Not base64url")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def proven_id(answer, nonce, url):
    """The id that this answer proves for this address and nonce, or None."""
    from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm  # Comes with aiortc.
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    try:
        key, signature = _decode(answer["publicKey"]), _decode(answer["signature"])
        server_id = base64.urlsafe_b64encode(hashlib.sha256(key).digest()).rstrip(b"=").decode()
        public_key = serialization.load_der_public_key(key)
        if answer["id"] != server_id or not isinstance(public_key, ec.EllipticCurvePublicKey):
            return None
        if public_key.curve.name != "secp256r1":
            return None
        parts = urlsplit(url)
        address = f"{parts.scheme}://{parts.hostname}:{parts.port or {'http': 80, 'https': 443}[parts.scheme]}"
        public_key.verify(
            signature, f"clipcascade server v1\n{nonce}\n{address}".encode(), ec.ECDSA(hashes.SHA256()))
        return server_id
    except (InvalidSignature, UnsupportedAlgorithm, ValueError, KeyError, TypeError, binascii.Error):
        return None


def ask_who(url, verify=True):
    """The id of the server at this address, proven. Raises NotProven or Unreachable."""
    nonce, deadline, body = new_nonce(), time.monotonic() + TIMEOUT_SEC, b""
    try:
        # No session: whoever is there gets no cookie. And no detour to another address.
        with requests.get(
                f"{url.rstrip('/')}{URL}?n={nonce}", headers={"X-ClipCascade-Find": "1", "Accept-Encoding": "identity"},
                verify=verify, timeout=TIMEOUT_SEC, allow_redirects=False, stream=True) as response:
            if response.status_code == 429 or response.status_code >= 500:
                raise Unreachable(f"HTTP {response.status_code}")
            if response.status_code == 200:
                for part in response.iter_content(1):
                    body += part
                    if len(body) > _MAX_ANSWER_BYTES or time.monotonic() > deadline:
                        break
    except Unreachable:
        raise
    except (requests.exceptions.ContentDecodingError, requests.exceptions.InvalidHeader, UnicodeError):
        body = b""
    except (requests.RequestException, OSError) as error:
        raise Unreachable(type(error).__name__) from error
    try:
        server_id = proven_id(json.loads(body), nonce, url)
    except (ValueError, RecursionError):
        server_id = None
    if server_id is None:
        raise NotProven("The computer at the server's address does not prove that it is a server")
    return server_id


_proofs = {}  # (address, id): when it was proven, and in which networks this computer was then.
_lock = threading.Lock()


def forget_proofs():
    with _lock:
        _proofs.clear()


def require(config):
    """The address to use for a request with the cookie or the password. Raises when that must not go there now.

    Every such request asks here first. Without a kept id it is the address as it is: most servers
    have a name and https, and older ones cannot prove anything.
    """
    url, server_id = config.data["server_url"].rstrip("/"), config.data.get("server_id")
    if not server_id or not is_home_server(url):
        return url
    networks = tuple(home_networks())
    with _lock:
        proof = _proofs.get((url, server_id))
    if proof is not None and proof[1] == networks and time.monotonic() - proof[0] < TRUST_SEC:
        return url
    try:
        if ask_who(url) != server_id:
            raise NotProven("Another server is at the server's address")
    except ConnectionError:
        with _lock:
            _proofs.pop((url, server_id), None)
        raise
    remember_proof(url, server_id, networks)
    return url


def remember_proof(url, server_id, networks=None):
    with _lock:
        _proofs[url, server_id] = time.monotonic(), tuple(home_networks()) if networks is None else networks
