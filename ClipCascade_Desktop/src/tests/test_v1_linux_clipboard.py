"""Which clipboard tool the Linux app uses. Needs neither a display nor xclip."""
import os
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

    def test_the_first_copy_after_an_empty_start_is_reported(self):
        self.assertEqual(self.reported(None, "đầu tiên"), ["đầu tiên"])


if __name__ == "__main__":
    unittest.main()
