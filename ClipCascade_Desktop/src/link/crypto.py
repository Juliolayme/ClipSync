"""The cryptography and the code of docs/v1/LINK.md, checked against link_vectors.json and keys_vectors.json there."""
import base64
import hashlib

from Crypto.Cipher import AES
from Crypto.Random import get_random_bytes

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


# Content v 2, for an account with a key of its own: both devices make fresh keys on P-256 --------

PUBLIC_KEY_BYTES = 65
_AAD_V2 = b"clipcascade link v2"


def curve():
    from Crypto.PublicKey import ECC  # Takes a moment to load, and only this needs it.
    return ECC


def read_public_key(text):
    """The point that another device says. Raises ValueError unless it is one of P-256, whole and written the usual way."""
    from account.keys import unb64u
    raw = unb64u(text, PUBLIC_KEY_BYTES)
    if raw[0] != 4:
        raise ValueError("Not an uncompressed public key")
    # Looks whether it is on the curve, but takes 0, 0 for the point at infinity, with which there is no secret at all.
    key = curve().construct(
        curve="P-256", point_x=int.from_bytes(raw[1:33], "big"), point_y=int.from_bytes(raw[33:], "big"))
    if key.pointQ.is_point_at_infinity() or raw_public_key(key) != raw:
        raise ValueError("Not a point of the curve")
    return key


def raw_public_key(key):
    return b"\x04" + b"".join(int(value).to_bytes(32, "big") for value in key.pointQ.xy)


def shared_secret(own, other):
    """The same 32 bytes for both: the x-coordinate of the point that only they can work out."""
    return int((other.pointQ * own.d).x).to_bytes(32, "big")


def box_content_v2(settings):
    return compact_json({
        "v": 2, "username": settings["username"], "key": settings["accountKey"], "keyId": settings["accountKeyId"]})


def seal_box_v2(secret, phone_public_key, content, own=None, nonce=None):
    """(own public key, box) for exactly this phone. The private key is gone when this returns. `own` and `nonce` for tests."""
    phone = read_public_key(phone_public_key)
    own = own or curve().generate(curve="P-256")
    shared = shared_secret(own, phone)
    public = raw_public_key(own)
    cipher = AES.new(derive_key(shared + secret, b"", b"clipcascade link box v2"), AES.MODE_GCM,
                     nonce=nonce or get_random_bytes(NONCE_BYTES))
    cipher.update(_AAD_V2 + raw_public_key(phone) + public)
    return b64u(public), b64u(cipher.nonce + b"".join(cipher.encrypt_and_digest(content.encode())))


def code_text(server, link_id, secret, other_hosts=()):
    """What the QR code says. Everything after # stays on the phone."""
    return f"{server}/link#" + ",".join(["1", link_id, b64u(secret), *other_hosts])
