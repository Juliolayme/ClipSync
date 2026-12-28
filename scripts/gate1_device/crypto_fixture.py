#!/usr/bin/env python3
"""Desktop side of the Desktop <-> Android encryption check (P-1).

make <fixture.json>                  encrypt with the real desktop CipherManager
verify <fixture.json> <android.json> decrypt what the Android app produced

All values are fixed dummy test data, not real credentials.
"""
import base64
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "ClipCascade_Desktop", "src"))

from Crypto.Cipher import AES  # noqa: E402
from core.config import Config  # noqa: E402
from utils.cipher_manager import CipherManager  # noqa: E402

USERNAME, PASSWORD, SALT = "gate1-user", "Mật khẩu thử 🔐", "gate1-salt"
TEXT = "Tiếng Việt có dấu, emoji 🔐 và\nxuống dòng"
FILES = {"ok.txt": base64.b64encode(b"gate1").decode(), "Báo cáo tháng 12.txt": base64.b64encode("nội dung".encode()).decode()}
# Longer than several 32 KiB bridge chunks and not chunk-aligned.
BINARY = bytes((i * 31 + i // 251) % 256 for i in range(200_003))


def b64(value):
    return base64.b64encode(value).decode("ascii")


def manager():
    config = Config()
    config.data.update(username=USERNAME, salt=SALT)
    cipher = CipherManager(config)
    config.data["hashed_password"] = cipher.hash_password(PASSWORD)
    return cipher, config


def plaintexts():
    return {"text": TEXT.encode(), "files": json.dumps(FILES).encode(), "binary": BINARY}


def legacy_encrypt(key, data):
    """What desktop builds before Gate 1 sent: PyCryptodome's default 16-byte nonce."""
    cipher = AES.new(key, AES.MODE_GCM)
    ciphertext, tag = cipher.encrypt_and_digest(data)
    assert len(cipher.nonce) == 16
    return {"nonce": cipher.nonce, "ciphertext": ciphertext, "tag": tag}


def make(path):
    cipher, config = manager()
    key = config.data["hashed_password"]
    cases = []
    for name, data in plaintexts().items():
        sealed = cipher.encrypt_bytes(data)
        if len(sealed["nonce"]) != 12:
            raise SystemExit(f"desktop nonce is {len(sealed['nonce'])} bytes, expected 12")
        cases.append({"name": name, "plaintext": b64(data), **{k: b64(v) for k, v in sealed.items()}})
    legacy = legacy_encrypt(key, TEXT.encode())
    with open(path, "w", encoding="utf-8") as output:
        json.dump({
            "key": b64(key),
            "password": PASSWORD,
            "kdf_salt": USERNAME + PASSWORD + SALT,
            "hash_rounds": config.data["hash_rounds"],
            "cases": cases,
            "legacy16": {"plaintext": b64(TEXT.encode()), **{k: b64(v) for k, v in legacy.items()}},
        }, output)
    print(f"wrote {len(cases)} desktop cases + 1 legacy 16-byte-nonce case")


def verify(fixture_path, android_path):
    cipher, config = manager()
    with open(fixture_path, encoding="utf-8") as source:
        assert json.load(source)["key"] == b64(config.data["hashed_password"]), "fixture key mismatch"
    with open(android_path, encoding="utf-8") as source:
        result = json.load(source)
    expected, seen = plaintexts(), set()
    for item in result["encrypted"]:
        nonce, ciphertext, tag = (base64.b64decode(item[k]) for k in ("nonce", "ciphertext", "tag"))
        if cipher.decrypt_bytes(nonce, ciphertext, tag) != expected[item["name"]]:
            raise SystemExit(f"{item['path']}/{item['name']}: plaintext differs")
        try:
            cipher.decrypt_bytes(nonce, ciphertext, bytes([tag[0] ^ 1]) + tag[1:])
        except ValueError:
            pass
        else:
            raise SystemExit(f"{item['path']}/{item['name']}: tampered tag accepted")
        seen.add((item["path"], item["name"]))
        print(f"OK Android -> Desktop {item['path']}/{item['name']} nonce={len(nonce)}B")
    wanted = {("library", "text"), ("library", "files"), ("native", "binary")}
    if seen != wanted:
        raise SystemExit(f"missing or unexpected cases: {seen ^ wanted}")
    print(f"Android API {result['sdk']}: legacy 16-byte nonce via library = {result['legacy16_library']}")
    print(f"Android API {result['sdk']}: legacy 16-byte nonce via native  = {result['legacy16_native']}")
    print(f"Android API {result['sdk']}: provider for 12-byte nonce = {result['provider12']}, 16-byte = {result['provider16']}")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "make":
        make(sys.argv[2])
    elif len(sys.argv) == 4 and sys.argv[1] == "verify":
        verify(sys.argv[2], sys.argv[3])
    else:
        raise SystemExit(__doc__)
