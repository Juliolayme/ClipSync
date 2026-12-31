"""A phone that signs in with a code from the computer, written from docs/v1/LINK.md without the code of either app."""
import base64
import hashlib
import hmac
import json
import os
import queue
import subprocess
import sys
import threading

import requests
from Crypto.Cipher import AES

from harness import REPO, WORK

sys.path.insert(0, str(REPO / "ClipCascade_Mobile" / "scripts" / "smoke"))
from peer import Peer  # noqa: E402  Puts the desktop app's folder on the path too.

import keys_reference as keys  # noqa: E402
from core.config import Config  # noqa: E402
from core.constants import SEND_DESTINATION  # noqa: E402
from files.network import own_addresses  # noqa: E402,F401  For the check.
from utils import binary_protocol as binary  # noqa: E402
from utils.cipher_manager import CipherManager  # noqa: E402


def b64u(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def unb64u(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def hkdf(secret, info):
    middle = hmac.new(bytes(32), secret, hashlib.sha256).digest()
    return hmac.new(middle, info + b"\x01", hashlib.sha256).digest()


class Phone:
    private = []  # What must not be in any log.

    def __init__(self, code, name="RMX3301"):
        self.server, _, rest = code.partition("/link#")
        version, self.id, secret, *self.hosts = rest.split(",")
        assert version == "1" and len(self.id) == 22 and len(secret) == 43, "not the code of LINK.md"
        self.secret, self.name = unb64u(secret), name
        self.claim_key, self.ticket = b64u(hkdf(self.secret, b"clipcascade link claim v1")), b64u(os.urandom(32))
        self.web = requests.Session()
        self.web.trust_env = False
        Phone.private += [secret, self.claim_key, self.ticket]

    def _tell(self, step, body):
        return self.web.post(
            f"{self.server}/device-links/{self.id}/{step}", json=body, headers={"X-ClipCascade-Link": "1"},
            timeout=10, allow_redirects=False)

    def try_claim(self):
        return self._tell("claim", {
            "claimKey": self.claim_key, "ticket": self.ticket, "name": self.name, "kind": "android"})

    def claim(self):
        answer = self.try_claim()
        assert answer.status_code == 200, f"claim: {answer.status_code}"
        return answer.json()["number"]

    def finish(self):
        """The status. After 200 the phone is signed in and has opened the box."""
        answer = self._tell("finish", {"ticket": self.ticket})
        if answer.status_code == 200:
            box = unb64u(answer.json()["box"])
            cipher = AES.new(hkdf(self.secret, b"clipcascade link box v1"), AES.MODE_GCM, nonce=box[:12])
            cipher.update(b"clipcascade link v1")
            self.account = json.loads(cipher.decrypt_and_verify(box[12:-16], box[-16:]))
            assert self.account["username"] == answer.json()["username"], "two different names"
            Phone.private += [text for text in (self.account["key"], self.cookies()["JSESSIONID"]) if text]
        else:
            assert "Set-Cookie" not in answer.headers, f"a session together with {answer.status_code}"
        return answer.status_code

    def cookies(self):
        return requests.utils.dict_from_cookiejar(self.web.cookies)

    def signed_in(self):
        answer = self.web.get(self.server + "/validate-session", timeout=10, allow_redirects=False)
        return answer.status_code == 200 and answer.text == "OK"

    def clipboard(self):
        return Clipboard(self.server, self.account, self.cookies())


class NewPhone(Phone):
    """One that knows content v 2 as well. After it is let in, `account_key` is the key of the account."""

    def __init__(self, code, name="RMX3301"):
        super().__init__(code, name)
        self.pair = keys.ECC.generate(curve="P-256")

    def try_claim(self):
        return self._tell("claim", {
            "claimKey": self.claim_key, "ticket": self.ticket, "name": self.name, "kind": "android",
            "publicKey": b64u(keys.public_bytes(self.pair))})

    def finish(self):
        answer = self._tell("finish", {"ticket": self.ticket})
        if answer.status_code == 200:
            said = answer.json()
            theirs, own = keys.unb64u(said["publicKey"], 65), keys.public_bytes(self.pair)
            account = json.loads(keys.unseal(
                keys.link_box_key(keys.agree(self.pair, theirs), self.secret), keys.link_box_aad(own, theirs),
                unb64u(said["box"])))
            assert account["v"] == 2 and account["username"] == said["username"], "another account"
            self.account_key = keys.unb64u(account["key"], 32)
            assert b64u(keys.key_id(self.account_key)) == account["keyId"], "a key with another name"
            Phone.private += [account["key"], self.cookies()["JSESSIONID"]]
            self.account = account
        return answer.status_code


class Clipboard(Peer):
    """The clipboard connection of a phone that is signed in already."""

    def __init__(self, server, account, cookies):
        self.config = Config("link-phone.json")
        self.config.data.update(
            server_url=server, username=account["username"], cookie=cookies, cipher_enabled=account["encryption"],
            hashed_password=base64.b64decode(account["key"]), salt=account["salt"], hash_rounds=account["hashRounds"])
        self.cipher = CipherManager(self.config) if account["encryption"] else None
        self.received, self.arrived, self.client = [], threading.Condition(), None
        self.connect()

    def send(self, text):
        if self.cipher is not None:
            super().send(text, legacy="E2E_SERVER_COMMAND" in os.environ)
            return
        self.client.send(destination=SEND_DESTINATION, headers={}, body=json.dumps(
            {"payload": text, "type": "text", "metadata": {}}))

    def _receive(self, frame):
        if self.cipher is not None:
            super()._receive(frame)
            return
        if isinstance(frame.body, bytes):
            body = binary.decode_frame(frame.body)
            content = binary.decode_content(body["payload"], body["type"])
        else:
            body = json.loads(frame.body)
            if "_cc_control" in body:
                return
            content = body["payload"]
        with self.arrived:
            self.received.append((body.get("type", "text"), content))
            self.arrived.notify_all()


class AppPhone:
    """The Android app's own JavaScript for this, under node. See link_phone.mjs."""

    def __init__(self, code, name="Máy của Lan"):
        self.process = subprocess.Popen(
            ["node", str(REPO / "scripts" / "v1" / "e2e" / "link_phone.mjs"),
             json.dumps({"text": code, "name": name, "folder": str(WORK / "link-phone")})],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
            env={**os.environ, "NO_PROXY": "*"})
        self._events = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.process.stdout:
            self._events.put(json.loads(line))
        self._events.put({"event": f"exit code {self.process.wait()}"})

    def next(self, event, seconds=20):
        try:
            found = self._events.get(timeout=seconds)
        except queue.Empty:
            raise AssertionError(f"the app's phone says nothing after {seconds} s; expected {event}") from None
        assert found["event"] == event, f"the app's phone says {found}, not {event}"
        return found

    def cancel(self):
        self.process.stdin.write("cancel\n")
        self.process.stdin.flush()

    def kill(self):
        self.process.kill()
