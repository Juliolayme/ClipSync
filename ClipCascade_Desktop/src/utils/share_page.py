"""The server's Share page (docs/v1/SHARE.md), which the tray opens in the browser, or a window that says why it cannot."""
import logging
import threading
import webbrowser
from urllib.parse import urlsplit

import requests

from utils.log_safe import kind_of
from utils.ssl_helper import requests_verify_arg
from utils.window_process import WindowProcess

INFO_URL, PAGE_URL = "/share-info", "/share"
TIMEOUT = (5, 8)  # Seconds to connect, then to wait for an answer.
RETRY_SEC = 20
TRIES = 3


def server_address(url):
    """Without a name and password that someone wrote in front of the host, or anything after the path."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path.rstrip('/')}"


class SharePage:
    """`state`: "on", "off" (switched off on the server), "older" (this server does not know it),
    "newer" (this app is too old for it) or "unknown" (no answer that says so)."""

    def __init__(self, config):
        self._config = config
        self._lock = threading.Lock()
        self._question = 0  # Only the answer to the latest counts.
        self.state = "unknown"

    @property
    def address(self):
        return server_address(self._config.data["server_url"]) + PAGE_URL

    def ask(self):
        """Find out again, in the background. Until then the last answer stays."""
        threading.Thread(target=self._ask, args=(self._next_question(), TRIES), name="SharePage", daemon=True).start()

    def ask_now(self):
        """The same once, for somebody who waits. Without an answer the state is "unknown"."""
        question = self._next_question()
        if not self._ask(question, 1):
            self._learn(question, "unknown")
        return self.state

    def _next_question(self):
        with self._lock:
            self._question += 1
            return self._question

    def _learn(self, question, state):
        with self._lock:
            if question == self._question:
                self.state = state

    def _ask(self, question, tries):
        wait = threading.Event().wait
        for attempt in range(tries):
            if attempt:
                wait(RETRY_SEC)
            if question != self._question:
                return True
            try:
                self._learn(question, self._look())
                return True
            except (requests.RequestException, OSError) as error:
                logging.info("No answer about the Share page (%s)", type(error).__name__)
        return False

    def _look(self):
        # Everybody may ask this, so the session stays here.
        answer = requests.get(
            self._config.data["server_url"].rstrip("/") + INFO_URL, verify=requests_verify_arg(self._config),
            timeout=TIMEOUT, allow_redirects=False)
        # An older server leads to its sign-in page. Anything else can come from whatever stands in front of the server.
        if answer.status_code == 404 or (
                answer.is_redirect and urlsplit(answer.headers["Location"]).path.endswith("/login")):
            return "older"
        info = answer.json() if answer.status_code == 200 else None
        if not isinstance(info, dict) or not isinstance(info.get("enabled"), bool):
            raise requests.RequestException("not the answer of a ClipCascade server")
        if not info["enabled"]:
            return "off"
        return "on" if info.get("version") == 1 else "newer"


def _run_window(connection, options):
    """Entry point of the window process."""
    from gui.share_window import run
    run(connection, options)


class SharePanel(WindowProcess):
    """The window that says why this server has no such page. It looks again itself, and opens the page once there is one."""

    def __init__(self, page, target=_run_window):
        super().__init__(target, "ClipCascadeShare")
        self.page = page

    def _answer(self, request):
        operation = request["op"]
        if operation == "check":
            return self.page.ask_now()
        if operation == "open":
            try:
                return "" if webbrowser.open(self.page.address) else self.page.address
            except Exception as error:
                logging.error("Failed to open the browser: %s", kind_of(error))
                return self.page.address
        raise ValueError("Unknown request")
