"""The requests of docs/v1/LINK.md that the signed-in computer makes."""
import logging
import re
from urllib.parse import urlsplit

import requests

from core.constants import CSRF_URL, SERVER_MODE_URL
from files.signaling import KINDS, clean_name
from finding import identity
from utils.request_manager import RequestManager
from utils.ssl_helper import requests_verify_arg

LINKS_URL = "/device-links"
TIMEOUT = (5, 8)  # Seconds to connect, then to wait for an answer.
STATES = ("waiting", "claimed", "approved", "done", "gone")

# Why there is no code. The rest of the reasons are in link/service.py.
CONNECTION, SERVER, BUSY = "connection", "server", "busy"
NEEDS_UPDATE, SIGN_IN = "needs_update", "sign_in"


class LinkError(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class LinkClient:
    def __init__(self, config):
        self._config = config
        self._csrf = ""

    def _call(self, method, path, body=None):
        """The answer. Raises LinkError when there is none, or when the session has ended."""
        headers = {"Cookie": RequestManager.format_cookie(self._config.data["cookie"] or {})}
        if method != "GET":
            headers["X-CSRF-TOKEN"] = self._csrf
        try:
            # Never follow the server elsewhere: this carries the session.
            answer = requests.request(
                method, identity.require(self._config) + path, headers=headers, json=body,
                verify=requests_verify_arg(self._config), timeout=TIMEOUT, allow_redirects=False)
        except (requests.RequestException, OSError) as error:
            logging.info("No answer about adding a phone (%s)", type(error).__name__)
            raise LinkError(CONNECTION) from None
        status = answer.status_code
        elsewhere = urlsplit(answer.headers.get("Location", "")).path.split(";")[0].rstrip("/")
        if status in (401, 403) or 300 <= status < 400 and elsewhere.endswith("/login"):
            raise LinkError(SIGN_IN)
        if status in (502, 503, 504):  # Another web server, in front of one that is off.
            raise LinkError(CONNECTION)
        if status == 429:
            raise LinkError(BUSY)
        if 300 <= status < 400 or status >= 500:
            self._unexpected(path if path.count("/") == 1 else LINKS_URL, status)
        return answer

    @staticmethod
    def _unexpected(path, status):
        logging.warning("The server answered %s with %s", path, status)
        raise LinkError(SERVER)

    @staticmethod
    def _object(answer):
        try:
            result = answer.json()
        except ValueError:
            result = None
        return result if isinstance(result, dict) else {}

    def check(self, content=1):
        """Raises LinkError when this server cannot do it, or not for this computer. `content` as in LINK.md."""
        try:
            answer = self._call("GET", LINKS_URL)
        except LinkError as error:
            if error.reason != SIGN_IN:
                raise
            # An older server shows its sign-in page for an address it does not know.
            self._call("GET", SERVER_MODE_URL)
            raise LinkError(NEEDS_UPDATE) from None
        found = self._object(answer)
        contents = found.get("contents", [1])
        if answer.status_code != 200 or found.get("version") != 1 or not isinstance(contents, list) or content not in contents:
            raise LinkError(NEEDS_UPDATE)
        token = self._object(self._call("GET", CSRF_URL)).get("token")
        self._csrf = token if isinstance(token, str) else ""

    def create(self, verifier, box=None):
        """Returns the id of a new link and how many seconds it waits for a phone. Without a box it has content v 2."""
        answer = self._call(
            "POST", LINKS_URL, {"v": 2, "verifier": verifier} if box is None else {"verifier": verifier, "box": box})
        link = self._object(answer)
        link_id, seconds = link.get("id"), link.get("expiresInSeconds")
        if (answer.status_code not in (200, 201) or type(seconds) is not int or not 0 < seconds <= 3600
                or not isinstance(link_id, str) or not re.fullmatch("[A-Za-z0-9_-]{22}", link_id)):
            self._unexpected(LINKS_URL, answer.status_code)
        return link_id, seconds

    def state(self, link_id):
        """Where the link is, from a claim on the phone's name, kind and number, and at the end whether it cancelled."""
        answer = self._call("GET", f"{LINKS_URL}/{link_id}")
        if answer.status_code in (404, 410):
            return {"state": "gone", "cancelled": False}
        link = self._object(answer)
        if link.get("state") == "gone" and answer.status_code == 200:
            return {"state": "gone", "cancelled": link.get("reason") == "left"}
        name, kind, number = (link.get(field) for field in ("name", "kind", "number"))
        known = link.get("state") in STATES and answer.status_code == 200
        if not known or link["state"] == "claimed" and not (
                isinstance(number, str) and re.fullmatch("[0-9]{4}", number)):
            self._unexpected(LINKS_URL, answer.status_code)
        found = {"state": link["state"], "number": number, "kind": kind if kind in KINDS else "",
                 "name": clean_name(name) if isinstance(name, str) else ""}
        if "publicKey" in link:  # Of the phone, for content v 2.
            found["public_key"] = link["publicKey"]
        return found

    def approve(self, link_id, number, public_key=None, box=None):
        """Whether the phone that shows this number was let in."""
        sealed = {} if box is None else {"publicKey": public_key, "box": box}
        return self._call(
            "POST", f"{LINKS_URL}/{link_id}/approve", {"number": number, **sealed}).status_code in (200, 204)

    def end(self, link_id):
        try:
            self._call("DELETE", f"{LINKS_URL}/{link_id}")
        except LinkError as error:
            logging.info("Could not take a code back; it runs out by itself (%s)", error.reason)
