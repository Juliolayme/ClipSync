"""Signing in with a password (docs/v1/KEYS.md, section 6), for the window and the terminal alike.

    flow = SignIn(config, request_manager, password)
    result = flow.start()                        # On a thread that may wait: this can take a minute.
    while isinstance(result, Question):          # The person has to say something first.
        result = flow.answer(value)              # True or a new password; None is no.
    # OLDER_WAY: the account is v 1. Nothing has been sent, sign in as always.
    # None: signed in. The key and the cookie are in config.data. A LoginFailure: what to show. CANCELLED: the person said no.
"""
import ipaddress
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from account import keys, notes
from account.client import AccountClient, LoginEnded, NoAnswer, Refused
from utils import login_errors
from utils.login_errors import LoginFailure

OLDER_WAY = "older_way"
CANCELLED = "cancelled"
MOST_BEGINNINGS = 5

FIRST_ON_HTTP, NEW_PASSWORD, NEW_KEY = "first_on_http", "new_password", "new_key"


@dataclass
class Question:
    """`kind` names the text under "account_ask." in i18n.py and the button under "account_yes."."""
    kind: str
    error: str = ""  # For a new password: why the last one was not taken, a word under "account_field.".
    failure: str = ""  # Or a whole sentence.


class _Again(Exception):
    """Something changed on the server meanwhile. Begin with the first step."""


class _Earlier(Exception):
    """A new password counts that was typed before the last one. The person has to know which one it is."""


def is_open_line(url):
    """Whether others in the network could answer in place of the server."""
    parts = urlsplit(url.strip())
    if parts.scheme.lower() != "http":
        return False
    host = (parts.hostname or "").lower()
    try:
        return not (host == "localhost" or ipaddress.ip_address(host).is_loopback)
    except ValueError:
        return True


class SignIn:
    def __init__(self, config, request_manager, password, stretched=None):
        """`stretched` = ((salt, rounds), M) when it is known already, after a move without an answer."""
        self._config, self._requests = config, request_manager
        self._client = AccountClient(config)
        self._password = password
        self._stretched = stretched
        self._has_session = False
        self._steps = self._run()
        self._making_since = None

    @property
    def is_making_key(self):
        """Whether the slow part has been running for more than a second, so that the person should hear about it."""
        since = self._making_since
        return since is not None and time.monotonic() - since > 1

    def start(self):
        return self._advance(None)

    def answer(self, value):
        return self._advance(value)

    def cancel(self):
        """The person has closed the window while a question was open."""
        self._steps.close()

    def _advance(self, value):
        try:
            return self._steps.send(value)
        except StopIteration as end:
            return end.value

    # The steps ------------------------------------------------------------------------

    def _run(self):
        done = False
        try:
            result = yield from self._try()
            done = result is None
            return result
        finally:
            if self._has_session and not done:
                self._client.sign_out()
            if not done:
                self._forget_login()
            self._password = self._stretched = None

    def _forget_login(self):
        self._config.data.update(self._config_without_login())

    @staticmethod
    def _config_without_login():
        return {"cookie": None, "accountKey": None, "accountKeyId": None, "hashed_password": None}

    def _try(self):
        self._forget_login()  # Of an earlier one that has ended.
        for _ in range(MOST_BEGINNINGS):
            try:
                return (yield from self._once())
            except (_Again, LoginEnded):
                if self._has_session:
                    self._client.sign_out()
                    self._has_session = False
            except _Earlier:
                return LoginFailure(login_errors.EARLIER_PASSWORD)
            except NoAnswer as error:
                return error.failure
            except Refused as error:
                return self._refusal(error)
        return LoginFailure(login_errors.UNKNOWN)

    @staticmethod
    def _refusal(error):
        if error.reason == "wait":
            return LoginFailure(login_errors.WAIT, minutes=error.minutes)
        return LoginFailure(login_errors.UNKNOWN)

    def _once(self):
        config, name = self._config, self._config.data["username"]
        settings = self._client.parameters()
        note = notes.of(config, name)
        if settings is None:
            if note is not None and note["v"] == 2:
                question = Question(OLDER_WAY)
            elif note is None and is_open_line(config.data["server_url"]):
                question = Question(FIRST_ON_HTTP)
            else:
                return OLDER_WAY
            return OLDER_WAY if (yield question) is True else CANCELLED

        proof = keys.proof(self._stretch(settings))
        config.data["password"] = proof
        try:
            signed_in, failure, cookie = self._requests.login()
        finally:
            config.data["password"] = ""
        if not signed_in:
            return failure
        config.data["cookie"] = cookie
        self._has_session = True
        account_key = yield from self._open(proof, note["replaced"] if note else [])
        if account_key is None:
            return CANCELLED
        kid = keys.key_id(account_key)
        config.data.update(accountKey=keys.b64u(account_key), accountKeyId=kid, hashed_password=None, login_ended="")
        notes.signed_in(config, 2, kid)
        return None

    def _stretch(self, settings, password=None):
        """M, worked out once for a password and its settings."""
        if password is None:
            password = self._password
            if self._stretched is not None and self._stretched[0] == settings:
                return self._stretched[1]
        self._making_since = time.monotonic()
        try:
            stretched = keys.stretch(password, keys.check_settings(*settings), settings[1])
        finally:
            self._making_since = None
        if password is self._password:
            self._stretched = settings, stretched
        return stretched

    def _open(self, proof, replaced):
        """The key: opened, or made when there is none. None when the person does not want to go on."""
        stretched = self._stretched[1]
        while True:
            try:
                found = self._client.open(proof)
                if found is None:
                    return self._make(stretched, proof, None)
                kid, wrapped = found
                if kid in replaced:
                    # A backup has brought back a key that a lost device may still have.
                    yield from self._change_password(proof)
                    return None
                try:
                    return keys.unwrap(stretched, kid, wrapped)
                except ValueError:
                    if (yield Question(NEW_KEY)) is not True:
                        return None
                    return self._make(stretched, proof, kid)
            except Refused as error:
                if error.reason in ("wrongPassword", "notMoved"):
                    raise _Again from None  # The password was changed, or the server put back, just now.
                if error.reason != "replaced":
                    raise
                # Another device was first. Its key it is.

    def _make(self, stretched, proof, replaces):
        account_key = keys.new_key()
        self._client.put_key(proof, replaces, keys.key_id(account_key), keys.wrap(stretched, account_key))
        return account_key

    def _change_password(self, proof):
        """Returns when the person does not want to. Otherwise a new password begins everything anew."""
        question, sent = Question(NEW_PASSWORD), {}  # By salt: a password that may have been taken.
        while True:
            new = yield question
            if new is None:
                return
            refused = keys.refuse_new_password(new) or ("same" if keys.same_password(new, self._password) else None)
            if refused:
                question = Question(NEW_PASSWORD, error=refused)
                continue
            try:
                self._go_on_if_taken(sent, new)
                salt = keys.b64u(keys.new_salt())
                stretched = self._stretch((salt, keys.ROUNDS), new)
                sent[salt] = new, stretched
                try:
                    self._client.change_password(proof, salt, keys.ROUNDS, keys.proof(stretched))
                except (NoAnswer, LoginEnded):
                    self._go_on_if_taken(sent, new)
                    raise
            except NoAnswer as error:
                question = Question(NEW_PASSWORD, failure=error.failure)
            except Refused as error:
                if error.reason in ("wrongPassword", "notMoved"):
                    raise _Again from None
                if error.reason == "defaultPassword":
                    question = Question(NEW_PASSWORD, error="common")
                else:
                    question = Question(NEW_PASSWORD, failure=self._refusal(error))
            else:
                self._begin_with(salt, new, stretched)

    def _go_on_if_taken(self, sent, new):
        """After no clear answer: the salt says which password the server has now."""
        if sent:
            settings = self._client.parameters()
            if settings is not None and settings[0] in sent:
                if sent[settings[0]][0] != new:
                    raise _Earlier
                self._begin_with(settings[0], *sent[settings[0]])

    def _begin_with(self, salt, password, stretched):
        self._password, self._stretched = password, ((salt, keys.ROUNDS), stretched)
        self._has_session = False  # Ended by the change.
        raise _Again
