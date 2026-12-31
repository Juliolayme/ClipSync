"""Keep the pinned items the same on all devices of an account. See docs/v1/PINS.md.

    pins = PinSync(config, history, files, pause)
    pins.start(); pins.stop()

Everything happens on one thread of its own. The others only put into its queue what they have noticed.
"""
import logging
import queue
import threading
import time

from files.signaling import PINS, READY
from pins import rules

ANSWER_SEC = 20  # Without a part for so long, the next content is asked for.
SEEN, HEARD, STOP = "seen", "heard", "stop"


class _Fetch:
    """One content on its way here."""

    def __init__(self, pin_id, device_id):
        self.pin_id, self.device_id = pin_id, device_id
        self.content = bytearray()
        self.asked_to = 0  # Parts up to here have been asked for.
        self.size = self.check = None
        self.deadline = 0


class PinSync:
    def __init__(self, config, history, files, pause=None):
        self._config, self._history, self._files, self._pause = config, history, files, pause
        self._queue = queue.SimpleQueue()
        self._waiting = threading.Event()  # A look at everything is in the queue already.
        self._thread = threading.Thread(target=self._run, name="Pins", daemon=True)
        self._store = None  # The one that knows about the pins of this account.
        self._greeted = None  # The connection, and the switches, with which the others were told and asked.
        self._compared = set()  # Ids of devices whose whole table was heard since then.
        self._told = {}  # Id: what the others know, as (n, flags), with HAVE only if they know it from here.
        self._have = {}  # Device id: the ids whose content it can give.
        self._failed = set()  # (device id, pin id) that did not work on this connection.
        self._fetch = None  # type= _Fetch
        files.pins = self
        history.add_listener(self.look)
        files.add_listener(self.look)
        if pause is not None:
            pause.add_listener(self.look)

    def start(self):
        self._thread.start()
        self.look()

    def stop(self, timeout=2):
        self._queue.put((STOP, None, None))
        if self._thread.is_alive():
            self._thread.join(timeout)

    def look(self):
        """Something may have changed: an item, a device, the connection, a switch. Returns at once."""
        if not self._waiting.is_set():
            self._waiting.set()
            self._queue.put((SEEN, None, None))

    def heard(self, device_id, body):
        self._queue.put((HEARD, device_id, body))

    # What may happen now ------------------------------------------------------------

    @property
    def possible(self):
        """Never in the clear."""
        return self._files.encrypts

    @property
    def enabled(self):
        return bool(self._config.data.get("sync_pins", True))

    def set_enabled(self, enabled):
        saved = self._config.save_preferences({"sync_pins": bool(enabled)})
        self.look()
        return saved

    def _is_on(self):
        return (self.enabled and self._history.enabled and self._files.encrypts and not self._files.stopping
                and self._files.signals.state == READY and not (self._pause is not None and self._pause.active))

    def _allows(self, name):
        return bool(self._config.data.get(name, True))

    def _terms(self):
        """When one of these changes, everything is compared again."""
        return self._files.signals.own_id, self._allows("send_clipboard"), self._allows("receive_clipboard")

    def _allows_kind(self, pin_id):
        return pin_id[0] == "t" or self._allows("enable_image_sharing")

    # The thread ---------------------------------------------------------------------

    def _run(self):
        while True:
            timeout = None if self._fetch is None else max(0.01, self._fetch.deadline - time.monotonic())
            try:
                what, device_id, body = self._queue.get(timeout=timeout)
            except queue.Empty:
                what, device_id, body = SEEN, None, None
                self._give_up()
            if what == STOP:
                return
            try:
                if what == SEEN:
                    self._waiting.clear()
                    self._look()
                else:
                    self._on_message(device_id, body)
            except ConnectionError:
                pass  # With the next connection everything begins anew.
            except Exception as error:
                # Never the words of an error that could quote an item.
                logging.error("Pinned items could not be compared (%s)", type(error).__name__)
                self._give_up()

    def _open(self):
        """The history, with the table for this account. None when there is no history now."""
        store = self._history.store()
        if store is not None and store is not self._store:
            store.begin_pins(self._config.data["username"])
            self._store = store
        return store

    def _look(self):
        if self._history.closing:
            return
        store = self._open() if self._history.enabled else None
        if store is None or not self._is_on():
            self._greeted = self._fetch = None
            return
        if self._terms() != self._greeted:
            self._begin()
        else:
            self._tell_changes()
        self._fetch_next()

    def _others(self):
        return [device["id"] for device in self._files.signals.devices if PINS in device["features"]]

    def _state(self):
        return rules.as_state(self._store.pins(), self._allows_kind)

    def _begin(self):
        """Connected, or taking part again: tell the others everything and ask them for the same."""
        self._greeted = self._fetch = None  # If this fails, the next look begins again.
        terms = self._terms()
        self._compared.clear()
        self._told.clear()
        self._have.clear()
        self._failed.clear()
        state = self._state()
        for device_id in self._others():
            self._send_table(device_id, state, ask=self._allows("receive_clipboard"))
        self._note_told(state)
        self._greeted = terms

    def _send_table(self, device_id, state, ask=None):
        for body in rules.pages(state if self._allows("send_clipboard") else [], ask):
            self._send(device_id, body)

    def _note_told(self, state):
        self._told = {pin_id: (number, flags) for pin_id, number, flags, _ in state}

    def _tell_changes(self):
        state = self._state()
        changes = [entry for entry in state if self._is_news(*entry[:3])]
        if changes and self._allows("send_clipboard"):
            for device_id in self._others():
                self._send_table(device_id, changes)
        self._note_told(state)
        self._note_compared()

    def _note_compared(self):
        """From now on an unpin from one of the others means that somebody saw the pin."""
        others = self._others()
        if others and self._allows("send_clipboard") and self._compared.issuperset(others):
            self._store.pins_compared()

    def _is_news(self, pin_id, number, flags):
        known, before = self._told.get(pin_id, (0, 0))
        return number != known or bool(flags & ~before)

    def _send(self, device_id, body):
        """One device that has just left must not keep the others from hearing."""
        try:
            self._files.send_body(device_id, body)
        except OSError:
            if self._files.signals.state != READY:
                raise ConnectionError("Not connected any more") from None

    # What the others say ------------------------------------------------------------

    def _on_message(self, device_id, body):
        if self._greeted is None or self._greeted != self._terms() or not self._is_on() or self._open() is None:
            return  # They are asked again when this device takes part.
        message = rules.read(body)
        if message is None:
            logging.info("A message about pinned items made no sense")
        elif message[0] == "state":
            self._on_state(device_id, *message[1:])
        elif message[0] == "get":
            self._on_question(device_id, *message[1:])
        elif message[0] == "part":
            self._on_part(device_id, *message[1:])
        elif self._is_fetching(device_id, message[1]):
            self._give_up()
            self._fetch_next()

    def _on_state(self, device_id, entries, ask):
        if self._allows("receive_clipboard"):
            have = self._have.setdefault(device_id, set())
            for pin_id, _, flags, _ in entries:
                if flags & rules.HAVE:
                    have.add(pin_id)
                    self._failed.discard((device_id, pin_id))
                else:
                    have.discard(pin_id)
            taken = self._store.take_pins(entries, apart=device_id not in self._compared)
            # The others have heard of these from the same device, or are asked by it.
            self._told.update({pin_id: (number, flags & rules.PINNED) for pin_id, number, flags, _ in taken})
            if taken:
                self._history.pins_changed()
            if ask is not None:
                self._compared.add(device_id)
        if ask:
            self._send_table(device_id, self._state(), ask=False)
        self._tell_changes()
        self._fetch_next()

    def _on_question(self, device_id, pin_id, at):
        found = (self._store.pin_content(pin_id)
                 if self._allows("send_clipboard") and self._allows_kind(pin_id) else None)
        if found is None or at >= len(found[0]):
            self._send(device_id, {"op": "pins", "none": pin_id})
            return
        for body in rules.parts(pin_id, found[0], at, found[1]):
            self._send(device_id, body)

    # Getting what is missing ---------------------------------------------------------

    def _is_fetching(self, device_id, pin_id):
        return self._fetch is not None and (self._fetch.device_id, self._fetch.pin_id) == (device_id, pin_id)

    def _give_up(self):
        if self._fetch is not None:
            self._failed.add((self._fetch.device_id, self._fetch.pin_id))
            self._fetch = None

    def _fetch_next(self):
        if self._fetch is not None:
            if self._fetch.device_id in self._others() and self._fetch.pin_id in self._wanted():
                return
            self._fetch = None
        if not self._allows("receive_clipboard"):
            return
        others = self._others()
        for pin_id in self._wanted():
            for device_id in others:
                if pin_id in self._have.get(device_id, ()) and (device_id, pin_id) not in self._failed:
                    self._fetch = _Fetch(pin_id, device_id)
                    self._ask_on()
                    return

    def _wanted(self):
        table = self._store.pins()
        return [pin_id for pin_id, entry in table.items()
                if rules.is_wanted(entry) and self._allows_kind(pin_id) and rules.has_room(table, pin_id)]

    def _ask_on(self):
        fetch = self._fetch
        at = len(fetch.content)
        fetch.asked_to = at + rules.PARTS * rules.PART
        fetch.deadline = time.monotonic() + ANSWER_SEC
        self._send(fetch.device_id, {"op": "pins", "get": fetch.pin_id, "at": at})

    def _on_part(self, device_id, body, content):
        fetch = self._fetch
        if not self._is_fetching(device_id, body["part"]) or body["at"] != len(fetch.content):
            return  # Late, or twice.
        if fetch.size is None:
            fetch.size, fetch.check = body["size"], body["sum"]
        if (fetch.size, fetch.check) != (body["size"], body["sum"]):
            self._give_up()  # Another content than before.
            self._fetch_next()
            return
        fetch.content += content
        fetch.deadline = time.monotonic() + ANSWER_SEC
        if len(fetch.content) < fetch.size:
            if len(fetch.content) >= fetch.asked_to:
                self._ask_on()
            return
        self._arrived(bytes(fetch.content), body)

    def _arrived(self, content, body):
        fetch, check = self._fetch, rules.digest(content)
        if check != fetch.check or rules.kind_of(fetch.pin_id) == "text" and check != fetch.pin_id[1:]:
            logging.warning("A pinned item from another device was damaged on its way")
            self._give_up()
        else:
            self._store.pin_arrived(fetch.pin_id, content, body["age"])
            self._fetch = None
            self._history.pins_changed()
            self._tell_changes()  # Another device may be waiting for it as well.
        self._fetch_next()
