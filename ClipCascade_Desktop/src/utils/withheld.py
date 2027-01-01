"""The last copy, when it was not sent because it may be sensitive. Knows which text it was, but does not keep it."""
import hashlib
import secrets
import time

_SAME_SEC = 3  # Longer than any monitor needs to report one copy twice.


class Withheld:
    def __init__(self):
        self.kind = None  # See utils/sensitive.py. None when the last copy was not held back.
        self._digest = None
        self._noted_at = 0
        self._key = secrets.token_bytes(32)
        self.on_change = None

    def _digest_of(self, text):
        return hashlib.blake2b(text.encode("utf-8", errors="replace"), key=self._key).digest()

    def note(self, kind, text):
        """Returns whether it is news, and not the same copy reported once more."""
        now, known = time.monotonic(), self.is_it(text)
        news = not known or now - self._noted_at > _SAME_SEC
        self._noted_at = now
        if not known:
            self._set(kind, self._digest_of(text))
        return news

    def clear(self):
        """Another copy was made, or the user sent this one."""
        if self.kind is not None:
            self._set(None, None)

    def _set(self, kind, digest):
        self.kind, self._digest = kind, digest
        if self.on_change is not None:
            self.on_change()

    def is_it(self, text):
        return self._digest is not None and self._digest_of(text) == self._digest
