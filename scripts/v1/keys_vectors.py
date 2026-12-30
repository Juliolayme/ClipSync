"""Writes docs/v1/keys_vectors.json, the numbers every app, the page and the server must agree on.

It follows docs/v1/KEYS.md on its own, so that a mistake in an app shows. Needs pycryptodome:

    python scripts/v1/keys_vectors.py            # writes the file
    python scripts/v1/keys_vectors.py --check    # fails when the file says something else
"""

import base64
import hashlib
import hmac
import json
import pathlib
import struct
import sys
import unicodedata

from Crypto.Cipher import AES

TARGET = pathlib.Path(__file__).resolve().parents[2] / "docs" / "v1" / "keys_vectors.json"

KINDS = {"text": 1, "image": 2, "files": 3, "signal": 16}


def b64u(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def hkdf(material, info):
    """RFC 5869 with SHA-256, no salt, 32 bytes."""
    secret = hmac.new(bytes(32), material, hashlib.sha256).digest()
    return hmac.new(secret, info + b"\x01", hashlib.sha256).digest()


def stretch(password, salt, rounds):
    return hashlib.pbkdf2_hmac("sha256", unicodedata.normalize("NFC", password).encode(), salt, rounds, 32)


def proof(stretched):
    return "v2." + b64u(hkdf(stretched, b"clipcascade v2 sign-in"))


def key_id(account_key):
    return hkdf(account_key, b"clipcascade v2 key id")[:8]


def aes(key, nonce, aad, plain):
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    cipher.update(aad)
    return nonce + b"".join(cipher.encrypt_and_digest(plain))


def wrap(stretched, account_key, nonce):
    return aes(hkdf(stretched, b"clipcascade v2 open"), nonce,
               b"clipcascade account key v2" + key_id(account_key), account_key)


def header(kid, kind, sender, number, recipients):
    return (bytes([2, KINDS[kind]]) + kid + sender + struct.pack(">QH", number, len(recipients))
            + b"".join(recipients))


def seal(account_key, kind, sender, number, recipients, nonce, plain, kid=None):
    front = header(kid or key_id(account_key), kind, sender, number, recipients)
    return front + aes(hkdf(account_key, b"clipcascade v2 sealed"), nonce, b"clipcascade sealed v2" + front, plain)


def content(kind, files, data):
    head = json.dumps({"type": kind, "files": files}, separators=(",", ":"), ensure_ascii=False).encode()
    return b"CCB1" + struct.pack(">I", len(head)) + head + data


def changed(data, place):
    return data[:place] + bytes([data[place] ^ 1]) + data[place + 1:]


def build():
    def run(start, length):
        return bytes((start + step) % 256 for step in range(length))

    account_key, other_key = run(100, 32), run(150, 32)
    phone, computer, tablet = run(1, 16), run(33, 16), run(65, 16)
    earlier = run(200, 16)  # What the computer was called before it connected anew.
    kid = key_id(account_key)

    passwords = []
    for name, password, rounds in (
        ("plain letters", "correct horse battery staple", 600_000),
        ("Vietnamese, letters and marks in one", unicodedata.normalize("NFC", "mật khẩu Của Lan"), 1_000_000),
        ("the same, letters and marks apart", unicodedata.normalize("NFD", "mật khẩu Của Lan"), 1_000_000),
        ("longer than one block of SHA-256, spaces at the ends stay", " " + "dài quá 64 byte " * 6, 600_000),
        ("a picture outside the first plane", "khóa \U0001F511", 600_000),
    ):
        stretched = stretch(password, run(0, 16), rounds)
        passwords.append({
            "name": name, "password": password, "salt": b64u(run(0, 16)), "rounds": rounds,
            "stretched": b64u(stretched), "proof": proof(stretched),
            "nonce": b64u(run(7, 12)), "wrapped": b64u(wrap(stretched, account_key, run(7, 12))),
        })

    text = content("text", None, "Xin chào\n\ttừ điện thoại".encode())
    files = content("files", [["a b.txt", 3], ["ảnh.png", 2]], b"abc\x00\x01")
    offer = b'{"op":"cancel","transfer":"6f9619ff-8b86-4d11-b42d-00c04fc964ff","reason":"user"}'

    def good(name, kind, number, recipients, plain, nonce):
        return {"name": name, "kind": kind, "number": number, "sender": b64u(phone),
                "recipients": [b64u(one) for one in recipients], "nonce": b64u(nonce), "plain": b64u(plain),
                "sealed": b64u(seal(account_key, kind, phone, number, recipients, nonce, plain))}

    first = seal(account_key, "text", phone, 6, [tablet, computer], run(50, 12), text)

    def bad(name, why, sealed, kind="text", last=5):
        return {"name": name, "why": why, "as": kind, "last": last, "sealed": b64u(sealed)}

    return {
        "about": "Made by scripts/v1/keys_vectors.py from docs/v1/KEYS.md. Test values, nobody's keys.",
        "passwords": passwords,
        "refusedSettings": [
            {"salt": b64u(run(0, 16)), "rounds": 599_999}, {"salt": b64u(run(0, 16)), "rounds": 5_000_001},
            {"salt": b64u(run(0, 15)), "rounds": 1_000_000}, {"salt": b64u(run(0, 16)), "rounds": "1000000"},
        ],
        "accountKey": b64u(account_key), "keyId": b64u(kid),
        "sealedKey": b64u(hkdf(account_key, b"clipcascade v2 sealed")),
        "good": [
            good("a text for two devices", "text", 6, [tablet, computer], text, run(50, 12)),
            good("files, the largest number JavaScript counts exactly", "files", 2 ** 53 - 1, [computer], files, run(80, 12)),
            good("a message about files", "signal", 1, [computer], offer, run(90, 12)),
        ],
        # Received by "computer", which has already accepted number `last` from this sender.
        "receiver": b64u(computer),
        "bad": [
            bad("the same packet again", "old", first, last=6),
            bad("an older packet after a newer one", "old", first, last=9),
            bad("from before this device connected anew", "notForUs",
                seal(account_key, "text", phone, 6, [tablet, earlier], run(50, 12), text)),
            bad("the device's own packet", "own",
                seal(account_key, "text", computer, 6, [computer], run(50, 12), text)),
            bad("a text shown as an image", "kind", first, kind="image"),
            bad("the kind changed on the way", "changed", first[:1] + b"\x02" + first[2:], kind="image"),
            bad("another key", "otherKey", seal(other_key, "text", phone, 6, [computer], run(50, 12), text)),
            bad("another key that claims to be ours", "changed",
                seal(other_key, "text", phone, 6, [computer], run(50, 12), text, kid=kid)),
            bad("the number raised on the way", "changed", changed(first, 33)),
            bad("a recipient changed on the way", "changed", changed(first, 40)),
            bad("the content changed on the way", "changed", changed(first, len(first) - 20)),
            bad("the end is missing", "changed", first[:-1]),
            bad("shorter than its own list", "form", first[:60]),
            bad("for nobody", "form", seal(account_key, "text", phone, 6, [], run(50, 12), text)),
            bad("a later version", "form", bytes([3]) + first[1:]),
        ],
    }


def main():
    text = json.dumps(build(), ensure_ascii=False, indent=2) + "\n"
    if "--check" in sys.argv[1:]:
        if TARGET.read_text(encoding="utf-8") != text:
            sys.exit(f"{TARGET} is not what this script makes")
        print("The file is up to date.")
    else:
        TARGET.write_text(text, encoding="utf-8")
        print(f"Wrote {TARGET}")


if __name__ == "__main__":
    main()
