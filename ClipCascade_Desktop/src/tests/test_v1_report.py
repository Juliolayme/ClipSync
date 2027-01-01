"""The file for reporting a fault: what is in it, and that no secret comes out wherever one was planted."""
import logging
import os
import re
import sys
import tempfile
import types
import unittest
from unittest import mock

import v1_support

v1_support.ensure_crypto()
sys.path.insert(0, os.path.join(v1_support.SRC_DIR, "packaging"))

import log_words as collecting  # noqa: E402

import i18n  # noqa: E402
from core.config import Config  # noqa: E402
from core.constants import LOG_LEVEL  # noqa: E402
from utils import fault_report  # noqa: E402
from utils.fault_report import FaultReport, RecentProblems, clean_log, private_values  # noqa: E402
from utils.log_safe import kind_of  # noqa: E402
from utils.log_words import WORDS  # noqa: E402

# Of every sort that could get into a log line by mistake.
SECRETS = [
    "Xk29fQpL", "hunter2", "Thanh-Laptop", "Nguyễn", "hợp đồng thuê nhà", "482913", "0912 345 678", "4111 1111 1111 1111",
    "192.168.1.23", "10.0.0.7:8080", "10.0.0.7", "1.1.1.1", "Secret123", "stop99", "482,913", "fe80::1c2d:3e4f:5a6b:7c8d", "2001:db8::42", "00:1A:2B:3C:4D:5E", "lan.pham@vidu.vn",
    "https://clip.nhalan.vn/login?x=1", "ws://192.168.1.23:8080/clipsocket", "clip.nhalan.vn",
    "JSESSIONID=9F86D081884C7D659A2FEAA0C55AD015", "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
    "dGhpcyBpcyBhIHNlY3JldCB0b2tlbg==", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl", "sk-proj-abcDEF123456",
    "AKIAIOSFODNN7EXAMPLE", "3fa85f64-5717-4562-b3fc-2c963f66afa6", r"C:\Users\lanpham\Desktop\Bảng lương tháng 12.xlsx",
    r"\\maychu\chung\luong.xlsx", "/home/lanpham/Tài liệu/luong.ods", "/Users/lanpham/Library/x.txt", "~/lanpham/x.txt",
    "luong-thang-12.xlsx", "P@ssw0rd!",
]
# What a secret is made of: none of these may be left over either.
PIECES = sorted({piece for secret in SECRETS for piece in re.findall(r"\w{4,}", secret)}
                - {"https", "login", "home", "Users", "Library", "Desktop", "proj"}, key=len)
TEMPLATES = [
    "Failed to send data: {}", "Login failed: refused ({})", "{}", "Error: '{}' is not a file", 'File not found: "{}"',
    "The server answered {} with 503", "P2P text {}: no peer completed sending", "[Errno 2] No such file or directory: '{}'",
    "HTTPConnectionPool(host='{}', port=8080): Max retries exceeded with url: /login", "value={};", "({})", "a{}", "before {} after {}",
]


def line(text, level="ERROR"):
    return f"2027-01-01 10:20:30,123 - {level} - {text}"


class Planted:
    """A word that is nowhere in the app, different each time, for one field."""
    def __init__(self):
        self.all = []

    def __call__(self, name):
        letters = "bcdghjkqvxz"
        number = len(self.all) + 1
        word = "zq" + "".join(letters[(number * step) % len(letters)] for step in (1, 3, 7, 5)) + str(7000 + number)
        self.all.append(word)
        return word


class ReportCase(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, "en")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.log = os.path.join(self.folder, "clipcascade_log.log")
        self.config = Config(file_name=os.path.join(self.folder, "DATA"))
        self.problems = RecentProblems()

    def write_log(self, text):
        with open(self.log, "w", encoding="utf-8") as target:
            target.write(text)

    def report(self, **options):
        return FaultReport(self.config, self.log, self.problems, store_works=lambda: True, **options).text()

    def assertClean(self, text, secrets):
        for secret in secrets:
            self.assertNotIn(secret.lower(), text.lower())


class TestNothingPrivateComesOut(ReportCase):
    def test_secrets_in_every_kind_of_log_line(self):
        for template in TEMPLATES:
            for secret in SECRETS:
                with self.subTest(template=template, secret=secret):
                    cleaned = clean_log(line(template.replace("{}", secret)))
                    self.assertClean(cleaned, [secret, *(piece for piece in PIECES if piece in secret)])
                    self.assertNotRegex(cleaned, r"(?<!\[)\b\d{4,}\b(?! digits)(?<!2027)", msg=cleaned)

    def test_secrets_in_lines_that_go_on(self):
        for secret in SECRETS:
            text = "\n".join((
                line("Sign-in failed unexpectedly"), "Traceback (most recent call last):",
                f'  File "C:\\Users\\{secret}\\app\\core\\application.py", line 12, in run', f"    open('{secret}')",
                "           ^^^^^^", f'  File "{secret}", line 4, in {secret}', f"ValueError: {secret}", f"{secret}", f"    {secret}"))
            with self.subTest(secret=secret):
                cleaned = clean_log(text)
                self.assertClean(cleaned, [secret, *(piece for piece in PIECES if piece in secret)])
                self.assertIn("ValueError", cleaned)
                self.assertIn("application.py:12", cleaned)

    def test_a_secret_in_every_field_of_the_settings(self):
        """With a word of its own in each field, whatever it is for, and again in the log and in names of files."""
        secret = Planted()

        def planted(name, value):
            if isinstance(value, bool) or name in ("max_clipboard_size_local_limit_bytes", "maxsize", "hash_rounds"):
                return value
            if name == "server_url":
                return f"https://{secret(name)}.example.net:9443/{secret(name)}"
            if name == "pause":
                return {"until": secret(name)}
            if isinstance(value, dict):
                return {secret(name): {secret(name): secret(name)}, "v": [secret(name)]}
            if isinstance(value, list):
                return [{"name": secret(name), "keep": secret(name)}, [secret(name)], secret(name)]
            return secret(name)

        self.config.data = {name: planted(name, value) for name, value in self.config.data.items()}
        self.config.data["a_field_of_a_later_version"] = secret("later")
        self.assertGreater(len(secret.all), 40)
        self.write_log("\n".join(
            [line(f"Failed: {word} and {word}@{word}.vn, '{word}', /srv/{word}/x") for word in secret.all] + secret.all))
        connection = types.SimpleNamespace(
            is_connected=secret("state"), disconnected=secret("state"), sign_in_needed=secret("state"), stopped_for=secret("state"))
        hotkeys = mock.Mock()
        hotkeys.snapshot.return_value = {"history": {"text": secret("keys"), "default": secret("keys"), "taken": False}}
        logger = logging.getLogger("planted")
        logger.propagate = False
        logger.addHandler(self.problems)
        for word in secret.all:
            try:
                raise ValueError(word)
            except ValueError as error:
                logger.error("Failed %s: %s", word, error, exc_info=True)
                logger.error(f"{word}Error happened to {word}")
                logger.error("A %s", f"{word.capitalize()}Error")
        for language in i18n.LANGUAGES:
            i18n.set_language(language)
            for sign_in_needed in (True, False):
                connection.sign_in_needed = sign_in_needed
                text = self.report(connection=connection, hotkeys=hotkeys, pause=types.SimpleNamespace(active=True))
                self.assertClean(text, secret.all + ["example.net", "9443"])
        self.assertIn("ValueError", text)

    def test_words_of_the_app_that_are_the_persons_names_go_too(self):
        """The name of an account can be a word that the log is made of."""
        self.config.data.update(username="server", device_name="Window Server", server_url="http://binary:8080")
        self.write_log(line("The server answered binary content to the window"))
        log = self.report().split("== Log")[1]
        for word in ("server", "binary", "window"):
            self.assertNotIn(word, log)

    def test_the_computer_and_its_user(self):
        with mock.patch.object(fault_report.platform, "node", return_value="signal.local"), \
                mock.patch.dict(os.environ, {"USERNAME": "transfer"}), \
                mock.patch("os.path.expanduser", return_value=os.path.join(os.sep, "home", "editor")):
            private = private_values(self.config)
            self.assertNotRegex(clean_log(line("signal transfer editor lost"), private), "signal|transfer|editor")

    def test_the_server_only_by_its_kind(self):
        for url, said in (
            ("http://192.168.1.5:8080", "http, home network, usual port"), ("https://clip.nhalan.vn", "https, Internet, usual port"),
            ("https://clip.nhalan.vn:9443/x", "https, Internet, another port"), ("http://localhost:8080", "http, this computer, usual port"),
            ("http://nas.local:81", "http, home network, another port"), ("http://[fe80::1]:8080", "http, home network, usual port"),
        ):
            self.config.data["server_url"] = url
            text = self.report()
            self.assertIn(f"server: {said}\n", text)
            self.assertNotIn(url.split("//")[1].split(":")[0].split("/")[0] if "local" not in url else "nas", text)
        for url in ("", "nonsense", "http://[", "ftp://x", "http://a:b"):
            self.config.data["server_url"] = url
            self.assertNotIn("server:", self.report())


class TestWhatIsInIt(ReportCase):
    def test_the_parts_in_order(self):
        text = self.report()
        self.assertEqual(re.findall(r"^== (.*)$", text, re.M), [
            "Version", "System", "Language", "Settings", "Connection", "Last errors", "Permissions", "Free disk space",
            "Log of the app, filtered"])
        self.assertIn("history_enabled: on\n", text)
        self.assertIn("save_password: off\n", text)
        self.assertRegex(text, r"== Free disk space\n(more|less) than \d+ [MG]B\n")
        for name in fault_report.SWITCHES:
            self.assertIsInstance(Config().data[name], bool, msg=name)

    def test_every_switch_is_in_the_list(self):
        """A new one should be thought about here. These two say nothing about a fault."""
        switches = {name for name, value in Config().data.items() if isinstance(value, bool)}
        self.assertEqual(switches - set(fault_report.SWITCHES), {"hide_login_success_dialog", "login_in_file_explained"})

    def test_the_connection(self):
        self.config.data["cookie"] = {"JSESSIONID": "x"}
        state = types.SimpleNamespace(is_connected=True, disconnected=False, sign_in_needed=False, stopped_for=None)
        self.assertIn("== Connection\nConnected\nmode: P2S\n", self.report(connection=state))
        state.is_connected, state.sign_in_needed, state.stopped_for = False, True, "server_older"
        self.assertIn("Sign in again (server_older)", self.report(connection=state))
        state.sign_in_needed = False
        self.assertIn("== Connection\nReconnecting", self.report(connection=state))

    def test_the_last_problems(self):
        logger = logging.getLogger("problems")
        logger.propagate = False
        logger.addHandler(self.problems)
        logger.info("nothing")
        for _ in range(3):
            logger.warning("Login failed: %s %s", "refused", "(ConnectionError < ConnectionRefusedError 10061)")
        try:
            raise TimeoutError("192.168.1.23")
        except TimeoutError:
            logger.exception("It took too long")
        lines = self.problems.lines()
        self.assertRegex(lines[0], r"^[\d-]+ [\d:]+ WARNING test_v1_report:\d+ refused, ConnectionError, ConnectionRefusedError \(x3\)$")
        self.assertRegex(lines[1], r"ERROR test_v1_report:\d+ TimeoutError$")
        for number in range(50):
            logger.error("x" * number + "%s", number, extra={})
        self.assertLessEqual(len(self.problems.lines()), fault_report.MAX_PROBLEMS)

    def test_ordinary_lines_stay_useful(self):
        for text in (
            "Websocket disconnected", "Login successful: 200", "Nothing heard from the server for 30 s; connecting again",
            "WebSocket reconnect attempt 3 in 12.5s", "Failed to send data: ConnectionError < ConnectionRefusedError 10061",
            "The shortcut Ctrl+Alt+… for history is used by another program (error 1409); use the tray menu instead",
            "Login failed: host_not_found (ConnectionError < NameResolutionError)", "File sharing is not connected (WebSocketTimeoutException)",
            "Copied without pasting (elevated)", "No useful answer about the account: server_error (/account: HTTP 503)",
        ):
            self.assertEqual(clean_log(line(text)), f"2027-01-01 10:20:30 ERROR {text}")
        self.assertEqual(
            clean_log(line("File transfer receive: done, 3 of 3 files, 104857600 of 104857600 bytes, direct")),
            "2027-01-01 10:20:30 ERROR File transfer receive: done, 3 of 3 files, [9 digits] of [9 digits] bytes, direct")

    def test_a_long_log_is_cut_at_its_beginning(self):
        self.write_log("\n".join(line(f"attempt {number % 100}") for number in range(20_000)) + "\n" + line("the last"))
        text = self.report()
        self.assertLess(len(text), 200_000)
        self.assertIn("the last", text)
        os.remove(self.log)
        self.assertTrue(self.report().endswith("filtered\nnone\n"))


class TestTheLogItself(unittest.TestCase):
    def test_the_list_of_words_is_up_to_date(self):
        """Run packaging/log_words.py when this fails. Until then new lines have gaps in the file, and no more than that."""
        words = collecting.collect()
        self.assertGreaterEqual(len(words & WORDS) / len(words), 0.97, msg=sorted(words - WORDS))
        self.assertTrue(all(word.isascii() and word.isalnum() or word == "window's" for word in WORDS))

    def test_an_error_is_logged_by_its_kind(self):
        import requests
        try:
            try:
                raise ConnectionRefusedError(111, "secret.example")
            except OSError as error:
                raise requests.ConnectionError("http://secret.example:8080") from error
        except requests.ConnectionError as error:
            self.assertEqual(kind_of(error), "ConnectionError < ConnectionRefusedError 111")
        loop = ValueError("x")
        loop.__cause__ = loop
        self.assertEqual(kind_of(loop), "ValueError")

    def test_no_line_of_the_app_quotes_an_error_or_an_address(self):
        """The text of an error can hold a path, an address or what was copied. utils/log_safe.py says its kind instead."""
        found = []
        for path in collecting.source_files():
            name = os.path.relpath(path, v1_support.SRC_DIR)
            if name.startswith("cli") or "self_test" in name:
                continue
            with open(path, encoding="utf-8") as source:
                text = source.read()
            for match in re.finditer(r"logging\.(?:info|warning|error|critical)\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)", text):
                call = match.group()
                if re.search(r"\{(?:e|error|err|exc|url|\w*path\w*|\w*director\w*)\}|, (?:e|err|exc|url|path)\)", call):
                    found.append((name, call))
        self.assertEqual(found, [])

    def test_a_failed_sign_in_does_not_write_the_address(self):
        from utils.request_manager import RequestManager
        config = Config()
        config.data.update(server_url="http://nhalan-secret.invalid:8080", username="lanpham")
        manager = RequestManager(config)
        with self.assertLogs(level=LOG_LEVEL) as logs:
            self.assertFalse(manager.login()[0])
            for ask in (manager.maxsize, manager.get_csrf_token, manager.logout):
                ask()
        self.assertNotIn("nhalan", "\n".join(logs.output))


if __name__ == "__main__":
    unittest.main()
