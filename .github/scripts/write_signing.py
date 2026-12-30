"""
Put the owner's Android key where Gradle reads it, only on the build machine.

Writes ClipCascade_Mobile/src/android/gradle.properties from the tracked
template and the key store next to app/build.gradle. Both are ignored by git.
Never prints a value.

Env, all required:
    ANDROID_KEYSTORE_BASE64      - the key store file as Base64
    MYAPP_UPLOAD_STORE_FILE      - its file name
    MYAPP_UPLOAD_KEY_ALIAS
    MYAPP_UPLOAD_STORE_PASSWORD
    MYAPP_UPLOAD_KEY_PASSWORD
"""

from __future__ import annotations

import base64
import os
import re
import sys
from pathlib import Path

ANDROID = Path(__file__).resolve().parents[2] / "ClipCascade_Mobile" / "src" / "android"
PROPERTIES = ("MYAPP_UPLOAD_STORE_FILE", "MYAPP_UPLOAD_KEY_ALIAS", "MYAPP_UPLOAD_STORE_PASSWORD", "MYAPP_UPLOAD_KEY_PASSWORD")
GUIDE = "See docs/v1/PHAT_HANH.md."


def escape(value: str) -> str:
    """For a Java .properties file, in which \\ and spaces at the start mean something."""
    text = value.replace("\\", "\\\\")
    if text[:1] in (" ", "\t"):
        text = "\\" + text
    return "".join(c if " " <= c <= "~" else _units(c) for c in text)


def _units(character: str) -> str:
    data = character.encode("utf-16-be")
    return "".join(f"\\u{data[i]:02x}{data[i + 1]:02x}" for i in range(0, len(data), 2))


def decode_key_store(text: str) -> bytes:
    try:
        content = base64.b64decode("".join(text.split()), validate=True)
    except ValueError:
        sys.exit(f"::error::ANDROID_KEYSTORE_BASE64 is not Base64. {GUIDE}")
    # JKS, or PKCS #12, which keytool makes today.
    if not content.startswith((b"\xfe\xed\xfe\xed", b"\x30\x82", b"\x30\x80")):
        sys.exit(f"::error::ANDROID_KEYSTORE_BASE64 does not hold a key store. {GUIDE}")
    return content


def write(android: Path, env: dict[str, str]) -> None:
    missing = [name for name in ("ANDROID_KEYSTORE_BASE64", *PROPERTIES) if not env.get(name, "").strip()]
    if missing:
        sys.exit(f"::error::Missing for signing the Android app: {', '.join(missing)}. {GUIDE}")
    name = env["MYAPP_UPLOAD_STORE_FILE"]
    if not re.fullmatch(r"[\w.-]+", name) or name == "debug.keystore" or name.startswith("."):
        sys.exit(f"::error::ANDROID_KEYSTORE_FILENAME must be a plain file name, and not debug.keystore. {GUIDE}")
    content = decode_key_store(env["ANDROID_KEYSTORE_BASE64"])
    text = (android / "gradle.properties.ci").read_text(encoding="utf-8")
    for key in PROPERTIES:
        line = f"{key}={escape(env[key])}"
        text, count = re.subn(rf"(?m)^{key}=.*$", lambda _: line, text)
        if count != 1:
            sys.exit(f"::error::{key} must be in gradle.properties.ci once")
    for path, data in ((android / "app" / name, content), (android / "gradle.properties", text.encode("ascii", "backslashreplace"))):
        path.write_bytes(data)
        path.chmod(0o600)
    print("The key store and gradle.properties are in place.")


if __name__ == "__main__":
    write(ANDROID, dict(os.environ))
