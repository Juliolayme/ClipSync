"""What has to go along when the app is packed: its own packages and its data. For licences see test_v1_licences.py."""
import os
import re
import unittest

import v1_support

SRC = v1_support.SRC_DIR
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


if __name__ == "__main__":
    unittest.main()
