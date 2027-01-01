"""One database under an older server, this one, the older one again and this one again.

older_server_check.py <older jar> <this jar>. Only for the workflow: starts servers on port 8090 of this machine, with
made-up people and passwords.
"""
import contextlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time

import requests
import websocket

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "ClipCascade_Desktop" / "src" / "tests"))
import keys_reference as keys  # noqa: E402

URL = "http://localhost:8090"
ADMIN, LAN, BINH, NEW, LATER = (f"mat khau thu {number} ngay nay" for number in range(5))


def need(condition, text):
    if not condition:
        raise SystemExit(f"FAIL: {text}")
    print(f"PASS: {text}", flush=True)


@contextlib.contextmanager
def server(jar, folder):
    log = open(folder / "server.log", "ab")
    settings = dict(os.environ, CC_PORT="8090", CC_ADMIN_INITIAL_PASSWORD=ADMIN)
    running = subprocess.Popen(["java", "-jar", str(jar)], cwd=folder, env=settings, stdout=log, stderr=log)
    try:
        for _ in range(120):
            with contextlib.suppress(requests.RequestException):
                if requests.get(URL + "/health", timeout=2).ok:
                    break
            time.sleep(0.5)
        else:
            print((folder / "server.log").read_text(errors="replace")[-6000:])
            raise SystemExit(f"FAIL: {jar.name} does not start with this database")
        yield
    finally:
        running.terminate()  # As a person stops it, so that H2 closes its file.
        running.wait(60)
        log.close()


class Person:
    def __init__(self, name):
        self.name, self.session = name, requests.Session()

    def sign_in(self, form):
        self.session = requests.Session()
        token = re.search(r'name="_csrf"[^>]*value="([^"]+)"', self.session.get(URL + "/login").text)[1]
        answer = self.session.post(URL + "/login", data={"username": self.name, "password": form, "_csrf": token},
                                   allow_redirects=False)
        return "error" not in answer.headers["Location"]

    def signed_in(self):
        return self.session.get(URL + "/validate-session").text == "OK"

    def send(self, method, path, body):
        token = self.session.get(URL + "/csrf-token").json()["token"]
        return self.session.request(method, URL + path, json=body, headers={"X-CSRF-TOKEN": token}, allow_redirects=False)

    def get(self, path):
        return self.session.get(URL + path).json()

    def connect_for_files(self):
        cookie = "; ".join(f"{one.name}={one.value}" for one in self.session.cookies)
        connection = websocket.create_connection(URL.replace("http", "ws") + "/filesharing", timeout=20, cookie=cookie)
        connection.send(json.dumps({"type": "HELLO", "version": 1, "name": "a", "kind": "android", "features": "held"}))
        while json.loads(connection.recv())["type"] != "WELCOME":
            pass
        time.sleep(1)  # What it can do is noted just after the answer.
        connection.close()


def main():
    older, this = (pathlib.Path(name).resolve() for name in sys.argv[1:])
    admin, lan, binh = Person("admin"), Person("lan"), Person("binh")
    laptop, phone, parcel = Person("binh"), Person("binh"), "A" * 22
    salt, account_key = bytes(range(16)), bytes(range(32))
    stretched = keys.stretch(NEW, salt, keys.ROUNDS)
    with tempfile.TemporaryDirectory() as name:
        folder = pathlib.Path(name)
        with server(older, folder):
            need(admin.sign_in(keys.fast_form(ADMIN)), "the older server makes the database")
            for person, password in ((lan, LAN), (binh, BINH)):
                need(admin.send("POST", "/admin/register-user", {
                    "username": person.name, "password": keys.fast_form(password), "role": "USER", "enabled": True,
                }).ok and person.sign_in(keys.fast_form(password)), f"{person.name} has an account and signs in")

        with server(this, folder):
            need(admin.signed_in() and lan.signed_in() and binh.signed_in(), "after the update everybody is still signed in")
            need(lan.get("/account-protection") == {"v": 1, "keyId": None}, "and nobody's account has changed")
            need(lan.send("POST", "/account-key/move", {
                "currentPassword": keys.fast_form(LAN), "salt": keys.b64u(salt), "rounds": keys.ROUNDS,
                "proof": keys.proof(stretched), "keyId": keys.b64u(keys.key_id(account_key)),
                "wrapped": keys.b64u(keys.wrap(stretched, account_key, os.urandom(12))),
            }).status_code == 204, "lan moves to a key of its own")
            need(not lan.sign_in(keys.fast_form(LAN)) and lan.sign_in(keys.proof(stretched)), "only the new password counts")
            need(laptop.sign_in(keys.fast_form(BINH)) and phone.sign_in(keys.fast_form(BINH)), "binh has two more devices")
            phone.connect_for_files()
            to = next(device["id"] for device in phone.get("/my-devices")["devices"] if device["current"])
            need(laptop.send("POST", "/held", {"id": parcel, "kind": "device", "to": to, "note": "A" * 80, "plainBytes": 100})
                 .status_code == 201, "one of them sends the other a file that the server keeps")

        with server(older, folder):
            need(binh.signed_in() and phone.signed_in() and binh.sign_in(keys.fast_form(BINH)),
                 "back on the older server binh notices nothing")
            need(not lan.sign_in(keys.fast_form(LAN)) and not lan.sign_in(keys.fast_form(NEW)),
                 "an app from before the keys cannot sign lan in")
            settings = requests.get(URL + "/sign-in-parameters", params={"username": "lan"})
            knows_keys = "json" in settings.headers.get("Content-Type", "")  # From 3.13.0 on. Before, it is the sign-in page.
            if knows_keys:
                need(lan.sign_in(keys.proof(stretched)) and lan.get("/account-protection")["v"] == 2, "a newer one can, the key is still there")
            else:
                need(admin.send("PUT", "/admin/update-user-password",
                                {"username": "lan", "newPassword": keys.fast_form(LATER)}).ok
                     and lan.sign_in(keys.fast_form(LATER)), "until the administrator sets a new password")

        with server(this, folder):
            if knows_keys:
                need(lan.signed_in() and lan.get("/account-protection")["v"] == 2, "updated again, lan is still signed in, with the key")
            else:
                need(lan.signed_in() and lan.get("/account-protection")["v"] == 1, "updated again, that account is an older one")
                need(requests.get(URL + "/sign-in-parameters", params={"username": "lan"}).json() == {"v": 1}
                     and lan.sign_in(keys.fast_form(LATER)), "and its password counts")
            need(binh.signed_in(), "binh is still signed in")
            need([one["id"] for one in laptop.get("/held")["mine"]] == [parcel], "and the file is still kept")


main()
