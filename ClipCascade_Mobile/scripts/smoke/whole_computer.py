"""The desktop app itself on this machine: its own Application with everything that it starts, signed in at the real server.

Only what a runner does not have is missing: windows, the tray, and the clipboard of the system. In its place is one
that the walk fills and reads. Run by hand, it talks to key_peer.py: whole_computer.py <server> <admin password>
"""
import functools
import os
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

from real_computer import RealComputer  # Puts the desktop app's folder on the path too.

from core import constants

constants.LINUX_USE_CLI_UI, constants.XMODE = True, False  # there is no window system here
from clipboard import clipboard_manager, clipboard_monitor_linux as monitor  # noqa: E402
from core import application  # noqa: E402
from history.service import HistoryService  # noqa: E402
from history.store import HistoryStore  # noqa: E402
from link import crypto, service as link  # noqa: E402
from utils.notification_manager import NotificationManager  # noqa: E402
from utils.signed_in import SignedInClient  # noqa: E402

application.USE_CLI = False  # The terminal app has no history, no files and no codes.


class _Desk:
    """The clipboard of this computer, and what its person is told. One app at a time has it."""

    follow = lambda *_: None  # noqa: E731
    holds, told, code = None, [], ""


def _follow(callback, **_):
    _Desk.follow = callback


def _hold(kind, content):
    _Desk.holds = kind, content


monitor.on_update, monitor.stop = _follow, lambda: _follow(lambda *_: None)
clipboard_manager.ClipboardManager._write_text = lambda self, text: _hold("text", text)
clipboard_manager.ClipboardManager._write_image = lambda self, image, received: _hold("image", image.size)
NotificationManager.notify = lambda self, title, message, *_, **__: _Desk.told.append(f"{title}: {message}")
# The server is at localhost, so a code names this machine. The emulator knows it by this address.
link.own_addresses = lambda: ["10.0.2.2"]
_code_text = crypto.code_text


def _keep_code(*parts):
    _Desk.code = _code_text(*parts)
    return _Desk.code


crypto.code_text = _keep_code


class WholeComputer(RealComputer):
    """What RealComputer can do with files and pins, and the rest of the app."""

    def __init__(self, server, name, adb):
        self.server, self.name, self.adb = server, name, adb
        self.folder = Path(tempfile.mkdtemp())
        self.outbox, self.received = self.folder / "outbox", self.folder / "received"
        self.outbox.mkdir()
        self.received.mkdir()
        self.store = HistoryStore(None, os.urandom(32))
        self._open()

    def _open(self):
        application.get_program_files_directory = application.get_user_data_directory = lambda: str(self.folder)
        application.HistoryService = functools.partial(HistoryService, open_store=lambda path, **_: (self.store, False))
        self.app = application.Application()
        self.config = self.app.config
        self.config.load()
        self.config.data.update(
            server_url=self.server, device_name=self.name, receive_files=True, use_keyring=False, cipher_enabled=True,
            default_file_download_location=str(self.received))
        self.app.prepare_pause()
        self.app.prepare_history()
        self.app.prepare_account()
        self.history, self._ids = self.app.history_service, []

    def sign_in(self, username, password):
        self.config.data.update(username=username, password=password)
        refused = self.app._sign_in_with_form_data()
        if refused is not None:
            raise RuntimeError(f"the computer could not sign in: {refused}")
        if not self.config.save(commit_storage=True):
            raise RuntimeError("the computer could not save its login")
        self.app.history_service.start()
        self.app.start_files()
        self.app.prepare_link()
        self.service, self.pins = self.app.file_service, self.app.pins
        self.service.add_listener(self._look)

    def stop(self):
        self.app.stop_link()
        self.app.stop_files()
        self.app.transport_manager.disconnect()
        self.app.transport_manager.wait_until_closed()
        self.app.history_service.begin_shutdown()

    def open_again(self):
        """Another start of the app, with what it has saved."""
        self.stop()
        self._open()

    # The person at this computer ------------------------------------------------------

    @property
    def transport(self):
        return self.app.transport_manager

    def copy(self, content):
        """A text, or a picture as the bytes of its file."""
        kind = "text" if isinstance(content, str) else "image"
        _hold(kind, content)
        _Desk.follow(kind, content)

    def has(self, content, seconds=30):
        """A text, or the size of a picture."""
        wanted = "text" if isinstance(content, str) else "image", content
        self._wait(lambda: _Desk.holds == wanted, f"{wanted[0]} on the clipboard of the computer", seconds)

    def connected(self, seconds=60, peers=None):
        self._wait(lambda: self.transport.is_connected and (peers is None or self.app.p2p_manager.live_connections == peers),
                   "the connection of the computer", seconds)

    def move(self, current, new):
        result = self.app.mover.move(current, new)
        if result != {"state": "done"}:
            raise RuntimeError(f"moving: {result}")

    def says(self, reason, seconds=60):
        self._wait(lambda: self.transport.stopped_for == reason, f"the computer to say {reason}", seconds)
        if self.config.data["accountKey"] or self.app.p2p_manager.live_connections:
            raise RuntimeError("the computer has stopped, but goes on with something")

    def dropped(self):
        """How many packets this connection has left out, by the word for why."""
        lines = getattr(self.transport.active, "_line", None), self.service.signals.line
        return [dict(line._dropped) for line in lines if line is not None]

    def new_code(self):
        """What the server's page makes of a new code, see link.js."""
        self.app.link_service.start()
        self.code_is("waiting")
        address, _, rest = _Desk.code.partition("/link#")
        return f"clipcascade://link?u={quote(address, safe='')}#{rest}"

    def code_is(self, phase, seconds=30):
        def look():
            view = self.app.link_service.snapshot()
            if view["phase"] == "failed":
                raise RuntimeError(f"the code has failed: {view}")
            return view["phase"] == phase and view

        return self._wait(look, f"the code to be {phase}", seconds)

    def lets_in(self, number):
        if not self.app.link_service.approve(number):
            raise RuntimeError("the computer could not say yes")
        self.code_is("done")

    def signs_out(self, kind="android"):
        account = SignedInClient(self.config)
        found = [device for device in account.devices() if device["kind"] == kind and not device["current"]]
        if len(found) != 1:
            raise RuntimeError(f"the computer sees {found}")
        account.sign_out(found[0]["id"])

    def secrets(self):
        return [text for text in (self.config.data["accountKey"], *(self.config.data["cookie"] or {}).values()) if text]


if __name__ == "__main__":
    from key_peer import Account, KeyPeer, keys
    from peer import Peer

    server, admin_password = sys.argv[1:3]
    admin = Account(server)
    admin.sign_in("admin", keys.fast_form(admin_password))
    admin.add_user("try-out-2", "an older password")
    computer, other = WholeComputer(server, "Computer", "adb"), Peer(server, "try-out-2", "an older password")
    try:
        computer.sign_in("try-out-2", "an older password")
        other.connect()
        time.sleep(1)
        computer.copy("Xin chào")
        assert other.wait_for("Xin chào")
        other.send("Đường Nguyễn Huệ")
        computer.has("Đường Nguyễn Huệ")
        computer.move("an older password", "another long password")
        computer.connected()
        other = KeyPeer(server, "try-out-2", "another long password")
        other.connect()
        other.wait_receivers()
        time.sleep(1)
        computer.copy("With the key")
        assert other.wait_for("With the key") and not other.dropped
        other.send("Và ngược lại")
        computer.has("Và ngược lại")
        computer.new_code()
        other.change_password("the last long password")
        computer.says("signed_out")
        computer.open_again()
        computer.sign_in("try-out-2", "the last long password")
        assert computer.config.data["accountNotes"]["try-out-2"]["replaced"], computer.config.data["accountNotes"]
        computer.stop()
        print("the desktop app itself: ok")
    except BaseException as error:
        print(type(error).__name__, error, _Desk.told)
        os._exit(1)
    os._exit(0)
