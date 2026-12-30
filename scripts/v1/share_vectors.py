"""Writes docs/v1/share_vectors.json, the numbers every version of the Share page must agree on.

It follows docs/v1/SHARE.md on its own, with other cryptography than share-core.js, so a mistake
in one of the two shows. Needs pycryptodome:

    python scripts/v1/share_vectors.py            # writes the file
    python scripts/v1/share_vectors.py --check    # fails when the file says something else
"""

import base64
import hashlib
import hmac
import json
import pathlib
import struct
import sys

from Crypto.Cipher import AES
from Crypto.PublicKey import ECC

TARGET = pathlib.Path(__file__).resolve().parents[2] / "docs" / "v1" / "share_vectors.json"


def b64u(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def hkdf(material, salt, info, length):
    """RFC 5869 with SHA-256."""
    secret = hmac.new(salt, material, hashlib.sha256).digest()
    result, block, number = b"", b"", 1
    while len(result) < length:
        block = hmac.new(secret, block + info + bytes([number]), hashlib.sha256).digest()
        result, number = result + block, number + 1
    return result[:length]


def key_from(seed):
    """The key whose secret number is the SHA-256 of a word."""
    return ECC.construct(curve="P-256", d=int.from_bytes(hashlib.sha256(seed).digest(), "big"))


def public_bytes(key):
    return b"\x04" + b"".join(int(value).to_bytes(32, "big") for value in key.pointQ.xy)


def private_jwk(key):
    x, y = (int(value).to_bytes(32, "big") for value in key.pointQ.xy)
    return {"kty": "EC", "crv": "P-256", "d": b64u(int(key.d).to_bytes(32, "big")), "x": b64u(x), "y": b64u(y)}


def seal(key, nonce, plain):
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    sealed, tag = cipher.encrypt_and_digest(plain)
    return sealed + tag


def compact(message):
    return json.dumps(message, ensure_ascii=False, separators=(",", ":"))


HOST, GUEST = key_from(b"share vectors: host"), key_from(b"share vectors: guest")
HOST_NONCE, GUEST_NONCE = bytes(range(32)), bytes(range(200, 232))
SECRET = bytes(range(64, 96))


def handshake(scanned):
    host_public, guest_public = public_bytes(HOST), public_bytes(GUEST)
    shared = int((GUEST.pointQ * HOST.d).x).to_bytes(32, "big")
    assert shared == int((HOST.pointQ * GUEST.d).x).to_bytes(32, "big")
    secret = SECRET if scanned else bytes(32)
    transcript = hashlib.sha256(b"clipcascade share v1" + host_public + guest_public + HOST_NONCE + GUEST_NONCE).digest()
    root = hkdf(shared + secret, transcript, b"root", 32)
    keys = {info: hkdf(root, transcript, info.encode(), 32)
            # The last two are for the second time that records go through the server.
            for info in ("signal host", "signal guest", "relay host", "relay guest", "relay host 2", "relay guest 2")}

    bodies = []
    for number, (sender, message) in enumerate((
            ("host", {"op": "welcome", "n": 1}),
            ("host", {"op": "sdp", "sdp": "v=0\r\n", "n": 2}),
            ("guest", {"op": "sdp", "sdp": "Trả lời 🙂", "n": 1}),
            ("guest", {"op": "ice", "candidate": {"candidate": "candidate:1", "sdpMid": "0", "sdpMLineIndex": 0}, "n": 2}))):
        nonce, plain = bytes([number + 1] * 12), compact(message)
        bodies.append({"from": sender, "nonce": b64u(nonce), "plain": plain,
                       "sealed": b64u(nonce + seal(keys[f"signal {sender}"], nonce, plain.encode()))})

    records = []
    for sender, turn, count, record in (
            ("host", 1, 0, b"\x01" + compact({"op": "text", "id": 1, "text": "Chào bạn"}).encode()),
            ("host", 1, 1, b"\x02" + struct.pack(">I", 2) + bytes(range(256))),
            ("guest", 1, 0, b"\x01" + compact({"op": "seen", "id": 1}).encode()),
            # Far on, so that both halves of the count are used.
            ("guest", 1, 2 ** 32 + 5, b"\x01" + compact({"op": "bye"}).encode()),
            ("guest", 2, 0, b"\x01" + compact({"op": "resume", "t": 2, "index": 0, "offset": 256}).encode()),
            ("host", 2, 0, b"\x01" + compact({"op": "file", "t": 2, "index": 0, "offset": 256}).encode())):
        nonce = bytes(4) + struct.pack(">Q", count)
        name = f"relay {sender}" + (f" {turn}" if turn > 1 else "")
        records.append({"from": sender, "turn": turn, "count": count, "record": b64u(record),
                        "frame": b64u(seal(keys[name], nonce, record))})

    return {
        "scanned": scanned,
        "hello": {"op": "hello", "commit": b64u(hashlib.sha256(guest_public + GUEST_NONCE).digest()), "scanned": scanned,
                  "name": "Chrome, Windows", "kind": "browser", "can": ["resume", "folders"]},
        "key": {"op": "key", "pub": b64u(host_public), "nonce": b64u(HOST_NONCE), "name": "Máy của Lan", "kind": "android",
                "can": ["resume", "folders"]},
        "reveal": {"op": "reveal", "pub": b64u(guest_public), "nonce": b64u(GUEST_NONCE)},
        "shared": b64u(shared), "transcript": b64u(transcript), "root": b64u(root),
        "number": f"{int.from_bytes(hkdf(root, transcript, b'number', 4), 'big') % 10000:04d}",
        "keys": {info: b64u(key) for info, key in keys.items()},
        "bodies": bodies, "records": records,
    }


def main():
    room = bytes(range(16, 32))
    vectors = {
        "about": "Made by scripts/v1/share_vectors.py from docs/v1/SHARE.md. The keys are for tests only.",
        "hostKey": private_jwk(HOST), "guestKey": private_jwk(GUEST),
        "hostNonce": b64u(HOST_NONCE), "guestNonce": b64u(GUEST_NONCE), "secret": b64u(SECRET),
        "id": b64u(room), "link": f"https://clip.example.com/share#1,{b64u(room)},{b64u(SECRET)}",
        "handshakes": [handshake(True), handshake(False)],
    }
    text = json.dumps(vectors, ensure_ascii=False, indent=1) + "\n"
    if "--check" in sys.argv:
        if TARGET.read_text(encoding="utf-8") != text:
            sys.exit(f"{TARGET} is not what this script writes")
        print("The vectors are up to date.")
        return
    TARGET.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {TARGET}")


if __name__ == "__main__":
    main()
