"""What has to go along when the app is packed: its own packages, its data and the licences of others."""
import importlib.metadata
import os
import re
import sys
import tempfile
import unittest

import v1_support

SRC = v1_support.SRC_DIR
sys.path.insert(0, os.path.join(SRC, "packaging"))
import reading_licences  # noqa: E402

NOT_THE_APP = {"tests", "packaging", "build", "dist"}


def section(text, name):
    """The part of the file between `name = [` or `{` and its end."""
    return re.search(rf"^{re.escape(name)} = [\[{{](.*?)^[\]}}]", text, re.S | re.M).group(1)


class TestPackaging(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(SRC, "pyproject.toml"), encoding="utf-8") as source:
            self.project = source.read()

    def test_every_package_and_data_folder_is_listed(self):
        there = {name for name in os.listdir(SRC) if name not in NOT_THE_APP and not name.startswith((".", "_"))
                 and os.path.isdir(os.path.join(SRC, name)) and os.listdir(os.path.join(SRC, name)) != ["__pycache__"]
                 and not name.endswith(".egg-info")}
        self.assertEqual(set(re.findall(r'"([^"]+)"', section(self.project, "packages"))), there)
        data = [name for name in os.listdir(os.path.join(SRC, "tessdata"))]
        listed = re.search(r"^tessdata = \[(.*)\]", self.project, re.M).group(1)
        self.assertEqual(sorted(re.findall(r'"([^"]+)"', listed)), sorted(data))
        with open(os.path.join(SRC, "ClipCascade_win.spec"), encoding="utf-8") as source:
            self.assertIn("('tessdata', 'tessdata')", source.read())

    def test_every_requirement_of_the_windows_app_is_listed(self):
        def names(text):
            return {re.split(r"[=<>;\s]", line, maxsplit=1)[0].lower().replace("_", "-") for line in text if line}

        with open(os.path.join(SRC, "requirements_win.txt"), encoding="utf-8") as source:
            needed = names(source.read().splitlines())
        listed = names(re.findall(r'^\s+"([^"]+)"', section(self.project, "dependencies"), re.M))
        self.assertEqual(needed - listed, set())

    @unittest.skipUnless(sys.platform == "win32", "only the Windows app reads images")
    def test_licences_of_the_reading_program(self):
        distribution = importlib.metadata.distribution("tesserocr")
        with tempfile.TemporaryDirectory() as folder:
            self.assertGreater(reading_licences.collect(folder, distribution), 20)
            with open(os.path.join(folder, "language-data", "LICENSE"), encoding="utf-8") as source:
                self.assertIn("Apache License", source.read())


if __name__ == "__main__":
    unittest.main()
