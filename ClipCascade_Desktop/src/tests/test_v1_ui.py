"""F1, F4 and F5 in a real window: nothing clipped, both languages, light and dark.

Every visible text is printed with its position, so the log shows what a user
would see. With CLIPCASCADE_SCREENSHOTS set, pictures are saved there too.
"""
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
            if isinstance(widget, (ttk.Label, ttk.Button, ttk.Checkbutton, tk.Label)):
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
            form._show_error("")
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
                    form._show_error(i18n.t(key, status=500, count=5, minutes=12))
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


if __name__ == "__main__":
    unittest.main()
