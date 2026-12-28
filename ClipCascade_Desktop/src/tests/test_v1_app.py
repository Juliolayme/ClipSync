"""The whole desktop app with only the server replaced: sign in, copy, history, quit.

The clipboard, its monitor, the tray icon, the credential store and the history
window's own process are the real ones.
"""
import json
import os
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
from core import application  # noqa: E402
from gui import info, login, tk_owner  # noqa: E402
from utils import secret_storage  # noqa: E402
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
    def test_from_sign_in_to_quit(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.addCleanup(i18n.set_language, "en")
        # Quitting destroys the Tk root for good; the next test needs its own.
        self.addCleanup(setattr, tk_owner, "_gui_root", None)
        copy_as_another_program("trước khi mở app")

        patch = mock.patch.object(application, "get_program_files_directory", lambda: folder.name)
        patch.start()
        self.addCleanup(patch.stop)
        # A name of its own, so a real login on this computer is never touched.
        patch = mock.patch.object(secret_storage, "SERVICE", f"ClipCascade test {uuid.uuid4().hex}")
        patch.start()
        self.addCleanup(patch.stop)
        data_file = os.path.join(folder.name, "DATA")
        app = application.Application(mutex_identifier="clipcascade-test.lock")
        app.config.data.update(language="vi", cipher_enabled=False, hide_login_success_dialog=True)
        app.config.save()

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

        asked, problems = threading.Event(), []

        def use():
            try:
                history = app.history_service
                panel = None
                wait(lambda: getattr(app.stomp_manager, "sys_tray", None), "the tray")
                panel = app.stomp_manager.sys_tray
                wait(lambda: panel.icon._running, "the tray loop")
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
            except BaseException as error:
                problems.append(error)
            finally:
                if app.stomp_manager.sys_tray is not None:
                    app.stomp_manager.sys_tray._on_quit(None, None)

        with mock.patch.object(application, "LoginForm", SignsItselfIn), \
                mock.patch.object(application, "CustomDialog", AnswersItself):
            user = threading.Thread(target=lambda: (wait(lambda: app.history_service, "the app"), use()), daemon=True)
            user.start()
            app.run()
        user.join(10)
        if problems:
            raise problems[0]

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
