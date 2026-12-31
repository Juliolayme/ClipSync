"""Pausing sync for a while: the state, its end, and what arrived meanwhile.

The end is kept as a moment on the clock, so a pause outlives a restart of the app and of the computer.
A clock that was changed can shorten a pause, but never make it longer than what was chosen.
"""
import logging
import threading
import time

MINUTES = (5, 15, 30)


class Pause:
    FIELD = "pause"  # In the preferences of this device.

    def __init__(self, config, clock=time.time, steady=time.monotonic):
        self.config = config
        self._clock, self._steady = clock, steady
        self._lock = threading.RLock()
        self._record = None  # {"minutes": None for "until turned on", "until", "arrived", "lost"}
        self._deadline = None  # On the clock that nobody can change, for as long as this process runs.
        self._waker = threading.Event()
        self._listeners = []
        self.on_end = None  # on_end(arrived, lost, by_itself), once after each pause.
        self.count = 0  # Pauses begun or ended so far; tells a copy from before from one after.

    # State ------------------------------------------------------------------

    @property
    def active(self):
        return self._record is not None

    def left(self):
        """Seconds until it ends by itself. None without an end, 0 when not paused."""
        with self._lock:
            record = self._record
            if record is None:
                return 0
            if record["minutes"] is None:
                return None
            return max(0, min(record["until"] - self._clock(), self._deadline - self._steady()))

    def snapshot(self):
        """What the windows and the tray show."""
        with self._lock:
            record = self._record or {}
            left = self.left()
            return {"active": self.active, "left": left, "until": self._ends_at(left),
                    "arrived": record.get("arrived", 0), "lost": record.get("lost", 0)}

    def _ends_at(self, left):
        """The moment on the clock, or None. The same each time it is asked, unless the clock was changed."""
        if self._record is None or left is None:
            return None
        until, ends = self._record["until"], self._clock() + left
        return until if abs(ends - until) < 5 else ends

    def add_listener(self, callback):
        """Call back after it began, ended, or something arrived. The callback must be quick."""
        self._listeners.append(callback)

    def _tell(self):
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:
                logging.exception("A listener of the pause failed")

    # Beginning and ending -----------------------------------------------------

    def load(self):
        """Go on with a pause from before the app was closed. Call it once, after the settings were read."""
        record = self._valid(self.config.data.get(self.FIELD))
        if record is None or self.active:
            return
        left = None if record["minutes"] is None else record["until"] - self._clock()
        if left is not None and left <= 0:
            self._save(None)
            if self.on_end is not None:
                self.on_end(record["arrived"], record["lost"], True)
            return
        with self._lock:
            if left is not None:
                longest = record["minutes"] * 60
                if left > longest:  # The clock was set back.
                    left, record["until"] = longest, self._clock() + longest
                    self._save(record)
                self._deadline = self._steady() + left
            self._record = record
            self.count += 1
            self._watch()

    @staticmethod
    def _valid(record):
        if not isinstance(record, dict) or "minutes" not in record:
            return None
        minutes, until = record.get("minutes"), record.get("until")
        if minutes is not None and (minutes not in MINUTES or not isinstance(until, (int, float))):
            return None
        numbers = {name: record.get(name) for name in ("arrived", "lost")}
        return {"minutes": minutes, "until": until,
                **{name: value if isinstance(value, int) else 0 for name, value in numbers.items()}}

    def begin(self, minutes=None):
        """Pause for this many minutes, or until end() is called. Returns whether a restart will remember it."""
        with self._lock:
            before = self._record or {"arrived": 0, "lost": 0}
            self._record = {
                "minutes": minutes, "until": None if minutes is None else self._clock() + minutes * 60,
                "arrived": before["arrived"], "lost": before["lost"]}
            self._deadline = None if minutes is None else self._steady() + minutes * 60
            self.count += 1
            saved = self._save(self._record)
            self._watch()
        logging.info("Sync is paused (%s)", "until turned on" if minutes is None else f"{minutes} min")
        self._tell()
        return saved

    def end(self, waker=None):
        """`waker` belongs to the pause that ran out, in case the user began another one just now."""
        with self._lock:
            record = self._record
            if record is None or waker is not None and waker is not self._waker:
                return
            self._record = self._deadline = None
            self.count += 1
            self._save(None)
            self._waker.set()
        logging.info("The pause is over")
        self._tell()
        if self.on_end is not None:
            self.on_end(record["arrived"], record["lost"], waker is not None)

    def _save(self, record):
        saved = self.config.save_preferences({self.FIELD: record and dict(record)})
        if not saved:
            logging.warning("The pause could not be saved")
        return bool(saved)

    # What arrives ---------------------------------------------------------------

    def arrived(self):
        """Something from another device came in and was not put on the clipboard."""
        self._add("arrived")

    def lost(self):
        """It is not in the history either, so the number is all there is to tell."""
        self._add("lost")

    def _add(self, name):
        with self._lock:
            if self._record is not None:
                self._record[name] += 1
                self._save(self._record)
            elif name == "lost" and self.on_end is not None:
                self.on_end(1, 1, True)  # The history found out just after the end.
        self._tell()

    # The end by itself --------------------------------------------------------------

    def _watch(self):
        """A thread for this pause. It looks once a second, because a sleeping computer stops timers."""
        self._waker.set()  # The thread of an earlier choice ends.
        self._waker = waker = threading.Event()
        if self._record["minutes"] is not None:
            threading.Thread(target=self._wait, args=(waker,), name="PauseEnd", daemon=True).start()

    def _wait(self, waker):
        while not waker.wait(min(1, max(0.01, self.left() or 0.01))):
            with self._lock:
                if waker.is_set() or not self.active:
                    return
                over = self.left() <= 0
            if over:
                self.end(waker)
                return
