"""The cryptography of docs/v1/FILE_SHARE.md and NEXT3.md, checked against the vectors there."""
import base64
import hashlib
import hmac
import json
import struct
import uuid

from Crypto.Cipher import AES

TAG_BYTES = 16
_NONCE_BYTES = 12
_SIGNAL_INFO = b"clipcascade files signal v1"
SENDER, RECEIVER = 1, 2  # The role byte of the proof.


def derive_key(secret, salt, info):
    """HKDF-SHA256 for one block of 32 bytes."""
    extracted = hmac.digest(salt or bytes(32), secret, "sha256")
    return hmac.digest(extracted, info + b"\x01", "sha256")


def record_key(secret, transfer_id, way, direction):
    return derive_key(secret, uuid.UUID(transfer_id).bytes, f"clipcascade files {way} {direction} v1".encode())


def connect_proof(secret, transfer_id, role):
    return hmac.digest(secret, b"connect" + uuid.UUID(transfer_id).bytes + bytes([role]), "sha256")


def accept_proof(secret, transfer_id, role):
    return hmac.digest(secret, b"accept" + uuid.UUID(transfer_id).bytes + bytes([role]), "sha256")


def resume_proof(secret, transfer_id, use):
    """The sender asks to go on. `use` is the id under which this one try stands."""
    return hmac.digest(secret, b"resume" + uuid.UUID(transfer_id).bytes + uuid.UUID(use).bytes, "sha256")


def resumed_proof(secret, transfer_id, use, index, offset):
    """The receiver answers from where."""
    return hmac.digest(
        secret, b"resumed" + uuid.UUID(transfer_id).bytes + uuid.UUID(use).bytes + struct.pack(">qq", index, offset),
        "sha256")


def file_hash():
    return hashlib.sha256()


def compact_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _body_cipher(shared_key, sender_id, receiver_id, nonce):
    cipher = AES.new(derive_key(shared_key, b"", _SIGNAL_INFO), AES.MODE_GCM, nonce=nonce)
    cipher.update(f"{sender_id}|{receiver_id}".encode())
    return cipher


def seal_body(shared_key, sender_id, receiver_id, body, nonce):
    ciphertext, tag = _body_cipher(shared_key, sender_id, receiver_id, nonce).encrypt_and_digest(
        compact_json(body).encode())
    return {"sealed": base64.b64encode(nonce + ciphertext + tag).decode("ascii")}


def open_body(shared_key, sender_id, receiver_id, body):
    """Raises ValueError for anything that was not sealed with this key by that sender for this receiver."""
    if not isinstance(body, dict) or not isinstance(body.get("sealed"), str):
        raise ValueError("The body is not sealed")
    raw = base64.b64decode(body["sealed"], validate=True)
    if len(raw) < _NONCE_BYTES + TAG_BYTES:
        raise ValueError("The sealed body is too short")
    plain = _body_cipher(shared_key, sender_id, receiver_id, raw[:_NONCE_BYTES]).decrypt_and_verify(
        raw[_NONCE_BYTES:-TAG_BYTES], raw[-TAG_BYTES:])
    return json.loads(plain)


class RecordCipher:
    """One direction of one connection. Records open only in the order they were sealed."""

    def __init__(self, key):
        self._key = key
        self._counter = 0

    def _next(self):
        nonce = self._counter.to_bytes(_NONCE_BYTES, "big")
        self._counter += 1
        return AES.new(self._key, AES.MODE_GCM, nonce=nonce)

    def seal(self, plain):
        return b"".join(self._next().encrypt_and_digest(plain))

    def open(self, sealed):
        """Raises ValueError for a changed, repeated or missing record."""
        sealed = memoryview(sealed)
        return self._next().decrypt_and_verify(sealed[:-TAG_BYTES], sealed[-TAG_BYTES:])
