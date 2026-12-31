"""F4: both languages are complete, and no window or menu text bypasses them."""
import ast
import os
import re
import string
import sys
import tempfile
import types
import unittest
from unittest import mock

import v1_support

import i18n
from core import constants
from core.config import Config

SRC_DIR = v1_support.SRC_DIR
GUI_FILES = sorted(
    os.path.join("gui", name) for name in os.listdir(os.path.join(SRC_DIR, "gui")) if name.endswith(".py"))
# These also put text in front of the user, besides code that does not.
OTHER_FILES = [
    os.path.join("core", "application.py"), os.path.join("core", "clipboard_limit.py"),
    os.path.join("utils", "notification_manager.py"), os.path.join("utils", "login_errors.py"),
    os.path.join("history", "present.py"), os.path.join("history", "panel.py"),
    os.path.join("files", "present.py"), os.path.join("files", "panel.py"),
    os.path.join("link", "service.py"), os.path.join("link", "panel.py"),
]
# Reviewed literals that are not interface text.
ALLOWED = {
    "No local limit",  # Stored in DATA by earlier versions; shown through t("no_limit").
    # Looked for in a web server's reply.
    "sent to https port", "http request to an https server", "host and port requires tls",
    "plain http to an ssl-enabled server port",
    "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run",
}


def fields(text):
    return sorted(name for _, name, _, _ in string.Formatter().parse(text) if name is not None)


def parse(path):
    with open(os.path.join(SRC_DIR, path), encoding="utf-8") as source:
        return ast.parse(source.read(), path)


class TestStrings(unittest.TestCase):
    def test_same_keys_and_placeholders(self):
        english, vietnamese = i18n.STRINGS["en"], i18n.STRINGS["vi"]
        self.assertEqual(set(i18n.STRINGS), set(i18n.LANGUAGES))
        self.assertEqual(english.keys() ^ vietnamese.keys(), set())
        for key in english:
            self.assertEqual(fields(english[key]), fields(vietnamese[key]), msg=key)
            self.assertTrue(english[key].strip() and vietnamese[key].strip(), msg=key)

    def test_counted_texts_come_in_pairs(self):
        for key in i18n.STRINGS["en"]:
            stem, dot, form = key.rpartition(".")
            if dot and form in ("one", "other"):
                self.assertIn(f"{stem}.one", i18n.STRINGS["en"])
                self.assertIn(f"{stem}.other", i18n.STRINGS["en"])
                self.assertIn("count", fields(i18n.STRINGS["en"][f"{stem}.other"]) + ["count"])

    def test_windows_takes_every_notification_whole(self):
        """Windows cuts or refuses more than 255 characters of text and 63 of title."""
        for language, strings in i18n.STRINGS.items():
            for key, text in strings.items():
                if key.startswith("notify_"):
                    length = len(text.replace("{menu}", strings["tray_sign_in_again"]).encode("utf-16-le")) // 2
                    is_title = f"{key}_message" in strings or key == "notify_unreadable"
                    self.assertLessEqual(length, 63 if is_title else 255, msg=f"{language} {key}")

    def test_the_history_help_promises_only_what_is_true(self):
        for language, words in (
            ("en", ("only if your password manager marks", "Pinned items are not removed", "while sync is stopped")),
            ("vi", ("chỉ bỏ qua mật khẩu khi trình quản lý mật khẩu đánh dấu", "đã ghim không tự xóa",
                    "Khi đã dừng đồng bộ, app vẫn lưu")),
        ):
            for word in words:
                self.assertIn(word, i18n.STRINGS[language]["help_history"])
            # Said for a locked store, a newer file and a full disk alike.
            self.assertNotRegex(i18n.STRINGS[language]["history_memory_only"], "password|mật khẩu")

    def test_no_emoji(self):
        emoji = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]")
        for language, strings in i18n.STRINGS.items():
            for key, text in strings.items():
                self.assertIsNone(emoji.search(text), msg=f"{language} {key}")

    def test_every_key_in_the_code_exists_and_every_key_is_used(self):
        used, prefixes = set(), set()
        for folder, _, names in os.walk(SRC_DIR):
            if os.path.basename(folder) in ("tests", "cli", "build", "dist"):
                continue
            for name in names:
                if not name.endswith(".py") or name == "i18n.py":
                    continue
                path = os.path.relpath(os.path.join(folder, name), SRC_DIR)
                tree = parse(path)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Constant) and isinstance(node.value, str):
                        used.add(node.value)
                    elif isinstance(node, ast.JoinedStr) and isinstance(node.values[0], ast.Constant):
                        prefixes.add(node.values[0].value)
                    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                            and node.func.id in ("t", "tn") and node.args
                            and isinstance(node.args[0], ast.Constant)):
                        key = node.args[0].value + (".other" if node.func.id == "tn" else "")
                        self.assertIn(key, i18n.STRINGS["en"], msg=path)
        prefixes = tuple(prefix for prefix in prefixes if prefix.endswith(("_", ".")))
        unused = [
            key for key in i18n.STRINGS["en"]
            if key not in used and re.sub(r"\.(one|other)$", "", key) not in used
            and not key.startswith(prefixes)
        ]
        self.assertEqual(unused, [])


class TestNoHardCodedText(unittest.TestCase):
    """Literals that look like sentences, or go into a text option, must be translated."""

    TEXT_OPTIONS = {"text", "title", "message", "label", "app_name"}

    def literals(self, tree):
        """Every string outside docstrings, logging, exceptions, lookups in i18n and the terminal."""
        skipped = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.body and isinstance(node.body[0], ast.Expr):
                    skipped.add(node.body[0].value)
            elif isinstance(node, ast.Raise):
                skipped.add(node)
            elif isinstance(node, ast.Call):
                function = node.func
                owner = getattr(function, "value", None)
                if getattr(owner, "id", None) == "logging" or getattr(function, "id", None) in ("t", "tn", "Echo"):
                    skipped.add(node)

        def walk(node):
            if node in skipped:
                return
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield node
            for child in ast.iter_child_nodes(node):
                yield from walk(child)

        return walk(tree)

    @staticmethod
    def looks_like_text(value):
        # Two real words next to each other, or anything beyond ASCII.
        words = re.search(r"[A-Za-zÀ-ỹ]{2,}[,.!?…]? +[A-Za-zÀ-ỹ]{2,}", value)
        return bool(words) or any(ord(char) > 0x2E7F or char in "✔✖⚠ℹ" for char in value)

    def test_gui_and_dialogs(self):
        found = []
        for path in GUI_FILES + OTHER_FILES:
            tree = parse(path)
            texts = {node for node in self.literals(tree) if self.looks_like_text(node.value)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    for keyword in node.keywords:
                        if (keyword.arg in self.TEXT_OPTIONS and isinstance(keyword.value, ast.Constant)
                                and isinstance(keyword.value.value, str) and keyword.value.value.strip()
                                and getattr(getattr(node.func, "value", None), "id", "") != "logging"):
                            texts.add(keyword.value)
            for node in texts:
                if node.value not in ALLOWED:
                    found.append(f"{path}:{node.lineno}: {node.value!r}")
        self.assertEqual(sorted(found), [])


class TestLanguageChoice(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, "en")

    @unittest.skipIf(sys.platform in ("win32", "darwin"), "Uses the variables of Linux desktops")
    def test_follows_the_system(self):
        for environment, expected in (
            ({"LANG": "vi_VN.UTF-8"}, "vi"), ({"LANG": "en_US.UTF-8"}, "en"), ({"LANG": "fr_FR"}, "en"),
            ({"LC_ALL": "en_US", "LANG": "vi_VN"}, "en"), ({"LANGUAGE": "vi:en"}, "vi"), ({}, "en"),
        ):
            with mock.patch.dict(os.environ, environment, clear=True):
                self.assertEqual(i18n.set_language("auto"), expected, msg=environment)

    def test_windows_in_english_with_vietnamese_formats(self):
        def kernel32(ui_language, locale):
            def get_locale(buffer, size):
                buffer.value = locale
                return len(locale)
            return types.SimpleNamespace(
                GetUserDefaultUILanguage=lambda: ui_language, GetUserDefaultLocaleName=get_locale)

        import ctypes
        for ui_language, locale, expected in (
            (0x042A, "vi-VN", "vi"), (0x0409, "vi-VN", "vi"), (0x0409, "en-US", "en"), (0x042A, "en-US", "vi"),
        ):
            windll = types.SimpleNamespace(kernel32=kernel32(ui_language, locale))
            with mock.patch.object(ctypes, "windll", windll, create=True), \
                    mock.patch.object(i18n.sys, "platform", "win32"):
                self.assertEqual(i18n.system_language(), expected)

    def test_a_choice_wins_and_nonsense_does_not(self):
        with mock.patch.object(i18n, "system_language", return_value="vi"):
            self.assertEqual(i18n.set_language("en"), "en")
            self.assertEqual(i18n.set_language("xx"), "vi")
            self.assertEqual(i18n.set_language(None), "vi")

    def test_the_terminal_app_names_what_is_in_its_own_menu(self):
        with open(os.path.join(SRC_DIR, "cli", "tray.py"), encoding="utf-8") as source:
            menu = source.read()
        with mock.patch.dict(i18n.STRINGS["en"]):  # Put back afterwards.
            i18n.use_terminal_words()
            for key in ("tray_logout", "tray_sign_in_again"):
                self.assertIn(f"{i18n.t(key)}\", self._on_", menu)
            notice = i18n.t("notify_sign_in_needed_message", menu=i18n.t("tray_sign_in_again"))
        self.assertIn("“Logoff and Quit”", notice)
        self.assertNotIn("history", notice, "it keeps none")

    def test_counts(self):
        i18n.set_language("en")
        self.assertEqual(i18n.tn("history_count", 1), "1 item")
        self.assertEqual(i18n.tn("history_count", 0), "0 items")
        i18n.set_language("vi")
        self.assertEqual(i18n.tn("history_count", 2), "2 mục")


class TestPreferences(unittest.TestCase):
    def test_new_settings_are_saved_on_their_own(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "DATA")
            config = Config(file_name=path)
            self.assertEqual(
                [config.data[key] for key in ("language", "history_enabled")], ["auto", True])
            self.assertTrue(config.save_preferences({"language": "vi"}))
            self.assertTrue(config.save_preferences({"history_enabled": False}))
            self.assertTrue(config.save_preferences({"history_hotkey": ""}))
            loaded = Config(file_name=path)
            loaded.load()
            self.assertEqual(
                [loaded.data[key] for key in ("language", "history_enabled", "history_hotkey")], ["vi", False, ""])

    def test_versions_and_downloads_are_this_projects_own(self):
        """The original project's installer is another app and would replace this one."""
        own = "https://github.com/Juliolayme/ClipSync"
        self.assertEqual(constants.VERSION_URL, "https://raw.githubusercontent.com/Juliolayme/ClipSync/main/version.json")
        self.assertEqual(constants.RELEASE_URL, f"{own}/releases/latest")
        self.assertTrue(constants.HELP_URL.startswith(own))
        self.assertIn("Sathvik-Rao", constants.GITHUB_URL, "the credit stays")


class TestGuide(unittest.TestCase):
    # Not ours: Windows and its keyboard say so, or it is a file in the kit.
    OTHERS = {"More info", "Run anyway", "Private", "Allow access", "Ctrl+Alt+H", "start-server.bat",
              "dat-lai-mat-khau.bat"}

    def test_what_it_names_is_called_that_on_the_screen(self):
        """Bold in the guide and the checklist is what to look for. Only bold that ends in : or ? is a heading."""
        project = os.path.join(SRC_DIR, "..", "..")

        def read(*path):
            with open(os.path.join(project, *path), encoding="utf-8") as source:
                return source.read()

        web = read("ClipCascade_Server", "ClipCascade_Backend", "src", "main", "resources", "static", "assets", "js", "strings.js")
        shown = set(i18n.STRINGS["vi"].values()) | self.OTHERS
        shown.update(re.findall(r"'[\w.]+': '((?:[^'\\]|\\.)*)',", read("ClipCascade_Mobile", "src", "Strings.js")))
        shown.update(re.findall(r'"[\w.]+": "((?:[^"\\]|\\.)*)",', web))
        shown.update(re.findall(r">([^<>]+)</string>", read(
            "ClipCascade_Mobile", "src", "android", "app", "src", "main", "res", "values-vi", "strings.xml")))
        for name in ("HUONG_DAN_CAI.md", "THU_TREN_MAY_THAT.md"):
            for bold in re.findall(r"\*\*(.+?)\*\*", read("docs", "v1", "trial", name)):
                if bold[-1] not in ":?":
                    self.assertIn(bold, shown, msg=name)


if __name__ == "__main__":
    unittest.main()
