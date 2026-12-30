"""Which program a copy comes from, asked of the real system where a display is there."""
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

import v1_support
from core.constants import LINUX, PLATFORM
from utils import programs
from utils.programs import ProgramRules
from v1_support import MemoryConfig

# A program with a window that owns the clipboard, and a second text a little later.
OWNER = """
import tkinter, sys
root = tkinter.Tk()
root.title("Chủ bảng nhớ tạm")
def copy(text):
    root.clipboard_clear()
    root.clipboard_append(text)
    root.update()
    print(text, flush=True)
root.after(200, lambda: copy(sys.argv[1]))
if len(sys.argv) > 2:
    root.after(1500, lambda: copy(sys.argv[2]))
root.mainloop()
"""


class TestRules(unittest.TestCase):
    def test_names(self):
        rules = ProgramRules(MemoryConfig())
        self.assertTrue(rules.set(r"C:\Program Files\KeePass\KeePass.exe", False))
        self.assertTrue(rules.set("/usr/bin/bitwarden", True))
        for name, expected in (("keepass.exe", "nothing"), ("KEEPASS", "nothing"), ("KeePassXC.exe", None),
                               ("bitwarden", "here"), ("Bitwarden.EXE", "here"), (None, None), ("", None)):
            self.assertEqual(rules.rule_for(name), expected, name)
        rules.set("KEEPASS", True)
        self.assertEqual(rules.list(), [{"name": "KeePass.exe", "keep": True}, {"name": "bitwarden", "keep": True}])
        rules.remove("keepass.exe")
        self.assertEqual([rule["name"] for rule in rules.list()], ["bitwarden"])
        self.assertFalse(rules.set('  ""  ', True))

    def test_what_was_not_saved_does_not_count(self):
        config = MemoryConfig()
        rules = ProgramRules(config)
        rules.on_change = mock.Mock()
        config.saves = False
        self.assertFalse(rules.set("a.exe", True))
        self.assertEqual(rules.list(), [])
        rules.on_change.assert_not_called()

    def test_nonsense_in_the_settings(self):
        for value in (None, "x", [1, {}, {"name": ""}, {"keep": True}]):
            self.assertEqual(ProgramRules(MemoryConfig(program_rules=value)).list(), [])

    def test_a_system_that_does_not_answer_means_no_name(self):
        with mock.patch.object(programs, "_x11_owner", side_effect=OSError), \
                mock.patch.object(programs, "_windows_owner", side_effect=OSError, create=True), \
                mock.patch.object(programs, "supported", return_value=True):
            self.assertIsNone(programs.clipboard_owner())


@unittest.skipUnless(PLATFORM.startswith(LINUX) and os.environ.get("DISPLAY") and programs.supported(), "needs X11")
class TestX11(unittest.TestCase):
    def owner(self, *texts):
        process = subprocess.Popen([sys.executable, "-c", OWNER, *texts], stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        self.assertEqual(process.stdout.readline().strip(), texts[0])
        return process

    def test_the_owner_has_a_name(self):
        self.owner("một")
        self.assertEqual(programs.clipboard_owner(), os.path.basename(os.path.realpath(sys.executable)))
        started = time.perf_counter()
        programs.clipboard_owner()
        print(f"\nasking X11 for the owner: {(time.perf_counter() - started) * 1000:.1f} ms")

    def test_the_monitor_does_not_read_what_is_on_the_list(self):
        from clipboard import clipboard_monitor_linux as monitor
        rules = {"rule": "nothing"}
        reported, read = [], []
        run = monitor.execute_command

        def execute(*command):
            answer = run(*command)
            if "TARGETS" not in command and answer[0]:
                read.append(answer[1])
            return answer

        with mock.patch.object(monitor, "execute_command", execute):
            monitor.on_update(lambda kind, content, copy: reported.append((content, copy["rule"])), ask_rule=lambda: (
                rules["rule"] if programs.clipboard_owner() else None))
            self.addCleanup(monitor.stop)
            process = self.owner("riêng tư", "riêng tư hai")
            self.assertEqual(process.stdout.readline().strip(), "riêng tư hai")
            time.sleep(1)
            subprocess.run(["xclip", "-selection", "clipboard"], input="chung".encode(), check=True)
            time.sleep(1)
            self.assertEqual(reported, [("chung", None)])
            self.assertNotIn("riêng".encode(), b"".join(read))

            rules["rule"] = "here"
            self.owner("chỉ ở đây")
            time.sleep(1)
            self.assertEqual(reported[1:], [("chỉ ở đây", "here")])


if __name__ == "__main__":
    unittest.main()
