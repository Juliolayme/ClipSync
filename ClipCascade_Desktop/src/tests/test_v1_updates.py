"""Whether a newer version is out (docs/v1/NEXT3.md, section 5), against a real HTTP server on this computer."""
import http.server
import json
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

import v1_support  # noqa: F401

from core.config import Config
from core.constants import RELEASE_URL
from utils import update_checker, update_panel
from utils.update_checker import UnusableAnswer, UpdateChecker, fetch, read_answer
from v1_support import MemoryConfig

VECTORS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "docs", "v1", "update_vectors.json")
DAY = 24 * 60 * 60


def answer(version, **more):
    return json.dumps({"windows": version, **more}).encode()


def wait(condition, what, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"Waited too long for {what}")
        time.sleep(0.01)


class TestReading(unittest.TestCase):
    def test_shared_cases(self):
        with open(VECTORS, encoding="utf-8") as source:
            vectors = json.load(source)
        for case in vectors["cases"]:
            with self.subTest(case["what"]):
                body = case["body"].replace("KEY", "windows").encode()
                checker = UpdateChecker(MemoryConfig(), "windows", vectors["current"], lambda: body)
                checker.check()
                if case["latest"] is None:
                    self.assertEqual((checker.status, checker.result), (None, "failed"))
                    continue
                self.assertEqual(checker.status, [case["newer"], case["latest"], vectors["current"], RELEASE_URL])
                self.assertEqual(checker.result, "new" if case["newer"] else "latest")
                self.assertEqual((checker.note("vi"), checker.note("en")), (case.get("vi", ""), case.get("en", "")))

    def test_a_very_long_note(self):
        for length, shown in ((300, 300), (301, 300), (50_000, 300)):
            _, notes = read_answer(answer("9.0.0", notes={"en": "đ" * length}), "windows")
            self.assertEqual(len(notes["en"]), shown)
            self.assertEqual(notes["en"].endswith("…"), length > 300)

    def test_brackets_without_end(self):
        with self.assertRaises(UnusableAnswer):
            read_answer(b"[" * 60_000, "windows")

    def test_bytes_that_are_no_text(self):
        with self.assertRaises(UnusableAnswer):
            read_answer(b"\xff\xfe{\x00", "windows")


class TestFetching(unittest.TestCase):
    def setUp(self):
        self.requests = requests = []
        self.replies = replies = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append((self.path, dict(self.headers)))
                try:
                    replies[self.path](self)
                except OSError:
                    pass  # The app hung up, as it should.

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        server.block_on_close = False
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{server.server_port}"

    @staticmethod
    def reply(body, status=200, **headers):
        def send(handler):
            handler.send_response(status)
            for name, value in {"Content-Length": len(body), **headers}.items():
                handler.send_header(name, str(value))
            handler.end_headers()
            handler.wfile.write(body)
        return send

    def test_the_question_says_nothing_about_the_user(self):
        self.replies["/v"] = self.reply(answer("3.13.0"))
        netrc = os.path.join(tempfile.mkdtemp(), "netrc")
        with open(netrc, "w") as target:
            target.write("machine 127.0.0.1 login lan password secret\n")
        with mock.patch.dict(os.environ, NETRC=netrc):
            self.assertEqual(fetch(self.url + "/v"), answer("3.13.0"))
        path, headers = self.requests[0]
        self.assertEqual(path, "/v")
        self.assertEqual(headers.pop("User-Agent"), "ClipCascade")
        self.assertEqual({name.lower() for name in headers}, {"host", "accept", "accept-encoding", "connection"})

    def test_a_redirect_is_not_followed(self):
        self.replies["/other"] = self.reply(answer("9.0.0"))
        for status in (301, 302, 303, 307, 308):
            for target in ("/other", f"http://localhost:{self.url.rsplit(':', 1)[1]}/other"):
                self.replies["/v"] = self.reply(b"", status, Location=target)
                with self.assertRaises(UnusableAnswer):
                    fetch(self.url + "/v")
        self.assertEqual({path for path, _ in self.requests}, {"/v"})

    def test_errors_and_size(self):
        for status in (204, 206, 403, 404, 429, 500, 503):
            self.replies["/v"] = self.reply(b"" if status == 204 else answer("9.0.0"), status)
            with self.assertRaises(UnusableAnswer):
                fetch(self.url + "/v")
        limit = update_checker.MAX_ANSWER
        self.replies["/v"] = self.reply(b" " * limit)
        self.assertEqual(len(fetch(self.url + "/v")), limit)
        self.replies["/v"] = self.reply(b" " * (limit + 1))
        with self.assertRaisesRegex(UnusableAnswer, "too large"):
            fetch(self.url + "/v")

    def test_an_answer_without_end(self):
        def forever(handler):
            handler.send_response(200)
            handler.end_headers()
            while True:
                handler.wfile.write(b" " * 4096)

        self.replies["/v"] = forever
        with self.assertRaisesRegex(UnusableAnswer, "too large"):
            fetch(self.url + "/v")

    def test_an_answer_that_drips(self):
        stop = threading.Event()
        self.addCleanup(stop.set)

        def drip(handler):
            handler.send_response(200)
            handler.end_headers()
            while not stop.wait(0.05):
                handler.wfile.write(b" ")
                handler.wfile.flush()

        self.replies["/v"] = drip
        started = time.monotonic()
        with mock.patch.object(update_checker, "TIME_LIMIT", 0.5), self.assertRaisesRegex(UnusableAnswer, "too long"):
            fetch(self.url + "/v")
        self.assertLess(time.monotonic() - started, 3)

    def test_no_server(self):
        with self.assertRaises(Exception):
            fetch("http://127.0.0.1:9/v")


class TestTelling(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "DATA")
        self.version = "3.13.0"
        self.now = time.time()
        clock = mock.patch.object(update_checker.time, "time", lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def started(self):
        """The app after a start, with what the file remembers."""
        config = Config(file_name=self.path)
        config.load()
        checker = UpdateChecker(config, "windows", "3.12.0", lambda: answer(self.version))
        checker.check()
        return checker

    def test_once_for_each_version(self):
        checker = self.started()
        self.assertEqual(checker.claim_alert()[1], "3.13.0")
        self.assertIsNone(checker.claim_alert())
        self.assertIsNotNone(checker.offer, "the line in the menu stays")
        self.now += 5 * DAY
        self.assertIsNone(self.started().claim_alert(), "told before the restart")
        self.version = "3.14.0"
        self.assertEqual(self.started().claim_alert()[1], "3.14.0")

    def test_later_is_a_day_later(self):
        checker = self.started()
        checker.claim_alert()
        checker.later("3.13.0")
        self.assertIsNone(checker.claim_alert())
        self.now += DAY - 60
        self.assertIsNone(self.started().claim_alert())
        self.now += 120
        again = self.started()
        self.assertEqual(again.claim_alert()[1], "3.13.0")
        self.assertIsNone(again.claim_alert())
        again.later("3.13.0")
        self.now -= 400 * DAY  # The clock was wrong, and was put right.
        self.assertIsNotNone(self.started().claim_alert())

    def test_skipped_until_the_next_version(self):
        self.started().skip("3.13.0")
        checker = self.started()
        self.assertEqual((checker.offer, checker.claim_alert(), checker.result), (None, None, "new"))
        self.version = "3.13.1"
        self.assertEqual(self.started().claim_alert()[1], "3.13.1")

    def test_turned_off(self):
        checker = self.started()
        self.assertTrue(checker.set_enabled(False))
        self.assertEqual((checker.offer, checker.claim_alert()), (None, None))
        checker = self.started()
        self.assertFalse(checker.enabled)

    def test_a_file_that_was_changed_by_hand(self):
        for choice in (None, "x", [], {"version": "3.13.0", "state": 7}, {"version": "3.13.0", "state": "later", "until": "x"},
                       {"version": "3.13.0", "state": "later"}, {"version": "3.13.0", "state": "later", "until": 1e99}):
            checker = UpdateChecker(MemoryConfig(update_choice=choice), "windows", "3.12.0", lambda: answer("3.13.0"))
            checker.check()
            self.assertIsNotNone(checker.claim_alert(), msg=choice)
            self.assertIsNone(checker.claim_alert(), msg=choice)

    def test_a_disk_that_takes_nothing(self):
        config = MemoryConfig()
        config.saves = False
        checker = UpdateChecker(config, "windows", "3.12.0", lambda: answer("3.13.0"))
        checker.check()
        self.assertIsNotNone(checker.claim_alert())
        self.assertIsNone(checker.claim_alert(), "not every second")

    def test_a_failure_keeps_what_was_found(self):
        checker = self.started()
        self.version = "x"
        checker.check()
        self.assertEqual((checker.result, checker.offer[1]), ("failed", "3.13.0"))


class TestAsking(unittest.TestCase):
    def checker(self, *answers, **settings):
        self.asked = []

        def fetch():
            self.asked.append(time.time())
            found = answers[min(len(self.asked), len(answers)) - 1]
            if isinstance(found, Exception):
                raise found
            return found

        checker = UpdateChecker(MemoryConfig(**settings), "windows", "3.12.0", fetch)
        self.addCleanup(checker.stop)
        return checker

    def test_once_after_the_start_and_a_day_later(self):
        checker = self.checker(answer("3.12.0"))
        checker.start()
        wait(lambda: checker.result == "latest", "the first question")
        time.sleep(0.3)
        self.assertEqual(len(self.asked), 1)
        self.assertAlmostEqual(checker._next_check - self.asked[0], DAY, delta=5)
        checker._next_check = time.time() - 1
        checker._wake.set()
        wait(lambda: len(self.asked) == 2, "the next day's question")

    def test_an_hour_after_a_failure(self):
        checker = self.checker(OSError("down"))
        checker.start()
        wait(lambda: checker.result == "failed", "the failure")
        self.assertAlmostEqual(checker._next_check - self.asked[0], 3600, delta=5)

    def test_turned_off_means_no_question(self):
        checker = self.checker(answer("3.13.0"), update_notifications=False)
        checker.start()
        time.sleep(0.4)
        self.assertEqual(self.asked, [])
        checker.set_enabled(True)
        wait(lambda: checker.result == "new", "the question after turning it on")

    def test_asking_by_hand_works_with_the_setting_off(self):
        checker = self.checker(answer("3.13.0"), update_notifications=False)
        checker.check_now()
        wait(lambda: checker.result == "new", "the answer")
        self.assertIsNone(checker.offer)

    def test_two_questions_at_once_are_one(self):
        go_on = threading.Event()
        self.addCleanup(go_on.set)
        asked = []
        checker = UpdateChecker(MemoryConfig(), "windows", "3.12.0",
                                lambda: (asked.append(1), go_on.wait(5), answer("3.13.0"))[2])
        self.addCleanup(checker.stop)
        checker.check_now()
        wait(lambda: asked, "the question")
        checker.start()
        for _ in range(5):
            checker.check_now()
        time.sleep(0.2)
        go_on.set()
        wait(lambda: checker.result == "new", "the answer")
        time.sleep(0.2)
        self.assertEqual(len(asked), 1)

    def test_nothing_a_stranger_wrote_gets_into_the_log(self):
        checker = self.checker(b'{"windows": "<secret-marker>"}')
        with self.assertLogs(level="WARNING") as logs:
            checker.check()
        self.assertNotIn("secret-marker", "".join(logs.output))


class TestPanel(unittest.TestCase):
    def test_what_the_window_may_ask(self):
        config = MemoryConfig()
        checker = UpdateChecker(config, "windows", "3.12.0", lambda: answer("3.13.0", notes={"vi": "Mới"}, url="https://evil"))
        panel = update_panel.UpdatePanel(checker, target=None)
        checker.check()
        view = panel._answer({"op": "state"})
        self.assertEqual((view["newer"], view["latest"], view["current"], view["notes"]), (True, "3.13.0", "3.12.0", {"vi": "Mới"}))
        with mock.patch.object(update_panel.webbrowser, "open", return_value=True) as browser:
            self.assertTrue(panel._answer({"op": "download"}))
        browser.assert_called_once_with(RELEASE_URL)
        with mock.patch.object(update_panel.webbrowser, "open", side_effect=OSError):
            self.assertFalse(panel._answer({"op": "download"}))
        panel._answer({"op": "later"})
        self.assertEqual(config.data["update_choice"]["state"], "later")
        panel._answer({"op": "skip"})
        self.assertEqual(config.data["update_choice"]["state"], "skipped")
        self.assertTrue(panel._answer({"op": "enable", "enabled": False}))
        self.assertFalse(checker.enabled)
        with self.assertRaises(ValueError):
            panel._answer({"op": "install"})


if __name__ == "__main__":
    unittest.main()
