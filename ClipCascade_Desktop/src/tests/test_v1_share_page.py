"""Does this server offer the Share page? Against a small web server that answers in every way it could."""
import http.server
import threading
import time
import unittest
from unittest import mock

import v1_support  # noqa: F401  Finds the app.

from utils import share_page
from utils.share_page import SharePage
from v1_support import MemoryConfig

GOOD = '{"version":1,"enabled":true,"stunUrl":"stun:example"}'


def wait(condition, what, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, f"timed out: {what}"
        time.sleep(0.01)


class TestSharePage(unittest.TestCase):
    def setUp(self):
        self.answers, self.requests, self.hold = [(200, GOOD)], [], threading.Event()
        self.hold.set()
        test = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                test.requests.append((self.path, dict(self.headers)))
                status, body = test.answers.pop(0) if len(test.answers) > 1 else test.answers[0]
                test.hold.wait(10)
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", body)
                    body = ""
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body.encode())

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.host = f"127.0.0.1:{server.server_port}"
        patcher = mock.patch.object(share_page, "RETRY_SEC", 0.05)
        patcher.start()
        self.addCleanup(patcher.stop)

    def page(self, server_url=None):
        return SharePage(MemoryConfig(server_url=server_url or f"http://{self.host}", cookie={"JSESSIONID": "secret"}))

    def asked(self, page, times=1):
        before = threading.active_count()
        page.ask()
        wait(lambda: len(self.requests) >= times and not [
            thread for thread in threading.enumerate() if thread.name == "SharePage"], f"the answer ({before})")
        return page.address

    def test_a_server_that_offers_it(self):
        self.assertEqual(self.asked(self.page()), f"http://{self.host}/share")
        (path, headers), = self.requests
        self.assertEqual(path, "/share-info")
        self.assertNotIn("Cookie", headers, "nobody needs to be signed in for this question")

    def test_the_address_holds_nothing_private(self):
        page = self.page(f"http://lan:mat-khau@{self.host}/clip/")
        self.assertEqual(self.asked(page), f"http://{self.host}/clip/share")
        self.assertEqual(self.requests[0][0], "/clip/share-info")

    def test_servers_that_do_not(self):
        for answer in ((200, GOOD.replace("true", "false")), (302, "/login"), (302, f"http://{self.host}/share-info"),
                       (404, "{}"), (403, GOOD), (200, "<html>sign in</html>"), (200, "[]"), (200, "null"),
                       (200, '{"version":2,"enabled":true}'), (200, '{"version":1,"enabled":"yes"}')):
            with self.subTest(answer):
                self.answers, self.requests[:] = [answer], []
                page = self.page()
                page.address = "http://before/share"
                self.assertIsNone(self.asked(page))
                self.assertEqual(len(self.requests), 1, "it asked again or followed the server elsewhere")

    def test_a_server_that_is_still_starting_is_asked_again(self):
        self.answers = [(502, ""), (503, ""), (200, GOOD)]
        self.assertIsNotNone(self.asked(self.page(), 3))

    def test_no_answer_changes_nothing(self):
        self.answers = [(502, "")]
        page = self.page()
        page.address = "http://before/share"
        self.assertEqual(self.asked(page, share_page.TRIES), "http://before/share")
        self.assertEqual(len(self.requests), share_page.TRIES)
        page = self.page("http://127.0.0.1:9")
        page.ask()
        time.sleep(0.3)
        self.assertIsNone(page.address)

    def test_only_the_latest_answer_counts(self):
        """The server was switched off and on again with another setting while the first question waited."""
        self.hold.clear()
        self.answers = [(200, GOOD), (200, GOOD.replace("true", "false"))]
        page = self.page()
        page.ask()
        wait(lambda: len(self.requests) == 1, "the first question")
        page.ask()
        wait(lambda: len(self.requests) == 2, "the second question")
        self.assertIsNone(page.address)
        self.hold.set()
        self.assertIsNone(self.asked(page, 3))


if __name__ == "__main__":
    unittest.main()
