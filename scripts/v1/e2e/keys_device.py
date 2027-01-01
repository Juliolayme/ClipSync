"""One more computer of the user, without a window: the present app's own code for signing in, both transports, files, those
that the server keeps, and moving an account. Unlike device.py it knows accounts with a key of their own (docs/v1/KEYS.md),
and stays signed in from one start to the next.

Started by harness.KeyDevice, which talks to it like to the probe inside a real app.
"""
import json
import logging
import os
import sys
import threading
import time
from pathlib import Path

import file_operations  # noqa: E402
import key_operations  # noqa: E402
import sitecustomize as probe  # noqa: E402
from account import keys, notes  # noqa: E402
from account.moving import Mover  # noqa: E402
from account.packets import Line  # noqa: E402
from account.sign_in import CANCELLED, OLDER_WAY, Question, SignIn  # noqa: E402
from clipboard.clipboard_manager import ClipboardManager  # noqa: E402
from core.config import Config  # noqa: E402
from files.service import FileService  # noqa: E402
from held.service import HeldService  # noqa: E402
from p2p.p2p_manager import P2PManager  # noqa: E402
from stomp_ws.stomp_manager import STOMPManager  # noqa: E402
from utils.cipher_manager import CipherManager  # noqa: E402
from utils.notification_manager import NotificationManager  # noqa: E402
from utils.request_manager import RequestManager  # noqa: E402
from utils.transport_manager import TransportManager  # noqa: E402
from utils.unreadable_notice import UnreadableNotice  # noqa: E402

options = json.loads(sys.argv[1])
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
done = threading.Event()
told = []  # What the person would see as a notification.
NotificationManager.notify = lambda self, title, message, *_, **__: told.append(f"{title}: {message}")


class Clipboard(ClipboardManager):
    """Everything but the clipboard of this computer."""

    received = []

    def on_copy(self, *_):
        pass

    def stop(self):
        pass

    def content_to_clipboard(self, content, type_="text", is_current=lambda: True):
        self.received.append((type_, content))


class Computer:
    def __init__(self):
        self.config = Config(str(Path(options["folder"]).parent / "DATA"))
        self.config.data.update(
            device_name=options["name"], receive_files=True, default_file_download_location=options["folder"],
            cipher_enabled=options["encrypted"], use_keyring=False)
        self.requests = RequestManager(self.config)
        self.transport = self.service = self.flow = self.password = None
        self.files_started = False
        self._renew()

    def _renew(self):
        """As after a fresh start of the app: everything that runs belongs to one login."""
        self._stop_files()
        if self.transport is not None:
            self.transport.disconnect()
            self.transport.wait_until_closed()
        managers = STOMPManager(self.config), P2PManager(self.config)
        for manager in managers:
            manager.clipboard_manager = Clipboard(self.config)
        self.transport = TransportManager(self.config, self.requests, *managers)
        self.transport.on_stopped = self._stopped
        self.mover = Mover(self.config, self.requests, self._take_over)
        self.service = FileService(self.config, on_other_key=UnreadableNotice(NotificationManager(self.config)).tell)
        self.held = HeldService(self.config, self.service)

    def _stop_files(self):
        if self.files_started:
            self.held.stop()
            self.service.stop()
            self.files_started = False

    def stop(self):
        self._stop_files()
        self.transport.disconnect()
        self.transport.wait_until_closed()

    def _stopped(self):
        self.service.end_all("signed_out")
        self.service.connect_anew()

    def _take_over(self, account_key, key_id, cookie):
        def change():
            self.config.data.update(accountKey=keys.b64u(account_key), accountKeyId=key_id, cookie=cookie,
                                    hashed_password=None, password="", login_ended="")
            notes.signed_in(self.config, 2, key_id)
            self.config.data["csrf_token"] = self.requests.get_csrf_token() or ""

        self.service.end_all("signed_out_there")
        self.transport.renew(change)
        self.service.connect_anew()

    # What the check asks for ----------------------------------------------------------

    def sign_in(self, request):
        self._renew()
        self.config.data.update(server_url=request["server"], username=request["username"])
        self.password = request["password"]
        self.flow = SignIn(self.config, self.requests, self.password)
        return self._go_on(self.flow.start())

    def come_back(self, request):
        """What the app does at its start with a login that is saved."""
        if not self.config.load():
            raise RuntimeError("no login is saved")
        self._renew()
        return self._connect()

    def answer(self, request):
        return self._go_on(self.flow.answer(request["value"]))

    def _go_on(self, result):
        if isinstance(result, Question):
            return {"question": result.kind, "error": result.error}
        if result == CANCELLED:
            return {"cancelled": True}
        if result == OLDER_WAY:
            self.config.data["password"] = CipherManager.string_to_sha3_512_lowercase_hex(self.password)
            signed_in, result, self.config.data["cookie"] = self.requests.login()
            self.config.data["password"] = ""
            if signed_in:
                result = None
                notes.signed_in(self.config, 1)
                self.config.data["hashed_password"] = CipherManager(self.config).hash_password(self.password)
        if result is not None:
            return {"failure": result.kind}
        self.config.save(commit_storage=True)
        return self._connect()

    def _connect(self):
        self.config.data["csrf_token"] = self.requests.get_csrf_token()
        connected, message = self.transport.connect()
        if not connected:
            return {"failure": f"not connected: {message}"}
        self.transport.is_login_phase = False
        self.service.start()
        self.held.start()
        self.files_started = True
        return {"signed_in": True}

    def copy(self, request):
        self.transport.active.send(request["text"], "text")

    def with_another_key(self, request):
        """Seal and open with a key that is not the account's, under the same name as before."""
        for owner, attribute in ((self.transport.active, "_line"), (self.service.signals, "line")):
            line, other = getattr(owner, attribute), Line(keys.new_key())
            line._key, line._key_id = other._key, other._key_id


computer = Computer()


def quit_(_, request):
    computer.stop()
    done.set()


probe.start({
    "sign_in": lambda _, request: computer.sign_in(request),
    "come_back": lambda _, request: computer.come_back(request),
    "answer": lambda _, request: computer.answer(request),
    "move": lambda _, request: computer.mover.move(request["current"], request["new"]),
    "ask_again": lambda _, request: computer.mover.ask_again(),
    "account": lambda _, request: key_operations.account(computer.config, computer.transport, computer.service),
    "secrets": lambda _, request: key_operations.secrets(computer.config),
    "files": lambda _, request: file_operations.run(computer.service, request),
    "copy": lambda _, request: computer.copy(request),
    "texts": lambda _, request: [content for kind, content in Clipboard.received if kind == "text"],
    "told": lambda _, request: told,
    "with_another_key": lambda _, request: computer.with_another_key(request),
    "quit": quit_,
}, lambda: None)
done.wait()
time.sleep(0.3)  # For the answer.
os._exit(0)
