"""A second device of an account with its own key (docs/v1/KEYS.md), at the real server.

Everything about the key comes from keys_reference.py, which is written from the document alone, so neither the
phone nor the desktop app is checked against itself. The frames and the connection are those of the desktop app.
Run by hand, it moves an account and two of them talk to each other: key_peer.py <server> <admin password> [direct]
"""
import base64
import hashlib
import json
import os
import re
import sys
import threading
import time
import uuid
from urllib.parse import quote

import requests

from peer import DESKTOP, SEND_DESTINATION, SUBSCRIPTION_DESTINATION, WEBSOCKET_ENDPOINT, Client, Config, DirectPeer, Peer, RequestManager, binary
from file_peer import Computer

sys.path.append(str(DESKTOP / "tests"))
import keys_reference as keys  # noqa: E402


class Account:
    """One login at the server, with a password. For an account that has not moved only what add_user and move need."""

    def __init__(self, server):
        self.server, self.session = server, requests.Session()

    def sign_in(self, username, password_text):
        self.username = username
        page = self.session.get(self.server + "/login", timeout=10).text
        token = re.search(r'name="_csrf"[^>]*value="([^"]+)"', page).group(1)
        answer = self.session.post(self.server + "/login", timeout=30, allow_redirects=False,
                                   data={"username": username, "password": password_text, "_csrf": token})
        if answer.status_code != 302 or "error" in answer.headers["Location"]:
            raise RuntimeError(f"the second device could not sign in: {answer.status_code}")

    def ask(self, method, path, body, expected):
        token = self.session.get(self.server + "/csrf-token", timeout=10).json()["token"]
        answer = self.session.request(method, self.server + path, json=body, timeout=30, allow_redirects=False,
                                      headers={"X-CSRF-TOKEN": token})
        if answer.status_code != expected:
            raise RuntimeError(f"{method} {path.split('/')[1]}: {answer.status_code}, expected {expected}")
        return answer.json() if answer.content and "json" in answer.headers.get("Content-Type", "") else None

    def add_user(self, username, password):
        self.ask("POST", "/admin/register-user",
                 {"username": username, "password": keys.fast_form(password), "role": "USER", "enabled": True}, 200)

    def protection(self):
        return self.session.get(self.server + "/account-protection", timeout=10).json()

    def parameters(self, username):
        return self.session.get(self.server + "/sign-in-parameters", params={"username": username}, timeout=10).json()


class KeyPeer(Peer):
    def __init__(self, server, username, password):
        self.account = Account(server)
        self.config = Config("smoke-peer.json")
        self.config.data.update(server_url=server, username=username)
        self.received, self.dropped = [], []
        self.arrived = threading.Condition()
        self.client = None
        self.sign_in(username, password)

    def sign_in(self, username, password):
        self.account = Account(self.account.server)
        settings = self.account.parameters(username)
        if settings["v"] != 2:
            raise RuntimeError(f"the account has not moved: {settings}")
        self.password = password
        self.stretched = keys.stretch(password, keys.unb64u(settings["salt"], 16), settings["rounds"])
        self.proof = keys.proof(self.stretched)
        self.account.sign_in(username, self.proof)
        self.config.data["cookie"] = {"JSESSIONID": self.account.session.cookies["JSESSIONID"]}
        box = self.account.ask("POST", "/account-key/open", {"proof": self.proof}, 200)
        if box["keyId"] is None:
            self.make_key(None)
        else:
            self.key = keys.unwrap(self.stretched, keys.unb64u(box["keyId"], 8), keys.unb64u(box["wrapped"], 60))

    def make_key(self, replaces):
        self.key = os.urandom(32)
        self.account.ask("POST", "/account-key", {
            "proof": self.proof, "replaces": replaces, "keyId": keys.b64u(keys.key_id(self.key)),
            "wrapped": keys.b64u(keys.wrap(self.stretched, self.key, os.urandom(12)))}, 204)

    def change_password(self, password):
        """Ends all logins, also this one. Nobody has a key then."""
        salt = os.urandom(16)
        self.account.ask("PUT", "/update-password", {
            "currentPassword": self.proof, "salt": keys.b64u(salt), "rounds": keys.ROUNDS,
            "newPassword": keys.proof(keys.stretch(password, salt, keys.ROUNDS))}, 200)

    # Clipboard ---------------------------------------------------------------------

    def connect(self):
        self.name, self.number, self.last = os.urandom(16), 0, {}
        self.taking = threading.Lock()
        client = self.client = Client(
            self.config.data["server_url"].replace("http", "ws", 1) + WEBSOCKET_ENDPOINT,
            headers={"Cookie": RequestManager.format_cookie(self.config.data["cookie"])})
        client.connect(
            headers={"x-clipcascade-recipient-updates": "1", "x-clipcascade-binary": "ccb1", "x-clipcascade-no-self-echo": "true",
                     "x-clipcascade-receive-limit": "unlimited", "x-clipcascade-session": keys.b64u(self.name)},
            timeout=10000,
            connectCallback=lambda _: client.subscribe(destination=SUBSCRIPTION_DESTINATION, callback=self._receive))

    def _receive(self, frame):
        if not isinstance(frame.body, bytes):
            if "_cc_control" not in json.loads(frame.body):
                self._drop("readable")
            return
        header, packet = binary.unpack(frame.body)
        if header.get("sealed") != 2:
            self._drop("readable")
            return
        with self.taking:
            opened = keys.open_packet(self.key, bytes(packet), header["type"], self.name, self.last)
            if opened[0] == "dropped":
                self._drop(opened[1])
                return
            content, sender, number = opened
            self.last[sender] = number
        with self.arrived:
            self.received.append((header["type"], binary.decode_content(content, header["type"])))
            self.arrived.notify_all()

    def _drop(self, why):
        print("the second device dropped a packet:", why)
        self.dropped.append(why)

    def receivers(self):
        """The other devices that have said a name for their connection: {name: id}"""
        found = self.session_get("/clipbinary/recipients").json()["recipients"]
        return {keys.unb64u(entry["session"], 16): entry["id"] for entry in found
                if "session" in entry and entry["session"] != keys.b64u(self.name)}

    def wait_receivers(self, timeout=30):
        end = time.time() + timeout
        while not (found := self.receivers()):
            if time.time() > end:
                raise RuntimeError("no other device has a name")
            time.sleep(0.5)
        return found

    def send(self, content, kind="text", with_key=None):
        found = self.wait_receivers()
        size = sum(map(len, content.values())) if kind == "files" else len(content.encode() if isinstance(content, str) else content)
        with self.taking:
            self.number += 1
            packet = keys.seal_packet(with_key or self.key, kind, self.name, self.number, list(found), os.urandom(12),
                                      binary.encode_content(content, kind))
            self.last_packet = (kind, size, packet, list(found.values()))
            self.send_again()

    def send_again(self):
        """The very same packet, as somebody who has recorded it would."""
        kind, size, packet, receivers = self.last_packet
        self.client.send(
            destination="/app/clipbinary",
            headers={"content-type": binary.CONTENT_TYPE, "x-clipcascade-recipients": ",".join(receivers)},
            body=binary.pack({"type": kind, "metadata": {"contentSizeBytes": size}, "encrypted": True, "sealed": 2}, packet))

    def send_readable(self, content):
        self.client.send(destination=SEND_DESTINATION, headers={}, body=json.dumps(
            {"payload": content, "type": "text", "metadata": {"contentSizeBytes": len(content.encode())}}))

    # A code for a phone, content v 2 of LINK.md ----------------------------------------

    def new_code(self, address):
        secret = os.urandom(32)
        self.link_secret = secret
        claim = keys.hkdf(secret, "clipcascade link claim v1")
        if self.account.session.get(self.account.server + "/device-links", timeout=10).json().get("contents") != [1, 2]:
            raise RuntimeError("the server knows nothing of content v 2")
        self.link = self.account.ask("POST", "/device-links", {"v": 2, "verifier": keys.b64u(hashlib.sha256(claim).digest())}, 201)["id"]
        self.code = f"{address}/link#1,{self.link},{keys.b64u(secret)}"
        return f"clipcascade://link?u={quote(address, safe='')}#1,{self.link},{keys.b64u(secret)}"

    def link_state(self, wanted, timeout=60):
        end = time.time() + timeout
        while (view := self.account.session.get(f"{self.account.server}/device-links/{self.link}", timeout=10).json())["state"] != wanted:
            if time.time() > end:
                raise RuntimeError(f"the code is {view['state']}, not {wanted}")
            time.sleep(0.5)
        return view

    def approve(self, view, key=None):
        own = keys.ECC.generate(curve="P-256")
        public, theirs = keys.public_bytes(own), keys.unb64u(view["publicKey"], 65)
        account_key = key or self.key
        plain = keys.compact({"v": 2, "username": self.account.username, "key": keys.b64u(account_key),
                              "keyId": keys.b64u(keys.key_id(self.key))})
        box = keys.seal(keys.link_box_key(keys.agree(own, theirs), self.link_secret), os.urandom(12), keys.link_box_aad(theirs, public), plain)
        self.account.ask("POST", f"/device-links/{self.link}/approve",
                         {"number": view["number"], "publicKey": keys.b64u(public), "box": keys.b64u(box)}, 204)

    def secrets(self):
        """What must be nowhere on the phone and in no log, in the forms in which it could be there."""
        forms = [self.proof, self.password]
        for value in (self.key, self.stretched):
            forms += [keys.b64u(value), base64.b64encode(value).decode().rstrip("="), value.hex()]
        return forms


class KeyDirectPeer(KeyPeer):
    """The same in direct mode: the connections of the desktop app, with other content on them."""

    devices = {}  # by their settings, because the desktop app's functions know only those

    def connect(self):
        self.name, self.number, self.last, self.taking = os.urandom(16), 0, {}, threading.Lock()
        self.parts, self.names = {}, {}
        self.change_the_desktop_app()
        self.devices[id(self.config)] = self
        DirectPeer.connect(self)

    @classmethod
    def change_the_desktop_app(cls):
        """It says a name, and what arrives comes here."""
        from core import constants
        constants.LINUX_USE_CLI_UI, constants.XMODE = True, False  # there is no window system here
        from p2p import p2p_manager

        if cls.devices:
            return
        plain = p2p_manager.capability_message
        p2p_manager.capability_message = lambda config, session=None: json.dumps(
            {**json.loads(plain(config, session)), "session": keys.b64u(cls.devices[id(config)].name)})
        p2p_manager.P2PManager._receive = lambda manager, frame, peer_id=None: cls.devices[id(manager.config)].take(frame, peer_id)

    def take(self, frame, peer_id):
        if not isinstance(frame, bytes):
            message = json.loads(frame)
            if message.get("_cc_keepalive"):
                self.names[peer_id] = keys.unb64u(message["session"], 16)
            else:
                self._drop("readable")
            return
        header, part = binary.unpack(frame)
        about = header["metadata"]
        pieces = self.parts.setdefault(about["id"], {})
        pieces[about["index"]] = part
        if len(pieces) == about["totalFragments"]:
            whole = b"".join(pieces[number] for number in range(len(pieces)))
            self._receive(type("Frame", (), {"body": binary.pack(header, whole)}))

    disconnect, linked = DirectPeer.disconnect, DirectPeer.linked

    def send(self, content, kind="text"):
        end = time.time() + 20
        while not (channels := {peer: channel for peer, channel in self.client.data_channels.copy().items()
                                if channel.readyState == "open" and peer in self.names}):
            if time.time() > end:
                raise RuntimeError("no direct connection with a name")
            time.sleep(0.2)
        with self.taking:
            self.number += 1
            packet = keys.seal_packet(self.key, kind, self.name, self.number, [self.names[peer] for peer in channels],
                                      os.urandom(12), binary.encode_content(content, kind))
            size = len(content.encode() if isinstance(content, str) else content)
            pieces = [packet[start:start + 15360] for start in range(0, len(packet), 15360)]
            about = {"id": str(uuid.uuid4()), "contentSizeBytes": size, "combinedRawPayloadSizeInBytes": len(packet),
                     "totalFragments": len(pieces), "isFragmented": len(pieces) > 1}

            async def hand_over():
                for number, piece in enumerate(pieces):
                    for channel in channels.values():
                        channel.send(binary.pack({"type": kind, "metadata": {**about, "index": number}, "encrypted": True, "sealed": 2}, piece))

            self.client.schedule_task(hand_over()).result(20)


class KeyComputer(Computer):
    """The stand-in for sending files of file_peer.py, with sealed messages. The files themselves are as they were."""

    def __init__(self, port, server, key):
        super().__init__(port, server, bytes(32))
        self.account_key, self.name, self.number, self.last, self.phone_session = key, os.urandom(16), 0, {}, None

    def _message(self, connection, message):
        if message["type"] == "HELLO":
            self.phone_session, self.last = keys.unb64u(message["session"], 16), {}
        if message["type"] != "MESSAGE":
            super()._message(connection, message)
            return
        assert message["to"] == self.id and list(message["body"]) == ["sealed2"], list(message["body"])
        packet = base64.urlsafe_b64decode(message["body"]["sealed2"] + "==")
        content, sender, number = keys.open_packet(self.account_key, packet, "signal", self.name, self.last)
        assert sender == self.phone_session
        self.last[sender] = number
        self.messages.put(json.loads(content))

    def announce(self):
        devices = [{"id": self.id, "name": "Máy tính thử", "kind": "windows", "features": self.features, "session": keys.b64u(self.name)},
                   {"id": self.phone_id, "name": self.phone_name, "kind": self.phone_kind, "features": self.phone_features,
                    "session": keys.b64u(self.phone_session)}]
        self._frame(self.phone, 1, json.dumps({"type": "DEVICES", "devices": devices}).encode())

    def tell(self, **body):
        self.number += 1
        packet = keys.seal_packet(self.account_key, "signal", self.name, self.number, [self.phone_session], os.urandom(12), keys.compact(body))
        self._frame(self.phone, 1, json.dumps({"type": "MESSAGE", "from": self.id, "body": {"sealed2": keys.b64u(packet)}}).encode())


def move(account, old, new):
    """What the phone does in the walk, for the check without a phone."""
    salt, key = os.urandom(16), os.urandom(32)
    stretched = keys.stretch(new, salt, keys.ROUNDS)
    account.ask("POST", "/account-key/move", {
        "currentPassword": keys.fast_form(old), "salt": keys.b64u(salt), "rounds": keys.ROUNDS, "proof": keys.proof(stretched),
        "keyId": keys.b64u(keys.key_id(key)), "wrapped": keys.b64u(keys.wrap(stretched, key, os.urandom(12)))}, 204)


if __name__ == "__main__":
    server, admin_password = sys.argv[1:3]
    admin = Account(server)
    admin.sign_in("admin", keys.fast_form(admin_password))
    admin.add_user("try-out", "an older password")
    person = Account(server)
    person.sign_in("try-out", keys.fast_form("an older password"))
    assert person.protection() == {"v": 1, "keyId": None}
    move(person, "an older password", "Một mật khẩu dài")
    direct = sys.argv[3:] == ["direct"]
    first, second = ((KeyDirectPeer if direct else KeyPeer)(server, "try-out", "Một mật khẩu dài") for _ in range(2))
    assert first.key == second.key
    for device in (first, second):
        device.connect()
    first.send("Xin chào")
    assert second.wait_for("Xin chào")
    if direct:
        second.send("Đường Nguyễn Huệ " * 5000)
        assert first.wait_for("Đường Nguyễn Huệ " * 5000) and not first.dropped + second.dropped
        first.disconnect(), second.disconnect()
        print("second device with a key of its own in direct mode: ok")
        os._exit(0)
    second.send({"a.txt": b"a"}, "files")
    second.send("Đường Nguyễn Huệ")
    assert first.wait_for("Đường Nguyễn Huệ")
    first.send_readable("readable")
    first.send_again()
    first.send("the last one")
    assert second.wait_for("the last one") and second.dropped == ["old"], second.dropped
    first.disconnect(), second.disconnect()
    first.new_code("http://10.0.2.2:8080")
    first.link_state("waiting")
    first.change_password("Another long password")
    second.sign_in("try-out", "Another long password")
    first.sign_in("try-out", "Another long password")
    assert first.key == second.key
    print("second device with a key of its own: ok")
