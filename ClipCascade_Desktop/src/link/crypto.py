"""The cryptography and the code of docs/v1/LINK.md, checked against docs/v1/link_vectors.json."""
import base64
import hashlib

from Crypto.Cipher import AES

from files.crypto import compact_json, derive_key

SECRET_BYTES = 32
NONCE_BYTES = 12
_AAD = b"clipcascade link v1"


def b64u(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def verifier(secret):
    """What the server keeps, to recognise a device that has read the code."""
    return hashlib.sha256(derive_key(secret, b"", b"clipcascade link claim v1")).digest()


def box_content(settings):
    """What a phone needs, besides its session, to be signed in like this computer."""
    encrypted = bool(settings["cipher_enabled"])
    return compact_json({
        "v": 1, "username": settings["username"], "encryption": encrypted,
        "key": base64.b64encode(settings["hashed_password"]).decode("ascii") if encrypted else "",
        "salt": settings["salt"], "hashRounds": settings["hash_rounds"],
    })


def seal_box(secret, content, nonce):
    cipher = AES.new(derive_key(secret, b"", b"clipcascade link box v1"), AES.MODE_GCM, nonce=nonce)
    cipher.update(_AAD)
    return b64u(nonce + b"".join(cipher.encrypt_and_digest(content.encode())))


def code_text(server, link_id, secret, other_hosts=()):
    """What the QR code says. Everything after # stays on the phone."""
    return f"{server}/link#" + ",".join(["1", link_id, b64u(secret), *other_hosts])
