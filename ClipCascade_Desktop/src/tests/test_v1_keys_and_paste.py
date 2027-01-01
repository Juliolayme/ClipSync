"""Choosing a shortcut, and what is kept about the window to paste into. Windows itself: test_v1_windows_paste.py."""
import os
import tempfile
import unittest
from unittest import mock

import v1_support

v1_support.ensure_crypto()

from core.config import Config  # noqa: E402
from history.panel import HistoryPanel  # noqa: E402
from utils.global_hotkey import hotkey_text, parse_hotkey  # noqa: E402
from utils.hotkeys import DEFAULTS, Hotkeys, problem_with  # noqa: E402
from utils.paste import Paster  # noqa: E402


class FakeHotkey:
    def __init__(self, text, callback, what=""):
        self.text, self.callback = text, callback

    def start(self):
        if self.text in self.taken or self.text in self.registered:
            return False
        self.registered[self.text] = self.callback
        return True

    def stop(self):
        del self.registered[self.text]


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "DATA")
        self.config = Config(file_name=self.path)


class TestChoosing(Case):
    def setUp(self):
        super().setUp()
        FakeHotkey.taken, FakeHotkey.registered = set(), {}
        self.hotkeys = Hotkeys(self.config, FakeHotkey)
        self.pressed = []
        self.callbacks = {name: lambda name=name: self.pressed.append(name) for name in DEFAULTS}

    def registered(self):
        return sorted(FakeHotkey.registered)

    def test_text_and_keys_are_the_same_thing(self):
        for text in ("Ctrl+Alt+H", "Ctrl+Shift+F12", "Alt+Win+7", "Ctrl+Alt+Shift+Win+Z", "Win+F24"):
            self.assertEqual(hotkey_text(*parse_hotkey(text)), text)
        self.assertEqual(hotkey_text(*parse_hotkey("win+ctrl+a")), "Ctrl+Win+A")

    def test_what_every_program_needs_is_refused(self):
        for text, problem in (
            ("Ctrl+C", "common"), ("Ctrl+V", "common"), ("Alt+F", "common"), ("Win+E", "common"), ("Alt+F4", "common"),
            ("Ctrl+F4", "common"), ("Win+F5", "common"), ("Ctrl+F5", ""), ("Alt+F9", ""), ("Ctrl+Shift+V", ""),
            ("Ctrl+Alt+H", ""), ("Alt+Win+H", ""),
        ):
            self.assertEqual(problem_with(*parse_hotkey(text)), problem, msg=text)
        self.assertEqual(problem_with(4, ord("H")), "modifier")
        self.assertEqual(problem_with(3, None), "key")

    def test_a_new_one_counts_at_once_and_is_saved(self):
        self.hotkeys.start(self.callbacks)
        changed = self.hotkeys.on_change = mock.Mock()
        self.assertEqual(self.hotkeys.set("history", "ctrl+shift+j"), {"problem": "", "types": ""})
        self.assertEqual(self.registered(), ["Ctrl+Shift+J"])
        self.assertEqual(self.hotkeys.working("history"), "Ctrl+Shift+J")
        self.assertEqual(changed.call_count, 1)
        FakeHotkey.registered["Ctrl+Shift+J"]()
        self.assertEqual(self.pressed, ["history"])
        loaded = Config(file_name=self.path)
        loaded.load()
        self.assertEqual(loaded.data["history_hotkey"], "Ctrl+Shift+J")
        self.hotkeys.set("plain_text", "Ctrl+Alt+P")
        self.assertEqual(self.registered(), ["Ctrl+Alt+P", "Ctrl+Shift+J"])
        self.hotkeys.set("history", "")
        self.assertEqual((self.registered(), self.hotkeys.working("history")), (["Ctrl+Alt+P"], ""))
        self.hotkeys.stop()
        self.assertEqual(self.registered(), [])

    def test_the_old_one_stays_when_the_new_one_does_not_work(self):
        self.config.data["plain_text_hotkey"] = "Ctrl+Alt+P"
        FakeHotkey.taken = {"Ctrl+Alt+K"}
        self.hotkeys.start(self.callbacks)
        before = self.registered()
        for text, problem in (("Ctrl+Alt+K", "taken"), ("alt+ctrl+p", "same"), ("Ctrl+V", "common"), ("Ctrl+Alt+?", "key")):
            self.assertEqual(self.hotkeys.set("history", text)["problem"], problem)
        with mock.patch.object(self.config, "save_preferences", return_value=False):
            self.assertEqual(self.hotkeys.set("history", "Ctrl+Alt+J")["problem"], "not_saved")
            self.assertEqual(self.hotkeys.set("history", "")["problem"], "not_saved")
        self.assertEqual(self.registered(), before)
        self.assertEqual(self.hotkeys.working("history"), "Ctrl+Alt+H")
        self.assertEqual(self.hotkeys.set("history", "Ctrl+Alt+H")["problem"], "")  # The same again.
        self.assertEqual(self.registered(), before)

    def test_while_a_field_waits_nothing_is_registered(self):
        self.hotkeys.start(self.callbacks)
        self.hotkeys.wait_for_keys(True)
        self.assertEqual(self.registered(), [])
        self.assertFalse(self.hotkeys.snapshot()["history"]["taken"])
        self.assertEqual(self.hotkeys.set("history", "Ctrl+Alt+J")["problem"], "")
        self.assertEqual(self.registered(), [])  # Tried, and let go again.
        self.hotkeys.wait_for_keys(False)
        self.assertEqual(self.registered(), ["Ctrl+Alt+J"])
        self.hotkeys.wait_for_keys(True)
        self.hotkeys.stop()
        self.hotkeys.wait_for_keys(False)  # The window closes after the app has let go.
        self.assertEqual(self.registered(), [])

    def test_before_the_app_listens_it_is_only_tried(self):
        FakeHotkey.taken = {"Ctrl+Alt+K"}
        self.assertEqual(self.hotkeys.set("history", "Ctrl+Alt+K")["problem"], "taken")
        self.assertEqual(self.hotkeys.set("history", "Ctrl+Alt+J")["problem"], "")
        self.assertEqual(self.registered(), [])

    def test_old_settings_go_on(self):
        """Also one that nobody could choose any more, and one that cannot be read."""
        self.config.data.update(history_hotkey="ctrl+h", plain_text_hotkey="Ctrl+Alt+ß")
        hotkeys = Hotkeys(self.config, FakeHotkey)
        hotkeys.start(self.callbacks)
        self.assertEqual(hotkeys.working("history"), "ctrl+h")
        self.assertEqual(hotkeys.set("history", "Ctrl+Alt+H")["problem"], "")

    def test_one_that_is_taken_is_known_as_such(self):
        FakeHotkey.taken = {"Ctrl+Alt+H"}
        self.hotkeys.start(self.callbacks)
        self.assertEqual(self.hotkeys.snapshot()["history"], {"text": "Ctrl+Alt+H", "default": "Ctrl+Alt+H", "taken": True})
        self.assertEqual(self.hotkeys.working("history"), "")


NOTEPAD = {"window": 100, "thread": 10, "process": 1, "class": "Notepad"}
OURS = {"window": 200, "thread": 20, "process": 2, "class": "TkTopLevel"}


class TestTheWindowToPasteInto(Case):
    def setUp(self):
        super().setUp()
        self.front, self.found = NOTEPAD, 7
        self.paster = Paster(self.config, lambda copied: self.found, lambda: self.front, lambda: {2})

    def panel(self):
        service = mock.Mock(closing=False)
        service.get.return_value = ("text", "một")
        service.is_here.return_value = False
        panel = HistoryPanel(service, lambda *found, **options: found, target=None, reader=mock.Mock(), paster=self.paster)
        panel._start_process = mock.Mock(side_effect=OSError)  # No window in this test.
        return panel

    def test_it_is_looked_at_before_our_window_opens(self):
        panel = self.panel()
        order = []
        self.paster._front = lambda: order.append("front") or NOTEPAD
        panel._start_process.side_effect = lambda options: order.append("window") or (_ for _ in ()).throw(OSError())
        with self.assertLogs():
            panel.open(by_shortcut=True)
        self.assertEqual(order, ["front", "window"])
        self.assertEqual(panel._answer({"op": "copy", "id": 1, "paste": True}), {"into": NOTEPAD, "position": 7, "problem": ""})
        self.assertIs(panel._answer({"op": "copy", "id": 1}), True)
        with self.assertLogs():
            panel.open()  # From the tray.
        self.assertIs(panel._answer({"op": "copy", "id": 1, "paste": True}), True)

    def test_pressing_the_shortcut_again_keeps_it(self):
        self.paster.remember()
        self.front = OURS
        self.paster.remember()
        self.assertEqual(self.paster.target, NOTEPAD)
        self.front = {**NOTEPAD, "window": 101}
        self.paster.remember()
        self.assertEqual(self.paster.target["window"], 101)

    def test_the_window_from_the_last_time_is_forgotten(self):
        """The history was closed without a choice. Later the shortcut is pressed in a window of this app."""
        panel = self.panel()
        with self.assertLogs():
            panel.open(by_shortcut=True)
        self.assertTrue(self.paster.ready)
        self.front = OURS
        with self.assertLogs():
            panel.open(by_shortcut=True)
        self.assertFalse(self.paster.ready)

    def test_our_own_window_is_never_one(self):
        self.front = OURS
        self.paster.remember()
        self.assertFalse(self.paster.ready)

    def test_windows_without_a_place_for_it(self):
        for name in ("Progman", "Shell_TrayWnd", "mintty", "PuTTY", "Vim"):
            self.paster.remember()
            self.front = {**NOTEPAD, "class": name}
            self.paster.remember()
            self.assertFalse(self.paster.ready, msg=name)
            self.front = NOTEPAD
        self.front = None
        self.paster.remember()
        self.assertFalse(self.paster.ready)

    def test_the_setting(self):
        self.paster.remember()
        self.assertTrue(self.paster.ready)
        self.config.save_preferences({"paste_on_enter": False})
        self.assertFalse(self.paster.ready)

    def test_something_else_on_the_clipboard_is_not_pasted(self):
        self.paster.remember()
        self.found = None
        self.assertEqual(self.paster.order("text", ("text", "x"))["problem"], "changed")

    def test_lines_in_a_command_window(self):
        for name, text, problem in (
            ("ConsoleWindowClass", "dir", ""), ("ConsoleWindowClass", "dir\r\n", "lines"), ("ConsoleWindowClass", "a\rb", "lines"),
            ("CASCADIA_HOSTING_WINDOW_CLASS", "a\nb", ""), ("Notepad", "a\nb", ""),
        ):
            self.front = {**NOTEPAD, "class": name}
            self.paster.remember()
            self.assertEqual(self.paster.order("text", ("text", text))["problem"], problem, msg=(name, text))

    def test_why_it_stayed_a_copy_is_logged(self):
        with self.assertLogs() as logs:
            self.paster.ended("elevated")
            self.paster.ended("pasted")
        self.assertEqual([record.getMessage() for record in logs.records], ["Copied without pasting (elevated)"])


if __name__ == "__main__":
    unittest.main()
