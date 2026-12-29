"""The server's Share page (docs/v1/SHARE.md), which the tray opens in the browser when the server offers it."""
import logging
import threading
from urllib.parse import urlsplit

import requests

from utils.ssl_helper import requests_verify_arg

INFO_URL, PAGE_URL = "/share-info", "/share"
TIMEOUT = (5, 8)  # Seconds to connect, then to wait for an answer.
RETRY_SEC = 20
TRIES = 3


class SharePage:
    def __init__(self, config):
        self._config = config
        self._lock = threading.Lock()
        self._question = 0  # Only the answer to the latest counts.
        self.address = None  # Of the page; None while the server is not known to offer it.

    def ask(self):
        """Find out again, in the background. Until then the last answer stays."""
        with self._lock:
            self._question += 1
            question = self._question
        threading.Thread(target=self._ask, args=(question,), name="SharePage", daemon=True).start()

    def _ask(self, question):
        wait = threading.Event().wait
        for attempt in range(TRIES):
            if attempt:
                wait(RETRY_SEC)
            if question != self._question:
                return
            try:
                offered = self._is_offered()
            except (requests.RequestException, OSError) as error:
                logging.info("No answer about the Share page (%s)", type(error).__name__)
                continue
            with self._lock:
                if question == self._question:
                    self.address = self._server() + PAGE_URL if offered else None
            return

    def _server(self):
        """Without a name and password that someone wrote in front of the host, or anything after the path."""
        parts = urlsplit(self._config.data["server_url"])
        return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path.rstrip('/')}"

    def _is_offered(self):
        # Everybody may ask this, so the session stays here. An older server leads to its sign-in page.
        answer = requests.get(
            self._config.data["server_url"].rstrip("/") + INFO_URL, verify=requests_verify_arg(self._config),
            timeout=TIMEOUT, allow_redirects=False)
        if answer.status_code in (429, 500, 502, 503, 504):  # Also another web server in front of one that is off.
            raise requests.HTTPError(str(answer.status_code))
        if answer.status_code != 200:
            return False
        try:
            info = answer.json()
        except ValueError:
            return False
        return isinstance(info, dict) and info.get("version") == 1 and info.get("enabled") is True
