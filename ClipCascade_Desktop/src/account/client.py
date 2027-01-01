"""The requests of docs/v1/KEYS.md, section 4, that a device makes.

Nothing here follows the server to another address by itself, and nothing that is sent or answered goes to the log.
"""
import logging
import re
from urllib.parse import urlencode, urljoin, urlsplit

import requests

from account.keys import check_settings, unb64u
from core.constants import CSRF_URL, LOGIN_URL, LOGOUT_URL, SERVER_MODE_URL
from finding import identity
from utils import login_errors
from utils.login_errors import LoginFailure
from utils.request_manager import RequestManager
from utils.ssl_helper import requests_verify_arg

PARAMETERS_URL = "/sign-in-parameters"
PROTECTION_URL = "/account-protection"
OPEN_URL, KEY_URL, MOVE_URL = "/account-key/open", "/account-key", "/account-key/move"
PASSWORD_URL = "/update-password"
TIMEOUT = (10, 30)  # Seconds to connect, then to wait for an answer.
_PORTS = {"http": 80, "https": 443}
# What /account-protection says about a login.
OLDER_SERVER = "older_server"


class Refused(Exception):
    """The server said no and why: one of the words of KEYS.md."""

    def __init__(self, reason, minutes=1):
        super().__init__(reason)
        self.reason, self.minutes = reason, minutes


class LoginEnded(Exception):
    """The server no longer knows this session."""


class NoAnswer(Exception):
    """None, or one that says nothing. It is not known what became of the request."""

    def __init__(self, failure):
        super().__init__(failure.kind)
        self.failure = failure  # The text for the person, a LoginFailure.


def _same_place(one, other, upgrade=False):
    """Whether two addresses are the same scheme, host and port, or with `upgrade` the same host with https."""
    one, other = urlsplit(one), urlsplit(other)
    if (one.hostname or "").lower() != (other.hostname or "").lower():
        return False
    if upgrade:
        return (one.scheme, other.scheme) == ("http", "https")
    if (one.scheme, other.scheme) == ("https", "http"):
        return True  # A server that does not know of the proxy with https in front of it. Only `one` is ever asked.
    return one.scheme == other.scheme and (one.port or _PORTS.get(one.scheme)) == (other.port or _PORTS.get(other.scheme))


def _path(url):
    return urlsplit(url).path.split(";")[0].rstrip("/")


class AccountClient:
    _http = requests  # What sends. A session of requests keeps the line open for the next one.

    def __init__(self, config):
        self._config = config
        self._csrf = None  # (cookie, token)

    # The way there ------------------------------------------------------------------

    def _failure(self, kind, detail, **values):
        logging.warning("No useful answer about the account: %s %s", kind, detail)
        return NoAnswer(LoginFailure(kind, **values))

    def _request(self, method, path, *, base=None, session=True, headers=None, timeout=TIMEOUT, **options):
        headers = dict(headers or {})
        if session:
            headers["Cookie"] = RequestManager.format_cookie(self._config.data["cookie"] or {})
        try:
            return self._http.request(
                method, (base or identity.require(self._config)) + path, headers=headers, timeout=timeout,
                verify=requests_verify_arg(self._config), allow_redirects=False, **options)
        except (requests.RequestException, OSError, UnicodeError) as error:
            # Those of requests name the address, and that has the name of the account.
            kind = login_errors.classify_exception(error, self._config.data["server_url"])
            if isinstance(error, ConnectionError) and kind == login_errors.UNKNOWN:
                kind = login_errors.UNREACHABLE  # identity.require
            raise self._failure(kind, f"({self._place(path)}: {type(error).__name__})") from None

    @staticmethod
    def _place(path):
        """For the log: what follows can be a name, or the part of a link that opens it."""
        return "/" + path.lstrip("/").split("/")[0].split("?")[0]

    def _unclear(self, path, answer):
        status = answer.status_code
        kind = login_errors.classify_response(status, answer.text[:2000]) if status >= 400 else login_errors.NOT_CLIPCASCADE
        return self._failure(kind, f"({self._place(path)}: HTTP {status})", status=status)

    @staticmethod
    def _object(answer):
        try:
            found = answer.json()
        except (ValueError, RecursionError):
            found = None
        return found if isinstance(found, dict) else {}

    @staticmethod
    def _asks_to_sign_in(answer):
        """What a server says to a session that it does not know, and an older one to an address that it does not know."""
        if answer.status_code == 401:
            return True
        target = urljoin(answer.url, answer.headers.get("Location", ""))
        # The sign-in page of a hotel or an airport says nothing about this session.
        return (300 <= answer.status_code < 400 and _path(target).endswith(LOGIN_URL)
                and urlsplit(target).hostname == urlsplit(answer.url).hostname)

    # Before signing in ----------------------------------------------------------------

    def parameters(self):
        """How the server wants the password of config.data["username"]: None for v 1, (salt, rounds) for v 2.

        Raises NoAnswer for everything that does not say so plainly. Then no form of the password may be sent.
        """
        for _ in range(3):
            base = self._base()
            path = f"{PARAMETERS_URL}?{urlencode({'username': self._config.data['username'].strip()})}"
            answer = self._request("GET", path, base=base, session=False)
            if answer.status_code == 200:
                return self._read_parameters(answer)
            if answer.status_code == 429:
                raise self._failure(login_errors.ASKED_TOO_OFTEN, "(asked too often)")
            if not 300 <= answer.status_code < 400:
                raise self._unclear(PARAMETERS_URL, answer)
            target = urljoin(base + path, answer.headers.get("Location", ""))
            if _path(target) == _path(base) + LOGIN_URL and _same_place(base, target):
                self._require_older_form(base)
                return None
            if _path(target) == _path(base) + PARAMETERS_URL and _same_place(base, target, upgrade=True):
                parts = urlsplit(target)
                self._config.data["server_url"] = (
                    f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{_path(target)[:-len(PARAMETERS_URL)]}")
                continue
            self._offer_other_address(target)
        raise self._failure(login_errors.UNKNOWN, "(the server sends this elsewhere again and again)")

    def _base(self):
        try:
            return identity.require(self._config)
        except ConnectionError:
            raise self._failure(login_errors.UNREACHABLE, "(it does not prove to be the known server)") from None

    def _read_parameters(self, answer):
        found = self._object(answer)
        version = found.get("v")
        if type(version) is int and version == 1:
            return None
        if type(version) is int and version == 2:
            try:
                check_settings(found.get("salt"), found.get("rounds"))
                return found["salt"], found["rounds"]
            except ValueError:
                pass
        raise self._failure(
            login_errors.UNKNOWN if type(version) is int else login_errors.NOT_CLIPCASCADE, "(not the settings of a password)")

    def _require_older_form(self, base):
        """An older server sends every address that it does not know to its sign-in page. A hotel's page has no such form."""
        page = self._request("GET", LOGIN_URL, base=base, session=False)
        if page.status_code != 200 or not re.search(r"<input\b[^>]*\bname=[\"']?_csrf\b", page.text, re.IGNORECASE):
            raise self._unclear(LOGIN_URL, page)

    def _offer_other_address(self, target):
        """As signing in does it: the new address goes into the form, for the person to look at and confirm."""
        for end in (PARAMETERS_URL, LOGIN_URL):
            if _path(target).endswith(end) and urlsplit(target).scheme in ("http", "https"):
                parts = urlsplit(target)
                address = f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{_path(target)[:-len(end)]}"
                self._config.data["server_url"] = address
                raise self._failure(login_errors.MOVED, "(the server is somewhere else)", address=address)
        raise self._failure(login_errors.UNKNOWN, "(the server sends this elsewhere)")

    # With a session ---------------------------------------------------------------------

    def protection(self):
        """What the server says about the account of this session: (version, keyId), or OLDER_SERVER.

        Raises LoginEnded, or NoAnswer when it is not known.
        """
        answer = self._request("GET", PROTECTION_URL)
        if self._asks_to_sign_in(answer):
            mode = self._request("GET", SERVER_MODE_URL)
            if self._asks_to_sign_in(mode):
                raise LoginEnded
            if mode.status_code == 200 and self._object(mode).get("mode") in ("P2S", "P2P"):
                return OLDER_SERVER
            raise self._unclear(SERVER_MODE_URL, mode)
        if answer.status_code == 404:
            return OLDER_SERVER
        found = self._object(answer) if answer.status_code == 200 else {}
        version, kid = found.get("v"), found.get("keyId")
        if type(version) is not int or version not in (1, 2) or not self._is_key_id(kid):
            raise self._unclear(PROTECTION_URL, answer)
        return version, kid if version == 2 else None

    @staticmethod
    def _is_key_id(kid):
        try:
            return kid is None or bool(unb64u(kid, 8))
        except ValueError:
            return False

    def open(self, proof):
        """(keyId, box), or None when no device has made a key yet."""
        found = self._object(self._send("POST", OPEN_URL, {"proof": proof}))
        kid, wrapped = found.get("keyId"), found.get("wrapped")
        if "keyId" not in found or not self._is_key_id(kid):
            raise self._failure(login_errors.UNKNOWN, "(not a box)")
        return None if kid is None else (kid, wrapped)

    def put_key(self, proof, replaces, kid, wrapped):
        self._send("POST", KEY_URL, {"proof": proof, "replaces": replaces, "keyId": kid, "wrapped": wrapped})

    def move(self, fast_form, salt, rounds, proof, kid, wrapped):
        self._send("POST", MOVE_URL, {
            "currentPassword": fast_form, "salt": salt, "rounds": rounds, "proof": proof, "keyId": kid, "wrapped": wrapped})

    def change_password(self, proof, salt, rounds, new_proof):
        self._send("PUT", PASSWORD_URL, {
            "currentPassword": proof, "salt": salt, "rounds": rounds, "newPassword": new_proof})

    def sign_out(self, timeout=(3, 5)):
        """Best effort: whoever calls this has given the login up already."""
        try:
            self._request("POST", LOGOUT_URL, data={"_csrf": self._token()}, timeout=timeout)
        except (NoAnswer, LoginEnded):
            pass

    def _token(self, anew=False):
        cookie = (self._config.data["cookie"] or {}).get("JSESSIONID")
        if anew or self._csrf is None or self._csrf[0] != cookie:
            answer = self._request("GET", CSRF_URL)
            if self._asks_to_sign_in(answer):
                raise LoginEnded
            token = self._object(answer).get("token") if answer.status_code == 200 else None
            if not isinstance(token, str):
                raise self._unclear(CSRF_URL, answer)
            self._csrf = cookie, token
        return self._csrf[1]

    def _send(self, method, path, fields):
        """The answer when it is a yes."""
        for anew in (False, True):
            answer = self._request(method, path, headers={"X-CSRF-TOKEN": self._token(anew)}, json=fields)
            status = answer.status_code
            if status in (200, 204):
                return answer
            found = self._object(answer) if 400 <= status < 500 else {}
            reason, minutes = found.get("reason"), found.get("minutes")
            if isinstance(reason, str):
                raise Refused(reason, minutes if type(minutes) is int and minutes > 0 else 1)
            if status != 403 and not self._asks_to_sign_in(answer):
                raise self._unclear(path, answer)
            # Without a reason this says nothing about the password. Perhaps only the token was too old.
        raise LoginEnded
