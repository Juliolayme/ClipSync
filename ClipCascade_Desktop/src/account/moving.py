"""Moving an account to a key of its own (docs/v1/KEYS.md, section 8). Only a person starts this.

    mover = Mover(config, request_manager, take_over)
    mover.move(current, new)      # On a thread that may wait. A dict with the "state" and what goes with it.
    mover.ask_again()             # After "unknown".

States: "field" (a field has to be corrected: "field", and "error" as a word under "account_field." or "text"),
"failed" ("text"), "unknown" (the server has not answered, so nobody knows), "done" ("earlier": with the password of the try
before, not with this one), "elsewhere" (another device was first).
"""
import threading
from dataclasses import dataclass, field

from account import keys
from account.client import AccountClient, LoginEnded, NoAnswer, Refused
from account.sign_in import SignIn
from i18n import t
from utils import login_errors
from utils.cipher_manager import CipherManager
from utils.login_errors import LoginFailure

FIELD, FAILED, UNKNOWN, DONE, ELSEWHERE = "field", "failed", "unknown", "done", "elsewhere"


@dataclass
class _Attempt:
    """Kept over several tries, so that the last answer can be understood and nothing slow is done twice."""
    password: str = field(repr=False)
    salt: str
    account_key: bytes = field(repr=False)
    stretched: bytes = field(repr=False)


def check_fields(current, new, again):
    """(field, word) of the first thing to correct, or None. Before anything is sent."""
    if not current:
        return "current", "missing"
    refused = keys.refuse_new_password(new)
    if refused:
        return "new", refused
    if keys.same_password(current, new):
        return "new", "same"
    if new != again:
        return "again", "different"
    return None


class Mover:
    def __init__(self, config, request_manager, take_over):
        self._config, self._requests = config, request_manager
        self._take_over = take_over  # take_over(account_key, keyId, cookie, change) puts the new login in place.
        self._client = AccountClient(config)
        self._attempt = None
        self._unknown = False  # Whether the account may have moved without this device having heard of it.
        self._lock = threading.Lock()  # One try at a time.

    def forget(self):
        """The window is gone. Keeps what is needed only while it is not known what became of the last try."""
        with self._lock:
            if not self._unknown:
                self._attempt = None

    def move(self, current, new, again=None):
        with self._lock:
            wrong = check_fields(current, new, new if again is None else again)
            if wrong:
                return {"state": FIELD, "field": wrong[0], "error": wrong[1]}
            if self._unknown:  # Another password must not take the place of one that may count already.
                before = self._attempt.password
                result = self._result_of(self._find_out(None))
                if result["state"] == DONE and before != new:
                    return {**result, "earlier": True}
                if result["state"] != FAILED:
                    return result
            return self._result_of(self._try(current, new))

    def ask_again(self):
        with self._lock:
            if self._attempt is None:
                return {"state": FAILED, "text": str(LoginFailure(login_errors.UNKNOWN))}
            return self._result_of(self._find_out(None))

    def _result_of(self, result):
        self._unknown = result["state"] == UNKNOWN
        if result["state"] in (DONE, ELSEWHERE):
            self._attempt = None
        return result

    def _try(self, current, new):
        attempt = self._attempt
        if attempt is None or attempt.password != new:
            salt = keys.new_salt()
            attempt = self._attempt = _Attempt(
                new, keys.b64u(salt), keys.new_key(), keys.stretch(new, salt, keys.ROUNDS))
        kid = keys.key_id(attempt.account_key)
        try:
            self._client.move(
                CipherManager.string_to_sha3_512_lowercase_hex(current), attempt.salt, keys.ROUNDS,
                keys.proof(attempt.stretched), kid, keys.wrap(attempt.stretched, attempt.account_key))
        except Refused as error:
            if error.reason == "wrongPassword":
                return {"state": FIELD, "field": "current", "error": "wrong"}
            if error.reason == "defaultPassword":
                return {"state": FIELD, "field": "new", "error": "common"}
            if error.reason == "wait":
                return {"state": FAILED, "text": str(LoginFailure(login_errors.WAIT, minutes=error.minutes))}
            if error.reason == "moved":
                return self._find_out(None)
            return {"state": FAILED, "text": str(LoginFailure(login_errors.UNKNOWN))}
        except NoAnswer as error:
            return self._find_out(str(error.failure))
        except LoginEnded:
            return self._find_out(t("devices_error.sign_in", menu=t("tray_sign_in_again")))
        self._finish(attempt.account_key, kid)
        return {"state": DONE}

    def _find_out(self, failure):
        """The salt that the server has now says whose password counts."""
        try:
            settings = self._client.parameters()
        except NoAnswer:
            return {"state": UNKNOWN}
        if settings is None:
            return {"state": FAILED, "text": failure or str(LoginFailure(login_errors.UNREACHABLE))}
        attempt = self._attempt
        if settings[0] != attempt.salt:
            return {"state": ELSEWHERE}
        # It worked, and only the answer was lost. Sign in with what the server has now.
        return self._sign_in(attempt, settings)

    def _sign_in(self, attempt, settings):
        """With a copy of the settings: the login in use stays until the new one is whole."""
        copy = _Login(self._config)
        result = SignIn(copy, type(self._requests)(copy), attempt.password, (settings, attempt.stretched)).start()
        if result is None:
            old = AccountClient(_Login(self._config))
            self._finish(keys.unb64u(copy.data["accountKey"], 32), copy.data["accountKeyId"], copy.data["cookie"])
            old.sign_out()  # The session that asked for the move. Nobody uses it any more.
            return {"state": DONE}
        if isinstance(result, LoginFailure):
            # Signing in tells a wrong password from a server that does not answer.
            if result.kind in (login_errors.BAD_CREDENTIALS, login_errors.REPEATED_FAILURES):
                return {"state": ELSEWHERE}
            return {"state": UNKNOWN}
        return {"state": ELSEWHERE}  # A question. It belongs into the sign-in window.

    def _finish(self, account_key, kid, cookie=None):
        self._take_over(account_key, kid, cookie or self._config.data["cookie"])


class _Login:
    """The settings of a login that is not in use yet, or not any more."""

    def __init__(self, config):
        self.data = dict(config.data)

    def save_preferences(self, updates):
        return True  # The one in use makes the note.
