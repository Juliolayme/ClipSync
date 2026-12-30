"""The user's "do not send the next copy": for one copy, and not for ever if none follows."""
import threading
import time

LASTS_SEC = 5 * 60


class HoldNext:
    def __init__(self, position=lambda: None, steady=time.monotonic):
        """`position` numbers the changes of the clipboard, where the system does. It tells the next copy
        from one that was already made but not read yet."""
        self._position, self._steady = position, steady
        self._lock = threading.Lock()
        self._until = self._after = None

    @property
    def armed(self):
        with self._lock:
            return self._until is not None and self._steady() < self._until

    def arm(self):
        with self._lock:
            self._until, self._after = self._steady() + LASTS_SEC, self._position()

    def disarm(self):
        with self._lock:
            self._until = self._after = None

    def take(self, position=None):
        """Whether to keep this copy here. Only the first one after arm() is."""
        with self._lock:
            if self._until is None:
                return False
            if self._steady() >= self._until:
                self._until = self._after = None
                return False
            if None not in (position, self._after) and position <= self._after:
                return False
            self._until = self._after = None
            return True
