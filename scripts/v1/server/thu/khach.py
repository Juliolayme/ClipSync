"""What a person's apps and browser do with the installed server, and what somebody with bad intentions tries.

Used only by the workflow. Every value here is made up for a server that lives for a few minutes.
"""
import argparse
import hashlib
import html
import json
import os
import re
import socket
import ssl
import sys
import time
from pathlib import Path

import requests
import websocket

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "ClipCascade_Server" / "reverse-proxy"))
import check_connection  # noqa: E402  the repository's own check of the apps' way in

WORK = Path(os.environ["THU_WORK"])
# Every header that this server or another one like it has ever read an address from.
FORGED = ["X-Forwarded-For", "Forwarded", "Proxy-Client-IP", "WL-Proxy-Client-IP", "HTTP_X_FORWARDED_FOR",
          "HTTP_X_FORWARDED", "HTTP_X_CLUSTER_CLIENT_IP", "HTTP_CLIENT_IP", "HTTP_FORWARDED_FOR",
          "HTTP_FORWARDED", "HTTP_VIA", "REMOTE_ADDR", "X-Real-IP"]


def sha3(password):
    return hashlib.sha3_512(password.encode()).hexdigest()


def need(condition, text):
    if not condition:
        raise SystemExit(f"FAIL: {text}")
    print(f"PASS: {text}")


class Client:
    def __init__(self, args):
        self.url = args.url.rstrip("/")
        self.ca = args.ca
        self.session = check_connection.ClientSession(self.url)
        self.session.verify = args.ca
        self.session.trust_env = False

    def get(self, path, **kwargs):
        return self.session.get(self.url + path, timeout=20, **kwargs)

    def post_login(self, username, password, headers=None, url=None):
        page = requests.Session()
        page.verify, page.trust_env = self.ca, False
        url = url or self.url
        token = re.search(r'name="_csrf"[^>]*value="([^"]+)"', page.get(url + "/login", timeout=20).text)
        cookies = page.cookies
        if url.startswith("http://"):  # the cookie is Secure, requests keeps it back on plain http
            headers = dict(headers or {}, Cookie="; ".join(f"{c.name}={c.value}" for c in cookies))
        answer = page.post(url + "/login", timeout=20, headers=headers, allow_redirects=False, data={
            "username": username, "password": sha3(password), "_csrf": html.unescape(token.group(1))})
        return answer.headers.get("Location", "")

    def sign_in(self, username, password):
        check_connection.login(self.session, self.url, username, password)

    def send(self, method, path, body):
        csrf = self.get("/csrf-token").json()
        return self.session.request(method, self.url + path, json=body, timeout=20,
                                    headers={csrf.get("headerName", "X-CSRF-TOKEN"): csrf["token"]})

    def socket(self, path, origin=None):
        cookie = "; ".join(f"{c.name}={c.value}" for c in self.session.cookies)
        return websocket.create_connection(
            self.url.replace("https://", "wss://") + path, timeout=20, cookie=cookie, origin=origin or self.url,
            redirect_limit=0, http_no_proxy=["*"], sslopt={"cert_reqs": ssl.CERT_REQUIRED, "ca_certs": self.ca})

    def save(self, name):
        (WORK / f"{name}.cookies").write_text(json.dumps(requests.utils.dict_from_cookiejar(self.session.cookies)))

    def load(self, name):
        for key, value in json.loads((WORK / f"{name}.cookies").read_text()).items():
            self.session.cookies.set(key, value, domain=re.sub(r"https?://|:\d+$", "", self.url), secure=True)


def first_look(client, args):
    client.sign_in("admin", args.password)
    cookies = list(client.session.cookies)
    need(cookies and all(c.secure for c in cookies), "the session cookie is only sent over HTTPS")
    need(client.get("/max-size").json()["maxsize"] == 10 << 20, "one copy may be 10 MiB")
    need(client.get("/file-sharing").json()["relayLimitBytes"] == 200 << 20, "a file through the server may be 200 MiB")
    usage = client.get("/admin/relay-usage").json()
    need(usage["limitBytes"] == 1000 << 30, "all files through the server together may be 1000 GiB a month")
    fresh = requests.get(client.url + "/signup", verify=client.ca, timeout=20, allow_redirects=False)
    need(fresh.status_code in (302, 303) and "signup" not in fresh.headers["Location"], "sign-up is off")
    share = requests.get(client.url + "/share-info", verify=client.ca, timeout=20, allow_redirects=False)
    if share.status_code == 200:
        need(share.json().get("enabled") is True, "the Share tab is on")
        need("refuses" not in share.json(), "this address may connect to it")
        crowd(client)
    else:
        print("INFO: this server build has no Share tab yet, so its settings are not tested.")
    slow(client)
    client.save("admin")
    keeps(client, args)


def slow(client):
    """More visitors than the server has threads, who send a letter every half second."""
    host, _, port = client.url.partition("://")[2].partition(":")
    trust = ssl.create_default_context(cafile=client.ca)
    head = (f"POST /login HTTP/1.1\r\nHost: {host}\r\nContent-Type: application/x-www-form-urlencoded\r\n"
            "Content-Length: 1000000\r\n\r\nx").encode()
    many = []
    for _ in range(450):
        many.append(trust.wrap_socket(socket.create_connection((host, int(port or 443)), timeout=20), server_hostname=host))
        many[-1].sendall(head)
    longest = 0
    for _ in range(6):
        for one in many:
            try:
                one.sendall(b"x")
            except OSError:
                pass  # It was cut.
        began = time.monotonic()
        requests.get(client.url + "/login", verify=client.ca, timeout=20).raise_for_status()
        longest = max(longest, time.monotonic() - began)
        time.sleep(0.5)
    for one in many:
        one.close()
    need(longest < 3, f"nobody else waits for them, {longest:.1f} s at most")


def keeps(client, args):
    client.load("admin")
    held = client.get("/file-sharing").json()["held"]
    need(held["accountBytes"] == 1 << 30, "the server can write where it keeps files, up to 1 GiB for an account")
    need(held["links"] is True, "links can be made")
    stranger = requests.get(client.url + "/open/links/" + "a" * 22, verify=client.ca, timeout=20)
    need(stranger.status_code == 404 and stranger.json() == {"reason": "gone"} and not stranger.cookies, "a stranger finds nothing with a made-up one")


def crowd(client):
    """Forty connections of one address, and what the one after them gets to know through the proxy."""
    guest = Client(argparse.Namespace(url=client.url, ca=client.ca))
    many = [guest.socket("/sharing") for _ in range(40)]
    try:
        guest.socket("/sharing").close()
        need(False, "an address has only so many connections")
    except websocket.WebSocketBadStatusException as error:
        need(error.status_code == 429, "an address has only so many connections")
    why = requests.get(client.url + "/share-info", verify=client.ca, timeout=20).json()
    need(why.get("refuses") == "crowded", "the page can find out why")
    for one in many:
        one.close()
    page = requests.get(client.url + "/login", verify=client.ca, timeout=20).text
    script = re.search(r'src="(/assets/js/ui-[0-9a-f]{32}\.js)"', page)
    kept = requests.get(client.url + script.group(1), verify=client.ca, timeout=20).headers["Cache-Control"]
    need("immutable" in kept, "browsers keep the scripts of the pages")


def sockets(client, args):
    client.load("admin")
    check_connection.check_websocket(client.session, client.url, client.ca, direct=True, hold_seconds=args.hold)
    one, two = client.socket("/filesharing"), client.socket("/filesharing")
    for device, name in ((one, "May 1"), (two, "May 2")):
        device.send(json.dumps({"type": "HELLO", "version": 1, "name": name, "kind": "windows"}))
    def until(device, kind):
        while True:
            message = json.loads(device.recv())
            if message["type"] == kind:
                return message
    until(one, "WELCOME")
    target = until(two, "WELCOME")["id"]
    one.send(json.dumps({"type": "MESSAGE", "to": target, "body": {"hello": "đến nơi"}}))
    need(until(two, "MESSAGE")["body"] == {"hello": "đến nơi"}, "two devices reach each other on /filesharing")
    one.close(), two.close()
    try:
        client.socket("/filesharing", origin="https://ke-xau.example").close()
        need(False, "a web page from elsewhere is kept out of the sockets")
    except websocket.WebSocketBadStatusException as error:
        need(error.status_code == 403, "a web page from elsewhere is kept out of the sockets")


def add_user(client, args):
    client.load("admin")
    answer = client.send("POST", "/admin/register-user",
                         {"username": args.user, "password": sha3(args.password), "role": "USER", "enabled": True})
    need(answer.ok, f"the administrator adds {args.user}")


def rows(client, user):
    page = client.get("/admin/bfa-snapshot/page", params={"search": user, "size": 100}).json()
    return [row for row in page.get("content", page.get("items", page.get("rows", []))) if row["username"] == user]


def forge(client, args):
    client.load("admin")
    client.send("PUT", "/admin/unlock-user", {"username": args.user})
    location = ""
    for attempt in range(1, 32):
        # A different made-up address in every header and every attempt.
        fake = {name: f"203.0.113.{attempt}" for name in FORGED}
        fake["Forwarded"] = f"for=203.0.113.{attempt}"
        location = client.post_login(args.user, "sai mat khau", fake)
    found = rows(client, args.user)
    sources = sorted({row["sourceIp"] for row in found})
    print("addresses the server counted:", sources)
    need(len(sources) == 1 and not sources[0].startswith("203.0.113."), "made-up addresses are not believed")
    if args.expect:
        need(sources == [args.expect], "the server sees the caller's own address")
    need("locked=" in location, "31 wrong passwords lock sign-in although every attempt claimed another address")


def control(client, args):
    """This machine may reach port 8080 itself, as if it were the proxy. If what it says about a visitor stops
    counting there, the forge check proves nothing. The other headers and earlier entries never count."""
    client.load("admin")
    fake = {name: "203.0.113.201" for name in FORGED if name != "Forwarded"}
    fake["X-Forwarded-For"] = "203.0.113.202, 203.0.113.200"
    client.post_login(args.user, "sai mat khau", fake, url=args.inner)
    found = {row["sourceIp"] for row in rows(client, args.user)}
    print("addresses the server counted:", sorted(found))
    need("203.0.113.200" in found, "control: straight to port 8080 the server does believe what a proxy adds")
    need(not found & {"203.0.113.201", "203.0.113.202"}, "but nothing else")


def alive(client, args):
    client.load("admin")
    answer = client.get("/validate-session")
    need(answer.text == "OK", "the earlier sign-in still counts")


def gone(client, args):
    client.load("admin")
    answer = client.get("/validate-session")
    need(answer.text != "OK", "the earlier sign-in counts no more")


def again(client, args):
    client.sign_in("admin", args.password)
    client.save("admin")
    alive(client, args)


def can(client, args):
    location = client.post_login(args.user, args.password)
    ok = bool(location) and "error" not in location
    need(ok != args.refused, f"{args.user} {'cannot' if args.refused else 'can'} sign in")


def version(client, args):
    client.load("admin")
    need(client.get("/server-version").json()["version"] == args.version, f"the server says it is {args.version}")


def max_size(client, args):
    client.load("admin")
    need(client.get("/max-size").json()["maxsize"] == args.mib << 20, f"the changed setting counts: {args.mib} MiB")


parser = argparse.ArgumentParser()
parser.add_argument("what", choices=["first_look", "sockets", "add_user", "forge", "control", "alive", "keeps", "gone", "again", "can", "version", "max_size"])
parser.add_argument("--url", required=True)
parser.add_argument("--ca", required=True)
parser.add_argument("--user")
parser.add_argument("--password")
parser.add_argument("--refused", action="store_true")
parser.add_argument("--expect")
parser.add_argument("--inner")
parser.add_argument("--version")
parser.add_argument("--mib", type=int)
parser.add_argument("--hold", type=float, default=0)
options = parser.parse_args()
globals()[options.what](Client(options), options)
