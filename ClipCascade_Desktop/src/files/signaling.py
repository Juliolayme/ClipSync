"""The connection to the server's /filesharing, over which devices find each other and arrange a transfer."""
import json
import logging
import random
import re
import threading
import time
import types
import uuid
from urllib.parse import urlsplit

import requests
import websocket

from account import protection
from account.packets import new_line, read_name
from core.config import Config
from core.constants import RECONNECT_WS_JITTER_RATIO, RECONNECT_WS_TIMER, SESSION_ENDED
from files.crypto import compact_json
from finding import identity
from utils.request_manager import RequestManager
from utils.server_discovery import SignInNeeded
from utils.ssl_helper import requests_verify_arg, websocket_sslopt_for_config
from utils.watched_socket import WatchedSocket

INFO_URL = "/file-sharing"
ENDPOINT = "/filesharing"
KINDS = ("windows", "mac", "linux", "android")
RESUME, FOLDERS = "resume", "folders"  # What this app can do beyond version 1, see docs/v1/NEXT3.md.
FEATURES = f"{RESUME} {FOLDERS}"
PINS = "pins"  # Sharing pinned items, see docs/v1/PINS.md. Only said when messages are sealed.
HELD = "held"  # Taking files that the server has kept, see docs/v1/HELD.md. The same goes for it.
MAX_NAME_LENGTH = 64
CONNECT_TIMEOUT_SEC = 10
RETRY_REFUSED_SEC = 60  # The server is too old, or the session has ended. Only a person can change that.
# What turns a text around or hides in it, as on Android, and half letters, which no window can draw.
_NOT_SHOWN = re.compile(
    "[\x00-\x1f\x7f-\x9f\xad\u061c\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff\ud800-\udfff]")

CONNECTING, READY, NEEDS_UPDATE, SIGN_IN = "connecting", "ready", "needs_update", "sign_in"


def clean_name(name):
    return _NOT_SHOWN.sub("", name).strip()[:MAX_NAME_LENGTH].strip()


def is_canonical_uuid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value.lower()
    except ValueError:
        return False


class SignalConnection:
    """Stays connected by itself until stop(). The callbacks run on its thread and must not wait."""

    def __init__(self, config, describe, on_message, on_frame, on_change, features=lambda: FEATURES):
        self._config = config
        self._describe = describe  # describe() returns this device's name and kind.
        self._features = features  # features() returns the words for what this app can do.
        self._on_message, self._on_frame, self._on_change = on_message, on_frame, on_change
        self.state = CONNECTING
        self.own_id = None
        self._all_devices = None
        self.relay_limit = 0
        self.held = None  # What the server says about keeping files for a while; None for an older one.
        self._stopped = threading.Event()
        self._retry_now = threading.Event()
        self._socket = None
        self.line = None  # What this device is on the present connection, for an account with a key of its own.
        self._thread = threading.Thread(target=self._run, name="FilesSignal", daemon=True)

    @property
    def devices(self):
        """The user's other devices, as {"id", "name", "kind", "features"}."""
        return [device for device in self._all_devices or () if device["id"] != self.own_id]

    @property
    def passes_features(self):
        """Whether the server tells what a device can do. An older one leaves that out, also for this one."""
        return any(device["features"] for device in self._all_devices or ())

    def start(self):
        self._thread.start()

    def stop(self, timeout):
        self._stopped.set()
        self.reconnect()
        if self._thread.is_alive():
            self._thread.join(timeout)
        web_socket = self._socket
        if web_socket is not None:
            web_socket.shutdown()

    def reconnect(self):
        """Connect afresh, for example with another name."""
        self._retry_now.set()
        web_socket = self._socket
        if web_socket is not None:
            threading.Thread(target=self._say_goodbye, args=(web_socket,), daemon=True).start()

    @staticmethod
    def _say_goodbye(web_socket):
        """The server answers this, which ends the reading. Can wait when much is being sent."""
        try:
            web_socket.send_close()
            time.sleep(2)
        except (OSError, websocket.WebSocketException):
            pass
        web_socket.shutdown()

    # Sending ----------------------------------------------------------------

    def _connected(self):
        web_socket = self._socket
        if web_socket is None or self.state != READY:
            raise ConnectionError("Not connected to the server")
        return web_socket

    def _send(self, data, opcode):
        try:
            self._connected().send(data, opcode)
        except websocket.WebSocketException as error:
            raise ConnectionError(str(error)) from error

    def send(self, message, line=None):
        """Raises ConnectionError when there is no connection. `line` is the one that this was sealed on, if any."""
        if line is not self.line:
            raise ConnectionError("Sealed for a connection that has ended")
        self._send(compact_json(message), websocket.ABNF.OPCODE_TEXT)

    def send_frame(self, frame):
        self._send(frame, websocket.ABNF.OPCODE_BINARY)

    # Staying connected ------------------------------------------------------

    def _run(self):
        while not self._stopped.is_set():
            delay = RECONNECT_WS_TIMER * (1 + random.uniform(-1, 1) * RECONNECT_WS_JITTER_RATIO)
            self._retry_now.clear()
            try:
                state = self._ask_server()
                if state == CONNECTING:
                    delay = self._stay_connected() or delay
                else:
                    if state != self.state:
                        logging.warning("The server refuses file sharing (%s)", state)
                    self._set_state(state)
                    delay = RETRY_REFUSED_SEC
            except Exception as error:
                # Also a wrong certificate file or an odd answer: none of this may end the thread.
                logging.info("File sharing is not connected (%s)", type(error).__name__)
                self._set_state(CONNECTING)
            self._retry_now.wait(delay)

    def _set_state(self, state):
        if state != READY:
            self.own_id = self._all_devices = None
        if state != self.state:
            self.state = state
            self._on_change()

    def _headers(self):
        return {"Cookie": RequestManager.format_cookie(self._config.data["cookie"] or {})}

    def _get(self, path):
        """The answer as an object; None for a missing page, and SIGN_IN for the sign-in page."""
        base = identity.require(self._config)
        response = requests.get(
            base + path, headers=self._headers(), verify=requests_verify_arg(self._config),
            timeout=CONNECT_TIMEOUT_SEC)
        answered = urlsplit(response.url)
        if (response.status_code in (401, 403) or answered.hostname == urlsplit(base).hostname
                and answered.path.split(";")[0].rstrip("/").endswith("/login")):
            return SIGN_IN
        if response.status_code == 404:
            return None
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("Unexpected answer")
        return result

    def name_of(self, device_id):
        """What this device calls itself on its connection; None for one that can open nothing sealed."""
        return next((read_name(device.get("session")) for device in self.devices if device["id"] == device_id), None)

    def _ask_server(self):
        try:
            protection.check(self._config)
        except protection.ServerTooOld:
            return NEEDS_UPDATE
        except SignInNeeded:
            return SIGN_IN
        info = self._get(INFO_URL)
        if info == SIGN_IN:
            # An older server shows its sign-in page for an address it does not know.
            return SIGN_IN if self._get("/server-mode") == SIGN_IN else NEEDS_UPDATE
        if info is None or info.get("version") != 1:
            return NEEDS_UPDATE
        limit = info.get("relayLimitBytes")
        self.relay_limit = limit if type(limit) is int and limit >= -1 else 0
        held = info.get("held")
        self.held = held if isinstance(held, dict) and all(
            type(held.get(field)) is int and held[field] >= 0
            for field in ("accountBytes", "linkBytes", "inboxBytes", "hours")) else None
        return CONNECTING

    def _stay_connected(self):
        """Read until the connection ends. Returns how soon to try again after one that worked."""
        # Not WebSocketApp: it cannot limit how long connecting may take.
        web_socket = websocket.create_connection(
            Config.convert_to_websocket_url(identity.require(self._config), ENDPOINT),
            timeout=CONNECT_TIMEOUT_SEC, header=self._headers(), enable_multithread=True,
            **({"sslopt": options} if (options := websocket_sslopt_for_config(self._config)) else {}))
        try:
            WatchedSocket.watch(types.SimpleNamespace(sock=web_socket, keep_running=True))
            name, kind = self._describe()
            line = self.line = new_line(self._config)
            web_socket.send(compact_json(
                {"type": "HELLO", "version": 1, "name": name, "kind": kind, "features": self._features(),
                 **({} if line is None else {"session": line.session})}))
            web_socket.settimeout(CONNECT_TIMEOUT_SEC)  # For the WELCOME.
            self._socket = web_socket
            started = time.monotonic()
            while not self._retry_now.is_set():
                opcode, data = web_socket.recv_data()
                if opcode == websocket.ABNF.OPCODE_CLOSE:
                    if data[2:] == SESSION_ENDED.encode():
                        return 0.1  # Find out at once whether this device was signed out.
                    break
                if self._handle(opcode, data):
                    web_socket.settimeout(None)
            return 1 if time.monotonic() - started > RECONNECT_WS_TIMER else None
        finally:
            self._socket = self.line = None
            web_socket.shutdown()
            self._set_state(CONNECTING)

    # Receiving --------------------------------------------------------------

    def _handle(self, opcode, data):
        """Returns True for the WELCOME."""
        if opcode == websocket.ABNF.OPCODE_BINARY:
            if len(data) > 32:
                self._on_frame(str(uuid.UUID(bytes=data[:16])), str(uuid.UUID(bytes=data[16:32])), data[32:])
            return False
        try:
            message = json.loads(data)
            kind = message["type"]
            if kind == "WELCOME" and is_canonical_uuid(message["id"]):
                self.own_id = message["id"]
                self._become_ready()
                return True
            if kind == "DEVICES":
                self._take_devices(message["devices"])
            elif self.own_id is not None:
                self._on_message(kind, message)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
            logging.warning("The server sent something unexpected for file sharing (%s)", type(error).__name__)
        return False

    def _take_devices(self, devices):
        self._all_devices = [
            {"id": device["id"], "kind": device["kind"] if device["kind"] in KINDS else "",
             "name": clean_name(device["name"]) or device["kind"],
             "features": features.split() if isinstance(features := device.get("features"), str) else [],
             **({"session": device["session"]} if self.line is not None and "session" in device else {})}
            for device in devices if is_canonical_uuid(device["id"])
        ]
        self._become_ready()

    def _become_ready(self):
        if self.own_id is not None and self._all_devices is not None:
            self.state = READY
            self._on_change()
