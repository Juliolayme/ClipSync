"""The shortcuts, what Enter does in the history, and the file for reporting a fault: pictures, keyboard, and what is asked for."""
import multiprocessing
import os
import sys
import threading
import tkinter as tk
import unittest
from unittest import mock

import v1_support

v1_support.ensure_crypto()

import i18n  # noqa: E402

from core.config import Config  # noqa: E402
from gui.login import LoginForm  # noqa: E402
from test_v1_ui import LOOKS, WindowCase, pump  # noqa: E402
from test_v1_ui_group1 import HISTORY, LETTER, SNIPPETS, HistoryWindowCase  # noqa: E402
from utils import fault_report, paste  # noqa: E402
from utils.hotkeys import Hotkeys  # noqa: E402
from utils.hotkeys_panel import HotkeysPanel  # noqa: E402
from utils.licences_panel import LicencesPanel  # noqa: E402
from utils.report_panel import ReportPanel  # noqa: E402


class FakeHotkey:
    """Stands in for RegisterHotKey."""
    taken = set()
    registered = []

    def __init__(self, text, callback, what=""):
        self.text, self.callback = text, callback

    def start(self):
        if self.text in self.taken or self.text in self.registered:
            return False
        self.registered.append(self.text)
        return True

    def stop(self):
        self.registered.remove(self.text)


class HotkeyCase(WindowCase):
    def setUp(self):
        super().setUp()
        FakeHotkey.taken, FakeHotkey.registered = set(), []
        self.config = Config(file_name=os.path.join(self.folder, "DATA"))
        self.hotkeys = Hotkeys(self.config, FakeHotkey)
        self.panel = HotkeysPanel(self.hotkeys)

    def start(self):
        self.hotkeys.start({"history": lambda: None, "plain_text": lambda: None})

    def serve(self, panel, window_class):
        app_end, window_end = multiprocessing.Pipe()
        process = mock.Mock()
        panel._process, panel._connection = process, app_end
        threading.Thread(target=panel._serve, args=(process, app_end), daemon=True).start()
        window = window_class(window_end, tk.Tk())
        self.addCleanup(window.close)
        return window

    def open(self):
        from gui.hotkeys_window import HotkeysWindow
        window = self.serve(self.panel, HotkeysWindow)
        pump(window.root, lambda: window.settings.history._shown is not None)
        return window

    def press(self, field, sequence, settle=True):
        field.entry.focus_force()
        field.update()
        # A virtual display has no Alt key, only the modifier that it usually is.
        field.entry.event_generate(sequence if sys.platform == "win32" else sequence.replace("Alt-", "Mod1-"))
        field.update()
        if settle:
            pump(field)


class TestHotkeysWindow(HotkeyCase):
    def test_looks(self):
        for language, dark in LOOKS:
            name = self.look(language, dark)
            self.start()
            window = self.open()
            self.inspect(window.root, f"hotkeys-{name}", window.theme)
            field = window.settings.history
            self.press(field, "<Control-Key-c>")
            self.inspect(window.root, f"hotkeys-common-{name}", window.theme)
            with mock.patch("utils.hotkeys.character_typed_by", return_value="@"):
                self.press(field, "<Control-Alt-Key-q>")
            self.assertIn("@", field.note.cget("text"))
            self.inspect(window.root, f"hotkeys-types-{name}", window.theme)
            FakeHotkey.taken = {"Ctrl+Shift+F8"}
            self.press(window.settings.plain_text, "<Control-Shift-F8>")
            self.inspect(window.root, f"hotkeys-taken-{name}", window.theme)
            window.close()
            self.hotkeys.stop()
            self.config.save_preferences({"history_hotkey": "Ctrl+Alt+H", "plain_text_hotkey": ""})

    def test_pressing_the_keys_changes_it_at_once(self):
        self.start()
        self.assertEqual(FakeHotkey.registered, ["Ctrl+Alt+H"])
        window = self.open()
        field = window.settings.history
        field.entry.focus_force()
        pump(window.root, lambda: FakeHotkey.registered == [])  # Or the present one would never arrive here.
        self.press(field, "<Control-Shift-Key-J>")
        self.assertEqual((field.value.get(), self.config.data["history_hotkey"]), ("Ctrl+Shift+J", "Ctrl+Shift+J"))
        window.close_button.focus_force()
        pump(window.root, lambda: FakeHotkey.registered == ["Ctrl+Shift+J"])
        self.assertEqual(self.hotkeys.working("history"), "Ctrl+Shift+J")

    def test_what_cannot_be_used_is_said_and_changes_nothing(self):
        FakeHotkey.taken = {"Ctrl+Shift+F8"}
        self.start()
        window = self.open()
        field = window.settings.history
        for sequence, problem in (
            ("<Key-k>", "modifier"), ("<Shift-Key-K>", "modifier"), ("<Control-Key-v>", "common"),
            ("<Alt-F4>", "common"), ("<Control-Alt-Key-comma>", "key"), ("<Control-Shift-F8>", "taken"),
        ):
            self.press(field, sequence)
            expected = i18n.t(f"hotkey_problem.{problem}").split("{")[0]
            self.assertTrue(field.note.cget("text").startswith(expected), msg=(sequence, field.note.cget("text")))
            self.assertEqual((field.value.get(), self.config.data["history_hotkey"]), ("Ctrl+Alt+H",) * 2)
        plain = window.settings.plain_text
        self.press(plain, "<Control-Alt-Key-h>")
        self.assertIn("Ctrl+Alt+H", plain.note.cget("text"))
        self.assertEqual(self.config.data["plain_text_hotkey"], "")

    def test_only_with_the_keyboard(self):
        self.start()
        window = self.open()
        self.assertIs(window.root.focus_get(), window.close_button)
        field, plain = window.settings.history, window.settings.plain_text
        stops = []
        for _ in range(7):
            (window.root.focus_get() or window.root).event_generate("<Tab>")
            window.root.update()
            stops.append(window.root.focus_get())
        self.assertEqual(stops, [field.entry, field.button, window.settings.paste_box, plain.entry, plain.button,
                                 window.close_button, field.entry])
        # Modifiers alone are shown, and Escape leaves it as it was without closing the window.
        field.entry.event_generate("<KeyPress-Control_L>")
        window.root.update()
        self.assertEqual(field.value.get(), "Ctrl+…")
        field.entry.event_generate("<Escape>")
        window.root.update()
        self.assertEqual(field.value.get(), "Ctrl+Alt+H")
        self.assertIs(window.root.focus_get(), field.button)
        self.assertFalse(window._closing)
        # Off with Backspace, and on again with the button.
        self.press(field, "<BackSpace>")
        self.assertEqual((field.value.get(), self.config.data["history_hotkey"]), ("Off", ""))
        field.button.focus_force()
        window.root.update()
        field.button.event_generate("<Return>")
        pump(window.root, lambda: self.config.data["history_hotkey"] == "Ctrl+Alt+H")
        pump(window.root, lambda: FakeHotkey.registered == ["Ctrl+Alt+H"])
        window.root.event_generate("<Escape>")
        pump_closed(window)

    def test_it_works_again_when_the_window_is_gone_while_it_waits(self):
        self.start()
        window = self.open()
        window.settings.history.entry.focus_force()
        pump(window.root, lambda: FakeHotkey.registered == [])
        window.close()
        wait(lambda: FakeHotkey.registered == ["Ctrl+Alt+H"])

    def test_one_that_is_taken_says_so_when_the_window_opens(self):
        FakeHotkey.taken = {"Ctrl+Alt+H"}
        self.start()
        window = self.open()
        self.assertIn("Another program uses Ctrl+Alt+H", window.settings.history.note.cget("text"))

    def test_pasting_can_be_turned_off(self):
        window = self.open()
        changed = self.panel.on_paste_changed = mock.Mock()
        window.settings.paste_box.invoke()
        pump(window.root, lambda: self.config.data["paste_on_enter"] is False)
        wait(lambda: changed.called)


def wait(condition):
    done = threading.Event()
    for _ in range(300):
        if condition():
            return
        done.wait(0.02)
    raise AssertionError("timed out")


def pump_closed(window):
    for _ in range(200):
        if window._closing:
            return
        window.root.update()
    raise AssertionError("The window is still open")


class TestSignInWindow(HotkeyCase):
    def form(self):
        form = LoginForm(self.config)
        self.addCleanup(lambda: form.winfo_exists() and form.close())
        form.offer_hotkeys(self.panel)
        form.offer_report(mock.Mock())
        form._toggle_extra_config()
        return form

    def test_looks(self):
        for language, dark in LOOKS:
            name = self.look(language, dark)
            form = self.form()
            self.inspect(form, f"login-hotkeys-{name}", form.theme)
            form.extra_canvas.yview_moveto(1)
            self.inspect(form, f"login-report-{name}", form.theme)
            form.close()

    @unittest.skipIf(sys.platform == "darwin", "Only Windows has this, and a Mac has other keys")
    def test_changing_one_before_signing_in(self):
        """Nothing is registered yet, but one that is taken is still found out."""
        FakeHotkey.taken = {"Ctrl+Shift+F8"}
        form = self.form()
        field = form.hotkey_settings.plain_text
        self.press(field, "<Control-Shift-F8>")
        self.assertIn("Another program", field.note.cget("text"))
        self.press(field, "<Control-Alt-Key-t>")
        self.assertEqual(self.config.data["plain_text_hotkey"], "Ctrl+Alt+T")
        self.assertEqual(FakeHotkey.registered, [])
        field.entry.event_generate("<Escape>")  # Stays on the page.
        form.update()
        self.assertTrue(form.show_extra)
        form._change_language("vi")
        self.assertEqual(form.hotkey_settings.plain_text.value.get(), "Ctrl+Alt+T")
        form.report_button.invoke()
        self.assertEqual(form.report_panel.open.call_count, 1)

    def test_signing_in_while_a_field_waits_for_keys(self):
        """A click on the button does not take the keyboard from the field, and then the window is gone."""
        self.start()
        form = self.form()
        form.hotkey_settings.history.entry.focus_force()
        pump(form, lambda: FakeHotkey.registered == [])
        form.close()
        self.assertEqual(FakeHotkey.registered, ["Ctrl+Alt+H"])
        self.assertEqual(self.hotkeys.set("history", "Ctrl+Alt+J")["problem"], "")
        self.assertEqual(FakeHotkey.registered, ["Ctrl+Alt+J"])


class TestReportWindow(HotkeyCase):
    def open(self):
        from gui.report_window import ReportWindow
        log = os.path.join(self.folder, "log")
        with open(log, "w", encoding="utf-8") as target:
            target.write("2027-01-01 10:20:30,123 - INFO - Websocket disconnected\n" * 40)
        self.report = fault_report.FaultReport(
            self.config, log, fault_report.RecentProblems(), hotkeys=self.hotkeys, store_works=lambda: True)
        window = self.serve(ReportPanel(self.report), ReportWindow)
        pump(window.root, lambda: window.report is not None)
        return window

    def test_looks(self):
        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open()
            self.inspect(window.root, f"report-{name}", window.theme)
            window._say(i18n.t("report_not_saved"), window.theme.danger)
            self.inspect(window.root, f"report-not-saved-{name}", window.theme)
            window.close()

    def test_just_what_is_shown_is_saved(self):
        window = self.open()
        self.assertIs(window.root.focus_get(), window.save_button)
        shown = window.field.get("1.0", "end-1c")
        self.assertIn("== Log of the app", shown)
        path = os.path.join(self.folder, "tệp báo lỗi.txt")
        with mock.patch("gui.report_window.filedialog.asksaveasfilename", return_value=path) as ask:
            window.save_button.invoke()
        self.assertRegex(ask.call_args.kwargs["initialfile"], r"^ClipCascade-problem-\d{8}-\d{4}\.txt$")
        with open(path, encoding="utf-8") as saved:
            self.assertEqual(saved.read(), shown)
        self.assertEqual(window.note.cget("text"), i18n.t("report_saved"))
        with mock.patch("gui.report_window.filedialog.asksaveasfilename",
                        return_value=os.path.join(self.folder, "nowhere", "x.txt")):
            window.save_button.invoke()
        self.assertEqual(window.note.cget("text"), i18n.t("report_not_saved"))

    def test_the_keyboard_leaves_the_text(self):
        window = self.open()
        window.field.focus_force()
        window.root.update()
        window.field.event_generate("<Tab>")
        window.root.update()
        self.assertIsNot(window.root.focus_get(), window.field)


class TestLicencesWindow(HotkeyCase):
    SOURCE = "https://github.com/Juliolayme/ClipSync/tree/0123456789abcdef"
    TEXT = f"ClipCascade\n    {SOURCE}\n\n" + "\n".join(f"Line {number} of a long licence." for number in range(15000))

    def open(self, found=None):
        from gui.licences_window import LicencesWindow
        found = found or mock.Mock(return_value=(self.TEXT, self.SOURCE))
        with mock.patch("utils.licences.read", found):
            window = self.serve(LicencesPanel(), LicencesWindow)
            pump(window.root, lambda: window.field.get("1.0", "1.5") != "")
        return window

    def test_looks(self):
        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open()
            self.inspect(window.root, f"licences-{name}", window.theme)
            window.close()

    def test_all_of_it_can_be_read_and_the_source_is_one_press_away(self):
        window = self.open()
        self.assertEqual(window.field.get("1.0", "end-1c"), self.TEXT)
        self.assertIs(window.root.focus_get(), window.field)
        window.field.event_generate("<End>")
        window.field.event_generate("x")
        self.assertEqual(window.field.get("1.0", "end-1c"), self.TEXT, "nobody changes a licence")
        with mock.patch("gui.licences_window.webbrowser.open") as browser:
            window.source_button.invoke()
            window.original_button.invoke()
        self.assertEqual([call.args[0] for call in browser.call_args_list],
                         [self.SOURCE, "https://github.com/Sathvik-Rao/ClipCascade"])
        window.field.event_generate("<Tab>")
        window.root.update()
        self.assertIsNot(window.root.focus_get(), window.field)

    def test_a_missing_file_is_said(self):
        window = self.open(mock.Mock(side_effect=FileNotFoundError("licences.txt")))
        self.assertEqual(window.field.get("1.0", "end-1c"), i18n.t("licences_missing"))


@unittest.skipIf(sys.platform == "darwin", "Only Windows has this, and a Mac has other keys")
class TestPasting(HistoryWindowCase):
    """The window's side. What Windows does with it is in test_v1_windows_paste.py."""
    TARGET = {"window": 1, "thread": 2, "process": 3, "class": "Edit"}

    def open(self, *args, target=TARGET, result=paste.PASTED, lines=False, **options):
        window = super().open(*args, **options)
        self.results = []
        self.paster = paste.Paster(self.config, lambda copied: 7, lambda: target, lambda: set())
        self.paster.remember()
        self.paster.ended = self.results.append
        self.panel.paster = self.paster
        self.panel._copy = lambda kind, content, here=False: self.copied.append((content, here)) or (kind, content)
        self.held = [True, False]
        self.pasted = []
        for name, stand_in in (
            ("keys_held", lambda: bool(self.held and self.held.pop(0))),
            ("paste_into", lambda *order: self.pasted.append(order) or result), ("bring_back", mock.Mock()),
        ):
            patcher = mock.patch.object(paste, name, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)
        window.refresh()
        pump(window.root, lambda: window.pastes == (target is not None))
        return window

    @mock.patch("gui.history_window.READ_DELAY_MS", 600_000)
    def test_looks(self):
        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open(HISTORY, SNIPPETS)
            self.inspect(window.root, f"paste-{name}", window.theme)
            for result, shown in (("lines", "lines"), ("elevated", "by-hand"), ("changed", "changed")):
                window._pastes_into = self.TARGET
                window._paste_ended(result)
                self.inspect(window.root, f"paste-not-{shown}-{name}", window.theme)
            window._cancel(window._status_timer)
            window._show_status()
            window._show_tab("snippets")
            pump(window.root, lambda: window._total)
            self.inspect(window.root, f"paste-snippets-{name}", window.theme)
            window._fill_in({"text": LETTER}, paste_it=True)
            self.inspect(window.root, f"paste-fill-{name}", window.theme)
            window.close()

    def texts(self):
        return [content for content, _ in self.copied]

    def test_enter_copies_and_pastes(self):
        window = self.open(HISTORY)
        self.assertIn("Enter to paste", window.status_label.cget("text"))
        self.key(window, "<Down>")
        self.key(window, "<Return>")
        self.key(window, "<Return>")  # The key repeats itself.
        pump_until(window, lambda: self.closed)
        self.assertEqual(self.texts(), [HISTORY[2][0]])
        self.assertEqual(self.pasted, [(self.TARGET, 7)])
        self.assertEqual(self.held, [], "it waited for the keys to go up")
        wait(lambda: self.results == ["pasted"])

    def test_control_enter_only_copies(self):
        window = self.open(HISTORY)
        self.key(window, "<Control-Return>")
        pump_until(window, lambda: self.closed)
        self.assertEqual((self.texts(), self.pasted), ([HISTORY[3][0]], []))

    def test_the_menu_says_what_enter_does(self):
        window = self.open(HISTORY)
        window._menu_for_selected()
        menu = self.menus[-1]
        self.assertEqual([(menu.entrycget(row, "label"), menu.entrycget(row, "accelerator")) for row in (0, 1)],
                         [("Paste", "Enter"), ("Copy", "Ctrl+Enter")])
        menu.invoke(1)
        pump_until(window, lambda: self.copied)
        self.assertEqual(self.pasted, [])

    def test_opened_from_the_tray_enter_copies(self):
        window = self.open(HISTORY, target=None)
        self.assertIn("Enter to copy", window.status_label.cget("text"))
        self.key(window, "<Return>")
        pump_until(window, lambda: self.closed)
        self.assertEqual((self.texts(), self.pasted), ([HISTORY[3][0]], []))

    def test_after_using_another_program_enter_copies(self):
        window = self.open(HISTORY)
        with mock.patch.object(paste, "another_is_in_front", return_value=False):
            window._look_where_one_is()  # Only between parts of this window.
            self.assertTrue(window.pastes)
        with mock.patch.object(paste, "another_is_in_front", return_value=True):
            window.root.event_generate("<FocusOut>")
            pump(window.root, lambda: self.paster.target is None)
            pump(window.root, lambda: "Enter to copy" in window.status_label.cget("text"))
        self.key(window, "<Return>")
        pump_until(window, lambda: self.closed)
        self.assertEqual((self.texts(), self.pasted), ([HISTORY[3][0]], []))

    def test_when_it_never_came_to_the_front_enter_copies(self):
        """Windows can refuse that. Then nothing says when the person goes on to another program."""
        window = self.open(HISTORY)
        with mock.patch.object(paste, "another_is_in_front", return_value=True):
            window._ticks = 0
            window._tick()
            pump(window.root, lambda: self.paster.target is None)
        self.key(window, "<Return>")
        pump_until(window, lambda: self.closed)
        self.assertEqual((self.texts(), self.pasted), ([HISTORY[3][0]], []))

    def test_turned_off_enter_copies(self):
        window = self.open(HISTORY)
        self.config.data["paste_on_enter"] = False
        self.panel.notify_changed()
        pump(window.root, lambda: not window.pastes)
        self.assertIn("Enter to copy", window.status_label.cget("text"))

    def test_when_it_cannot_be_pasted_it_says_so_and_stays_a_copy(self):
        for result in ("gone", "elevated", "held", "front", "blocked"):
            self.closed = []
            window = self.open(HISTORY, result=result)
            self.key(window, "<Return>")
            pump(window.root, lambda: self.pasted)
            self.assertEqual(window.status_label.cget("text"), "Copied. Press Ctrl+V to paste.", msg=result)
            self.assertFalse(self.closed)
            pump_until(window, lambda: self.closed)

    def test_when_the_clipboard_has_changed_nothing_is_pasted_and_it_can_be_tried_again(self):
        window = self.open(HISTORY, result="changed")
        self.key(window, "<Return>")
        pump(window.root, lambda: self.pasted)
        self.assertIn("has just changed", window.status_label.cget("text"))
        self.key(window, "<Return>")
        pump(window.root, lambda: len(self.pasted) == 2)
        self.assertEqual(len(self.copied), 2)

    def test_several_lines_are_not_pasted_into_a_command_window(self):
        window = self.open([("rm a\nrm b", "local", ())], target={**self.TARGET, "class": "ConsoleWindowClass"})
        self.key(window, "<Return>")
        pump(window.root, lambda: "several lines" in window.status_label.cget("text"))
        self.assertEqual((self.texts(), self.pasted), (["rm a\nrm b"], []))
        self.assertEqual(paste.bring_back.call_args.args, ({**self.TARGET, "class": "ConsoleWindowClass"},))

    def test_an_item_that_has_just_reached_its_end(self):
        """What may be sensitive goes by itself, also in the moment before Enter."""
        window = self.open(HISTORY)
        self.service.store().delete(window.list.selected_item["id"])
        self.key(window, "<Return>")
        pump(window.root, lambda: window.status_label.cget("text") == i18n.t("history_copy_failed"))
        self.assertEqual((self.copied, self.pasted), ([], []))
        window.refresh()
        pump(window.root, lambda: len(window.list.items) == len(HISTORY) - 1)
        self.key(window, "<Return>")
        pump_until(window, lambda: self.closed)
        self.assertEqual((self.texts(), len(self.pasted)), ([HISTORY[2][0]], 1))

    def test_with_a_filter_only_what_it_shows(self):
        window = self.open(HISTORY)
        window._set_filter("image")
        self.key(window, "<Return>", window.search_entry)
        pump(window.root)
        self.assertEqual((self.copied, self.pasted), ([], []))
        window._set_filter("link")
        self.key(window, "<Return>", window.search_entry)
        pump_until(window, lambda: self.closed)
        self.assertEqual(self.texts(), [HISTORY[0][0]])

    def test_a_snippet(self):
        window = self.open(HISTORY, SNIPPETS, tab="snippets")
        self.key(window, "<Return>")
        pump_until(window, lambda: self.closed)
        self.assertEqual(self.texts(), [SNIPPETS[0][1]])
        self.assertEqual(len(self.pasted), 1)

    def test_a_snippet_to_fill_in(self):
        for sequence, pastes in (("<Return>", 1), ("<Control-Return>", 0)):
            self.closed = []
            window = self.open(HISTORY, [("", "Chào {tên}")], tab="snippets")
            self.key(window, "<Return>")
            pump(window.root, lambda: window.prompt is not None)
            window.field_entries[0].insert(0, "Lan")
            self.key(window, sequence, window.field_entries[0])
            pump_until(window, lambda: self.closed)
            self.assertEqual((self.texts(), len(self.pasted)), (["Chào Lan"], pastes))


def pump_until(window, condition):
    """Also when the window goes away meanwhile."""
    import time
    deadline = time.monotonic() + 8
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("The window did not get there in time")
        if not window._closing:
            window.root.update()
        time.sleep(0.01)


if __name__ == "__main__":
    unittest.main()
