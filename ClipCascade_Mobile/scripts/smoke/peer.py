"""A second device for the emulator check, built from the desktop app's own
protocol modules: real sign-in, real encryption, real STOMP frames."""
import json
import sys
import threading
import time
from pathlib import Path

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


if __name__ == "__main__":
    # Two peers talking to each other: checks this file without a phone.
    first, second = (Peer(*sys.argv[1:4]) for _ in range(2))
    for device in (first, second):
        device.connect()
    time.sleep(1)
    first.send("Xin chào", legacy=True)
    first.send("Đường Nguyễn Huệ")
    assert second.wait_for("Xin chào") and second.wait_for("Đường Nguyễn Huệ")
    print("second device protocol: ok")
