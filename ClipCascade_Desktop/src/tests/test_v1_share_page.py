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
        return page.state

    def test_a_server_that_offers_it(self):
        page = self.page()
        self.assertEqual(page.state, "unknown")
        self.assertEqual(self.asked(page), "on")
        self.assertEqual(page.address, f"http://{self.host}/share")
        (path, headers), = self.requests
        self.assertEqual(path, "/share-info")
        self.assertNotIn("Cookie", headers, "nobody needs to be signed in for this question")

    def test_the_address_holds_nothing_private(self):
        page = self.page(f"http://lan:mat-khau@{self.host}/clip/")
        self.assertEqual(self.asked(page), "on")
        self.assertEqual(page.address, f"http://{self.host}/clip/share")
        self.assertEqual(self.requests[0][0], "/clip/share-info")

    def test_servers_that_do_not(self):
        for state, answer in (
            ("off", (200, GOOD.replace("true", "false"))), ("off", (200, '{"version":2,"enabled":false}')),
            ("older", (302, "/login")), ("older", (302, f"http://{self.host}/clip/login")), ("older", (404, "{}")),
            ("newer", (200, '{"version":2,"enabled":true}')),
        ):
            with self.subTest(answer):
                self.answers, self.requests[:] = [answer], []
                page = self.page()
                page.state = "on"
                self.assertEqual(self.asked(page), state)
                self.assertEqual(len(self.requests), 1, "it asked again or followed the server elsewhere")

    def test_what_says_nothing_about_the_server(self):
        """The page of a hotel's Wi-Fi, or a proxy in front of a server that is off. Nobody is told that their server is old."""
        for answer in ((200, "<html>sign in</html>"), (200, "[]"), (200, "null"), (200, '{"version":1,"enabled":"yes"}'),
                       (302, "http://hotel.example/welcome"), (403, GOOD), (429, ""), (502, "")):
            with self.subTest(answer):
                self.answers, self.requests[:] = [answer], []
                page = self.page()
                self.assertEqual(self.asked(page, share_page.TRIES), "unknown")
                self.assertEqual(len(self.requests), share_page.TRIES)
                page.state = "on"
                self.assertEqual(page.ask_now(), "unknown", "somebody waits for this answer")
                self.assertEqual(len(self.requests), share_page.TRIES + 1)

    def test_a_server_that_is_still_starting_is_asked_again(self):
        self.answers = [(502, ""), (503, ""), (200, GOOD)]
        self.assertEqual(self.asked(self.page(), 3), "on")

    def test_no_answer_changes_nothing(self):
        self.answers = [(502, "")]
        page = self.page()
        page.state = "on"
        self.assertEqual(self.asked(page, share_page.TRIES), "on")
        self.assertEqual(self.page("http://127.0.0.1:9").ask_now(), "unknown")

    def test_only_the_latest_answer_counts(self):
        """The server was switched off and on again with another setting while the first question waited."""
        self.hold.clear()
        self.answers = [(200, GOOD), (200, GOOD.replace("true", "false"))]
        page = self.page()
        page.ask()
        wait(lambda: len(self.requests) == 1, "the first question")
        page.ask()
        wait(lambda: len(self.requests) == 2, "the second question")
        self.assertEqual(page.state, "unknown")
        self.hold.set()
        self.assertEqual(self.asked(page, 3), "off")

    def test_what_the_window_asks_for(self):
        panel = share_page.SharePanel(self.page())
        self.assertEqual(panel._answer({"op": "check"}), "on")
        address = f"http://{self.host}/share"
        for opened, answer in ((True, ""), (False, address), (OSError("none"), address)):
            with mock.patch.object(share_page.webbrowser, "open", side_effect=[opened]) as browser:
                self.assertEqual(panel._answer({"op": "open"}), answer)
            browser.assert_called_once_with(address)


if __name__ == "__main__":
    unittest.main()
