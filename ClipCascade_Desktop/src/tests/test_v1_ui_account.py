"""The window that moves an account to a key of its own, and what signing in can ask (docs/v1/KEYS.md, sections 6, 8 and 10)."""
import sys
import threading
import time
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

import v1_support

v1_support.ensure_crypto()

from test_v1_ui import LOOKS, WindowCase, descendants, pump  # noqa: E402

import i18n  # noqa: E402
from account import keys  # noqa: E402
from account.sign_in import CANCELLED, Question  # noqa: E402
from core.config import Config  # noqa: E402
from gui.account_window import AccountWindow  # noqa: E402
from gui.login import LoginForm  # noqa: E402
from gui.tk_owner import get_gui_root  # noqa: E402
from utils.login_errors import LoginFailure  # noqa: E402

OLD, NEW = "mật khẩu cũ", "k7mvq2xw9thc4npz"


class App:
    """The other end of the pipe. Answers what the test has put into `answers`, or nothing yet."""

    def __init__(self):
        self.requests, self.answers, self.inbox, self.closed = [], [], [], False

    def send(self, request):
        self.requests.append(request)
        if self.answers:
            self.inbox.append({"reply": request["seq"], "value": self.answers.pop(0)})

    def poll(self):
        return bool(self.inbox)

    def recv(self):
        return self.inbox.pop(0)

    def close(self):
        self.closed = True


class TestAccountWindow(WindowCase):
    def open(self, *answers):
        self.app = App()
        self.app.answers += answers
        window = AccountWindow(self.app, tk.Tk())
        self.addCleanup(window.close)
        pump(window.root)
        return window

    def fill(self, window, current=OLD, new=NEW, again=None):
        for name, value in (("current", current), ("new", new), ("again", new if again is None else again)):
            window.fields.variables[name].set(value)

    def press(self, window, button=None):
        (button or window.main_button).invoke()
        pump(window.root, lambda: not self.app.inbox)
        pump(window.root)

    def shown(self, window):
        return [str(widget.cget("text")) for widget in descendants(window.root)
                if isinstance(widget, (ttk.Label, ttk.Button)) and widget.winfo_viewable()]

    def test_looks(self):
        for language, dark in LOOKS:
            look = self.look(language, dark)
            window = self.open()
            self.inspect(window.root, f"account-first-{look}", window.theme)
            window.fields.make_button.invoke()
            self.inspect(window.root, f"account-made-{look}", window.theme)
            self.fill(window, new="mật khẩu mới của mình")
            self.inspect(window.root, f"account-easy-to-mistype-{look}", window.theme)
            self.fill(window, new="ngắn")
            window.main_button.invoke()
            self.inspect(window.root, f"account-short-{look}", window.theme)
            self.assertLess(window.root.winfo_height(), window.root.winfo_screenheight() - 40)
            self.fill(window)
            window.main_button.invoke()
            window._say(i18n.t("account_making_key"), window.theme.muted)
            self.inspect(window.root, f"account-waiting-{look}", window.theme)
            for state in ("unknown", "elsewhere", "done"):
                window._answered({"state": state})
                self.inspect(window.root, f"account-{state}-{look}", window.theme)
            window._answered({"state": "failed", "text": str(LoginFailure("unreachable"))})
            self.inspect(window.root, f"account-failed-{look}", window.theme)
            window.close()

    def test_every_sentence_at_a_field_fits(self):
        for language in i18n.LANGUAGES:
            i18n.set_language(language)
            window = self.open()
            for key in i18n.STRINGS[language]:
                if key.startswith("account_field."):
                    window.fields.refuse("new", i18n.t(key))
                    pump(window.root)
                    label = window.fields.errors["new"]
                    self.assertLessEqual(label.winfo_reqwidth(), label.winfo_width(), key)
                    self.assertLessEqual(label.winfo_reqheight(), label.winfo_height(), key)
            window.close()

    def test_nothing_is_sent_before_the_fields_are_right(self):
        window = self.open()
        for current, new, again, field, word in (
                ("", NEW, NEW, "current", "missing"), (OLD, "ngắn", "ngắn", "new", "short"),
                (OLD, "Matkhau123456", "Matkhau123456", "new", "common"), (OLD, "x" * 201, "x" * 201, "new", "long"),
                ("một mật khẩu", "một mật khẩu", "", "new", "same"), (OLD, NEW, NEW + "x", "again", "different")):
            self.fill(window, current, new, again)
            self.press(window)
            self.assertIn(i18n.t(f"account_field.{word}"), self.shown(window))
            self.assertTrue(window.fields.entries[field].instate(["invalid"]))
            self.assertIs(window.root.focus_get(), window.fields.entries[field])
        self.assertEqual(self.app.requests, [])
        self.fill(window)
        self.assertNotIn(i18n.t("account_field.different"), self.shown(window), "gone with the next letter")

    def test_a_made_password_is_shown_and_goes_twice(self):
        window = self.open({"state": "done"})
        window.fields.variables["current"].set(OLD)
        self.press(window, window.fields.make_button)
        made = window.fields.variables["new"].get()
        self.assertIsNone(keys.refuse_new_password(made))
        self.assertEqual([window.fields.entries[name].cget("show") for name in ("current", "new", "again")], ["•", "", ""])
        self.press(window)
        self.assertEqual([(one["op"], one["current"], one["new"]) for one in self.app.requests], [("move", OLD, made)])
        self.assertIn(i18n.t("account_moved"), self.shown(window))
        self.assertNotIn(made, self.shown(window))
        self.assertEqual(window.fields.variables["new"].get(), "")
        self.press(window)
        self.assertTrue(self.app.closed)

    def test_one_press_is_one_try_and_the_wait_is_explained(self):
        window = self.open()
        self.fill(window)
        for _ in range(3):
            window.main_button.invoke()
            window._on_return(None)
        self.assertEqual(len(self.app.requests), 1)
        self.assertNotIn(i18n.t("account_making_key"), self.shown(window))
        pump(window.root, lambda: i18n.t("account_making_key") in self.shown(window), 3)
        self.app.inbox.append({"reply": self.app.requests[0]["seq"], "value": {"state": "field", "field": "current", "error": "wrong"}})
        pump(window.root, lambda: not window.busy)
        pump(window.root)
        self.assertNotIn(i18n.t("account_making_key"), self.shown(window))
        self.assertIn(i18n.t("account_field.wrong"), self.shown(window))
        self.assertEqual(window.fields.variables["new"].get(), NEW, "typed once is enough")

    def test_no_answer_and_then_it_did_not_work(self):
        window = self.open({"state": "unknown"}, {"state": "unknown"}, {"state": "failed", "text": "Mất mạng"})
        self.fill(window)
        self.press(window)
        self.assertIn(i18n.t("account_move_unknown"), self.shown(window))
        self.press(window)
        self.press(window)
        self.assertEqual([one["op"] for one in self.app.requests], ["move", "ask_again", "ask_again"])
        self.assertIn("Mất mạng", self.shown(window))
        self.assertIn(i18n.t("account_new_password"), self.shown(window), "the fields are there again")
        self.app.answers.append({"state": "done"})
        self.fill(window)
        self.press(window)
        self.assertIn(i18n.t("account_moved"), self.shown(window))

    def test_another_device_was_first(self):
        window = self.open({"state": "elsewhere"})
        self.fill(window)
        self.press(window)
        self.assertIn(i18n.t("account_moved_elsewhere"), self.shown(window))
        window.main_button.invoke()
        self.assertEqual(self.app.requests[-1]["op"], "sign_in")
        self.assertTrue(self.app.closed)


class TestQuestions(WindowCase):
    """In the sign-in window."""

    def form(self, *results, **values):
        self.config = Config(file_name=f"{self.folder}/DATA")
        self.config.data.update(server_url="http://192.168.1.50:8080", username="lan", **values)
        results, self.answers = list(results), []
        form = LoginForm(self.config, on_submit=lambda: results.pop(0),
                         on_answer=lambda value: (self.answers.append(value), results.pop(0))[1])
        self.addCleanup(lambda: form.winfo_exists() and form.close())
        form.password_var.set(OLD)
        form.login_button.invoke()
        pump(form, lambda: not form.busy)
        pump(form)
        return form

    def test_looks(self):
        for language, dark in LOOKS:
            look = self.look(language, dark)
            for question in (Question("older_way"), Question("first_on_http"), Question("new_key"),
                             Question("new_password"), Question("new_password", error="common"),
                             Question("new_password", failure=LoginFailure("unreachable"))):
                form = self.form(question)
                name = f"{question.kind}{'-again' if question.error else '-failed' if question.failure else ''}"
                self.inspect(form, f"question-{name}-{look}", form.theme)
                self.assertLess(form.winfo_height(), form.winfo_screenheight() - 40)
                form.close()
            form = self.form(None if False else CANCELLED)
            form.explain("account_changed")
            form._show_waiting(True)
            self.inspect(form, f"login-account-changed-{look}", form.theme)
            form.close()

    def test_a_quick_enter_does_not_give_the_password_away(self):
        for kind in ("older_way", "first_on_http"):
            form = self.form(Question(kind), CANCELLED)
            self.assertIs(form.focus_get(), form.no_button)
            form._on_return(None)
            pump(form, lambda: self.answers and not form.busy)
            pump(form)
            self.assertEqual(self.answers, [None])
            self.assertTrue(form.main_page.winfo_viewable())
            self.assertEqual(form.error_var.get(), "", "that was the person's own wish")
            form.close()

    def test_yes_goes_on_and_ends_the_window(self):
        form = self.form(Question("older_way"), None)
        form.yes_button.invoke()
        pump(get_gui_root(), lambda: not form.winfo_exists())
        self.assertEqual(self.answers, [True])

    def test_one_question_after_the_other(self):
        form = self.form(Question("new_password"), Question("new_password", error="same"), LoginFailure("bad_credentials"))
        fields = form.question_fields
        fields.variables["new"].set(OLD)
        fields.variables["again"].set(OLD)
        form.yes_button.invoke()
        self.assertEqual(self.answers, [], "the present password is refused here already")
        for number in range(2):
            fields = form.question_fields
            for name in ("new", "again"):
                fields.variables[name].set(NEW)
            form.yes_button.invoke()
            pump(form, lambda: len(self.answers) == number + 1 and not form.busy)
        self.assertEqual(self.answers, [NEW, NEW])
        self.assertIn(i18n.t("login_error.bad_credentials"), form.error_var.get())
        self.assertTrue(form.main_page.winfo_viewable())

    def test_closing_the_window_while_it_asks(self):
        form = self.form(Question("new_key"))
        form.on_quit()
        self.assertTrue(form.cancelled)
        self.assertEqual(self.answers, [], "the app itself signs out then")

    def test_what_has_no_effect_for_such_an_account_is_hidden(self):
        form = self.form(CANCELLED, accountNotes={"lan": {"v": 2, "replaced": []}, "minh": {"v": 1, "replaced": []}})
        form._toggle_extra_config()
        for name, there in (("lan", False), ("minh", True), ("ai đó", True), ("lan", False)):
            form.username_var.set(name)
            pump(form)
            for widget in (form.hash_rounds_entry, form.salt_entry):
                self.assertEqual(bool(widget.winfo_ismapped()), there, name)
        self.assertEqual(form.hash_rounds_var.get(), "664937", "kept, because another server may need it")


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(sys.platform.startswith("linux"), "about X11")
class TestClosedDialog(unittest.TestCase):
    def test_it_leaves_the_screen_though_tk_is_not_used_again(self):
        from Xlib import display

        from gui.info import CustomDialog

        def shown():
            screen = display.Display()
            try:
                tops = screen.screen().root.query_tree().children
                return [found.id for top in tops for found in (top, *top.query_tree().children)
                        if found.get_wm_name() == "ClipCascade" and found.get_attributes().map_state == 2]
            finally:
                screen.close()

        dialog = CustomDialog("xong", msg_type="success", timeout=700)
        seen = []
        looking = threading.Timer(0.4, lambda: seen.extend(shown()))
        looking.start()
        dialog.mainloop()
        looking.join()
        time.sleep(0.3)
        self.assertTrue(seen)
        self.assertEqual(shown(), [])
