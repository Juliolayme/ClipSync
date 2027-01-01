"""The whole desktop app with only the server replaced: sign in, copy, history, quit.

The clipboard, its monitor, the tray icon, the credential store and the history
window's own process are the real ones.
"""
import faulthandler
import gc
import http.server
import ipaddress
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from unittest import mock

import v1_support

try:
    import aiortc  # noqa: F401
    import Crypto  # noqa: F401
    import pystray  # noqa: F401
    import tkinter  # noqa: F401
except Exception as error:
    if v1_support.REAL_DEPS:
        raise
    raise unittest.SkipTest(f"needs the app's packages: {error}")

import i18n  # noqa: E402
from account import keys  # noqa: E402
from core import application  # noqa: E402
from fake_file_server import FakeFileServer  # noqa: E402
from fake_held_server import FakeHeldServer  # noqa: E402
from fake_key_server import FakeKeyServer  # noqa: E402
from fake_link_server import FakeLinkServer  # noqa: E402
from files import network, transfer  # noqa: E402
from files.service import FileService  # noqa: E402
from gui import info, login, tk_owner  # noqa: E402
from gui import tray as tray_module  # noqa: E402
from held_visitor import Visitor  # noqa: E402
from link import crypto as link_crypto, service as link_service  # noqa: E402
from utils import reconnect, secret_storage  # noqa: E402
from utils.login_errors import LoginFailure  # noqa: E402

HELPER = os.path.join(os.path.dirname(__file__), "windows_clipboard_source.py")


def copy_as_another_program(text):
    if sys.platform == "win32":
        subprocess.run([sys.executable, HELPER, "text", text], check=True, timeout=30)
    else:
        subprocess.run(["xclip", "-selection", "clipboard"], input=text.encode(), check=True, timeout=30)


def wait(condition, what, seconds=30):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, f"timed out: {what}"
        time.sleep(0.05)


class TestApplication(unittest.TestCase):
    def new_app(self, **settings):
        """The app in a folder of its own, with these settings saved as if by an earlier start."""
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        # Last of all, and here: Tcl ends the process when another thread happens to collect an old window.
        self.addCleanup(gc.collect)
        self.addCleanup(folder.cleanup)
        self.addCleanup(i18n.set_language, "en")
        # Quitting destroys the Tk root for good; the next test needs its own.
        self.addCleanup(setattr, tk_owner, "_gui_root", None)
        for name in ("get_program_files_directory", "get_user_data_directory"):
            patch = mock.patch.object(application, name, lambda: folder.name)
            patch.start()
            self.addCleanup(patch.stop)
        # A name of its own, so a real login on this computer is never touched.
        patch = mock.patch.object(secret_storage, "SERVICE", f"ClipCascade test {uuid.uuid4().hex}")
        patch.start()
        self.addCleanup(patch.stop)
        app = application.Application(mutex_identifier=f"clipcascade-test-{uuid.uuid4().hex}.lock")
        # No test asks the Internet. The ones about new versions put their own answer here.
        app.update_checker._fetch = lambda: b'{"windows": "1.0.0", "linux_gui": "1.0.0", "macos": "1.0.0"}'
        app.config.data.update(language="vi", cipher_enabled=False, hide_login_success_dialog=True, **settings)
        app.config.save()
        return app, folder

    def run_app(self, app, use):
        """Run it on this thread, as main.py does, while `use(tray)` acts as the user on another. Then quit."""
        problems = []

        def user():
            try:
                wait(lambda: getattr(app.stomp_manager, "sys_tray", None), "the tray")
                tray = app.stomp_manager.sys_tray
                wait(lambda: tray.icon._running, "the tray loop")
                use(tray)
            except BaseException as error:
                problems.append(error)
            finally:
                if getattr(app.stomp_manager, "sys_tray", None) is None:
                    # Nothing can end run() now, so show where it is and stop.
                    faulthandler.dump_traceback(file=sys.__stderr__, all_threads=True)
                    os._exit(1)
                app.stomp_manager.sys_tray._on_quit(None, None)

        thread = threading.Thread(target=user, daemon=True)
        thread.start()
        app.run()
        thread.join(10)
        if problems:
            raise problems[0]

    def saved_login(self, **settings):
        """A sign-in from an earlier start, in the file so that no credential store is asked."""
        return dict(cookie={"JSESSIONID": "saved"}, username="lan", use_keyring=False, **settings)

    def test_starting_before_the_network_is_up(self):
        """The computer starts faster than its Wi-Fi. The saved sign-in is fine, so nobody has to type anything."""
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        app, _ = self.new_app(**self.saved_login(server_url=f"http://127.0.0.1:{port}"))
        app.request_manager.get_metadata = lambda: None
        sent = []

        def connected():
            app.stomp_manager.clipboard_manager.on_copy(
                lambda payload, kind, is_current, content_size_bytes: sent.append(payload))
            app.stomp_manager.is_connected = True
            return True, ""

        app.stomp_manager.connect = connect = mock.Mock(side_effect=connected)

        class Answers(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = {"/server-mode": b'{"mode": "P2S"}', "/max-size": b'{"maxsize": 1048576}'}.get(self.path, b"")
                self.send_response(200 if body else 404)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        def use(tray):
            texts = lambda: [item["text"] for item in app.history_service.list()]
            self.assertEqual(tray._connection_status(), i18n.STRINGS["vi"]["status_reconnecting"])
            time.sleep(1)
            copy_as_another_program("chép khi chưa có mạng")
            wait(lambda: texts() == ["chép khi chưa có mạng"], "keeping a copy without a connection")
            connect.assert_not_called()

            server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Answers)
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            wait(lambda: app.transport_manager.is_connected, "connecting once the network is there", 20)
            wait(lambda: tray._connection_status() == i18n.STRINGS["vi"]["status_connected"], "the status")
            copy_as_another_program("chép khi đã nối")
            wait(lambda: sent == ["chép khi đã nối"], "sending a copy")
            wait(lambda: len(texts()) == 2, "keeping it")

        no_window = mock.Mock(side_effect=AssertionError("asked to sign in"))
        with mock.patch.object(application, "LoginForm", no_window), \
                mock.patch.object(reconnect, "RECONNECT_WS_TIMER", 1):
            self.run_app(app, use)
        no_window.assert_not_called()

    def test_a_new_version(self):
        """One notice, the window with its answers, and nothing more about it after the next start."""
        app, folder = self.new_app(**self.saved_login(server_url="http://127.0.0.1:9"))
        notices, asked = [], []

        def prepare(app):
            app.request_manager.get_metadata = lambda: None
            app.transport_manager.connect = lambda: (True, "")
            app.update_checker._fetch = lambda: (
                b'{"windows": "99.0.0", "linux_gui": "99.0.0", "notes": {"vi": "Xin ch\xc3\xa0o"}}')

        def items(menu):
            for entry in menu:
                yield entry
                if entry.submenu:
                    yield from items(entry.submenu)

        def keys(tray):
            return {getattr(entry, "_clipcascade_key", "") for entry in items(tray.icon.menu)}

        def use(tray):
            wait(lambda: notices, "the notice")
            self.assertEqual(notices, [("Đã có bản mới", "ClipCascade 99.0.0 đã ra. Mở menu ở khay để xem.")])
            wait(lambda: "update" in keys(tray), "the line in the menu")
            answer = app.update_panel._answer
            app.update_panel._answer = lambda request: (asked.append(request["op"]), answer(request))[1]
            tray._on_update(None, None)
            wait(lambda: "state" in asked, "the window asking what it should show", 60)
            app.update_panel._answer({"op": "skip"})
            wait(lambda: "update" not in keys(tray), "the line going away")
            self.assertIn("check_update", keys(tray))
            time.sleep(1.5)
            self.assertEqual(len(notices), 1)

        prepare(app)
        with mock.patch.object(tray_module.NotificationManager, "notify",
                               lambda manager, title, message, **options: notices.append((title, message))):
            self.run_app(app, use)
            tk_owner._gui_root = None
            again = application.Application(mutex_identifier=f"clipcascade-test-{uuid.uuid4().hex}.lock")
            prepare(again)
            self.run_app(again, lambda tray: (wait(lambda: again.update_checker.result == "new", "the check"), time.sleep(2)))
        self.assertEqual(len(notices), 1, "skipped before the app was started again")

    def test_sending_and_receiving_files(self):
        server = FakeFileServer().start()
        self.addCleanup(server.stop)
        app, folder = self.new_app(**self.saved_login(server_url=server.url, device_name="Máy bàn"))
        received = os.path.join(folder.name, "received")
        os.mkdir(received)
        app.config.save_preferences({"default_file_download_location": received})
        app.request_manager.get_metadata = lambda: None
        app.transport_manager.connect = lambda: (True, "")
        path = os.path.join(folder.name, "Ảnh.jpg")
        with open(path, "wb") as target:
            target.write(b"x" * 1_000_000)
        phone_folder = os.path.join(folder.name, "phone")
        os.mkdir(phone_folder)
        phone = FileService(v1_support.MemoryConfig(
            server_url=server.url, cookie={"JSESSIONID": "saved"}, cipher_enabled=False, receive_files=True,
            device_name="Điện thoại", default_file_download_location=phone_folder))
        notices, asked = [], threading.Event()

        def use(tray):
            phone.start()
            self.addCleanup(phone.stop)
            wait(lambda: phone.signals.devices and app.file_service.signals.devices, "finding each other")
            self.assertEqual(phone.signals.devices[0]["name"], "Máy bàn")
            phone.send(phone.signals.devices[0]["id"], [path])
            wait(lambda: os.listdir(received) == ["Ảnh.jpg"], "receiving a file")
            wait(lambda: notices, "the notification")

            answer = app.files_panel._answer
            app.files_panel._answer = lambda request: (asked.set(), answer(request))[1]
            tray._open_files()
            self.assertTrue(asked.wait(60), "the window did not open")
            self.window = app.files_panel._process
            self.assertEqual(app.files_panel._answer(
                {"op": "send", "device": app.file_service.signals.devices[0]["id"], "paths": [path]}), "")
            wait(lambda: os.listdir(phone_folder) == ["Ảnh.jpg"], "sending a file")

        with mock.patch.object(network, "_NEARBY", [ipaddress.ip_network("127.0.0.0/8")]), \
                mock.patch.object(transfer, "own_addresses", lambda: ["127.0.0.1"]), \
                mock.patch.object(application.NotificationManager, "notify",
                                  lambda manager, title, message, **options: notices.append((title, message))):
            self.run_app(app, use)
        self.assertEqual(notices[0][0], i18n.STRINGS["vi"]["notify_download_done"])
        self.assertIn("Điện thoại", notices[0][1])
        self.assertEqual(len(notices), 1, "the open window says itself what it sent")
        self.assertFalse(self.window.is_alive(), "the window outlived the app")
        wait(lambda: not phone.signals.devices, "leaving the list of devices")

    def test_links(self):
        """Made, copied and used while the app runs. Signing out ends the ones with which others send files."""
        server = FakeHeldServer().start()
        self.addCleanup(server.stop)
        server.held = {**server.held, "links": True}
        app, folder = self.new_app(**self.saved_login(server_url=server.url, device_name="Máy bàn"))
        app.request_manager.get_metadata = app.request_manager.logout = lambda: None
        app.transport_manager.connect = lambda: (True, "")
        path = os.path.join(folder.name, "Ảnh.jpg")
        with open(path, "wb") as target:
            target.write(b"x" * 1000)
        notices, copied, asked = [], [], threading.Event()

        def use(tray):
            wait(lambda: app.file_service.signals.state == "ready", "the server")
            app._copy = lambda kind, content, here: copied.append((kind, content, here))
            answer = app.files_panel._answer
            app.files_panel._answer = lambda request: (
                asked.set() if request["op"] == "links" else None, answer(request))[1]
            tray._open_links()
            self.assertTrue(asked.wait(60), "the page did not open")
            made = answer({"op": "link", "paths": [path], "seconds": 3600, "downloads": 0})
            inbox = answer({"op": "link_inbox", "seconds": 3600, "bytes": 1 << 20})
            wait(lambda: len(app.held.links.snapshot()["rows"]) == 2, "both")
            for link in (made, inbox):
                self.assertTrue(answer({"op": "link_copy", "id": link["id"]}))
            for encrypts, stays_here in ((True, False), (False, True)):
                app.config.data["cipher_enabled"] = encrypts
                self.assertTrue(answer({"op": "link_copy", "id": made["id"]}))
                self.assertIs(copied.pop()[2], stays_here, "or the server could read what opens the files")
            (_, download, _), (_, receive, _) = copied
            self.assertEqual(Visitor(server).download(download), {"Ảnh.jpg": b"x" * 1000})
            Visitor(server).send(receive, {"cv.pdf": b"abc"}, "Hoa")
            wait(lambda: notices, "the notification")
            self.assertEqual(app.link_book.entries().keys(), {made["id"], inbox["id"]})
            app.logoff_and_exit()
            self.assertEqual(app.link_book.entries().keys(), {made["id"]}, "that one belongs to the account")

        store = v1_support.FakeCredentialStore()
        with mock.patch.object(secret_storage, "backend", lambda: store), \
                mock.patch.object(application.NotificationManager, "notify",
                                  lambda manager, title, message, **options: notices.append((title, message))):
            self.run_app(app, use)
        self.assertEqual(notices, [("Có người gửi tệp cho bạn",
                                    "Hoa: cv.pdf. Mở “Gửi tệp” trong ClipCascade để nhận hoặc từ chối.")])

    def test_adding_a_phone(self):
        server = FakeLinkServer().start()
        self.addCleanup(server.stop)
        app, _ = self.new_app(**{**self.saved_login(server_url=server.url), "cookie": {"JSESSIONID": "good"}})
        app.request_manager.get_metadata = lambda: None
        app.transport_manager.connect = lambda: (True, "")
        codes, real = [], link_crypto.code_text

        def use(tray):
            entry = next(entry for entry in tray.icon.menu.items if getattr(entry, "_clipcascade_key", "") == "link")
            self.assertEqual(entry.text, i18n.STRINGS["vi"]["tray_link"])
            phase = lambda: app.link_service.snapshot()["phase"]
            tray._open_link()
            wait(lambda: phase() == "waiting", "the window asking for a code", 60)
            server.claim(codes[-1])
            wait(lambda: phase() == "claimed", "the question")
            self.assertTrue(app.link_panel._answer({"op": "approve", "number": server.number}))
            wait(lambda: phase() == "done", "the phone to be signed in")
            self.window = app.link_panel._process
            app.link_panel._answer({"op": "new"})
            wait(lambda: phase() == "waiting", "another code")
            self.assertEqual(len(server.open_links), 1)
            tray.on_logoff_callback()
            self.assertEqual(server.open_links, [], "signing out ends the link")
            asked = [path for _, path in server.requests]
            self.assertLess(max(i for i, path in enumerate(asked) if path.startswith("/device-links/")),
                            asked.index("/logout"), "while the session was still valid")

        with mock.patch.object(link_crypto, "code_text", lambda *args: (codes.append(real(*args)), codes[-1])[1]), \
                mock.patch.object(link_service, "own_addresses", lambda: ["192.168.1.5"]):
            self.run_app(app, use)
        self.assertFalse(self.window.is_alive(), "the window outlived the app")

    def test_a_refused_saved_sign_in_opens_the_window(self):
        # Not even a saved password undoes signing this computer out on another device.
        app, _ = self.new_app(**self.saved_login(server_url="http://127.0.0.1:9", save_password=True, password="hash"))
        app.request_manager.login = lambda: self.fail("signed in by itself")

        class Closed(login.LoginForm):
            def __init__(self, *args, **options):
                super().__init__(*args, **options)
                self.after(100, lambda: (opened.append(self.explanation), self.on_quit()))

        opened = []
        answer = mock.Mock(status_code=200, url="http://127.0.0.1:9/login?expired")
        app.request_manager.get = lambda **options: answer
        with mock.patch.object(application, "LoginForm", Closed), self.assertRaises(SystemExit):
            app.run()
        self.assertEqual(opened, ["login_signed_out"])

    def test_signing_in_again_after_being_signed_out_elsewhere(self):
        """The app starts afresh with its sign-in window, and the history stays."""
        app, folder = self.new_app(**self.saved_login(server_url="http://127.0.0.1:9"))
        app.request_manager.get_metadata = lambda: None
        app.transport_manager.connect = lambda: (True, "")
        started, persistent = [], []

        def use(tray):
            app.history_service.record("text", "giữ lại")
            wait(lambda: app.history_service.list(), "the history")
            if app.history_service.persistent:
                persistent.append(1)
            app.transport_manager.sign_in_needed = True
            tray.update_menu()
            key = lambda name: next(entry for entry in tray.icon.menu.items if getattr(entry, "_clipcascade_key", "") == name)
            wait(lambda: any(getattr(entry, "_clipcascade_key", "") == "sign_in_again" for entry in tray.icon.menu.items), "the entry")
            self.assertEqual(key("sign_in_again").text, "Đăng nhập lại…")
            key("sign_in_again")(tray.icon)
            wait(lambda: not tray.icon._running, "the end of the tray")

        def start(command, **options):
            again = application.Application(mutex_identifier=os.path.basename(app.mutex_identifier))
            again.ensure_single_instance()  # Ends the test when the first one still has the lock.
            again.config.load()
            started.append((command, again.config.data["cookie"], again.config.data["username"]))
            again._cleanup_lock_file()

        with mock.patch.object(application, "subprocess", mock.Mock(Popen=start)):
            self.run_app(app, use)
        self.assertEqual(started, [([sys.executable, os.path.join(v1_support.SRC_DIR, "main.py")], None, "lan")])
        if persistent:  # Not on a computer without a place for its key.
            self.assertTrue(os.path.exists(os.path.join(folder.name, application.HISTORY_FILE_NAME)))

    def test_an_account_with_a_key_of_its_own(self):
        """Signed in with the window, then the key is changed, as if by moving, and the person signs out."""
        server = FakeKeyServer().start()
        self.addCleanup(server.stop)
        server.add("lan", "một mật khẩu dài", v=2)
        app, folder = self.new_app(server_url=server.url, use_keyring=False)
        app.request_manager.get_metadata = lambda: None
        connections = []

        def connect():
            manager = app.stomp_manager
            connections.append((app.config.data["accountKeyId"], app.config.data["cookie"]))
            manager.is_connected = True
            return True, ""

        app.stomp_manager.connect = connect

        class SignsItselfIn(login.LoginForm):
            def __init__(self, *args, **options):
                super().__init__(*args, **options)
                self.username_var.set("lan")
                self.password_var.set("một mật khẩu dài")
                self.after(100, self.login_button.invoke)

        def saved():
            with open(os.path.join(folder.name, "DATA")) as source:
                return json.load(source)

        def use(panel):
            data, key_id = app.config.data, server.accounts["lan"]["keyId"]
            wait(lambda: app.transport_manager.is_connected, "the connection")
            self.assertEqual((data["accountKeyId"], data["password"], data["hashed_password"]), (key_id, "", None))
            self.assertEqual((saved()["accountKeyId"], saved()["cookie"]), (key_id, None))
            self.assertEqual(saved()["accountNotes"]["lan"]["v"], 2)
            self.assertFalse(app.transport_manager.can_move)

            another = keys.new_key()
            server.accounts["lan"]["keyId"] = keys.key_id(another)
            app._take_over_key(another, keys.key_id(another), data["cookie"])
            wait(lambda: len(connections) == 2, "connecting anew", 20)
            self.assertEqual(connections[1][0], keys.key_id(another))
            self.assertEqual(saved()["accountKey"], keys.b64u(another))

            app.logoff_and_exit()
            self.assertEqual([data[name] for name in ("accountKey", "accountKeyId", "cookie")], [None] * 3)
            self.assertNotIn("accountKey", saved())
            self.assertEqual(saved()["accountNotes"]["lan"]["replaced"], [key_id])
            self.assertEqual([one for one in server.sessions.values() if one["user"]], [])

        with mock.patch.object(application, "LoginForm", SignsItselfIn):
            self.run_app(app, use)

    def test_from_sign_in_to_quit(self):
        copy_as_another_program("trước khi mở app")
        server = FakeKeyServer().start()  # Says what kind of account it is.
        self.addCleanup(server.stop)
        server.add("lan", "mật khẩu")
        app, folder = self.new_app(server_url=server.url)
        data_file = os.path.join(folder.name, "DATA")

        # The server: the first password is refused, the second is right.
        tries = []

        def sign_in():
            tries.append(app.config.data["username"])
            if len(tries) == 1:
                return False, LoginFailure("bad_credentials"), None
            return True, "", {"JSESSIONID": "x"}

        app.request_manager.login = sign_in
        app.request_manager.get_csrf_token = lambda: ""
        app.request_manager.get_metadata = lambda: None
        sent = []

        def connect():
            app.transport_manager.active = app.stomp_manager
            app.stomp_manager.is_connected = True
            app.stomp_manager.clipboard_manager.on_copy(
                lambda payload, kind, is_current, content_size_bytes: sent.append(payload))
            return True, ""

        app.transport_manager.connect = connect
        errors_shown = []

        class SignsItselfIn(login.LoginForm):
            def __init__(self, *args, **options):
                super().__init__(*args, **options)
                self.username_var.set("lan")
                self.password_var.set("mật khẩu")
                self.after(100, self.login_button.invoke)

            def _show_error(self, message):
                super()._show_error(message)
                if message:
                    errors_shown.append(message)
                    self.after(100, self.login_button.invoke)

        questions, before_answer = [], []

        class AnswersItself(info.CustomDialog):
            """Presses "Save in a file" in the only dialog that has several buttons."""

            def __init__(self, message, **options):
                super().__init__(message, **options)
                if options.get("actions"):
                    questions.append(message)
                    with open(data_file) as source:
                        before_answer.append(source.read())
                    self.after(300, lambda: self._choose("file"))

        asked = threading.Event()

        def use(panel):
            history = app.history_service
            time.sleep(1)
            sent.clear()

            texts = lambda: [item["text"] for item in history.list()]
            copy_as_another_program("chép khi đang nối")
            wait(lambda: sent == ["chép khi đang nối"], "sending a copy")
            wait(lambda: texts()[:1] == ["chép khi đang nối"], "keeping a copy")

            panel._on_disconnect(None, None)
            copy_as_another_program("chép khi đã dừng")
            wait(lambda: texts()[:1] == ["chép khi đã dừng"], "keeping a copy while stopped")
            self.assertEqual(len(sent), 1)

            connect()
            item = next(item for item in history.list() if item["text"] == "chép khi đang nối")
            self.assertTrue(app.history_panel._answer({"op": "copy", "id": item["id"]}))
            wait(lambda: len(sent) == 2, "sending a copy made from the history")
            self.assertEqual(sent[1], "chép khi đang nối")
            wait(lambda: texts()[:2] == ["chép khi đang nối", "chép khi đã dừng"], "moving it to the top")

            answer = app.history_panel._answer
            app.history_panel._answer = lambda request: (asked.set(), answer(request))[1]
            panel._open_history()
            self.assertTrue(asked.wait(60), "the history window did not open")
            self.window = app.history_panel._process
            print("history kept on disk:", history.persistent)
            self.persistent = history.persistent

        with mock.patch.object(application, "LoginForm", SignsItselfIn), \
                mock.patch.object(application, "CustomDialog", AnswersItself):
            self.run_app(app, use)

        with open(data_file) as source:
            saved = json.load(source)
        if sys.platform == "win32":
            # Kept in Credential Manager without a question.
            self.assertEqual(questions, [])
            self.addCleanup(secret_storage.delete_password, secret_storage.backend(), saved["secret_ref"])
            self.assertIn("JSESSIONID", secret_storage.get_password(saved["secret_ref"]))
            self.assertNotIn("JSESSIONID", json.dumps(saved))
        else:
            # The Linux runner has no keyring: ask first, then use the file.
            self.assertEqual(questions, [i18n.STRINGS["vi"]["login_storage_question"]])
            self.assertNotIn("JSESSIONID", before_answer[0])
            self.assertEqual(saved["cookie"], {"JSESSIONID": "x"})
        self.assertEqual(tries, ["lan", "lan"])
        self.assertEqual(errors_shown, [i18n.STRINGS["vi"]["login_error.bad_credentials"]])
        self.assertFalse(self.window.is_alive(), "the history window outlived the app")
        monitor = sys.modules[type(app.stomp_manager.clipboard_manager).__module__].clipboard_monitor
        self.assertIsNone(monitor._clipboard_thread, "the clipboard monitor is still running")
        self.assertEqual(self.persistent, sys.platform == "win32")  # The Linux runner has no keyring.
        files = os.listdir(folder.name)
        self.assertEqual("CLIPBOARD_HISTORY" in files, self.persistent)
        for name in files:
            with open(os.path.join(folder.name, name), "rb") as saved:
                self.assertNotIn("chép khi".encode(), saved.read(), msg=name)


if __name__ == "__main__":
    unittest.main()
