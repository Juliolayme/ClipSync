import json
import logging
import requests
from core.constants import *
from core.config import Config
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from finding import identity
from utils import login_errors
from utils.login_errors import LoginFailure
from utils.ssl_helper import requests_verify_arg

LOGIN_TIMEOUT = (10, 30)  # Seconds to connect, then to wait for an answer.


class RequestManager:
    def __init__(self, config: Config):
        self.config = config
        self._failed_logins = (None, 0)  # Account and how often in a row it was refused.

    def _verify(self):
        return requests_verify_arg(self.config)

    @staticmethod
    def format_cookie(cookie: dict) -> str:
        """
        Format the cookie string for headers.
        """
        return f"JSESSIONID={cookie.get('JSESSIONID', '')};"

    def _login_failure(self, kind, detail="", **values):
        logging.error("Login failed: %s %s", kind, detail)
        return False, LoginFailure(kind, **values), None

    def _bad_credentials(self):
        account = (self.config.data["server_url"], self.config.data["username"])
        count = self._failed_logins[1] + 1 if self._failed_logins[0] == account else 1
        self._failed_logins = (account, count)
        if count >= login_errors.REPEATED_FAILURES_LIMIT:
            return self._login_failure(login_errors.REPEATED_FAILURES, count=count)
        return self._login_failure(login_errors.BAD_CREDENTIALS)

    @staticmethod
    def _login_path(url):
        return urlsplit(url).path.split(";")[0].rstrip("/")

    @classmethod
    def _is_login_page(cls, url):
        return cls._login_path(url).endswith(LOGIN_URL)

    def _follow_move(self, requested, answered):
        """The login page came from `answered`. Return whether the password may be sent there.

        The same place is fine, and so is the same host with https:// instead
        of http://, which is then kept. Anything else could be someone else's.
        """
        before, after = urlsplit(requested), urlsplit(answered)
        same_page = before.hostname == after.hostname and self._login_path(requested) == self._login_path(answered)
        ports = [parts.port or {"http": 80, "https": 443}.get(parts.scheme) for parts in (before, after)]
        if same_page and before.scheme == after.scheme and ports[0] == ports[1]:
            return True
        if same_page and (before.scheme, after.scheme) == ("http", "https"):
            self.config.data["server_url"] = self._server_of(answered)
            return True
        return False

    @classmethod
    def _server_of(cls, login_page):
        parts = urlsplit(login_page)
        return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{cls._login_path(login_page)[:-len(LOGIN_URL)]}"

    def _moved(self, answered):
        """Nothing was sent. Offer the new address in the form, for the user to look at and confirm."""
        if not self._is_login_page(answered):
            return self._login_failure(login_errors.UNKNOWN, "(the server sends sign-ins elsewhere)")
        self.config.data["server_url"] = address = self._server_of(answered)
        return self._login_failure(login_errors.MOVED, address=address)

    def login(self) -> tuple[bool, str, dict]:
        try:
            session = requests.Session()
            login_url = self.config.data["server_url"] + LOGIN_URL

            # Fetch the login page to get the CSRF token
            response = session.get(login_url, verify=self._verify(), timeout=LOGIN_TIMEOUT)

            if response.status_code != 200:
                return self._login_failure(
                    login_errors.classify_response(response.status_code, response.text[:2000]),
                    f"(login page: HTTP {response.status_code})", status=response.status_code,
                )

            soup = BeautifulSoup(response.text, "html.parser")
            csrf_input = soup.find("input", {"name": "_csrf"})
            if csrf_input is None or not csrf_input.get("value"):
                return self._login_failure(
                    login_errors.NOT_CLIPCASCADE, "(login page did not contain a CSRF token)")
            csrf_token = csrf_input["value"]
            if response.history:
                if not self._follow_move(login_url, response.url):
                    return self._moved(response.url)
                login_url = self.config.data["server_url"] + LOGIN_URL

            identity.require(self.config)
            # Login with the credentials
            form_data = {
                "username": self.config.data["username"],
                "password": self.config.data["password"],
                "_csrf": csrf_token,
            }
            response = session.post(
                login_url, data=form_data, verify=self._verify(), timeout=LOGIN_TIMEOUT, allow_redirects=False,
            )
            if response.status_code in (307, 308):
                # These repeat the request, password included, at another address.
                return self._moved(urljoin(login_url, response.headers.get("Location", "")))
            if response.is_redirect:
                # The usual answer to a sign-in, right or wrong. Only this page is opened, nothing is sent.
                identity.require(self.config)  # The new cookie goes along.
                response = session.get(
                    urljoin(login_url, response.headers["Location"]), verify=self._verify(), timeout=LOGIN_TIMEOUT)
            if response.status_code != 200:
                kind = login_errors.classify_response(response.status_code)
                if kind == login_errors.NOT_CLIPCASCADE:
                    kind = login_errors.UNKNOWN  # The login page was the right one.
                return self._login_failure(
                    kind, f"(sign-in: HTTP {response.status_code})", status=response.status_code)
            # A refused sign-in leads back to the login page with this fixed text.
            if "bad credentials" in response.text.lower():
                minutes = login_errors.lock_minutes(BeautifulSoup(response.text, "html.parser"))
                if minutes:
                    return self._login_failure(login_errors.LOCKED, minutes=minutes)
                return self._bad_credentials()
            if self._is_login_page(response.url):
                return self._login_failure(login_errors.UNKNOWN, "(sent back to the login page)")

            # login successful
            self._failed_logins = (None, 0)
            cookie = session.cookies.get_dict()
            logging.info(f"Login successful: {response.status_code}")
            return True, "Login successful", cookie
        except Exception as e:
            kind = login_errors.classify_exception(e, self.config.data["server_url"])
            return self._login_failure(kind, f"({type(e).__name__}: {e})")

    def binary_recipients(self):
        """An authenticated, per-transfer snapshot; old servers fall back to v1."""
        try:
            response = requests.get(identity.require(self.config) + "/clipbinary/recipients",
                                    headers={"Cookie": self.format_cookie(self.config.data["cookie"])},
                                    verify=self._verify(), timeout=3)
            if response.status_code != 200:
                return None
            plan = response.json()
            peers = plan.get("recipients")
            import re
            if plan.get("format") != "ccb1" or not isinstance(peers, list) or len(peers) > 256:
                return None
            if not all(isinstance(peer, dict) and isinstance(peer.get("id"), str)
                       and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", peer["id"])
                       and type(peer.get("binary")) is bool for peer in peers):
                return None
            return {flag: [peer["id"] for peer in peers if peer["binary"] == flag] for flag in (False, True)}
        except (requests.RequestException, ConnectionError, ValueError, TypeError):
            return None

    def maxsize(self) -> int:
        try:
            response = RequestManager.get(
                url=identity.require(self.config) + MAXSIZE_URL,
                headers={
                    "Cookie": RequestManager.format_cookie(self.config.data["cookie"])
                },
                verify=self._verify(),
            )
            if response.status_code == 200:
                # maxsize request successful
                maxsize = response.json().get("maxsize", MAX_SIZE)
                logging.info(f"Max size: {maxsize}")
                return maxsize
        except Exception as e:
            logging.error(
                f"Error fetching max size: {e}, defaulting to {MAX_SIZE} Bytes"
            )
        return MAX_SIZE

    def get_server_mode(self) -> str:
        try:
            response = RequestManager.get(
                url=identity.require(self.config) + SERVER_MODE_URL,
                headers={
                    "Cookie": RequestManager.format_cookie(self.config.data["cookie"])
                },
                verify=self._verify(),
            )
            if response.status_code == 200:
                # server mode request successful
                server_mode = response.json().get("mode")
                logging.info(f"Server mode: {server_mode}")
                return server_mode
        except Exception as e:
            logging.error(f"Error fetching server mode: {e}")
            raise

    def get_stun_url(self) -> str:
        try:
            response = RequestManager.get(
                url=identity.require(self.config) + STUN_URL,
                headers={
                    "Cookie": RequestManager.format_cookie(self.config.data["cookie"])
                },
                verify=self._verify(),
            )
            if response.status_code == 200:
                # stun url request successful
                stun_url = response.json().get("url")
                logging.info(f"STUN URL: {stun_url}")
                return stun_url
        except Exception as e:
            logging.error(f"Error fetching STUN URL: {e}")
            raise

    def get_metadata(self) -> dict:
        try:
            response = RequestManager.get(
                url=METADATA_URL,
                verify=True,
                timeout=(3, 5),  # The tray icon waits for this; the server may have no internet.
            )
            if response.status_code == 200:
                # metadata request successful
                return response.json()
        except Exception as e:
            logging.error(f"Error fetching metadata: {e}")
            raise

    def logout(self):
        try:
            response = RequestManager.post(
                url=identity.require(self.config) + LOGOUT_URL,
                data={"_csrf": self.config.data["csrf_token"]},
                headers={
                    "Cookie": RequestManager.format_cookie(self.config.data["cookie"])
                },
                verify=self._verify(),
            )
            if response.status_code == 204:
                logging.info(f"Logout successful: {response.status_code}")
        except Exception as e:
            logging.error(f"Error during logout: {e}")

    def get_csrf_token(self) -> str:
        try:
            response = RequestManager.get(
                url=identity.require(self.config) + CSRF_URL,
                headers={
                    "Cookie": RequestManager.format_cookie(self.config.data["cookie"])
                },
                verify=self._verify(),
            )

            if response.status_code == 200:
                # CSRF token request successful
                return json.loads(response.text).get("token", "")
        except Exception as e:
            logging.error(f"Error fetching CSRF token: {e}")
            return ""

    @staticmethod
    def get(url: str, headers: dict = None, verify=True, timeout=None) -> requests.Response:
        """
        A generic GET mapper for handling GET requests.
        """
        try:
            response = requests.get(url, headers=headers, verify=verify, timeout=timeout)
            response.raise_for_status()  # Will raise an HTTPError if the HTTP request returned an unsuccessful status code
            return response
        except Exception as e:
            logging.error(f"Error during GET request to {url}: {e}")
            raise

    @staticmethod
    def post(
        url: str, data: dict, headers: dict = None, verify=True
    ) -> requests.Response:
        """
        A generic POST mapper for handling POST requests.
        """
        try:
            response = requests.post(url, data=data, headers=headers, verify=verify)
            response.raise_for_status()  # Will raise an HTTPError if the HTTP request returned an unsuccessful status code
            return response
        except Exception as e:
            logging.error(f"Error during POST request to {url}: {e}")
            raise
