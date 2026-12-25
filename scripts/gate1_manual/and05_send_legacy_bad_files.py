#!/usr/bin/env python3
"""Manual Gate 1 helper for AND-05 (outside production code).

Sends a legacy JSON 'files' batch containing:
  - "ok.txt"        (valid)
  - "file.txt:ads"  (dangerous NTFS ADS colon)
  - "../x"          (dangerous path traversal)
to the tester's own ClipCascade test server over STOMP (/app/cliptext).

Security note:
  - Contains NO hardcoded passwords, cookies, or tokens.
  - Provide credentials via interactive prompt or environment variables
    (CC_TEST_USERNAME / CC_TEST_PASSWORD, or CC_TEST_JSESSIONID).
  - Run ONLY against your own local/staging test server.
"""
import argparse
import base64
import getpass
import hashlib
import http.cookiejar
import json
import os
import re
import sys
import urllib.parse
import urllib.request


LEGACY_TEST_BATCH = {
    "ok.txt": base64.b64encode(b"gate1-and05-ok").decode("ascii"),
    "file.txt:ads": base64.b64encode(b"gate1-and05-ads").decode("ascii"),
    "../x": base64.b64encode(b"gate1-and05-traversal").decode("ascii"),
}


def login_and_get_cookie(base_url: str, username: str, password: str) -> str:
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    with opener.open(f"{base_url}/login", timeout=10) as resp:
        html = resp.read().decode("utf-8", errors="replace")
    match = re.search(r'name="_csrf"[^>]*value="([^"]+)"', html)
    if not match:
        raise RuntimeError("Could not find _csrf token on /login page")
    csrf_token = match.group(1)

    prehashed = hashlib.sha3_512(password.encode("utf-8")).hexdigest().lower()
    form = urllib.parse.urlencode(
        {"username": username, "password": prehashed, "_csrf": csrf_token}
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/login",
        data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with opener.open(req, timeout=10) as resp:
        if "error" in resp.geturl():
            raise RuntimeError("Authentication failed on test server")

    cookies = [f"{c.name}={c.value}" for c in jar]
    if not any(c.startswith("JSESSIONID=") for c in cookies):
        raise RuntimeError("No JSESSIONID cookie returned after login")
    return "; ".join(cookies)


def stomp_frame(command: str, headers: dict, body: str = "") -> str:
    lines = [command]
    for k, v in headers.items():
        lines.append(f"{k}:{v}")
    lines.append("")
    lines.append(body)
    return "\n".join(lines) + "\x00"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Send AND-05 legacy bad-files batch to your own ClipCascade test server."
    )
    parser.add_argument(
        "--server-url",
        required=True,
        help="Base URL of your own test server (e.g. http://localhost:8080).",
    )
    parser.add_argument(
        "--username",
        default=os.environ.get("CC_TEST_USERNAME", ""),
        help="Test account username (or set CC_TEST_USERNAME).",
    )
    args = parser.parse_args()

    try:
        import websocket
    except ImportError:
        print(
            "Missing optional dependency 'websocket-client'. Install in a test venv with: "
            "pip install websocket-client",
            file=sys.stderr,
        )
        return 2

    base_url = args.server_url.rstrip("/")
    jsessionid = os.environ.get("CC_TEST_JSESSIONID", "").strip()
    if jsessionid:
        cookie_header = f"JSESSIONID={jsessionid}"
    else:
        username = args.username or input("Test server username: ").strip()
        password = os.environ.get("CC_TEST_PASSWORD") or getpass.getpass("Test server password: ")
        cookie_header = login_and_get_cookie(base_url, username, password)

    ws_url = base_url.replace("https://", "wss://", 1).replace("http://", "ws://", 1) + "/clipsocket"
    legacy_payload = json.dumps(LEGACY_TEST_BATCH)
    body = json.dumps(
        {
            "payload": legacy_payload,
            "type": "files",
            "metadata": {"contentSizeBytes": sum(len(base64.b64decode(v)) for v in LEGACY_TEST_BATCH.values())},
        }
    )

    ws = websocket.create_connection(ws_url, header=[f"Cookie: {cookie_header}"], timeout=10)
    try:
        ws.send(stomp_frame("CONNECT", {"accept-version": "1.2", "heart-beat": "0,0"}))
        connected = ws.recv()
        if not str(connected).startswith("CONNECTED"):
            raise RuntimeError(f"Unexpected STOMP handshake response: {connected!r}")

        ws.send(
            stomp_frame(
                "SEND",
                {
                    "destination": "/app/cliptext",
                    "content-type": "application/json",
                    "content-length": str(len(body.encode("utf-8"))),
                },
                body,
            )
        )
        ws.send(stomp_frame("DISCONNECT", {}))
    finally:
        ws.close()

    print("Sent AND-05 legacy files batch: ok.txt, file.txt:ads, ../x")
    print("Verify on Android 12+:")
    print("  1. Only 'ok.txt' is available/saved.")
    print("  2. Notification 'ClipCascade: Files skipped' reports 2 skipped files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
