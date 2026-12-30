"""Whether a newer version is out (docs/v1/NEXT3.md, section 5).

Asks once after the start and once a day, and not at all when the user turned it off. The question
carries nothing about the user. Nothing is downloaded or installed: the user gets a page to open.
"""
import json
import logging
import re
import threading
import time

import requests

from core.constants import APP_VERSION, RELEASE_URL, VERSION_URL

CHECK_INTERVAL = 24 * 60 * 60
RETRY_INTERVAL = 60 * 60
ASK_AGAIN_AFTER = 24 * 60 * 60  # "Later"
TIME_LIMIT = 10  # Seconds for the whole answer.
MAX_ANSWER = 64 * 1024
MAX_NOTE = 300

_VERSION = re.compile(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}")
_BLANKS = re.compile("[\x00-\x20\x7f-\xa0\u2028\u2029]+")
# Signs nobody sees that can turn the text around or hide a part of it, and halves of signs.
_HIDDEN = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\ud800-\udfff]")


class UnusableAnswer(ValueError):
    pass


def parse_version(value):
    # Published versions are stable major.minor.patch releases.
    if not isinstance(value, str) or not _VERSION.fullmatch(value.strip()):
        raise UnusableAnswer("no usable version")
    return tuple(int(part) for part in value.strip().split("."))


def clean_note(value):
    if not isinstance(value, str):
        return ""
    text = _HIDDEN.sub("", _BLANKS.sub(" ", value[:20 * MAX_NOTE])).strip()
    return text if len(text) <= MAX_NOTE else text[:MAX_NOTE - 1].rstrip() + "…"


def read_answer(body, key):
    """(version, notes by language) from the bytes of version.json. No other field is looked at."""
    try:
        content = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError) as error:
        raise UnusableAnswer("not JSON") from error
    if not isinstance(content, dict):
        raise UnusableAnswer("not an object")
    version = content.get(key)
    parse_version(version)
    notes = content.get("notes")
    notes = {language: clean_note(notes.get(language)) for language in ("vi", "en")} if isinstance(notes, dict) else {}
    return version.strip(), {language: text for language, text in notes.items() if text}


def fetch(url=VERSION_URL):
    """The bytes at the address, or an error. Runs until the time is up, whoever is on the other side."""
    result = {}
    abandoned = threading.Event()

    def ask():
        try:
            with requests.get(
                url, stream=True, timeout=TIME_LIMIT,
                # An address in the answer is never followed, not even to the same place.
                allow_redirects=False,
                headers={"User-Agent": "ClipCascade", "Accept-Encoding": "identity"},
                auth=lambda request: request,  # Otherwise requests looks for a password in .netrc.
            ) as response:
                if response.status_code != 200:
                    raise UnusableAnswer(f"HTTP {response.status_code}")
                body = b""
                for part in response.iter_content(4096):
                    body += part
                    if len(body) > MAX_ANSWER:
                        raise UnusableAnswer("too large")
                    if abandoned.is_set():
                        return
                result["body"] = body
        except Exception as error:
            result["error"] = error

    worker = threading.Thread(target=ask, name="UpdateQuestion", daemon=True)
    worker.start()
    worker.join(TIME_LIMIT)
    abandoned.set()
    if "body" in result:
        return result["body"]
    raise result.get("error") or UnusableAnswer("took too long")


class UpdateChecker:
    """What is known about newer versions, and what the user said about them.

    `status` is None, or [is it newer, that version, the one in use, the page to open].
    `result` is None, "checking", "new", "latest" or "failed", for the last question.
    """

    def __init__(self, config, key, current=APP_VERSION, fetch=fetch):
        self.config = config
        self.key = key
        self.current = current
        self.status = None
        self.notes = {}
        self.result = None
        self.on_change = None
        self._fetch = fetch
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._stopped = False
        self._next_check = 0  # On time.time(), so that it counts while the computer sleeps.
        self._thread = None

    @property
    def enabled(self):
        return self.config.data.get("update_notifications") is not False

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True, name="update-checker")
            self._thread.start()

    def stop(self):
        self._stopped = True
        self._wake.set()

    def set_enabled(self, enabled):
        saved = self.config.save_preferences({"update_notifications": bool(enabled)})
        self._wake.set()
        self._changed()
        return saved

    # Asking -----------------------------------------------------------------

    def _run(self):
        while not self._stopped:
            wait = self._next_check - time.time()
            if self.enabled and not 0 < wait <= CHECK_INTERVAL:  # Also when the clock was put back.
                if not self.check():
                    self._wake.wait(1)  # The user's own question is on its way.
                continue
            # Short waits recover soon after the computer wakes from sleep.
            self._wake.wait(min(60, wait) if self.enabled else 60)
            self._wake.clear()

    def check(self):
        """Ask now. The last good answer stays when this one cannot be used. False if one is on its way already."""
        with self._lock:
            if self.result == "checking":
                return False
            self.result = "checking"
        self._changed()
        result = "failed"
        try:
            latest, notes = read_answer(self._fetch(), self.key)
            newer = parse_version(latest) > parse_version(self.current)
            self.status, self.notes = [newer, latest, self.current, RELEASE_URL], notes
            result = "new" if newer else "latest"
        except Exception as error:
            # Its text can quote what a stranger sent.
            detail = error if isinstance(error, UnusableAnswer) else type(error).__name__
            logging.warning("Could not check for a new version: %s", detail)
        with self._lock:
            self._next_check = time.time() + (RETRY_INTERVAL if result == "failed" else CHECK_INTERVAL)
            self.result = result
        self._changed()
        return True

    def check_now(self):
        """The user asks, also with the setting off."""
        threading.Thread(target=self.check, name="UpdateCheckNow", daemon=True).start()

    def _changed(self):
        if self.on_change is not None:
            self.on_change()

    # Telling ----------------------------------------------------------------

    def _choice(self, version):
        """What the user did about this version: {} or {"version", "state", "until"}. The file can say anything."""
        saved = self.config.data.get("update_choice")
        return saved if isinstance(saved, dict) and saved.get("version") == version else {}

    def _choose(self, version, state, until=0):
        choice = {"update_choice": {"version": version, "state": state, "until": until}}
        if not self.config.save_preferences(choice):
            self.config.data.update(choice)  # At least until the app quits, or it would tell every second.
        self._changed()

    @property
    def offer(self):
        """The status while there is something to offer: a newer version, wanted and not skipped."""
        status = self.status
        if status and status[0] and self.enabled and self._choice(status[1]).get("state") != "skipped":
            return status
        return None

    def note(self, language):
        return self.notes.get(language) or next(iter(self.notes.values()), "")

    def claim_alert(self):
        """The status, once for each version and again a day after "later". Then it counts as told."""
        with self._lock:
            status = self.offer
            if status is None:
                return None
            choice = self._choice(status[1])
            if choice.get("state") == "told":
                return None
            if choice.get("state") == "later":
                until = choice.get("until")
                if isinstance(until, (int, float)) and 0 < until - time.time() <= ASK_AGAIN_AFTER:
                    return None
            self._choose(status[1], "told")
            return status.copy()

    def later(self, version):
        self._choose(version, "later", int(time.time()) + ASK_AGAIN_AFTER)

    def skip(self, version):
        self._choose(version, "skipped")

    def snapshot(self):
        """For the window (gui/update_window.py)."""
        status = self.status
        return {
            "result": self.result, "current": self.current, "latest": status[1] if status else "",
            "newer": bool(status and status[0]), "notes": self.notes, "enabled": self.enabled,
            "page": RELEASE_URL,
        }
