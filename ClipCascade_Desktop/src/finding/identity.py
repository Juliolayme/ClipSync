"""Makes sure that a server is the one this app knows, before anything else goes there.

The proof is for the address the app itself uses. A false server can pass the question on to the real one,
but gets the proof for the real one's address. See docs/v1/GROUP3.md, "Trying to break it".
"""
import base64
import binascii
import hashlib
import json
import re
import socket
import time
from urllib.parse import urlsplit

import requests

from finding.search import is_home_address, new_nonce

URL = "/server-identity"
TIMEOUT_SEC = 3
_MAX_ANSWER_BYTES = 8192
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
        address = f"{parts.scheme}://{parts.hostname}:{parts.port or 80}"
        public_key.verify(
            signature, f"clipcascade server v1\n{nonce}\n{address}".encode(), ec.ECDSA(hashes.SHA256()))
        return server_id
    except (InvalidSignature, UnsupportedAlgorithm, ValueError, KeyError, TypeError, binascii.Error):
        return None


def _fetch(host, port, path):
    """The status and the text at an address, or Unreachable. Three seconds and some kilobytes at most, whatever comes.

    Not with requests: its time limit begins anew with every byte, so a stranger who sends one a second, or
    headers without an end, could hold the app for days. HTTP/1.0 is answered in one piece.
    """
    deadline, answer = time.monotonic() + TIMEOUT_SEC, b""
    asked = f"GET {path} HTTP/1.0\r\nHost: {host}:{port}\r\nX-ClipCascade-Find: 1\r\nConnection: close\r\n\r\n"
    try:
        with socket.create_connection((host, port), timeout=TIMEOUT_SEC) as line:
            line.sendall(asked.encode("ascii"))
            while len(answer) <= _MAX_ANSWER_BYTES:
                line.settimeout(max(0.001, deadline - time.monotonic()))
                part = line.recv(4096)
                if not part:
                    break
                answer += part
    except TimeoutError as error:
        if b"\r\n\r\n" not in answer:
            raise Unreachable("Too slow") from requests.exceptions.ReadTimeout(error)  # utils/login_errors.py knows these.
    except OSError as error:
        raise Unreachable(type(error).__name__) from requests.exceptions.ConnectionError(error)
    head, ended, text = answer.partition(b"\r\n\r\n")
    if not ended and len(answer) <= _MAX_ANSWER_BYTES:
        raise Unreachable("It hung up")
    status = re.match(rb"HTTP/1\.[01] (\d{3})\b", head)
    return int(status[1]) if status else 0, text


def ask_who(url):
    """The id of the server at this address (http://<host>:<port>), proven. Raises NotProven or Unreachable.

    No session: whoever is there gets no cookie. And no detour to another address.
    """
    nonce, parts = new_nonce(), urlsplit(url)
    status, text = _fetch(parts.hostname, parts.port or 80, f"{URL}?n={nonce}")
    if status == 429 or status >= 500:
        raise Unreachable(f"HTTP {status}")
    try:
        server_id = proven_id(json.loads(text), nonce, url) if status == 200 else None
    except (ValueError, RecursionError):
        server_id = None
    if server_id is None:
        raise NotProven("The computer at the server's address does not prove that it is a server")
    return server_id


def require(config):
    """The address to use for a request with the cookie or the password. Raises when that must not go there now.

    Every such request asks here right before it is sent. No proof is ever used twice: a server can go and a
    stranger take its address within seconds. Without a kept id it is the address as it is: most servers have a
    name and https, and older ones cannot prove anything.
    """
    url, server_id = config.data["server_url"].rstrip("/"), config.data.get("server_id")
    if server_id and is_home_server(url) and ask_who(url) != server_id:
        raise NotProven("Another server is at the server's address")
    return url
