"""A second device for the emulator check, built from the desktop app's own
protocol modules: real sign-in, real encryption, real STOMP frames, and for
direct mode the real WebRTC code.
Run by hand, two of them talk to each other: peer.py <server> <name> <password> [direct]
"""
import json
import logging
import re
import sys
import threading
import time
from pathlib import Path

import requests

DESKTOP = Path(__file__).resolve().parents[3] / "ClipCascade_Desktop" / "src"
sys.path.insert(0, str(DESKTOP))

from core.config import Config  # noqa: E402
from core.constants import SEND_DESTINATION, SUBSCRIPTION_DESTINATION, WEBSOCKET_ENDPOINT  # noqa: E402
from stomp_ws.client import Client  # noqa: E402
from utils import binary_protocol as binary  # noqa: E402
from utils.cipher_manager import CipherManager  # noqa: E402
from utils.request_manager import RequestManager  # noqa: E402
from utils.transfer_limits import SIZE_FIELD  # noqa: E402


class Peer:
    def __init__(self, server, username, password):
        self.config = Config("smoke-peer.json")
        self.config.data.update(
            server_url=server, username=username,
            password=CipherManager.string_to_sha3_512_lowercase_hex(password),
        )
        self.cipher = CipherManager(self.config)
        self.config.data["hashed_password"] = self.cipher.hash_password(password)
        ok, message, cookie = RequestManager(self.config).login()
        if not ok:
            raise RuntimeError(f"second device could not sign in: {message}")
        self.config.data["cookie"] = cookie
        self.received = []
        self.arrived = threading.Condition()
        self.client = None

    def connect(self):
        client = self.client = Client(
            self.config.data["server_url"].replace("http", "ws", 1) + WEBSOCKET_ENDPOINT,
            headers={"Cookie": RequestManager.format_cookie(self.config.data["cookie"])},
        )
        client.connect(
            headers={"x-clipcascade-recipient-updates": "1", "x-clipcascade-binary": "ccb1",
                     "x-clipcascade-no-self-echo": "true", "x-clipcascade-receive-limit": "unlimited"},
            timeout=10000,
            connectCallback=lambda _: client.subscribe(destination=SUBSCRIPTION_DESTINATION, callback=self._receive),
        )

    def disconnect(self):
        self.client.disconnect()

    def session_get(self, path):
        return requests.get(self.config.data["server_url"] + path, timeout=10, cookies=self.config.data["cookie"])

    def account_answers(self):
        """What the server says about this login, None when it has ended."""
        answer = requests.get(self.config.data["server_url"] + "/account-protection", timeout=10, allow_redirects=False,
                              cookies=self.config.data["cookie"])
        return answer.json() if answer.status_code == 200 else None

    def shared_key(self):
        return self.config.data["hashed_password"]

    def _receive(self, frame):
        if isinstance(frame.body, bytes):
            body = binary.decode_frame(frame.body)
            content = binary.decode_content(body["payload"], body["type"], self.cipher)
        else:
            body = json.loads(frame.body)
            if "_cc_control" in body:
                return
            content = self.cipher.decrypt(**CipherManager.decode_from_json_string(body["payload"]))
        with self.arrived:
            self.received.append((body.get("type", "text"), content))
            self.arrived.notify_all()

    def forget(self):
        with self.arrived:
            self.received.clear()

    def wait_for(self, text, timeout=20):
        with self.arrived:
            return self.arrived.wait_for(lambda: ("text", text) in self.received, timeout)

    def wait_for_image(self, timeout=20):
        with self.arrived:
            return self.arrived.wait_for(lambda: any(kind == "image" for kind, _ in self.received), timeout)

    def has(self, text):
        with self.arrived:
            return ("text", text) in self.received

    def send(self, content, kind="text", legacy=False):
        if kind == "files":
            size = sum(map(len, content.values()))
        else:
            size = len(content.encode() if isinstance(content, str) else content)
        if legacy:
            envelope = CipherManager.encode_to_json_string(**self.cipher.encrypt(content))
            self.client.send(destination=SEND_DESTINATION, headers={}, body=json.dumps(
                {"payload": envelope, "type": kind, "metadata": {SIZE_FIELD: size}}))
            return
        plan = RequestManager(self.config).binary_recipients()
        raw = binary.encode_content(content, kind, self.cipher)
        self.client.send(
            destination="/app/clipbinary",
            headers={"content-type": binary.CONTENT_TYPE, "x-clipcascade-recipients": ",".join(plan[True])},
            body=binary.encode_frame(raw, kind, {SIZE_FIELD: size}, True),
        )


def lock_name(server, username):
    """Signs in wrongly until the server blocks the name. Returns how many tries that took."""
    session = requests.Session()
    page = session.get(server + "/login", timeout=10).text
    # For a name that does not exist the server expects what an account with its own key sends (docs/v1/KEYS.md,
    # section 4). Anything else can never be right there, so it does not count.
    wrong = "v2." + "A" * 43
    for number in range(1, 61):
        token = re.search(r'name="_csrf"[^>]*value="([^"]+)"', page).group(1)
        page = session.post(server + "/login", timeout=10, data={"username": username, "password": wrong, "_csrf": token}).text
        if re.search(r'data-lock-minutes="\d+"', page):
            return number
    raise RuntimeError("the server never blocked the name")


class DirectPeer(Peer):
    """The same person's computer in direct mode, where the server only
    introduces the devices. Needs requirements_linux_cli.txt of the desktop app."""

    def connect(self):
        from core import constants
        constants.LINUX_USE_CLI_UI, constants.XMODE = True, False  # there is no window system here
        from clipboard.clipboard_manager import ClipboardManager
        from p2p.p2p_manager import P2PManager
        from utils.server_discovery import discover_server

        peer = self

        class Clipboard(ClipboardManager):
            """Everything but the clipboard of this computer."""

            def on_copy(self, *_):
                pass

            def stop(self):
                pass

            def content_to_clipboard(self, content, type_="text", is_current=lambda: True):
                with peer.arrived:
                    peer.received.append((type_, content))
                    peer.arrived.notify_all()

        discover_server(self.config, RequestManager(self.config))
        if self.config.data["server_mode"] != "P2P":
            raise RuntimeError("this server is not in direct mode")
        self.client = P2PManager(self.config, is_login_phase=False)
        self.client.clipboard_manager = Clipboard(self.config)
        connected, message = self.client._connect_once()
        if not connected:
            raise RuntimeError(f"second device could not connect: {message}")

    def disconnect(self):
        self.client.disconnect()
        self.client.shutdown(timeout=20)

    def linked(self, timeout=60):
        """Until there is a direct connection to exactly one other device."""
        end = time.time() + timeout
        while time.time() < end:
            self.client._sync_live_connections_count()
            if self.client.live_connections == 1:
                return True
            time.sleep(0.2)
        for name, connection in self.client.peer_connections.items():
            print(name, connection.connectionState, connection.iceConnectionState, connection.signalingState)
        return False

    def send(self, content, kind="text"):
        self.client.send(content, kind)


if __name__ == "__main__":
    # Two peers talking to each other: checks this file without a phone.
    logging.basicConfig(level=logging.WARNING)
    direct = sys.argv[4:] == ["direct"]
    first, second = ((DirectPeer if direct else Peer)(*sys.argv[1:4]) for _ in range(2))
    for device in (first, second):
        device.connect()
    if direct:
        assert first.linked() and second.linked()
        first.send("Xin chào")
        assert second.wait_for("Xin chào")
        second.send("Đường Nguyễn Huệ")
        assert first.wait_for("Đường Nguyễn Huệ")
    else:
        time.sleep(1)
        first.send("Xin chào", legacy=True)
        first.send("Đường Nguyễn Huệ")
        assert second.wait_for("Xin chào") and second.wait_for("Đường Nguyễn Huệ")
    for device in (first, second):
        device.disconnect()
    print(f"second device protocol{' in direct mode' if direct else ''}: ok")
