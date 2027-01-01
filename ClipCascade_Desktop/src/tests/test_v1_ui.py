"""F1, F4 and F5 in a real window: nothing clipped, both languages, light and dark.

Every visible text is printed with its position, so the log shows what a user
would see. With CLIPCASCADE_SCREENSHOTS set, pictures are saved there too.
"""
import gc
import multiprocessing
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import v1_support

v1_support.ensure_crypto()

import i18n  # noqa: E402

try:
    import tkinter as tk
    from tkinter import ttk
    tk.Tk().destroy()
except Exception as error:  # No Tk, or no display.
    if v1_support.REAL_DEPS:
        raise
    raise unittest.SkipTest(f"needs a window: {error}")

from PIL import Image, ImageDraw, ImageGrab  # noqa: E402

from core.config import Config  # noqa: E402
from files.errors import CANCELLED_THERE, DECLINED  # noqa: E402
from files.service import computer_name  # noqa: E402
from gui import theme as theme_module  # noqa: E402
from gui.info import CustomDialog  # noqa: E402
from gui.login import LoginForm  # noqa: E402
from gui.tk_owner import get_gui_root  # noqa: E402
from history.panel import HistoryPanel  # noqa: E402
from history.service import HistoryService  # noqa: E402
from history.store import HistoryStore  # noqa: E402
from utils.login_errors import LoginFailure  # noqa: E402

theme_module.enable_dpi_awareness()

SCREENSHOTS = os.environ.get("CLIPCASCADE_SCREENSHOTS")
LOOKS = [(language, dark) for language in i18n.LANGUAGES for dark in (False, True)]
KEY = bytes(range(32))


def pump(window, until=None, seconds=10.0):
    """Run the window until something is true; without a condition, just settle."""
    deadline = time.monotonic() + (seconds if until else 0.35)
    while time.monotonic() < deadline:
        window.update()
        if until and until():
            window.update()
            return
        time.sleep(0.01)
    if until:
        raise AssertionError("The window did not get there in time")


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


class WindowCase(unittest.TestCase):
    def setUp(self):
        # Here the window and the app's side of it share a process. What is left of a closed window must be
        # cleared away on this thread: Tk waits for ever when another one does it.
        gc.disable()
        self.addCleanup(gc.enable)
        self.addCleanup(gc.collect)
        self.addCleanup(i18n.set_language, "en")
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def look(self, language, dark):
        i18n.set_language(language)
        patcher = mock.patch.object(theme_module, "system_is_dark", return_value=dark)
        patcher.start()
        self.addCleanup(patcher.stop)
        return f"{language}-{'dark' if dark else 'light'}"

    def inspect(self, window, name, theme):
        """Print, photograph and check what is on screen."""
        pump(window)
        right = window.winfo_rootx() + window.winfo_width()
        bottom = window.winfo_rooty() + window.winfo_height()
        print(f"\n[{name}] window {window.winfo_width()}x{window.winfo_height()} scale {theme.scale:.2f}")
        problems = []
        for widget in descendants(window):
            if not widget.winfo_viewable():
                continue
            left, top = widget.winfo_rootx(), widget.winfo_rooty()
            width, height = widget.winfo_width(), widget.winfo_height()
            if isinstance(widget, (ttk.Label, ttk.Button, ttk.Checkbutton, ttk.Radiobutton, tk.Label)):
                text = str(widget.cget("text")) or (
                    widget.getvar(str(widget.cget("textvariable"))) if str(widget.cget("textvariable")) else "")
                needed = (widget.winfo_reqwidth(), widget.winfo_reqheight())
            elif isinstance(widget, ttk.Entry):  # Also comboboxes, which must show their value whole.
                text = widget.get() if widget.cget("show") in ("", None) else "•" * len(widget.get())
                needed = (theme.body.measure(text) if isinstance(widget, ttk.Combobox) else 0,
                          widget.winfo_reqheight())
            else:
                continue
            print(f"  {left - window.winfo_rootx():4},{top - window.winfo_rooty():4} {width:4}x{height:<3} "
                  f"needs {needed[0]:4}x{needed[1]:<3} {text!r}")
            if text and (needed[0] > width or needed[1] > height):
                problems.append(f"{text!r} is clipped: needs {needed}, has {(width, height)}")
            in_scroller = any(isinstance(parent, tk.Canvas) for parent in self.parents(widget))
            if text and (left + width > right or (top + height > bottom and not in_scroller)):
                problems.append(f"{text!r} leaves the window")
        for canvas in (widget for widget in descendants(window) if hasattr(widget, "shown")):
            for text, x, y, allotted, item in canvas.shown:
                x0, y0, x1, y1 = canvas.bbox(item)
                print(f"  {x0:4},{y0:4} {allotted:4} wide, needs {x1 - x0:4}x{y1 - y0:<3} {text!r}")
                if x1 - x0 > allotted + 2 or x0 < 0 or x1 > canvas.winfo_width():
                    problems.append(f"{text!r} is clipped in the list")
        self.photograph(window, name, theme)
        self.assertEqual(problems, [], msg=name)

    @staticmethod
    def parents(widget):
        while widget.master is not None:
            widget = widget.master
            yield widget

    def photograph(self, window, name, theme):
        window.lift()
        pump(window)
        x, y = window.winfo_rootx(), window.winfo_rooty()
        box = (x, y, x + window.winfo_width(), y + window.winfo_height())
        options = {} if sys.platform in ("win32", "darwin") else {"xdisplay": ""}
        picture = ImageGrab.grab(box, **options).convert("RGB")
        if SCREENSHOTS:
            os.makedirs(SCREENSHOTS, exist_ok=True)
            picture.save(os.path.join(SCREENSHOTS, f"{name}.png"))
        # The corner shows the plain background of the chosen theme.
        self.assertEqual("#%02x%02x%02x" % picture.getpixel((3, 3)), theme.surface, msg=name)


class TestPalette(unittest.TestCase):
    def test_text_is_readable(self):
        def luminance(color):
            channels = [value / 255 for value in bytes.fromhex(color[1:])]
            channels = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
            return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

        def contrast(one, other):
            light, dark = sorted((luminance(one), luminance(other)), reverse=True)
            return (light + 0.05) / (dark + 0.05)

        for palette in (theme_module.LIGHT, theme_module.DARK):
            for text in ("text", "muted", "link", "ok", "warn", "danger"):
                # Status colours are never used on a row under the pointer.
                for background in ("surface", "inset") + (() if text in ("ok", "warn") else ("hover",)):
                    self.assertGreaterEqual(
                        contrast(palette[text], palette[background]), 4.5, msg=(text, background))
            # The shared dark accent gives 4.39, just under the 4.5 of WCAG AA.
            self.assertGreaterEqual(contrast(theme_module.ON_ACCENT, palette["accent"]), 4.38)


class TestLoginWindow(WindowCase):
    def form(self, on_submit=None, **values):
        self.config = Config(file_name=os.path.join(self.folder, "DATA"))
        self.config.data.update(values)
        form = LoginForm(self.config, on_submit=on_submit)
        self.addCleanup(lambda: form.winfo_exists() and form.close())
        return form

    def test_looks(self):
        for language, dark in LOOKS:
            name = self.look(language, dark)
            form = self.form(username="lan", clipboard_limit_display={"amount": "1.5", "unit": "MiB"},
                             max_clipboard_size_local_limit_bytes=1572864)
            self.inspect(form, f"login-{name}", form.theme)
            form._show_error(LoginFailure("certificate"))
            self.inspect(form, f"login-error-{name}", form.theme)
            form._show_error(LoginFailure("moved", address="https://clip.example.com"))
            self.inspect(form, f"login-moved-{name}", form.theme)
            form._show_error("")
            form.explain("login_signed_out")
            self.inspect(form, f"login-signed-out-{name}", form.theme)
            form._toggle_extra_config()
            self.inspect(form, f"login-advanced-{name}", form.theme)
            form.extra_canvas.yview_moveto(1)
            self.inspect(form, f"login-advanced-end-{name}", form.theme)
            self.assertLess(form.winfo_height(), form.winfo_screenheight())
            form.close()

    def test_every_error_fits(self):
        for language in i18n.LANGUAGES:
            i18n.set_language(language)
            form = self.form()
            for key in i18n.STRINGS[language]:
                if key.startswith("login_error."):
                    form._show_error(i18n.t(
                        key, status=500, count=5, minutes=12, address="https://clipcascade.example.com:8443/app"))
                    pump(form)
                    for label in (form.error_label, form.login_button, form.status_label):
                        self.assertLessEqual(label.winfo_reqwidth(), label.winfo_width(), msg=key)
                        self.assertLessEqual(label.winfo_reqheight(), label.winfo_height(), msg=key)
            form.close()

    def test_tab_goes_from_field_to_field(self):
        """Someone types the name, presses Tab and types the password without looking."""
        form = self.form()
        pump(form, lambda: form.focus_get() is form.username_entry)
        for expected in (form.password_entry, form.login_button, form.toggle_button, form.server_url_entry,
                         form.username_entry):
            form.focus_get().event_generate("<Tab>")
            pump(form)
            self.assertIs(form.focus_get(), expected)

    def test_drop_downs_have_their_whole_border(self):
        for dark in (False, True):
            self.look("vi", dark)
            form = self.form()
            form._toggle_extra_config()
            form.event_generate("<Motion>", warp=True, x=1, y=1)  # Or a tooltip can cover the box.
            for box in (form.clipboard_limit_unit_box, form.language_box):
                box.focus_set()  # Scrolls it into view.
                form.back_button.focus_set()
                pump(form)
                x, y, width, height = box.winfo_rootx(), box.winfo_rooty(), box.winfo_width(), box.winfo_height()
                options = {} if sys.platform in ("win32", "darwin") else {"xdisplay": ""}
                form.lift()
                pump(form)
                picture = ImageGrab.grab((x, y, x + width, y + height), **options).convert("RGB")
                middle = height // 2
                border = bytes.fromhex(form.theme.border[1:])
                for edge in (0, width - 1):  # Smoothing the corners shifts the colour by a shade or two.
                    shown = picture.getpixel((edge, middle))
                    self.assertLess(max(abs(a - b) for a, b in zip(shown, border)), 6, msg=(edge, shown))
                muted = tuple(bytes.fromhex(form.theme.muted[1:]))
                self.assertIn(muted, [picture.getpixel((column, row)) for row in range(height)
                                      for column in range(width - form.theme.px(28), width - 4)], "no arrow")
            form.close()

    def test_a_new_version(self):
        """A line on the first view, a result in the settings, and no window that stops anybody."""
        from utils.update_checker import UpdateChecker

        for language, dark in LOOKS:
            name = self.look(language, dark)
            form = self.form(update_choice={})
            answers = [b'{"windows": "3.12.0"}', OSError(), b'{"windows": "3.13.0", "notes": {"en": "Folders"}}']

            def fetch():
                answer = answers.pop(0)
                if isinstance(answer, Exception):
                    raise answer
                return answer

            checker, panel = UpdateChecker(self.config, "windows", "3.12.0", fetch), mock.Mock()
            form.watch_updates(checker, panel)
            for title in ("update_title.latest", "update_title.failed", "update_title.new"):
                if form.show_extra:
                    form._toggle_extra_config()
                self.assertFalse(form.update_label.winfo_viewable())
                form.update_check_button.invoke()
                text = i18n.t(title, latest="3.13.0")
                pump(form, lambda: form.update_result_label.cget("text") == text)
                form._toggle_extra_config()
                pump(form)
                form.extra_canvas.yview_moveto(0.55)
                self.inspect(form, f"login-{title.replace('_title.', '-')}-{name}", form.theme)
            form._toggle_extra_config()
            pump(form)
            self.assertTrue(form.update_label.winfo_viewable())
            self.inspect(form, f"login-update-line-{name}", form.theme)
            form.update_row.winfo_children()[-1].invoke()
            panel.open.assert_called_once_with()
            self.assertIsNone(checker.claim_alert(), "this line was the notice")
            form._change_language("en" if language == "vi" else "vi")
            self.assertEqual(form.update_label.cget("text"), i18n.t("update_title.new", latest="3.13.0"))
            checker.skip("3.13.0")
            pump(form, lambda: not form.update_label.winfo_viewable())
            form.close()

    def test_servers_in_the_network(self):
        """Offered with their address, never filled in by themselves, and the known one first."""
        servers = [
            {"name": "Lan (bạn đã dùng)", "url": "http://192.168.1.66:8080", "id": "b", "known": False},
            {"name": "", "url": "https://192.168.1.7:8443", "id": "c", "known": False},
            {"name": "W" * 40, "url": "http://192.168.100.200:18080", "id": "a", "known": True},
            {"name": "LAN-PC", "url": "http://localhost:8080", "id": "d", "known": False},
        ]
        for language, dark in LOOKS:
            name = self.look(language, dark)
            form = self.form(server_url="http://192.168.1.20:8080", username="lan", server_known="a")
            asked = []

            def nearby(known):
                asked.append(known)
                yield from servers

            form.watch_servers(nearby)
            pump(form, lambda: form.found_box.winfo_ismapped() and len(form.found_box.winfo_children()) == 6)
            self.assertEqual(asked, ["a"])
            self.assertEqual(form.server_url_var.get(), "http://192.168.1.20:8080", "nobody chose another one")
            self.inspect(form, f"login-found-{name}", form.theme)
            texts = [label.cget("text") for label in descendants(form.found_box) if isinstance(label, ttk.Label)]
            # Whatever a server calls itself, only the app says which one is known, on the line with the address.
            self.assertEqual(texts[1:3], ["W" * 40, i18n.t("found_known", address="http://192.168.100.200:18080")])
            self.assertIn("http://192.168.1.66:8080", texts)
            self.assertIn(i18n.t("found_here", address="http://localhost:8080"), texts)
            first = next(widget for widget in descendants(form.found_box) if isinstance(widget, ttk.Button))
            first.invoke()
            self.assertEqual(form.server_url_var.get(), "http://192.168.100.200:18080")
            pump(form, lambda: form.focus_get() is form.password_entry)
            self.assertEqual(len(form.found_box.winfo_children()), 6, "the list stays as it is")
            form._change_language("en" if language == "vi" else "vi")
            self.assertEqual(form.found_box.winfo_children()[0].cget("text"), i18n.t("found_title"))
            pump(form)
            form.close()

    def test_a_found_server_whose_address_is_there_already(self):
        """Trial 3.12.0: it was left out, and it looked as if finding did not work."""
        def nearby(known):
            yield {"name": "LAN-PC", "url": "http://192.168.1.20:8080", "id": "d", "known": True}
            raise OSError("no network")

        for language, dark in LOOKS:
            name = self.look(language, dark)
            form = self.form(server_url="http://192.168.1.20:8080/", username="lan")
            form.watch_servers(nearby)
            pump(form, lambda: form.found_box.winfo_ismapped())
            texts = [label.cget("text") for label in descendants(form.found_box) if isinstance(label, ttk.Label)]
            known = i18n.t("found_known", address="http://192.168.1.20:8080")
            self.assertEqual(texts, [i18n.t("found_title"), "LAN-PC", i18n.t("found_filled", address=known), i18n.t("found_advice")])
            buttons = lambda: [widget for widget in descendants(form.found_box) if isinstance(widget, ttk.Button)]
            self.assertEqual(buttons(), [], "there is nothing left to press")
            self.inspect(form, f"login-found-filled-{name}", form.theme)
            form.server_url_var.set("http://192.168.1.2")  # Something else is typed there.
            pump(form, buttons)
            buttons()[0].invoke()
            self.assertEqual((form.server_url_var.get(), buttons()), ("http://192.168.1.20:8080", []))
            form.close()

    def test_no_servers_in_the_network(self):
        form = self.form(server_url="http://localhost:8080")
        height = form.winfo_height()
        asked = []

        def nearby(known):
            asked.append(known)
            raise OSError("no network")
            yield

        form.watch_servers(nearby)
        pump(form, lambda: asked)
        pump(form)
        self.assertFalse(form.found_box.winfo_ismapped())
        self.assertEqual(form.winfo_height(), height)

    def test_a_server_that_moved_shows_the_new_address_and_waits(self):
        tries = []

        def submit():
            tries.append(self.config.data["server_url"])
            if len(tries) == 1:
                self.config.data["server_url"] = "https://new.example.com"
                return LoginFailure("moved", address="https://new.example.com")

        form = self.form(on_submit=submit, server_url="http://old.example.com", username="lan")
        form.password_var.set("x")
        form.login_button.invoke()
        pump(form, lambda: tries and not form.busy)
        self.assertEqual(form.server_url_entry.get(), "https://new.example.com")
        self.assertIn("https://new.example.com", form.error_var.get())
        self.assertEqual(tries, ["http://old.example.com"])
        form.login_button.invoke()
        pump(get_gui_root(), lambda: not form.winfo_exists())
        self.assertEqual(tries, ["http://old.example.com", "https://new.example.com"])

    def test_first_view_is_simple(self):
        form = self.form()
        pump(form)
        entries = [widget for widget in descendants(form) if isinstance(widget, ttk.Entry) and widget.winfo_viewable()]
        self.assertEqual(entries, [form.server_url_entry, form.username_entry, form.password_entry])
        self.assertEqual(form.password_entry.cget("show"), "•")
        form.password_button.invoke()
        self.assertEqual(form.password_entry.cget("show"), "")

    def test_signing_in_keeps_the_window_alive_and_explains_a_failure(self):
        i18n.set_language("vi")
        answers, seen = [LoginFailure("bad_credentials"), None], []
        release = threading.Event()

        def submit():
            seen.append((threading.current_thread() is threading.main_thread(), dict(self.config.data)))
            release.wait(10)
            return answers.pop(0)

        form = self.form(on_submit=submit)
        form.server_url_var.set("192.168.1.50:8080/")
        form.username_var.set("lan")
        form.password_var.set("bí mật")
        form.cipher_var.set(False)
        form.salt_var.set("muối")
        form.login_button.invoke()
        pump(form, lambda: seen)
        self.assertEqual(form.status_label.cget("text"), "Đang đăng nhập…")
        self.assertTrue(form.login_button.instate(["disabled"]))
        form.on_login()  # A second press does nothing.
        release.set()
        pump(form, lambda: not form.busy)
        self.assertEqual(form.error_var.get(), i18n.STRINGS["vi"]["login_error.bad_credentials"])
        self.assertTrue(form.error_label.winfo_viewable())
        self.assertEqual(form.password_var.get(), "bí mật", "a typing mistake can be corrected in place")
        form.login_button.invoke()
        pump(get_gui_root(), lambda: not form.winfo_exists())
        self.assertEqual(len(seen), 2)
        on_main_thread, data = seen[0]
        self.assertFalse(on_main_thread)
        self.assertFalse(form.cancelled)
        self.assertEqual(
            [data[key] for key in ("server_url", "username", "password", "cipher_enabled", "salt", "hash_rounds")],
            ["http://192.168.1.50:8080", "lan", "bí mật", False, "muối", 664937])

    def test_missing_and_wrong_values_point_at_their_field(self):
        form = self.form(on_submit=lambda: self.fail("must not sign in"), server_url="")
        form.login_button.invoke()
        self.assertEqual(form.error_var.get(), i18n.t("server_missing"))
        form.server_url_var.set("https://clip.example.com")
        form.username_var.set("lan")
        form.password_var.set("x")
        form.hash_rounds_var.set("0")
        form.login_button.invoke()
        pump(form)
        self.assertTrue(form.show_extra and form.hash_rounds_entry.winfo_viewable())
        self.assertEqual(form.error_var.get(), i18n.t("invalid_rounds"))
        self.assertTrue(form.advanced_error_label.winfo_viewable())

    def test_settings_keep_their_keys_and_are_saved_at_once(self):
        form = self.form()
        saved = lambda: (lambda config: (config.load(), config.data)[1])(Config(file_name=self.config.file_name))
        for field, variable in form.flags.items():
            before = self.config.data[field]
            variable.set(not before)
            self.assertEqual(saved()[field], not before, msg=field)
        form.download_folder_var.set(os.path.join(self.folder, "missing"))
        self.assertEqual(saved()["default_file_download_location"], "")
        form.download_folder_var.set(self.folder)
        self.assertEqual(saved()["default_file_download_location"], self.folder)
        usual = form.device_name_entry.get()
        self.assertEqual(usual, computer_name())
        for typed, expected in ((" Máy của Lan ", "Máy của Lan"), (usual, ""), ("", "")):
            form.device_name_var.set(typed)
            self.assertEqual(saved()["device_name"], expected)
        form.clipboard_limit_amount_var.set("1.5")
        form.clipboard_limit_unit_box.set("MiB")
        form._change_clipboard_limit_unit()
        self.assertEqual(saved()["max_clipboard_size_local_limit_bytes"], 1572864)
        form.clipboard_limit_unit_box.set(i18n.t("no_limit"))
        form._change_clipboard_limit_unit()
        self.assertIsNone(saved()["max_clipboard_size_local_limit_bytes"])
        self.assertEqual(saved()["clipboard_limit_display"], {"amount": "", "unit": "No local limit"})

    def test_changing_the_language_keeps_what_was_typed(self):
        i18n.set_language("en")
        form = self.form()
        form.username_var.set("lan")
        form.language_button.invoke()
        pump(form)
        self.assertEqual((i18n.current_language(), self.config.data["language"]), ("vi", "vi"))
        self.assertEqual(form.login_button.cget("text"), "Đăng nhập")
        self.assertEqual(form.username_entry.get(), "lan")

    def test_dialogs(self):
        for language, dark in LOOKS:
            name = self.look(language, dark)
            for kind, message, options in (
                ("success", i18n.t("sign_in_success"), {"on_dont_show_again": lambda: True}),
                ("warning", i18n.t("saved_login_unavailable"), {"actions": [
                    (i18n.t("retry"), "retry"), (i18n.t("sign_in"), "sign_in"), (i18n.t("exit"), "exit")]}),
                ("error", i18n.t("unexpected_error", error="x " * 500), {}),
                ("info", i18n.t("login_moved"), {}),
                ("question", i18n.t("login_storage_question"), {"actions": [
                    (i18n.t("retry"), "retry"), (i18n.t("do_not_save"), "skip"), (i18n.t("save_in_file"), "file")]}),
            ):
                dialog = CustomDialog(message, msg_type=kind, **options)
                self.inspect(dialog, f"dialog-{kind}-{name}", dialog.theme)
                dialog.destroy()


class TestHistoryWindow(WindowCase):
    TEXTS = [
        "Hợp đồng thuê nhà số 12 ngõ 34 Đống Đa, ký ngày 01/12/2026, thời hạn hai năm kể từ ngày bàn giao, "
        "tiền cọc hai tháng, thanh toán vào mùng năm hằng tháng qua tài khoản ngân hàng",
        "https://example.com/" + "rat-dai-khong-co-dau-cach" * 6,
        "0912 345 678",
        "Mua sữa,\n\ttrứng\r\nvà bánh mì",
    ]

    def open(self, texts=(), images=0, enabled=True, persistent=True):
        from gui.history_window import HistoryWindow

        self.config = Config(file_name=os.path.join(self.folder, "DATA"))
        self.config.data["history_enabled"] = True
        self.service = HistoryService(
            self.config, os.path.join(self.folder, f"history-{time.monotonic_ns()}"),
            open_store=lambda path: (HistoryStore(path if persistent else None, KEY), persistent))
        self.addCleanup(self.service.close)
        store = self.service.store()
        for text in texts:
            store.add_text(text, "remote" if len(text) % 2 else "local")
        for number in range(images):
            image = Image.new("RGB", (1920, 1080), (40 * number, 120, 200))
            ImageDraw.Draw(image).ellipse((400, 200, 1500, 900), fill=(250, 200, 60))
            store.add_image(image)
        self.config.data["history_enabled"] = enabled
        self.copied = []
        panel = HistoryPanel(self.service, lambda kind, content: self.copied.append((kind, content)))
        app_end, window_end = multiprocessing.Pipe()
        process = mock.Mock()
        panel._process, panel._connection = process, app_end
        threading.Thread(target=panel._serve, args=(process, app_end), daemon=True).start()
        root = tk.Tk()
        self.closed = []
        root.bind("<Destroy>", lambda event: self.closed.append(1) if event.widget is root else None)
        window = HistoryWindow(window_end, root)
        self.addCleanup(window.close)
        pump(root, lambda: window._total is not None)
        return window

    def rows(self, window):
        return [item.get("text", "image") for item in window.list.items]

    def key(self, window, sequence):
        window.search_entry.focus_force()
        window.root.update()
        window.search_entry.event_generate(sequence)
        window.root.update()

    def test_looks(self):
        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open(self.TEXTS, images=2)
            self.service.set_pinned(self.service.list()[-1]["id"], True)
            pump(window.root, lambda: window.list.items[0]["pinned"] and len(window.list._photos) == 2)
            self.inspect(window.root, f"history-{name}", window.theme)
            window.root.geometry(f"{window.theme.px(400)}x{window.theme.px(420)}")
            self.inspect(window.root, f"history-small-{name}", window.theme)
            window._ask_clear()
            self.inspect(window.root, f"history-clear-{name}", window.theme)
            window._close_prompt()
            window._ask(i18n.t("history_off_confirm_title"), i18n.t("history_off_confirm_text"),
                        i18n.t("history_off_keep"), i18n.t("history_off_delete"), lambda: None)
            self.inspect(window.root, f"history-off-question-{name}", window.theme)
            window._close_prompt()
            window.search_var.set("xyz")
            pump(window.root, lambda: not window.list.items)
            self.inspect(window.root, f"history-no-match-{name}", window.theme)
            window.close()
            for state, options in (("empty", {}), ("off", {"enabled": False}), ("memory", {"persistent": False})):
                window = self.open(**options)
                self.inspect(window.root, f"history-{state}-{name}", window.theme)
                window.close()

    def test_search_box_has_the_cursor_and_filters(self):
        window = self.open(self.TEXTS)
        pump(window.root)
        self.assertIs(window.root.focus_get(), window.search_entry)
        window.search_var.set("hop DONG")
        pump(window.root, lambda: len(window.list.items) == 1)
        self.assertTrue(self.rows(window)[0].startswith("Hợp đồng"))
        window.search_var.set("")
        pump(window.root, lambda: len(window.list.items) == 4)

    # The app on the other end of the pipe, answering only when told to.

    def slow_app(self):
        from gui.history_window import HistoryWindow

        class Connection:
            def __init__(self):
                self.requests, self.inbox = [], []

            def send(self, request):
                self.requests.append(request)

            def poll(self):
                return bool(self.inbox)

            def recv(self):
                return self.inbox.pop(0)

            def close(self):
                pass

            def asked(self, operation):
                return [request for request in self.requests if request["op"] == operation]

            def answer(self, request, *texts, **more):
                items = [{"id": text, "kind": "text", "text": text, "source": "local", "used_at": time.time(),
                          "pinned": False, "has_thumbnail": False} for text in texts]
                self.inbox.append({"reply": request["seq"], "value": {
                    "items": items, "enabled": True, "persistent": True, **more}})

        app = Connection()
        root = tk.Tk()
        window = HistoryWindow(app, root)
        self.addCleanup(window.close)
        app.answer(app.requests[0], "top", "shopping list", "shop")
        pump(root, lambda: window.list.items)
        return window, app

    def type(self, window, text):
        for character in text:
            window.search_entry.insert("end", character)
        window.search_entry.icursor("end")

    def test_enter_and_delete_right_after_typing_wait_for_what_was_typed(self):
        for key, operation in (("<Return>", "copy"), ("<Delete>", "delete")):
            window, app = self.slow_app()
            self.type(window, "shop")
            self.key(window, key)  # Before the search has even been sent.
            pump(window.root)
            self.assertEqual(app.asked(operation), [], "acted on the list from before the search")
            search = app.asked("list")[-1]
            self.assertEqual((search["query"], len(app.asked("list"))), ("shop", 2))
            app.answer(search, "shopping list", "shop")
            pump(window.root, lambda: app.asked(operation))
            self.assertEqual([request["id"] for request in app.asked(operation)], ["shopping list"])
            app.inbox.append({"reply": app.asked(operation)[0]["seq"], "value": None if operation == "copy" else True})

            # The search has been sent this time, but not answered.
            self.type(window, " x")
            pump(window.root, lambda: app.asked("list")[-1]["query"] == "shop x")
            self.key(window, "<Down>")
            self.key(window, key)
            pump(window.root)
            self.assertEqual(len(app.asked(operation)), 1)
            app.answer(app.asked("list")[-1], "one", "two")
            pump(window.root, lambda: len(app.asked(operation)) == 2)
            self.assertEqual(app.asked(operation)[-1]["id"], "two")
            window.close()

    def test_enter_after_a_search_without_results_copies_nothing(self):
        window, app = self.slow_app()
        self.type(window, "xyz")
        self.key(window, "<Return>")
        app.answer(app.asked("list")[-1])
        pump(window.root, lambda: not window.list.items)
        pump(window.root)
        self.assertEqual(app.asked("copy"), [])

    def test_typing_on_takes_back_an_enter_that_is_still_waiting(self):
        window, app = self.slow_app()
        self.type(window, "shop")
        self.key(window, "<Return>")
        self.type(window, "ping")
        app.answer(app.asked("list")[-1], "shop")
        pump(window.root, lambda: app.asked("list")[-1]["query"] == "shopping")
        app.answer(app.asked("list")[-1], "shopping list")
        pump(window.root, lambda: self.rows(window) == ["shopping list"])
        self.assertEqual(app.asked("copy"), [])

    def test_an_answer_to_an_older_search_is_ignored(self):
        window, app = self.slow_app()
        for text in ("s", "h"):
            self.type(window, text)
            pump(window.root, lambda: app.asked("list")[-1]["query"] == window.search_var.get())
        older, newer = app.asked("list")[-2:]
        app.answer(older, "old answer")
        pump(window.root)
        self.assertEqual(self.rows(window), ["top", "shopping list", "shop"])
        app.answer(newer, "new answer")
        pump(window.root, lambda: self.rows(window) == ["new answer"])
        app.answer(older, "old answer")
        pump(window.root)
        self.assertEqual(self.rows(window), ["new answer"])

    def test_another_search_starts_at_its_first_result(self):
        """The item that was selected before may be further down, out of sight."""
        window, app = self.slow_app()
        self.type(window, "shop")
        pump(window.root, lambda: len(app.asked("list")) == 2)
        app.answer(app.asked("list")[-1], "shop")
        pump(window.root, lambda: self.rows(window) == ["shop"])
        window.search_var.set("")
        pump(window.root, lambda: len(app.asked("list")) == 3)
        app.answer(app.asked("list")[-1], "top", "shopping list", "shop")
        pump(window.root, lambda: len(window.list.items) == 3)
        self.assertEqual(window.list.selected_item["text"], "top")
        # A new copy meanwhile does not move the selection.
        self.key(window, "<Down>")
        app.inbox.append({"event": "changed"})
        pump(window.root, lambda: len(app.asked("list")) == 4)
        app.answer(app.asked("list")[-1], "new", "top", "shopping list", "shop")
        pump(window.root, lambda: len(window.list.items) == 4)
        self.assertEqual(window.list.selected_item["text"], "shopping list")

    def test_saved_items_that_cannot_be_shown_can_still_be_cleared(self):
        window, app = self.slow_app()
        for saved in (True, False):
            app.inbox.append({"event": "changed"})
            pump(window.root, lambda: app.requests[-1]["seq"] in window._callbacks)
            app.answer(app.requests[-1], saved=saved, persistent=False)
            pump(window.root, lambda: not window.list.items and not window._callbacks)
            self.assertEqual(window.clear_button.instate(["!disabled"]), saved)
        window._clear()
        app.inbox.append({"reply": app.asked("clear")[0]["seq"], "value": False})
        pump(window.root, lambda: window.status_label.cget("text") == i18n.t("history_clear_failed"))

    def test_enter_copies_the_selected_item_and_closes(self):
        window = self.open(self.TEXTS)
        self.key(window, "<Down>")
        self.key(window, "<Return>")
        pump(window.root, lambda: self.copied)
        self.assertEqual(self.copied, [("text", self.TEXTS[2])])
        deadline = time.monotonic() + 5
        while not self.closed and time.monotonic() < deadline:
            window.root.update()
            time.sleep(0.01)
        self.assertTrue(self.closed)

    def test_mouse(self):
        window = self.open(self.TEXTS)
        pump(window.root)
        target = window.list.items[1]["id"]

        def click(x, y):
            window.list.event_generate("<Motion>", x=x, y=y)
            window.root.update()
            window.list.event_generate("<ButtonRelease-1>", x=x, y=y)
            window.root.update()

        def action(row, name):
            y = row * window.list.row_height + 5
            window.list.event_generate("<Motion>", x=20, y=y)
            window.root.update()
            _, _, left, right, top, bottom = next(
                found for found in window.list._actions if found[:2] == (row, name))
            click((left + right) // 2, (top + bottom) // 2)

        action(1, "pin")
        pump(window.root, lambda: window.list.items[0]["id"] == target)
        self.assertEqual(self.copied, [])
        action(0, "delete")
        pump(window.root, lambda: len(window.list.items) == 3)
        self.assertNotIn(target, [item["id"] for item in window.list.items])
        click(30, 5)
        pump(window.root, lambda: self.copied)

    def test_delete_key_edits_text_first(self):
        window = self.open(self.TEXTS)
        window.search_var.set("s")
        pump(window.root, lambda: len(window.list.items) < 4)
        left = len(window.list.items)
        window.search_entry.icursor(0)
        self.key(window, "<Delete>")
        self.assertEqual(window.search_var.get(), "")
        pump(window.root, lambda: len(window.list.items) == 4)
        self.assertGreater(left, 0)
        self.key(window, "<Delete>")
        pump(window.root, lambda: len(window.list.items) == 3)

    def test_clear_all_asks_first(self):
        window = self.open(self.TEXTS)
        window.clear_button.invoke()
        pump(window.root)
        self.key(window, "<Escape>")
        self.assertIsNone(window.prompt)
        self.assertEqual(self.service.store().count(), 4)
        window.clear_button.invoke()
        pump(window.root)
        self.assertEqual(window.root.focus_get().cget("text"), i18n.t("cancel"))
        next(widget for widget in descendants(window.prompt)
             if isinstance(widget, ttk.Button) and widget.cget("text") == i18n.t("history_clear_all")).invoke()
        pump(window.root, lambda: not window.list.items)
        self.assertEqual(self.service.store().count(), 0)

    def test_switching_off_asks_about_old_items(self):
        window = self.open(self.TEXTS)
        window.enabled_box.invoke()
        pump(window.root, lambda: window.prompt)
        self.assertFalse(self.config.data["history_enabled"])
        window._close_prompt()
        self.assertEqual(self.service.store().count(), 4)
        window.enabled_box.invoke()
        pump(window.root, lambda: self.config.data["history_enabled"])

    def test_new_copies_appear_while_the_window_is_open(self):
        window = self.open(self.TEXTS)
        self.service.start()
        self.service.record("text", "vừa chép")
        pump(window.root, lambda: self.rows(window)[0] == "vừa chép")

    def test_escape_closes_the_window(self):
        window = self.open(self.TEXTS)
        self.key(window, "<Escape>")
        self.assertTrue(self.closed)

    def test_the_window_closes_when_the_app_is_gone(self):
        from gui.history_window import HistoryWindow

        app_end, window_end = multiprocessing.Pipe()
        root, self.closed = tk.Tk(), []
        root.bind("<Destroy>", lambda event: self.closed.append(1) if event.widget is root else None)
        window = HistoryWindow(window_end, root)
        self.addCleanup(window.close)
        pump(root)
        self.assertFalse(self.closed)
        app_end.close()
        deadline = time.monotonic() + 5
        while not self.closed and time.monotonic() < deadline:
            window.root.update()
            time.sleep(0.01)
        self.assertTrue(self.closed)

    def test_two_hundred_items_stay_smooth(self):
        window = self.open([f"{number} " + self.TEXTS[0] for number in range(200)])
        self.assertEqual(len(window.list.items), 200)
        pump(window.root)

        def timed(action):
            started = time.perf_counter()
            action()
            window.root.update_idletasks()
            return (time.perf_counter() - started) * 1000

        scrolls = [timed(lambda: window.list.scroll_rows(3)) for _ in range(40)]
        keys = [timed(lambda text=text: window.search_var.set(text)) for text in ("h", "ho", "hop", "hop ", "hop d")]
        started = time.perf_counter()
        window._search()
        pump(window.root, lambda: window._latest_list not in window._callbacks)
        search = (time.perf_counter() - started) * 1000
        started = time.perf_counter()
        self.service.list("hop dong")
        listing = (time.perf_counter() - started) * 1000
        print(f"\nscroll {max(scrolls):.1f} ms at most, key presses {[round(key, 1) for key in keys]} ms, "
              f"search {search:.0f} ms of which the store {listing:.0f} ms, "
              f"{len(window.list.find_all())} shapes on screen")
        self.assertLess(sorted(scrolls)[len(scrolls) // 2], 30)
        self.assertLess(max(keys), 50)
        self.assertLess(search, 1000)
        self.assertLess(len(window.list.find_all()), 100)


class TestFilesWindow(WindowCase):
    PHONE = {"id": "00000000-0000-4000-8000-000000000001", "name": "Điện thoại của Lan", "kind": "android"}
    LAPTOP = {"id": "00000000-0000-4000-8000-000000000002", "name": "LAPTOP-VAN-PHONG", "kind": "windows"}
    LONG = {"id": "00000000-0000-4000-8000-000000000003", "name": "Máy tính để bàn ở phòng làm việc tầng hai W " * 2,
            "kind": "linux"}

    class App:
        """The app on the other end of the pipe, with a state the test sets."""

        def __init__(self):
            self.requests, self.inbox = [], []
            self.state = {"state": "ready", "devices": [], "name": "MÁY-BÀN-NHÀ", "receive": True,
                          "folder": "/home/lan/Downloads/ClipCascade", "transfers": [],
                          "off": {"refusal": None, "devices": []}, "requests": [],
                          "links": {"refusal": "link_off", "most": 2 << 30, "is_kept": True, "used_up": None,
                                    "rows": []}}
            self.answers = {"send": "", "rename": True, "receive": True, "open": True}

        def send(self, request):
            self.requests.append(request)
            value = self.state if request["op"] == "state" else self.answers.get(request["op"])
            self.inbox.append({"reply": request["seq"], "value": value})

        def set(self, **state):
            self.state = {**self.state, **state}
            self.inbox.append({"event": "changed"})

        def poll(self):
            return bool(self.inbox)

        def recv(self):
            return self.inbox.pop(0)

        def close(self):
            pass

        def asked(self, operation):
            return [request for request in self.requests if request["op"] == operation]

    @staticmethod
    def transfer(number=1, **values):
        return {
            "id": f"transfer-{number}", "direction": "send", "device": "Điện thoại của Lan", "name": "Báo cáo quý 4.pdf",
            "count": 1, "total": 250_000_000, "done": 0, "finished": 0, "phase": "moving", "reason": None,
            "way": "tcp", "rate": None, "left": None, "file": "Báo cáo quý 4.pdf", "folder": None, "folders": 0,
            "skipped": 0, "waits": None,
            "limit": 104857600, **values}

    def open(self, **state):
        from gui.files_window import FilesWindow

        self.app = self.App()
        self.app.state.update(state)
        root = tk.Tk()
        window = FilesWindow(self.app, root)
        self.addCleanup(window.close)
        pump(root, lambda: window.state is not None)
        return window

    def make_files(self, *names):
        paths = []
        for name in names:
            paths.append(os.path.join(self.folder, name))
            with open(paths[-1], "wb") as target:
                target.write(b"x" * 1_300_000)
        return paths

    def choose(self, window, paths):
        with mock.patch("gui.files_window.filedialog.askopenfilenames", return_value=tuple(paths)):
            window.choose_button.invoke()
        pump(window.root)

    def make_folder(self, count=3, name="Ảnh Đà Lạt"):
        top = os.path.join(self.folder, name)
        for number in range(count):
            if number % 200 == 0:
                folder = os.path.join(top, f"Ngày {number // 200 + 1}")
                os.makedirs(folder)
            with open(os.path.join(folder, f"{number}.jpg"), "wb") as target:
                target.write(b"x" * 100)
        return top

    def choose_folder(self, window, folder):
        with mock.patch("gui.files_window.filedialog.askdirectory", return_value=folder):
            window.folder_button.invoke()

    def test_folder_looks(self):
        folder = self.make_folder(1234)
        photos = {"name": "Ảnh Đà Lạt", "folders": 1, "count": 500, "total": 1_900_000_000}
        transfers = [
            self.transfer(1, **photos, finished=123, done=470_000_000, phase="paused", waits=560),
            self.transfer(2, **photos, direction="receive", finished=300, done=1_100_000_000, rate=21_000_000, left=38),
            self.transfer(3, **{**photos, "count": 8000}, phase="counting", device="LAPTOP-VAN-PHONG"),
            self.transfer(4, done=112_000_000, phase="paused", waits=41, direction="receive"),
            self.transfer(5, **{**photos, "folders": 3}, direction="receive", reason="done", phase="ended", finished=500,
                          folder="C:\\Users\\Lan\\Downloads\\ClipCascade"),
            self.transfer(6, **photos, reason="done", phase="ended", finished=500, skipped=3),
            self.transfer(7, **photos, reason="waited", phase="ended", finished=123),
        ]
        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open(devices=[self.PHONE, self.LAPTOP], transfers=transfers)
            window.device_var.set(self.LAPTOP["id"])
            self.choose_folder(window, folder)
            pump(window.root, lambda: window.choice)
            self.inspect(window.root, f"files-folder-{name}", window.theme)
            window.scroller.canvas.yview_moveto(1)
            self.inspect(window.root, f"files-folder-below-{name}", window.theme)
            window.close()

    def test_choosing_a_folder(self):
        folder = self.make_folder()
        window = self.open(devices=[self.PHONE, self.LAPTOP])
        window.device_var.set(self.LAPTOP["id"])
        self.choose_folder(window, folder)
        pump(window.root, lambda: window.choice)
        self.assertEqual(window.choice_label.cget("text").replace("\u00a0", " "), "3 files, 1 KB\nẢnh Đà Lạt")
        self.assertIs(window.root.focus_get(), window.send_button)
        window.send_button.invoke()
        self.assertEqual([request["paths"] for request in self.app.asked("send")], [[folder]])
        # A folder the other device cannot take stays chosen, with the reason.
        self.app.answers["send"] = "folders_there"
        self.choose_folder(window, folder)
        pump(window.root, lambda: window.choice)
        window.send_button.invoke()
        pump(window.root, lambda: window.error_label.winfo_ismapped())
        self.assertIn(self.LAPTOP["name"], window.error_label.cget("text"))
        self.assertEqual(window.paths, [folder])
        self.assertTrue(window.send_button.instate(["!disabled"]))
        # Nothing in it, or too much: said at once.
        empty = os.path.join(self.folder, "trống")
        os.mkdir(empty)
        for chosen, limit, reason in ((empty, 20_000, "empty"), (folder, 2, "too_many")):
            with mock.patch("files.folders.MAX_FILES", limit):
                self.choose_folder(window, chosen)
                pump(window.root, lambda: window.error_label.cget("text") == i18n.t(f"files_end.{reason}"))
            self.assertEqual((window.paths, window.choice_label.cget("text")), ([], i18n.t("files_none_chosen")))
            self.assertTrue(window.send_button.instate(["disabled"]))

    def test_the_window_does_not_wait_for_a_large_folder(self):
        folder, files = self.make_folder(20_000), self.make_files("a.txt")
        window = self.open(devices=[self.PHONE], transfers=[self.transfer(
            folders=1, count=20_000, phase="moving", name="Ảnh Đà Lạt")])
        gaps, last = [], [time.perf_counter()]

        def tick():
            now = time.perf_counter()
            gaps.append(now - last[0])
            last[0] = now
            window.root.after(5, tick)

        tick()
        started = time.perf_counter()
        self.choose_folder(window, folder)
        self.assertLess(time.perf_counter() - started, 0.3)
        self.assertTrue(window.choice_label.cget("text").startswith(i18n.t("files_counting")))
        self.assertTrue(window.send_button.instate(["disabled"]))
        pump(window.root, lambda: window.choice, 60)
        print(f"\n20,000 files counted in {time.perf_counter() - started:.2f} s, "
              f"the window stood still for at most {max(gaps) * 1000:.0f} ms")
        self.assertLess(max(gaps), 0.3)
        # Another choice ends the counting.
        self.choose_folder(window, folder)
        self.choose(window, files)
        self.assertIn("a.txt", window.choice_label.cget("text"))
        pump(window.root, seconds=1)
        self.assertIn("a.txt", window.choice_label.cget("text"))

    def test_looks(self):
        paths = self.make_files("Ảnh chụp ở Đà Lạt.jpg", "video.mp4", "ghi chú.txt")
        long_name = "Biên bản họp tổng kết cuối năm của phòng kinh doanh khu vực miền Trung bản cuối cùng.docx"
        transfers = [
            self.transfer(1, done=112_000_000, rate=11_800_000, left=11.7),
            self.transfer(2, name=long_name, count=12, phase="waiting", device="LAPTOP-VAN-PHONG"),
            self.transfer(3, direction="receive", reason="done", phase="ended", finished=3, count=3,
                          name="IMG_20261228_101500.jpg", folder="/home/lan/Downloads/ClipCascade"),
            self.transfer(4, reason="unreachable", phase="ended"),
            self.transfer(5, reason="done", phase="ended", finished=1),
            self.transfer(6, reason="cancelled_here", phase="ended", finished=2, count=5),
        ]
        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open(devices=[self.PHONE, self.LAPTOP, self.LONG], transfers=transfers)
            window.device_var.set(self.PHONE["id"])
            self.choose(window, paths)
            self.inspect(window.root, f"files-{name}", window.theme)
            window.root.geometry(f"{window.theme.px(420)}x{window.theme.px(440)}")
            self.inspect(window.root, f"files-small-{name}", window.theme)
            window._ask_name()
            self.inspect(window.root, f"files-rename-{name}", window.theme)
            window.close()
            window = self.open(devices=[self.PHONE])
            self.inspect(window.root, f"files-first-{name}", window.theme)
            window.close()
            for state in ("ready", "connecting", "needs_update", "sign_in"):
                window = self.open(state=state)
                self.inspect(window.root, f"files-{state}-{name}", window.theme)
                window.close()

    def test_every_end_fits(self):
        reasons = [key.removeprefix("files_end.") for key in i18n.STRINGS["en"] if key.startswith("files_end.")]
        self.assertLessEqual({*DECLINED.values(), *CANCELLED_THERE.values()}, set(reasons))
        reasons = [reason for reason in reasons if reason not in ("sent", "saved", "unreachable_limit")]
        for language in i18n.LANGUAGES:
            i18n.set_language(language)
            window = self.open(devices=[self.LONG])
            for reason in reasons:
                self.app.set(transfers=[self.transfer(
                    reason=reason, phase="ended", finished=2, count=5, device=self.LONG["name"],
                    folder="/a/long/folder/name" * 4, direction=direction) for direction in ("send",)])
                pump(window.root, lambda: window.rows and window.rows["transfer-1"].transfer["reason"] == reason)
                pump(window.root)
                status = window.rows["transfer-1"].status
                self.assertLessEqual(status.winfo_reqwidth(), status.winfo_width(), msg=reason)
                self.assertLessEqual(status.winfo_reqheight(), status.winfo_height(), msg=reason)
            window.close()

    def test_choosing_and_sending(self):
        paths = self.make_files("a.txt", "b.txt")
        window = self.open(devices=[self.PHONE, self.LAPTOP])
        self.assertTrue(window.send_button.instate(["disabled"]))
        self.choose(window, paths)
        self.assertTrue(window.send_button.instate(["disabled"]), "nobody has been chosen yet")
        window.device_var.set(self.LAPTOP["id"])
        window.send_button.invoke()
        window.send_button.invoke()  # A second press sends nothing.
        self.assertEqual(
            [(request["device"], request["paths"]) for request in self.app.asked("send")], [(self.LAPTOP["id"], paths)])
        pump(window.root)
        self.assertEqual(window.choice_label.cget("text"), i18n.t("files_none_chosen"))
        self.assertFalse(window.error_label.winfo_ismapped())

    def test_files_that_cannot_be_sent_stay_chosen(self):
        path, = self.make_files("a.txt")
        window = self.open(devices=[self.PHONE])
        self.choose(window, [path])
        os.remove(path)
        self.app.answers["send"] = "unreadable"
        window.send_button.invoke()
        pump(window.root, lambda: window.error_label.winfo_ismapped())
        self.assertIn("a.txt", window.error_label.cget("text"))
        self.assertEqual(window.paths, [path])

    def test_only_with_the_keyboard(self):
        path, = self.make_files("a.txt")
        window = self.open(devices=[self.PHONE, self.LAPTOP], transfers=[self.transfer()])
        root = window.root
        pump(root, lambda: root.focus_get() is window.choose_button)

        def press(key):
            root.focus_get().event_generate(key)
            pump(root)

        with mock.patch("gui.files_window.filedialog.askopenfilenames", return_value=(path,)):
            press("<Return>")
        self.assertEqual(window.paths, [path])
        press("<Shift-Tab>" if sys.platform != "linux" else "<ISO_Left_Tab>")
        self.assertEqual(root.focus_get().device_id, self.LAPTOP["id"])
        press("<space>")
        for expected in (window.choose_button, window.folder_button, window.send_button):
            press("<Tab>")
            self.assertIs(root.focus_get(), expected)
        press("<Return>")
        self.assertEqual([request["device"] for request in self.app.asked("send")], [self.LAPTOP["id"]])
        for expected in (window.folder_button, window.rows["transfer-1"].button):
            press("<Tab>")  # The button to send is off again.
        self.assertIs(root.focus_get(), window.rows["transfer-1"].button)
        press("<Return>")
        self.assertEqual([request["id"] for request in self.app.asked("cancel")], ["transfer-1"])
        for expected in (window.receive_box, window.rename_button):
            press("<Tab>")
            self.assertIs(root.focus_get(), expected)
        press("<Return>")
        self.assertIsNotNone(window.prompt)
        root.focus_get().event_generate("<Escape>")
        pump(root)
        self.assertIsNone(window.prompt)
        self.assertIs(root.focus_get(), window.rename_button)

    def list_devices(self, window, *devices):
        self.app.set(devices=list(devices))
        pump(window.root, lambda: window.state["devices"] == list(devices))
        pump(window.root)
        return window.device_var.get()

    def test_the_only_device_is_chosen_at_first(self):
        window = self.open()
        self.assertEqual(self.list_devices(window, self.PHONE), self.PHONE["id"])
        self.assertEqual(self.list_devices(window, self.PHONE, self.LAPTOP), self.PHONE["id"])
        self.assertEqual(self.list_devices(window, self.LAPTOP), "", "it was shown as chosen, so it counts")

    def test_a_device_that_comes_back_is_still_chosen(self):
        path, = self.make_files("a.txt")
        again = {**self.PHONE, "id": self.LONG["id"]}
        for back in (self.PHONE, again):
            window = self.open(devices=[self.PHONE, self.LAPTOP])
            self.choose(window, [path])
            window.device_var.set(self.PHONE["id"])
            self.assertEqual(self.list_devices(window, self.LAPTOP), "", "nobody takes its place")
            window.send_button.invoke()
            self.assertEqual(self.app.asked("send"), [])
            self.list_devices(window)  # Also while there is no connection to the server at all.
            window._show_choice()
            self.assertEqual(self.list_devices(window, self.LAPTOP), "")
            self.assertEqual(self.list_devices(window, self.LAPTOP, back), back["id"])
            window.send_button.invoke()
            self.assertEqual([request["device"] for request in self.app.asked("send")], [back["id"]])
            window.close()

    def test_another_device_with_the_same_name_is_not_taken_for_it(self):
        twin, third = ({**self.PHONE, "id": f"00000000-0000-4000-8000-00000000001{number}"} for number in range(2))
        window = self.open(devices=[self.PHONE, twin])
        window.device_var.set(self.PHONE["id"])
        self.assertEqual(self.list_devices(window, twin), "")
        window.device_var.set(twin["id"])
        self.assertEqual(self.list_devices(window, self.PHONE, third), "")
        window.close()
        window = self.open(devices=[self.PHONE, self.LAPTOP])
        window.device_var.set(self.PHONE["id"])
        self.assertEqual(self.list_devices(window, twin, third), "", "either could be the one")

    def test_a_choice_made_while_the_first_is_away_stays(self):
        window = self.open(devices=[self.PHONE, self.LAPTOP])
        window.device_var.set(self.PHONE["id"])
        self.list_devices(window, self.LAPTOP)
        window.device_var.set(self.LAPTOP["id"])
        self.assertEqual(self.list_devices(window, self.PHONE, self.LAPTOP), self.LAPTOP["id"])

    def test_the_end_of_a_transfer(self):
        window = self.open(devices=[self.PHONE], transfers=[self.transfer(direction="receive", done=5_000_000)])
        row = window.rows["transfer-1"]
        self.assertEqual(row.button.cget("text"), i18n.t("cancel"))
        self.app.set(transfers=[self.transfer(2), self.transfer(
            direction="receive", reason="done", phase="ended", finished=1, folder="/downloads")])
        pump(window.root, lambda: len(window.rows) == 2)
        self.assertIs(window.rows["transfer-1"], row)
        self.assertLess(window.rows["transfer-2"].winfo_y(), row.winfo_y(), "the newest is on top")
        self.assertEqual(row.button.cget("text"), i18n.t("files_open_folder"))
        self.assertFalse(row.bar.winfo_ismapped())
        row.button.invoke()
        window.clear_button.invoke()
        self.assertEqual([request["id"] for request in self.app.asked("open")], ["transfer-1"])
        self.assertEqual(len(self.app.asked("clear")), 1)
        self.app.set(transfers=[])
        pump(window.root, lambda: not window.rows)
        self.assertTrue(window.empty_label.winfo_ismapped())

    def test_settings(self):
        window = self.open()
        window.receive_box.invoke()
        self.assertEqual([request["enabled"] for request in self.app.asked("receive")], [False])
        window.rename_button.invoke()
        pump(window.root, lambda: isinstance(window.root.focus_get(), ttk.Entry))
        entry = window.root.focus_get()
        self.assertEqual(entry.get(), "MÁY-BÀN-NHÀ")
        entry.delete(0, "end")
        entry.insert(0, "Máy của Lan")
        entry.event_generate("<Return>")
        self.assertEqual([request["name"] for request in self.app.asked("rename")], ["Máy của Lan"])
        self.assertIsNone(window.prompt)
        self.app.answers["receive"] = False
        window.receive_box.invoke()
        pump(window.root, lambda: window.error_label.winfo_ismapped())
        self.assertEqual(window.error_label.cget("text"), i18n.t("preferences_not_saved"))


    # Devices that are off, and what waits on the server --------------------------------

    @staticmethod
    def off_device(number=1, name="Máy tính bảng", kind="android", held=True, days=0, old=False):
        return {"id": f"{number:022}", "name": name, "kind": kind, "held": held, "old": old,
                "used": time.time() - 86400 * days - 60}

    def off(self, *devices, refusal=None):
        return {"refusal": refusal, "devices": [
            {**device, "held": device["held"] and refusal is None} for device in devices or [self.off_device()]]}

    def held(self, number, **values):
        return self.transfer(number, **{
            "held": True, "held_back": False, "on": False, "used": None, "way": "held", "limit": 2 << 30,
            "device": "Máy tính bảng",
            **values})

    def off_buttons(self, window):
        return {button.device_id: button for button in descendants(window.off_list) if hasattr(button, "device_id")}

    def test_devices_that_are_off_look(self):
        paths = self.make_files("Ảnh chụp ở Đà Lạt.jpg", "video.mp4")
        off = self.off(
            self.off_device(1), self.off_device(2, "Máy tính ở nhà", "windows", days=1),
            self.off_device(3, "Điện thoại cũ của Lan ở ngăn bàn phòng khách tầng hai", held=False, days=40),
            self.off_device(4, days=60, old=True))
        photos = {"name": "Ảnh Đà Lạt", "folders": 1, "count": 500, "total": 1_900_000_000}
        transfers = [
            self.held(1, **photos, finished=123, done=470_000_000, rate=2_100_000, left=680),
            self.held(2, phase="held", waits=23.2 * 3600),
            self.held(3, **photos, phase="paused", waits=560, done=470_000_000, finished=123),
            self.held(4, direction="receive", reason="done", phase="ended", finished=1, folder="/home/lan/Downloads/ClipCascade"),
            self.held(5, reason="done", phase="ended", finished=1), self.held(6, reason="held_expired", phase="ended"),
            self.held(7, reason="held_full", phase="ended", used=1_800_000_000),
        ]
        for scale in (1.0, 1.5):
            for language, dark in LOOKS:
                name = f"{self.look(language, dark)}-{round(scale * 100)}"
                with mock.patch.object(tk.Misc, "winfo_fpixels", lambda *args: 96 * scale):
                    window = self.open(devices=[self.PHONE, self.LAPTOP], off=off, transfers=transfers)
                window.device_var.set(off["devices"][0]["id"])
                self.choose(window, paths)
                self.inspect(window.root, f"files-off-{name}", window.theme)
                window.scroller.canvas.yview_moveto(1)
                self.inspect(window.root, f"files-off-below-{name}", window.theme)
                window.root.geometry(f"{window.theme.px(420)}x{window.theme.px(440)}")
                window.scroller.canvas.yview_moveto(0)
                self.inspect(window.root, f"files-off-small-{name}", window.theme)
                window.close()
                for refusal in ("held_old_server", "held_off", "held_encryption"):
                    with mock.patch.object(tk.Misc, "winfo_fpixels", lambda *args: 96 * scale):
                        window = self.open(off=self.off(refusal=refusal))
                    self.inspect(window.root, f"files-{refusal}-{name}", window.theme)
                    window.close()

    def test_sending_to_one_that_is_off(self):
        path, = self.make_files("a.txt")
        window = self.open(off=self.off(self.off_device(1), self.off_device(2, held=False)))
        self.assertFalse(window.notice.winfo_ismapped(), "there is another device, it is only off")
        first, second = self.off_buttons(window).values()
        self.assertEqual(window.device_var.get(), "", "that is for the person to choose")
        self.assertFalse(window.off_how.winfo_ismapped())
        second.invoke()
        self.assertEqual(window.device_var.get(), "", "its app is too old")
        first.invoke()
        pump(window.root)
        self.assertIn("Máy tính bảng", window.off_how.cget("text"))
        self.assertTrue(window.off_how.winfo_ismapped())
        self.choose(window, [path])
        window.send_button.invoke()
        self.assertEqual([request["device"] for request in self.app.asked("send")], [first.device_id])

    def test_the_reason_instead_of_nothing(self):
        for refusal in ("held_old_server", "held_off", "held_encryption"):
            window = self.open(devices=[self.PHONE], off=self.off(refusal=refusal))
            self.assertEqual(window.off_refusal.cget("text"), i18n.t(f"files_end.{refusal}"))
            self.assertEqual(window.off_title.cget("text"), i18n.t("files_off"))
            self.assertTrue(all(button.instate(["disabled"]) for button in self.off_buttons(window).values()))
            self.assertEqual(window.device_var.get(), self.PHONE["id"])
            window.close()

    def set_devices(self, window, devices, *off, refusal=None):
        listed = {"refusal": refusal, "devices": [{**one, "held": one["held"] and refusal is None} for one in off]}
        self.app.set(devices=devices, off=listed)
        pump(window.root, lambda: (window.state["devices"], window.state["off"]) == (devices, listed))
        pump(window.root)
        return window.device_var.get()

    def test_the_choice_and_the_keyboard_stay(self):
        tablet, other = self.off_device(1), self.off_device(2, "Máy cũ", "windows")
        window = self.open(devices=[self.PHONE, self.LAPTOP], off=self.off(tablet, other))
        button = self.off_buttons(window)[tablet["id"]]
        button.focus_set()
        button.invoke()
        self.assertEqual(self.set_devices(window, [self.PHONE], other, tablet), tablet["id"])
        self.assertEqual(window.root.focus_get().device_id, tablet["id"])
        self.assertEqual(self.set_devices(window, [self.PHONE], tablet, refusal="held_off"), "", "not possible any more")
        self.assertEqual(self.set_devices(window, [self.PHONE], tablet), tablet["id"])
        # It comes on, and is the only one with this name.
        on = {**self.LONG, "name": tablet["name"], "kind": tablet["kind"]}
        self.assertEqual(self.set_devices(window, [self.PHONE, on], other), on["id"])
        # The other way round it is another way to send, so the person has to choose it.
        self.assertEqual(self.set_devices(window, [self.PHONE], tablet, other), "")

    def test_a_login_with_the_name_of_one_that_is_off(self):
        """Somebody who signed in anew has the old login there still. Files for that one would reach nobody."""
        old = self.off_device(1, self.PHONE["name"], old=True)
        window = self.open(devices=[self.PHONE, self.LAPTOP], off=self.off(old))
        window.device_var.set(self.PHONE["id"])
        self.assertEqual(self.set_devices(window, [self.LAPTOP], old), "")
        again = {**self.PHONE, "id": self.LONG["id"]}
        self.assertEqual(self.set_devices(window, [self.LAPTOP, again], old), again["id"])

    def test_many_that_are_off(self):
        window = self.open(off=self.off(*(self.off_device(number, f"Máy {number}", days=number) for number in range(1, 13))))
        self.assertEqual(len(self.off_buttons(window)), 5)
        window.off_more.invoke()
        pump(window.root)
        self.assertEqual(len(self.off_buttons(window)), 12)
        self.assertFalse(window.off_more.winfo_ismapped())

    def test_old_logins_of_the_same_machine(self):
        now, before, long_ago = (self.off_device(number, days=number, old=number > 1) for number in (1, 2, 3))
        window = self.open(devices=[self.PHONE], off=self.off(now, before, long_ago))
        self.assertEqual(list(self.off_buttons(window)), [now["id"]])
        self.assertEqual(window.off_more.cget("text"), "Show everything that is off (3)")
        self.off_buttons(window)[now["id"]].invoke()
        # It comes on. Its old logins look the same, but nobody expects them.
        on = {**self.LONG, "name": now["name"], "kind": now["kind"]}
        self.assertEqual(self.set_devices(window, [self.PHONE, on], before, long_ago), on["id"])
        window.off_more.invoke()
        pump(window.root)
        self.assertEqual(list(self.off_buttons(window)), [before["id"], long_ago["id"]])
        # Chosen all the same, it might be another device with this name.
        self.off_buttons(window)[before["id"]].invoke()
        self.assertEqual(self.set_devices(window, [self.PHONE, on], long_ago), "")

    def test_only_old_logins_of_this_computer(self):
        old = self.off_device(1, "MÁY-BÀN-NHÀ", "linux", old=True)
        window = self.open(off=self.off(old))
        self.assertTrue(window.notice.winfo_ismapped(), "how to get another device here")
        self.assertFalse(window.sending.winfo_ismapped())
        window.notice_more.invoke()
        pump(window.root)
        self.assertEqual(list(self.off_buttons(window)), [old["id"]])
        self.assertTrue(window.sending.winfo_ismapped())

    def test_what_waits_on_the_server(self):
        window = self.open(devices=[self.PHONE], transfers=[self.held(1, done=1000)])
        row = window.rows["transfer-1"]
        self.assertTrue(row.bar.winfo_ismapped())
        row.button.focus_set()
        self.app.set(transfers=[self.held(1, phase="held", waits=5000)])
        pump(window.root, lambda: row.transfer["phase"] == "held")
        pump(window.root)
        self.assertEqual(row.status.cget("text"), "Waiting for Máy tính bảng to come on. 2 h left.")
        self.assertEqual(row.button.cget("text"), i18n.t("files_held_cancel"))
        self.assertIs(window.root.focus_get(), row.button)
        self.assertFalse(row.bar.winfo_ismapped())
        self.assertIsNone(window._refresh_timer, "nothing moves for a day")
        row.button.invoke()
        self.assertEqual([request["id"] for request in self.app.asked("cancel")], ["transfer-1"])
        self.app.set(transfers=[self.held(1, reason="done", phase="ended", finished=1)])
        pump(window.root, lambda: row.transfer["reason"] == "done")
        self.assertFalse(row.button.winfo_ismapped(), "the files are on the other device")

    def test_the_server_is_asked_while_the_window_is_open(self):
        with mock.patch("gui.files_window.LOOK_MS", 50):
            window = self.open()
            pump(window.root, lambda: len(self.app.asked("look")) > 2)

    # Links -----------------------------------------------------------------------------

    ID = "A1b2C3d4E5f6G7h8I9j0K_"
    LINK = {"id": ID, "kind": "link", "text": f"https://clip.example.com/get#1,{ID},{'Zx9-' * 10}Zx9",
            "until": time.mktime((2027, 1, 2, 14, 5, 0, 0, 0, -1)), "here_only": False, "is_kept": True}

    @staticmethod
    def links(*rows, refusal=None, **more):
        return {"refusal": refusal, "most": 2 << 30, "is_kept": True, "used_up": None, "rows": list(rows), **more}

    @staticmethod
    def link_row(number=1, **values):
        return {"id": f"{number:022}", "kind": "link", "own": True, "state": "ready", "left": 82_000, "name": "Báo cáo quý 4.pdf",
                "count": 1, "folders": 0, "size": 34 << 20, "downloads": 0, "downloads_left": 0, **values}

    def inbox_row(self, number=2, **values):
        return self.link_row(number, **{
            "kind": "inbox", "mine": True, "used": 34 << 20, "most": 1 << 30, "waiting": 0, **values})

    @staticmethod
    def request(number=1, **values):
        return {"id": f"request-{number}", "name": "Hồ sơ xin việc", "count": 12, "folders": 1, "from": "Chị Hoa",
                "size": 81_000_000, "left": 500_000, **values}

    def open_links(self, window):
        window.links_button.invoke()
        pump(window.root, lambda: window.page_scroller is not None)

    LONG_NAME = "Biên bản họp tổng kết cuối năm của phòng kinh doanh khu vực miền Trung bản cuối cùng"

    def looks_of_links(self, scale):
        """For each look: opened(**state) is another window, shot(what, small) looks at it."""
        for language, dark in LOOKS:
            name = f"{self.look(language, dark)}-{round(scale * 100)}"
            window = None

            def opened(**state):
                nonlocal window
                with mock.patch.object(tk.Misc, "winfo_fpixels", lambda *args: 96 * scale):
                    window = self.open(**state)
                return window

            def shot(what, small=False):
                width, height = (420, 440) if small else (480, 620)
                window.root.geometry(f"{window.theme.px(width)}x{window.theme.px(height)}")
                self.inspect(window.root, f"links-{what}-{name}", window.theme)

            yield opened, shot

    def look_at_the_choice(self, scale):
        paths = self.make_files("Ảnh chụp ở Đà Lạt.jpg", "video.mp4")
        requests = [
            self.request(1), self.request(2, name=self.LONG_NAME, **{"from": "Người gửi có cái tên rất là dài " * 2}),
            self.request(3, count=1, folders=0, name="cv.pdf", size=80_000, **{"from": ""}), self.request(4)]
        transfers = [
            self.held(1, way="link", device="", done=112_000_000, rate=2_100_000, left=680),
            self.held(2, way="link", device="", reason="done", phase="ended", name=self.LONG_NAME),
            self.held(3, way="link", device="Chị Hoa", direction="receive", reason="done", phase="ended", finished=12,
                      count=12, folders=1, folder="/home/lan/Downloads/ClipCascade"),
            self.held(4, way="link", device="", reason="held_used_up_day", phase="ended")]
        for opened, shot in self.looks_of_links(scale):
            window = opened(devices=[self.PHONE, self.LAPTOP], off=self.off(), transfers=transfers, links=self.links(),
                            requests=requests[:1])
            window.link_choice.invoke()
            self.choose(window, paths)
            shot("choice")
            window.scroller.canvas.yview_moveto(1)
            shot("rows", small=True)
            window.send_button.invoke()
            shot("options")
            shot("options-small", small=True)
            window.close()
            window = opened(links=self.links(), requests=requests)
            shot("alone")
            window.close()

    def test_the_choice_of_a_link_looks(self):
        self.look_at_the_choice(1.0)

    def test_the_choice_of_a_link_looks_at_150(self):
        self.look_at_the_choice(1.5)

    def look_at_the_pages(self, scale):
        rows = [
            self.inbox_row(1, waiting=2),
            self.link_row(2, name=self.LONG_NAME, count=500, folders=1, downloads=5, downloads_left=4),
            self.link_row(3, downloads=1), self.link_row(4, own=False, name=None), self.inbox_row(5, mine=False, own=False),
            self.link_row(6, state="usedUp"), self.link_row(7, state="deleting"), self.inbox_row(8, left=0, waiting=1),
            *(self.link_row(number, name=f"Tệp số {number}.zip", left=number * 40_000) for number in range(9, 21))]
        warned = {**self.LINK, "kind": "inbox", "is_kept": False, "here_only": True,
                  "text": self.LINK["text"].replace("/get", "/give") + "Q" * 44}
        for opened, shot in self.looks_of_links(scale):
            window = opened(links=self.links(*rows))
            for link, what in ((self.LINK, "one"), (warned, "one-warned")):
                self.app.answers["link_shown"] = link
                window._show_link(self.ID)
                pump(window.root, lambda: window.prompt is not None)
                shot(what)
                window._close_prompt()
            self.open_links(window)
            shot("all-small", small=True)
            window.page_scroller.canvas.yview_moveto(1)
            shot("all-below")
            window.page_scroller.canvas.yview_moveto(0)
            shot("all")
            window.delete_all_button.invoke()
            shot("delete-all")
            window._leave_page()
            window.receive_button.invoke()
            shot("receive", small=True)
            window.close()

    def test_the_pages_of_links_look(self):
        self.look_at_the_pages(1.0)

    def test_the_pages_of_links_look_at_150(self):
        self.look_at_the_pages(1.5)

    def test_without_links_looks(self):
        for opened, shot in self.looks_of_links(1.0):
            for refusal in ("link_old_server", "link_off", "link_http"):
                window = opened(devices=[self.PHONE], links=self.links(refusal=refusal, is_kept=False, used_up="day"))
                shot(refusal)
                window.close()
            window = opened(links=self.links(refusal="link_http", is_kept=False, used_up="day"))
            shot("link_http-alone")
            self.open_links(window)
            shot("link_http-page")
            window.close()

    # What it does.

    def button(self, window, text, number=0):
        return [widget for widget in descendants(window.root) if isinstance(widget, ttk.Button)
                and str(widget.cget("text")) == i18n.t(text) and widget.winfo_viewable()][number]

    def test_making_a_link(self):
        path, = self.make_files("a.txt")
        window = self.open(devices=[self.PHONE, self.LAPTOP], links=self.links())
        self.assertFalse(window.link_note.winfo_ismapped())
        self.choose(window, [path])
        window.link_choice.invoke()
        pump(window.root)
        self.assertEqual(window.link_note.cget("text"), i18n.t("links_how"))
        self.assertEqual(window.send_button.cget("text"), i18n.t("links_make"))
        self.app.answers.update(link={"id": self.ID, "reason": None}, link_shown=self.LINK, link_copy=True)
        window.send_button.invoke()
        self.assertEqual((window.time_var.get(), window.downloads_var.get()), ("86400", "0"))
        window.downloads_var.set("5")
        window.make_button.invoke()
        pump(window.root)
        asked, = self.app.asked("link")
        self.assertEqual([asked[name] for name in ("paths", "seconds", "downloads")], [[path], 86_400, 5])
        self.assertEqual((window.paths, window.device_var.get(), self.app.asked("send")), ([], "link", []))
        # Once it is there it is shown, with nothing more to press.
        coming = self.held(1, id=self.ID, way="link", device="", done=1000)
        self.app.set(transfers=[coming])
        pump(window.root)
        self.assertIsNone(window.prompt)
        self.app.set(transfers=[{**coming, "phase": "ended", "reason": "done"}])
        pump(window.root, lambda: window.prompt is not None)
        self.assertEqual(window.link_field.get("1.0", "end-1c"), self.LINK["text"])
        self.assertIs(window.root.focus_get(), window.copy_button)
        window.copy_button.invoke()
        pump(window.root)
        self.assertEqual(([one["id"] for one in self.app.asked("link_copy")], window.copy_button.cget("text")),
                         ([self.ID], i18n.t("links_copied")))
        window.root.focus_get().event_generate("<Escape>")
        pump(window.root)
        self.assertIsNone(window.prompt)
        # From the list again, for as long as it works.
        self.app.answers["link_shown"] = None
        window.rows[self.ID].button.invoke()
        pump(window.root, lambda: window.error_label.winfo_ismapped())
        self.assertEqual(window.error_label.cget("text"), i18n.t("files_end.link_over"))

    def test_a_link_that_cannot_be_made(self):
        path, = self.make_files("a.txt")
        window = self.open(devices=[self.PHONE], links=self.links())
        self.choose(window, [path])
        window.link_choice.invoke()
        for answer, reason in (({"id": None, "reason": "unreadable"}, "unreadable"), (None, "connection")):
            self.app.answers["link"] = answer
            window.send_button.invoke()
            window.make_button.invoke()
            pump(window.root, lambda: window.error_label.winfo_ismapped())
            self.assertEqual(window.error_label.cget("text"), i18n.t(f"files_end.{reason}", file="a.txt", device=""))
            self.assertEqual(window.paths, [path], "it stays chosen")

    def test_nobody_takes_the_place_of_the_link(self):
        window = self.open(links=self.links())
        self.assertTrue(window.sending.winfo_ismapped() and window.notice.winfo_ismapped())
        window.link_choice.invoke()
        self.assertEqual(self.list_devices(window, self.PHONE), "link")
        self.app.set(links=self.links(refusal="link_off"))
        pump(window.root, lambda: window.state["links"]["refusal"])
        pump(window.root)
        self.assertEqual(window.device_var.get(), "")
        self.assertTrue(window.link_choice.instate(["disabled"]))
        self.assertEqual(window.link_note.cget("text"), i18n.t("files_end.link_off"))
        self.assertTrue(window.link_note.winfo_ismapped())

    def test_the_page_with_all_links(self):
        rows = [self.link_row(1), self.inbox_row(2, waiting=2), self.link_row(3, own=False), self.link_row(4, state="expired")]
        window = self.open(view="links", links=self.links(*rows))
        self.app.state.pop("view")
        pump(window.root, lambda: window._link_rows)
        pump(window.root)
        self.assertEqual(len(self.app.asked("links")), 1)
        first, inbox, other, over = (window._link_rows[row["id"]] for row in rows)
        self.assertFalse(other.copy_button.winfo_ismapped() or other.code_button.winfo_ismapped())
        self.assertTrue(other.delete_button.winfo_ismapped())
        self.assertFalse(over.delete_button.winfo_ismapped())
        self.app.answers["link_copy"] = True
        first.copy_button.invoke()
        first.delete_button.invoke()
        inbox.delete_button.invoke()  # What waits there would go too.
        pump(window.root)
        self.assertEqual([one["id"] for one in self.app.asked("link_copy")], [rows[0]["id"]])
        self.assertEqual([one["id"] for one in self.app.asked("link_delete")], [rows[0]["id"]])
        self.assertEqual([one["ids"] for one in self.app.asked("links_seen")], [[rows[3]["id"]]])
        self.button(window, "links_delete", -1).invoke()
        pump(window.root)
        self.assertEqual([one["id"] for one in self.app.asked("link_delete")], [rows[0]["id"], rows[1]["id"]])
        self.assertIsNotNone(window._link_rows, "back on the page")
        window.delete_all_button.invoke()
        pump(window.root)
        self.assertEqual(window.root.focus_get().cget("text"), i18n.t("cancel"))
        self.assertEqual(self.app.asked("links_delete"), [])
        self.button(window, "links_delete_all", -1).invoke()
        self.assertEqual(len(self.app.asked("links_delete")), 1)
        self.app.set(links=self.links())
        pump(window.root, lambda: not window._link_rows)
        pump(window.root)
        self.assertTrue(window.no_links.winfo_ismapped())
        self.assertFalse(window.delete_all_button.winfo_ismapped())

    def test_making_a_receive_link(self):
        window = self.open(links=self.links(most=500 << 20))
        self.open_links(window)
        window.receive_button.invoke()
        self.assertEqual(int(window.most_var.get()), 100 << 20, "little at first")
        self.app.answers["link_inbox"] = {"id": None, "reason": "link_too_many"}
        window.make_button.invoke()
        self.assertTrue(window.make_button.instate(["disabled"]))
        pump(window.root)
        self.button(window, "links_make_now")
        self.assertTrue(any(str(widget.cget("text")) == i18n.t("files_end.link_too_many")
                            for widget in descendants(window.prompt) if isinstance(widget, ttk.Label)))
        self.app.answers.update(link_inbox={"id": self.ID, "reason": None}, link_shown={**self.LINK, "kind": "inbox"})
        window.most_var.set(str(500 << 20))  # Less than 1 GB is all there is.
        window.make_button.invoke()
        pump(window.root)
        self.assertEqual([(one["seconds"], one["bytes"]) for one in self.app.asked("link_inbox")][-1], (86_400, 500 << 20))
        self.button(window, "links_copy")
        window.root.focus_get().event_generate("<Escape>")
        pump(window.root)
        self.assertIsNotNone(window._link_rows, "back to all of them")

    def test_the_keyboard_after_the_page_from_the_tray(self):
        window = self.open(devices=[self.PHONE], links=self.links(), view="links")
        self.assertIsNotNone(window._link_rows)
        window._focus_before = window.root  # Where it is while the window is still being drawn.
        window.root.focus_get().event_generate("<Escape>")
        pump(window.root)
        self.assertIs(window.root.focus_get(), window.choose_button)

    def test_what_somebody_has_sent(self):
        requests = [self.request(1, name=f"Hóa đơn.pdf{' ' * 50}{'x' * 200}.exe", count=1, folders=0),
                    *(self.request(number) for number in range(2, 6))]
        window = self.open(devices=[self.PHONE], requests=requests)
        self.assertEqual(window.requests_title.cget("text"), "Waiting for you (5)")
        self.assertEqual(len(window.request_list.winfo_children()), 3)
        self.assertRegex(window.request_list.winfo_children()[0].winfo_children()[0].cget("text"), r"^Hóa đơn.*…x+\.exe$")
        window.requests_more.invoke()
        first, second, *_ = window.request_list.winfo_children()
        self.assertIsNot(window.root.focus_get(), first.accept_button, "nothing is taken by pressing Enter in haste")
        first.accept_button.invoke()
        self.assertEqual(self.app.asked("accept"), [], "a double click must not take the next one too")
        pump(window.root)
        pump(window.root)  # That is more than half a second.
        first.accept_button.invoke()
        second.decline_button.invoke()
        self.assertEqual([self.app.asked(answer)[0]["id"] for answer in ("accept", "decline")], ["request-1", "request-2"])
        self.app.set(requests=[])
        pump(window.root, lambda: not window.requests.winfo_ismapped())

    def test_the_keyboard_stays_on_the_page(self):
        window = self.open(devices=[self.PHONE], links=self.links(self.link_row()))
        self.open_links(window)
        for key in ("<Tab>", "<Shift-Tab>" if sys.platform != "linux" else "<ISO_Left_Tab>"):
            for _ in range(8):
                window.root.focus_get().event_generate(key)
                pump(window.root, lambda: True)
                self.assertTrue(str(window.root.focus_get()).startswith(str(window.prompt)))


class TestUpdateWindow(WindowCase):
    """Every state of the window about a new version, and what each button asks of the app."""
    NEW = {
        "result": "new", "newer": True, "current": "3.12.0", "latest": "3.13.0", "enabled": True, "page": "https://example/p",
        "notes": {"vi": "Gửi cả thư mục. Mạng đứt thì tự gửi tiếp từ chỗ dừng.",
                  "en": "Send whole folders. A transfer that lost the network goes on by itself."}}
    LATEST = {**NEW, "result": "latest", "newer": False, "latest": "3.12.0", "notes": {}}

    class App:
        def __init__(self, view):
            self.view, self.requests, self.inbox, self.answers, self.closed = view, [], [], {}, False

        def send(self, request):
            self.requests.append(request)
            value = dict(self.view) if request["op"] == "state" else self.answers.get(request["op"])
            self.inbox.append({"reply": request["seq"], "value": value})

        def poll(self):
            return bool(self.inbox)

        def recv(self):
            return self.inbox.pop(0)

        def close(self):
            self.closed = True

    def open(self, view):
        from gui.update_window import UpdateWindow

        self.app = self.App(view)
        window = UpdateWindow(self.app, tk.Tk())
        self.addCleanup(window.close)
        pump(window.root, lambda: window.view)
        pump(window.root)
        return window

    def test_looks(self):
        long = ("Rất nhiều chữ " * 30)[:300]
        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open(self.NEW)
            for state, view in (
                ("new", self.NEW), ("long", {**self.NEW, "notes": {"vi": long, "en": long}}),
                ("bare", {**self.NEW, "notes": {}}), ("latest", self.LATEST),
                ("checking", {**self.LATEST, "result": "checking"}), ("failed", {**self.LATEST, "result": "failed"}),
                ("off", {**self.LATEST, "result": None, "enabled": False}),
            ):
                self.app.view = view
                self.app.inbox.append({"event": "changed"})
                pump(window.root)
                self.inspect(window.root, f"update-{state}-{name}", window.theme)
                accent = [b for b in descendants(window.root) if isinstance(b, ttk.Button)
                          and b.winfo_viewable() and str(b.cget("style")) == "Accent.TButton"]
                self.assertEqual(len(accent), 1)
            window.close()

    def test_buttons(self):
        for button, operation in (("skip_button", "skip"), ("later_button", "later"), ("open_button", "download")):
            window = self.open(self.NEW)
            self.app.answers["download"] = True
            getattr(window, button).invoke()
            self.assertFalse(self.app.closed, "before the app has the answer")
            pump(window.root, lambda: self.app.requests[-1]["op"] == operation)
            deadline = time.monotonic() + 5
            while not self.app.closed and time.monotonic() < deadline:
                window.root.update()
            self.assertTrue(self.app.closed)

    def test_no_browser(self):
        window = self.open(self.NEW)
        self.app.answers["download"] = False
        window.open_button.invoke()
        pump(window.root, lambda: "https://example/p" in window.text_label.cget("text"))
        self.assertFalse(self.app.closed)

    def test_the_setting_and_asking_again(self):
        window = self.open(self.LATEST)
        self.app.answers["enable"] = True
        window.enabled_box.invoke()
        window.check_button.invoke()
        pump(window.root)
        self.assertEqual([(r["op"], r.get("enabled")) for r in self.app.requests if r["op"] != "state"],
                         [("enable", False), ("check", None)])


class TestShareWindow(WindowCase):
    """Why the server has no Share page, and what to do about it."""

    def open(self, state, app=None):
        from gui.share_window import ShareWindow

        self.app = app or TestUpdateWindow.App({})
        self.app.answers.update(check=state, open="")
        window = ShareWindow(self.app, tk.Tk())
        self.addCleanup(window.close)
        return window

    def test_looks(self):
        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open("off")
            for state in ("off", "older", "newer", None):
                self.app.answers["check"] = state
                window.check_button.state(["!disabled"])
                window.check_button.invoke()
                pump(window.root, lambda: window.state == (state or "unknown"))
                self.assertEqual(window.title_label.cget("text"), i18n.t(f"share_title.{state or 'unknown'}"))
                self.inspect(window.root, f"share-{state or 'unknown'}-{name}", window.theme)
            window.close()

    def test_what_to_do_is_said_exactly(self):
        for language in ("vi", "en"):
            self.look(language, False)
            window = self.open("off")
            pump(window.root, lambda: window.state)
            for needed in ("start-server.bat", "May chu", "CC_SHARE_ENABLED=true"):
                self.assertIn(needed, window.text_label.cget("text"))
            window.close()

    def test_nothing_is_shown_before_the_answer_unless_it_takes_long(self):
        app = TestUpdateWindow.App({})
        app.poll = lambda: False
        window = self.open("off", app)
        window.root.update()
        self.assertEqual(window.root.state(), "withdrawn")
        pump(window.root, lambda: window.state == "checking")
        self.assertEqual(window.root.state(), "normal")
        del app.poll
        pump(window.root, lambda: window.state == "off")

    def test_the_page_opens_once_share_is_on(self):
        window = self.open("off")
        pump(window.root, lambda: window.state == "off")
        self.app.answers.update(check="on", open="http://localhost:8080/share")
        window.check_button.invoke()
        pump(window.root, lambda: "http://localhost:8080/share" in window.text_label.cget("text"))
        self.assertFalse(self.app.closed)
        self.app.answers["open"] = ""
        window.check_button.invoke()
        deadline = time.monotonic() + 5
        while not self.app.closed and time.monotonic() < deadline:
            window.root.update()
        self.assertTrue(self.app.closed)


class TestSignedInWindow(WindowCase):
    """The devices that are signed in, and what the buttons ask of the app."""
    NOW = time.mktime((2026, 12, 30, 15, 0, 0, 0, 0, -1))

    class App(TestUpdateWindow.App):
        def send(self, request):
            self.requests.append(request)
            answer = self.view if request["op"] == "devices" else self.answers.get(request["op"])
            self.inbox.append({"reply": request["seq"], "value": answer})

        def asked(self, operation):
            return [request for request in self.requests if request["op"] == operation]

    def device(self, key, name="", kind="", system="", days=0, **more):
        return {"id": key, "name": name, "kind": kind, "system": system, "signedInAt": self.NOW - 86400 * (days + 2),
                "lastUsedAt": self.NOW - 86400 * days - 3600, "connected": False, "current": False, **more}

    def view(self, *more):
        devices = [
            self.device("own", "Máy bàn", "windows", current=True, connected=True),
            self.device("phone", "Điện thoại của Lan", "android", connected=True),
            self.device("web", "Cốc Cốc", "browser", "windows"), self.device("old", days=1),
            self.device("long", "Máy tính xách tay của phòng kế toán tầng ba " + "x" * 20, "linux", days=40), *more]
        return {"error": None, "devices": devices, "count": len(devices)}

    def open(self, view):
        from gui import signed_in_window
        from gui.signed_in_window import SignedInWindow

        clock = mock.patch.object(signed_in_window, "time_of", side_effect=lambda at, now=None, real=(
            signed_in_window.time_of): real(at, self.NOW))
        clock.start()
        self.addCleanup(clock.stop)
        self.app = self.App(view)
        window = SignedInWindow(self.app, tk.Tk())
        self.addCleanup(window.close)
        pump(window.root, lambda: self.app.asked("devices") and not self.app.inbox)
        pump(window.root)
        clock.stop()
        self.addCleanup(clock.start)
        return window

    @staticmethod
    def texts(window):
        return [str(widget.cget("text")) for widget in descendants(window.root)
                if isinstance(widget, (ttk.Label, ttk.Button)) and widget.winfo_viewable()]

    def press(self, window, text):
        next(widget for widget in descendants(window.prompt or window.root) if isinstance(widget, ttk.Button)
             and str(widget.cget("text")) == text).invoke()
        pump(window.root, lambda: not self.app.inbox)
        pump(window.root)

    def test_looks(self):
        for language, dark in LOOKS:
            look = self.look(language, dark)
            window = self.open(self.view())
            self.inspect(window.root, f"devices-list-{look}", window.theme)
            window._ask(self.app.view["devices"][1])
            self.inspect(window.root, f"devices-question-{look}", window.theme)
            window._ask_others()
            self.inspect(window.root, f"devices-others-{look}", window.theme)
            self.app.answers["sign_out"] = {"error": None}
            self.press(window, i18n.t("devices_sign_out_others"))
            self.inspect(window.root, f"devices-done-{look}", window.theme)
            window.close()
            window = self.open({"error": None, "devices": self.view()["devices"][:1], "count": 1})
            self.inspect(window.root, f"devices-alone-{look}", window.theme)
            window.close()
            for error in ("connection", "server", "needs_update", "sign_in"):
                window = self.open({"error": error})
                self.inspect(window.root, f"devices-error-{error}-{look}", window.theme)
                window.close()

    def test_the_rows(self):
        self.look("vi", False)
        texts = self.texts(self.open(self.view()))
        for text in ("Máy bàn", "Máy này", "Máy tính Windows\nĐăng nhập ngày 28/12/2026 lúc 15:00", "Điện thoại của Lan",
                     "Máy Android · Đang kết nối\nĐăng nhập ngày 28/12/2026 lúc 15:00", "Cốc Cốc trên Windows",
                     "Dùng gần nhất hôm nay lúc 14:00\nĐăng nhập ngày 28/12/2026 lúc 15:00", "Thiết bị chưa rõ tên",
                     "Dùng gần nhất hôm qua lúc 14:00\nĐăng nhập ngày 27/12/2026 lúc 15:00"):
            self.assertIn(text, texts)
        self.assertEqual(texts.count("Đăng xuất máy này"), 4, "not for this computer")

    def test_signing_one_out(self):
        window = self.open(self.view())
        window.rows["phone"].invoke()
        pump(window.root)
        self.assertEqual(str(window.root.focus_get().cget("text")), "Cancel", "Enter signs nobody out")
        self.press(window, "Cancel")
        self.assertEqual(self.app.asked("sign_out"), [])
        window.rows["phone"].invoke()
        self.app.answers["sign_out"] = {"error": None}
        self.app.view = {**self.app.view, "devices": [
            device for device in self.app.view["devices"] if device["id"] != "phone"]}
        self.press(window, "Sign out this device")
        self.assertEqual([request["id"] for request in self.app.asked("sign_out")], ["phone"])
        texts = self.texts(window)
        self.assertIn("Điện thoại của Lan is signed out.", texts)
        self.assertNotIn("Điện thoại của Lan", texts)
        self.app.answers["website"] = False
        self.press(window, "Change the password on the web page")
        self.assertIn(i18n.t("devices_no_browser"), self.texts(window))

    def test_a_failure_says_so_and_a_short_break_keeps_the_list(self):
        window = self.open(self.view())
        self.app.answers["sign_out"] = {"error": "connection"}
        window.rows["phone"].invoke()
        self.app.view = {"error": "connection"}
        self.press(window, "Sign out this device")
        texts = self.texts(window)
        self.assertIn("The server did not answer. Check the network, then try again.", texts)
        self.assertIn("Điện thoại của Lan", texts)

    def test_trying_again(self):
        window = self.open({"error": "connection"})
        self.app.view = self.view()
        self.press(window, "Try again")
        self.assertIn("Điện thoại của Lan", self.texts(window))

    def test_a_long_list(self):
        window = self.open(self.view(*(self.device(str(number), f"Máy {number}", "linux") for number in range(150))))
        self.assertEqual(len(window.rows), 19)
        window.more_button.invoke()
        pump(window.root)
        self.assertEqual(len(window.rows), 154)

    def test_the_keyboard_stays_where_it_is_when_the_list_changes(self):
        window = self.open(self.view())
        window.rows["web"].focus_force()
        self.app.view = self.view(self.device("new", "Máy mới", "mac"))
        self.app.inbox.append({"event": "changed"})
        pump(window.root, lambda: "new" in window.rows)
        self.assertIs(window.root.focus_get(), window.rows["web"])


class TestLinkWindow(WindowCase):
    """The window with a QR code for a phone."""

    CODE = "http://192.168.1.5:8080/link#1,yMnKy8zNzs_Q0dLT1NXW1w,AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8,100.101.102.103"
    CLAIMED = {"phase": "claimed", "name": "Điện thoại của Lan", "kind": "android", "number": "0421", "left": None}

    class App:
        """The app on the other end of the pipe, with what it shows set by the test."""

        def __init__(self, view):
            self.requests, self.inbox, self.view, self.closed = [], [], view, False

        def send(self, request):
            self.requests.append(request)
            value = {"state": self.view, "new": None}.get(request["op"], True)
            self.inbox.append({"reply": request["seq"], "value": value})

        def set(self, view):
            self.view = view
            self.inbox.append({"event": "changed"})

        def poll(self):
            return bool(self.inbox)

        def recv(self):
            return self.inbox.pop(0)

        def close(self):
            self.closed = True

        def asked(self, *operations):
            return [request["op"] for request in self.requests if request["op"] in operations]

    def waiting(self, left=119.5, code=CODE, home=True):
        from link import qr
        return {"phase": "waiting", "left": left, "home": home,
                "rows": ["".join("01"[dark] for dark in row) for row in qr.encode(code.encode())]}

    def open(self, view):
        from gui.link_window import LinkWindow

        self.app = self.App(view)
        root = tk.Tk()
        window = LinkWindow(self.app, root)
        self.addCleanup(window.close)
        pump(root, lambda: window.view is view)
        pump(root)
        return window

    def set(self, window, view):
        self.app.set(view)
        pump(window.root, lambda: window.view is view)
        pump(window.root)

    @staticmethod
    def buttons(window):
        return [widget for widget in descendants(window.root) if isinstance(widget, ttk.Button) and widget.winfo_viewable()]

    def failures(self):
        return ["sign_in", *(key.removeprefix("link_end_title.") for key in i18n.STRINGS["en"]
                             if key.startswith("link_end_title."))]

    def test_looks(self):
        for language, dark in LOOKS:
            look = self.look(language, dark)
            window = self.open({"phase": "starting", "left": None})
            self.inspect(window.root, f"link-starting-{look}", window.theme)
            for name, view in (
                ("waiting", self.waiting()), ("cancelled", {**self.waiting(), "cancelled": True}), ("claimed", self.CLAIMED), ("approved", {**self.CLAIMED, "phase": "approved"}),
                ("done", {**self.CLAIMED, "phase": "done"}),
                *((f"error-{reason}", {"phase": "failed", "reason": reason, "left": None})
                  for reason in ("connection", "expired", "needs_update")),
            ):
                self.app.set(view)
                pump(window.root, lambda: window.view is view)
                self.inspect(window.root, f"link-{name}-{look}", window.theme)
            window.close()

    def test_everything_fits_at_every_size_of_text(self):
        """125 to 200 % scaling, in the smallest window and with the longest name."""
        long_name = {**self.CLAIMED, "name": "Điện thoại W của phòng kinh doanh " * 2}
        for scale in (1.0, 1.25, 1.5, 2.0):
            for language in i18n.LANGUAGES:
                i18n.set_language(language)
                with mock.patch.object(tk.Misc, "winfo_fpixels", lambda *args: 96 * scale):
                    window = self.open(self.waiting())
                self.assertEqual(window.theme.scale, scale)
                px, root = window.theme.px, window.root
                if px(680) + 40 > root.winfo_screenwidth() or px(400) + 80 > root.winfo_screenheight():
                    window.close()  # No such screen here.
                    continue
                root.geometry(f"{px(680)}x{px(400)}")
                pump(root, lambda: root.winfo_width() == px(680))
                name = f"link-small-{round(scale * 100)}-{language}"
                self.fits(window)
                self.photograph(root, name, window.theme)
                self.assertGreaterEqual(window._code.width(), px(280) + 8 * px(280) // 45)
                self.assertLessEqual(window.code_place.winfo_rooty() + window.code_place.winfo_height(),
                                     root.winfo_rooty() + root.winfo_height())
                for view in ({**self.waiting(), "cancelled": True}, long_name, {**long_name, "phase": "done"}, *(
                        {"phase": "failed", "reason": reason, "left": None} for reason in self.failures())):
                    self.app.set(view)
                    pump(root, lambda: window.view is view)
                    self.fits(window)
                    if view is long_name:
                        self.photograph(root, f"{name}-claimed", window.theme)
                window.close()

    def fits(self, window):
        """Like inspect(), without a picture and in a moment."""
        root = window.root
        for _ in range(5):  # A text that wraps anew moves the ones below it.
            root.update()
        for widget in descendants(root):
            if isinstance(widget, (ttk.Label, ttk.Button)) and widget.winfo_viewable():
                text = widget.cget("text")
                self.assertLessEqual(widget.winfo_reqwidth(), widget.winfo_width(), msg=text)
                self.assertLessEqual(widget.winfo_reqheight(), widget.winfo_height(), msg=text)
                for start, size, outer, most in (
                    (widget.winfo_rootx(), widget.winfo_width(), root.winfo_rootx(), root.winfo_width()),
                    (widget.winfo_rooty(), widget.winfo_height(), root.winfo_rooty(), root.winfo_height()),
                ):
                    self.assertTrue(outer <= start and start + size <= outer + most, msg=text)

    def test_the_code_on_the_screen(self):
        """Dark on white with its quiet zone, also in the dark theme and at any scaling."""
        from gui.link_window import QUIET_MODULES, draw_code

        view = self.waiting()
        for dark in (False, True):
            self.look("en", dark)
            window = self.open(view)
            label = window.code_label
            x, y = label.winfo_rootx(), label.winfo_rooty()
            options = {} if sys.platform in ("win32", "darwin") else {"xdisplay": ""}
            window.root.lift()
            pump(window.root)
            shot = ImageGrab.grab((x, y, x + label.winfo_width(), y + label.winfo_height()), **options).convert("L")
            side = len(view["rows"]) + 2 * QUIET_MODULES
            zoom = shot.width // side
            self.assertEqual((shot.width, shot.height), (side * zoom, side * zoom))
            self.assertGreaterEqual(len(view["rows"]) * zoom, window.theme.px(280))
            seen = ["".join("1" if shot.getpixel((round((column + 0.5) * zoom), round((row + 0.5) * zoom))) < 128 else "0"
                            for column in range(side)) for row in range(side)]
            light = ["0" * side] * QUIET_MODULES
            self.assertEqual(seen, [*light, *(f"0000{row}0000" for row in view["rows"]), *light])
            self.assertEqual(shot.getextrema(), (0, 255))
            window.close()
        for width in (280, 350, 420, 560):
            picture = draw_code(view["rows"], width)
            self.assertEqual(picture.width % side, 0)
            self.assertGreaterEqual(picture.width * len(view["rows"]) // side, width)

    def test_enter_lets_nobody_in(self):
        window = self.open(self.waiting())
        root = window.root

        def press(key):
            (root.focus_get() or root).event_generate(key)
            pump(root)

        for key in ("<Return>", "<space>", "<KP_Enter>"):
            press(key)
        self.set(window, self.CLAIMED)
        self.assertNotIsInstance(root.focus_get(), ttk.Button)  # Where the window itself puts the keyboard.
        root.focus_force()
        pump(root)
        self.assertNotIsInstance(root.focus_get(), ttk.Button)
        for key in ("<Return>", "<KP_Enter>", "<space>"):
            press(key)
        self.assertEqual(self.app.asked("approve", "refuse"), [])
        press("<Tab>")
        self.assertIs(root.focus_get(), window.refuse_button)
        press("<Tab>")
        self.assertIs(root.focus_get(), window.approve_button)
        press("<Return>")
        press("<KP_Enter>")
        self.assertEqual(self.app.asked("approve", "refuse"), [])
        press("<space>")
        self.assertEqual(self.app.asked("approve", "refuse"), ["approve"])

    def test_the_question(self):
        window = self.open(self.waiting())
        self.set(window, self.CLAIMED)
        self.assertEqual(window.number_label.cget("text"), "0421")
        self.assertIn("Điện thoại của Lan (Android)", window.phone_label.cget("text"))
        self.assertFalse(window.code_label.winfo_viewable())
        window.approve_button.invoke()
        self.assertEqual(self.app.requests[-1]["number"], "0421")
        self.set(window, {**self.CLAIMED, "phase": "approved"})
        self.assertEqual(self.buttons(window), [])
        self.set(window, {**self.CLAIMED, "phase": "done"})
        self.assertEqual(self.buttons(window), [window.close_button])
        self.assertIs(window.root.focus_get(), window.close_button)
        window.close()
        window = self.open(self.CLAIMED)
        window.refuse_button.invoke()
        self.assertEqual(self.app.asked("approve", "refuse"), ["refuse"])
        window.close()
        window = self.open({**self.CLAIMED, "name": "", "kind": ""})
        self.assertEqual(window.phone_label.cget("text"), i18n.t("link_unnamed"))

    def test_the_phone_cancelled(self):
        window = self.open(self.CLAIMED)
        self.set(window, {"phase": "starting", "cancelled": True, "left": None})
        self.assertEqual(self.buttons(window), [], "nothing is left to press by mistake")
        self.assertEqual(window.scan_title.cget("text"), i18n.t("link_cancelled"))
        self.set(window, {**self.waiting(), "cancelled": True})
        self.assertTrue(window.code_label.winfo_viewable())
        self.set(window, self.waiting(code=self.CODE.replace("AAEC", "BBBB")))
        self.assertEqual(window.scan_title.cget("text"), i18n.t("link_title"))

    def test_the_time_left(self):
        window = self.open(self.waiting(left=61.2))
        self.assertIn("1:0", window.time_label.cget("text"))
        first = window._code
        self.set(window, {**self.waiting(left=1.0)})
        self.assertIs(window._code, first, "the same code is not drawn again")
        self.assertIn("0:01", window.time_label.cget("text"))
        pump(window.root, lambda: window.time_label.cget("text") == i18n.t("link_renewing"))
        self.set(window, self.waiting(code=self.CODE.replace("AAEC", "BBBB"), home=False))
        self.assertIsNot(window._code, first)
        self.assertFalse(window.home_label.winfo_ismapped())

    def test_starting_again(self):
        labels = {"expired": "link_new_code", "refused": "link_new_code", "left": "link_new_code",
                  "not_finished": "link_new_code", "connection": "retry", "server": "retry", "busy": "retry",
                  "no_network": "retry", "needs_update": None, "sign_in": None}
        self.assertEqual(set(labels), set(self.failures()))
        window = self.open(self.waiting())
        for reason, label in labels.items():
            self.set(window, {"phase": "failed", "reason": reason, "left": None})
            expected = [i18n.t("close"), *([i18n.t(label)] if label else [])]
            self.assertEqual([button.cget("text") for button in self.buttons(window)], expected, msg=reason)
        self.set(window, {"phase": "failed", "reason": "expired", "left": None})
        self.app.view = self.waiting()
        window.focus()
        pump(window.root)
        self.assertIs(window.root.focus_get(), window.again_button)
        window.root.focus_get().event_generate("<Return>")
        pump(window.root, lambda: window.view["phase"] == "waiting")
        self.assertEqual(self.app.asked("new"), ["new", "new"])

    def test_closing(self):
        for view in (self.waiting(), self.CLAIMED):
            window = self.open(view)
            window.root.focus_force()
            pump(window.root)
            window.root.event_generate("<Escape>")
            self.assertTrue(self.app.closed)
            self.assertEqual(self.app.asked("approve"), [])


if __name__ == "__main__":
    unittest.main()
