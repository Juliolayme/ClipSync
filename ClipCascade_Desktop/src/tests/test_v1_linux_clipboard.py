"""Which clipboard tool the Linux app uses. Needs neither a display nor xclip."""
import os
import tempfile
import time
import unittest
from unittest import mock

import v1_support  # noqa: F401

from clipboard import clipboard_monitor_linux as monitor

EMPTY = (False, "Error: target TARGETS not available\n")  # What xclip answers before the first copy.


class TestClipboardTool(unittest.TestCase):
    def test_empty_clipboard_on_x11_still_uses_xclip(self):
        """The app often starts with the computer, before anything was copied."""
        with mock.patch.dict(os.environ), mock.patch.object(monitor, "execute_command", return_value=EMPTY):
            os.environ.pop("WAYLAND_DISPLAY", None)
            self.assertTrue(monitor.is_x_clipboard_owner())

    def test_wayland_is_still_asked(self):
        with mock.patch.dict(os.environ, WAYLAND_DISPLAY="wayland-0"):
            for answer in (EMPTY, (True, b"TARGETS\n")):
                with mock.patch.object(monitor, "execute_command", return_value=answer):
                    self.assertEqual(monitor.is_x_clipboard_owner(), answer[0])


    @unittest.skipIf(os.name == "nt", "a Linux command")
    def test_a_tool_that_never_answers_does_not_end_the_watching(self):
        """xclip hangs when what it reads is replaced halfway."""
        with mock.patch.object(monitor, "_COMMAND_TIMEOUT_SEC", 0.1):
            self.assertEqual(monitor.execute_command("sleep", "60"), (False, "No answer from sleep"))

    def pretend_xclip(self, script):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, "xclip")
        with open(path, "w") as tool:
            tool.write("#!/bin/sh\n" + script)
        os.chmod(path, 0o755)
        patch = mock.patch.dict(os.environ, PATH=folder.name + os.pathsep + os.environ["PATH"])
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(monitor._slow_commands.clear)

    @unittest.skipIf(os.name == "nt", "a Linux command")
    def test_a_stuck_xclip_holds_up_later_copies_only_briefly(self):
        """Two programs reading one large picture leave one of them waiting for good."""
        self.pretend_xclip("exec sleep 60\n")
        with mock.patch.object(monitor, "_XCLIP_FIRST_TIMEOUT_SEC", 0.3):
            began = time.monotonic()
            self.assertEqual(monitor.execute_command("xclip", "-o"), (False, "No answer from xclip"))
            self.assertLess(time.monotonic() - began, 5)

    @unittest.skipIf(os.name == "nt", "a Linux command")
    def test_content_that_is_only_slow_is_read_at_the_next_look(self):
        self.pretend_xclip("sleep 1\nprintf picture\n")
        with mock.patch.object(monitor, "_XCLIP_FIRST_TIMEOUT_SEC", 0.3):
            self.assertFalse(monitor.execute_command("xclip", "-o")[0])
            self.assertEqual(monitor.execute_command("xclip", "-o"), (True, b"picture"))

    @unittest.skipIf(os.name == "nt", "a Linux command")
    def test_stopping_does_not_wait_for_a_stuck_tool(self):
        """Quit once took longer than 12 s because of it."""
        self.pretend_xclip("exec sleep 60\n")
        with mock.patch.object(monitor, "_runner", lambda *_: monitor.execute_command("xclip", "-o")):
            monitor.on_update(lambda *_: None)
            time.sleep(0.3)
            began = time.monotonic()
            monitor.stop()
            self.assertLess(time.monotonic() - began, 2)
        self.assertIsNone(monitor._clipboard_thread)
        self.assertFalse(monitor._stopping.is_set())


class TestCells(unittest.TestCase):
    """LibreOffice and Excel offer copied cells as text and as a picture of the cells."""

    def reported(self, monitor_function, text, picture=b"png"):
        seen, targets = [], b"TARGETS\nUTF8_STRING\nimage/png\n"

        def execute(*command):
            if "TARGETS" in command or "-l" in command:
                return True, targets
            if "image/png" in command:
                return True, picture
            return (True, text.encode()) if text is not None else (False, "Error: target UTF8_STRING not available")

        looks = iter([True] * 4 + [False])
        process = mock.Mock(**{"poll.return_value": None, "stdout.readline.side_effect": [b"\n", b"\n", b""]})
        with mock.patch.object(monitor, "execute_command", side_effect=execute), \
                mock.patch.object(monitor, "_run_poll", mock.Mock(is_set=lambda: next(looks, False))), \
                mock.patch.object(monitor.time, "sleep"), \
                mock.patch.object(monitor.subprocess, "Popen", return_value=process), \
                mock.patch.object(monitor, "_callback_update", lambda *event: seen.append(event)):
            monitor_function()
        return seen

    def test_text_wins_over_the_picture_of_it(self):
        for run in (lambda: self.poll(True), lambda: self.poll(False), lambda: monitor._monitor_wl_watch(True, True)):
            self.assertEqual(self.reported(run, "Tên\tSố\nCám\t12"), [("text", "Tên\tSố\nCám\t12")])
            self.assertEqual(self.reported(run, " \n"), [("image", b"png")])
            self.assertEqual(self.reported(run, None), [("image", b"png")])

    @staticmethod
    def poll(x_mode):
        """Start with an empty clipboard, or the first content counts as older than the app."""
        answers, empty = monitor.execute_command, [EMPTY]
        with mock.patch.object(
                monitor, "execute_command", side_effect=lambda *command: empty.pop() if empty else answers(*command)):
            monitor._monitor_x_wl_clipboard(x_mode, True, True)


class TestStarting(unittest.TestCase):
    def reported(self, *contents):
        """What the polling monitor reports when these are found one after another; None is an empty clipboard."""
        left, seen = list(contents), []

        def execute(*command):
            if command[-2:] == ("TARGETS", "-o"):
                if left[0] is None:
                    left.pop(0)
                    return EMPTY
                return True, b"TARGETS\nUTF8_STRING\n" if isinstance(left[0], str) else b"TARGETS\nimage/png\n"
            content = left.pop(0)
            return True, content.encode() if isinstance(content, str) else content

        def sleep(_seconds):
            if not left:
                monitor._run_poll.clear()

        monitor._run_poll.set()
        with mock.patch.object(monitor, "execute_command", side_effect=execute), \
                mock.patch.object(monitor.time, "sleep", side_effect=sleep), \
                mock.patch.object(monitor, "_callback_update", lambda kind, content: seen.append(content)):
            monitor._monitor_x_wl_clipboard(True, enable_image_monitoring=True, enable_file_monitoring=True)
        return seen

    def test_what_was_copied_before_the_app_started_stays_here(self):
        """Sending it would replace something newer on every other device."""
        self.assertEqual(self.reported("cũ", "cũ", "mới"), ["mới"])
        self.assertEqual(self.reported(b"old picture", b"new picture"), [b"new picture"])

    def test_what_was_copied_before_the_app_started_stays_here_even_if_slow(self):
        """The short first try fails; the picture read at the second look is still the old one."""
        for later, reported in ((b"old picture", []), ("mới", ["mới"])):
            looks, seen = [b"old picture", later], []

            def execute(*command):
                if command[-2:] == ("TARGETS", "-o"):
                    return True, b"TARGETS\nUTF8_STRING\n" if isinstance(looks[0], str) else b"TARGETS\nimage/png\n"
                content = looks.pop(0)
                if looks:
                    monitor._slow_commands.add(command)
                    return False, "No answer from xclip"
                monitor._slow_commands.discard(command)
                return True, content.encode() if isinstance(content, str) else content

            monitor._run_poll.set()
            with mock.patch.object(monitor, "execute_command", side_effect=execute), \
                    mock.patch.object(monitor.time, "sleep", lambda _: looks or monitor._run_poll.clear()), \
                    mock.patch.object(monitor, "_callback_update", lambda kind, content: seen.append(content)):
                monitor._monitor_x_wl_clipboard(True, enable_image_monitoring=True, enable_file_monitoring=True)
            self.assertEqual(seen, reported)

    def test_the_first_copy_after_an_empty_start_is_reported(self):
        self.assertEqual(self.reported(None, "đầu tiên"), ["đầu tiên"])


if __name__ == "__main__":
    unittest.main()
