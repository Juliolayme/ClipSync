"""Lets a phone sign in with a code that this computer shows (docs/v1/LINK.md, "Computer").

One code at a time, for as long as its window is open. The secret in the code and
the shared key stay here; the window gets the drawing and what to say.
"""
import functools
import ipaddress
import logging
import re
import threading
import time
from urllib.parse import urlsplit

from Crypto.Random import get_random_bytes

from files.network import own_addresses
from link import crypto, qr
from link.client import CONNECTION, SERVER, SIGN_IN, LinkClient, LinkError

MAX_RENEWALS = 5
MAX_OTHER_HOSTS = 3
POLL_SEC = 1
PATIENCE_SEC = 10  # How long the server may be away while a code is shown.
PREVIOUS_CODE_SEC = 15

# Where it stands.
STARTING, WAITING, CLAIMED, APPROVED, DONE, FAILED = (
    "starting", "waiting", "claimed", "approved", "done", "failed")
# How it failed, besides the reasons in link/client.py.
NO_NETWORK = "no_network"
EXPIRED = "expired"  # Nobody used any of the codes.
REFUSED = "refused"  # By the person at this computer.
LEFT = "left"  # The phone, before it was let in: too late, or cancelled where the server is older.
NOT_FINISHED = "not_finished"  # The phone, after it was let in.
# No failure: the phone said that it does not want to any more, and there is a new code at once.
CANCELLED = "cancelled"


def reachable_server(server_url):
    """The server's address as a phone can use it, and other hosts it has. Raises LinkError without a network."""
    parts = urlsplit(server_url.rstrip("/"))
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    if host != "localhost" and host != "::1" and not re.fullmatch(r"127(\.\d+){1,3}", host):
        # Written the one way every phone reads: small letters, no accents. A name and a password
        # that someone put in front of the host are for this computer alone, not for a picture.
        if ":" in host:
            host = f"[{host}]"
        elif not host.isascii():
            host = host.encode("idna").decode()
        return f"{parts.scheme}://{host}{port}{parts.path}", []
    # 169.254 is what Windows gives an adapter without a network.
    hosts = [address for address in own_addresses() if ":" not in address and not address.startswith("169.254.")]
    if not hosts:
        raise LinkError(NO_NETWORK)
    return f"{parts.scheme}://{hosts[0]}{port}{parts.path}", hosts[1:1 + MAX_OTHER_HOSTS]


def is_home_address(server):
    """Whether only devices in the same home or office can use this address."""
    try:
        return ipaddress.ip_address(urlsplit(server).hostname or "").is_private
    except ValueError:
        return False  # A name. It says nothing about where the server is.


class _Attempt(threading.Thread):
    """From the first code to a phone that is signed in, or to the reason why not."""

    def __init__(self, config, client, on_change, previous):
        super().__init__(name="PhoneLink", daemon=True)
        self._config, self._client, self._on_change = config, client, on_change
        self._previous = previous
        self._lock = threading.Lock()  # Guards the fields below.
        self._wake = threading.Event()
        self._view = {"phase": STARTING}
        self._until = None
        self._over = False  # Ended here: by closing the window, by a no, or by quitting.
        self._let_in = False

    # Seen from the app ------------------------------------------------------

    def snapshot(self):
        with self._lock:
            # Rounded, because at the first moment 120 s can come out as a hair more, and the window rounds up.
            left = None if self._until is None else round(max(0, self._until - time.monotonic()), 3)
            return {**self._view, "left": left}

    def approve(self, number):
        """Let the phone with this number in, if it is still the one that waits."""
        with self._lock:
            if self._over or self._view["phase"] != CLAIMED or self._view["number"] != number:
                return False
            self._let_in = True
            self._view = {**self._view, "phase": APPROVED}
        self._wake.set()
        self._on_change()
        return True

    def refuse(self):
        with self._lock:
            if self._over or self._view["phase"] != CLAIMED:
                return False
            self._over = True
            self._view = {"phase": FAILED, "reason": REFUSED}
        self._wake.set()
        self._on_change()
        return True

    def end(self):
        with self._lock:
            self._over = True
        self._wake.set()

    # On its own thread ------------------------------------------------------

    def _show(self, phase, until=None, **values):
        with self._lock:
            if self._over:
                return
            self._view, self._until = {"phase": phase, **values}, until
            if phase == STARTING:
                self._let_in = False  # That was another phone, or another try of the same one.
        self._on_change()

    def run(self):
        if self._previous is not None:
            # Its code must not take the place of the new one on the server.
            self._previous.join(PREVIOUS_CODE_SEC)
            self._previous = None
        try:
            if not self._over:
                self._client.check(2 if self._config.data.get("accountKey") else 1)
            unused, cancelled = 0, False
            while unused <= MAX_RENEWALS:
                if self._over:
                    return
                outcome = self._offer_code(cancelled)
                if outcome not in (EXPIRED, CANCELLED):
                    return
                cancelled = outcome == CANCELLED
                unused = 0 if cancelled else unused + 1
            self._show(FAILED, reason=EXPIRED)
        except Exception as error:
            self._show_error(error)

    def _show_error(self, error):
        if not isinstance(error, LinkError):
            # Its text could quote what is in the code.
            logging.error("Adding a phone failed (%s)", type(error).__name__)
        self._show(FAILED, reason=getattr(error, "reason", SERVER))

    def _offer_code(self, cancelled):
        """Returns how the link ended, None when that was here. `cancelled` says why there is another code."""
        if cancelled:
            self._show(STARTING, cancelled=True)
        settings = dict(self._config.data)
        has_own_key = bool(settings.get("accountKey"))  # Then the box is made at the yes, for the phone that was let in.
        if not has_own_key and settings["cipher_enabled"] and not settings["hashed_password"]:
            raise LinkError(SIGN_IN)
        server, other_hosts = reachable_server(settings["server_url"])
        secret = get_random_bytes(crypto.SECRET_BYTES)
        box = None if has_own_key else crypto.seal_box(
            secret, crypto.box_content(settings), get_random_bytes(crypto.NONCE_BYTES))
        link_id, seconds = self._client.create(crypto.b64u(crypto.verifier(secret)), box)
        outcome = None
        try:
            rows = qr.encode(crypto.code_text(server, link_id, secret, other_hosts).encode())
            self._show(
                WAITING, until=time.monotonic() + seconds, home=is_home_address(server), cancelled=cancelled,
                rows=["".join("01"[dark] for dark in row) for row in rows])
            outcome = self._watch(link_id, functools.partial(self._make_box, settings, secret) if has_own_key else None)
        except Exception as error:
            self._show_error(error)  # First of all: the server may take long to answer the next request.
        if outcome is None:
            self._client.end(link_id)
        elif outcome in (LEFT, NOT_FINISHED):
            self._show(FAILED, reason=outcome)
        return outcome

    @staticmethod
    def _check_key(public_key):
        """Before anybody is asked about a phone that could not be let in."""
        try:
            crypto.read_public_key(public_key)
        except ValueError:
            raise LinkError(SERVER) from None

    @staticmethod
    def _make_box(settings, secret, public_key):
        try:
            return crypto.seal_box_v2(secret, public_key, crypto.box_content_v2(settings))
        except ValueError:
            raise LinkError(SERVER) from None  # Not a key. No phone of ours sends such a thing.

    def _watch(self, link_id, make_box):
        """Follow one link until the server has ended it. Returns None when it still has to be ended."""
        phone = public_key = away_since = None
        accepted, sealed = False, ()
        while True:
            self._wake.wait(POLL_SEC)
            self._wake.clear()
            if self._over:
                return None
            let_in = self._let_in  # Can change while the server is asked.
            try:
                if let_in and not accepted:
                    # Once for each phone: after a lost answer the same goes again.
                    if make_box is not None and not sealed:
                        sealed = make_box(public_key)
                    accepted = self._client.approve(link_id, phone["number"], *sealed)
                link = self._client.state(link_id)
            except LinkError as error:
                away_since = away_since or time.monotonic()
                if error.reason not in (CONNECTION, SERVER) or time.monotonic() - away_since > PATIENCE_SEC:
                    raise
                continue
            away_since = None
            state, key = link.pop("state"), link.pop("public_key", None)
            if state == "gone" and link["cancelled"]:
                return CANCELLED
            if state == "gone":
                return EXPIRED if phone is None else NOT_FINISHED if let_in else LEFT
            if state == CLAIMED and phone is None:
                phone, public_key = link, key  # The one that is shown is the one that gets in.
                if make_box is not None:
                    self._check_key(public_key)
                self._show(CLAIMED, **phone)
            elif state == CLAIMED and (
                    (link["number"], key) != (phone["number"], public_key) or let_in and not accepted):
                self._show(FAILED, reason=LEFT)  # Another one waits than the one shown here.
                return None
            elif state == DONE:
                self._show(DONE, **(phone or link))
                return DONE


class LinkService:
    def __init__(self, config, client=None):
        self._config = config
        self._client = client or LinkClient(config)
        self._attempt = None
        self._lock = threading.Lock()
        self._on_change = lambda: None
        self.stopping = False

    def set_listener(self, on_change):
        self._on_change = on_change

    def start(self):
        """Begin afresh with a new code."""
        with self._lock:
            if self.stopping:
                return
            previous = self._attempt
            if previous is not None:
                previous.end()
            self._attempt = _Attempt(self._config, self._client, self._on_change, previous)
            self._attempt.start()

    def _current(self):
        with self._lock:
            return self._attempt

    def snapshot(self):
        attempt = self._current()
        return attempt.snapshot() if attempt is not None else {"phase": STARTING, "left": None}

    def approve(self, number):
        attempt = self._current()
        return attempt is not None and attempt.approve(number)

    def refuse(self):
        attempt = self._current()
        return attempt is not None and attempt.refuse()

    def end(self):
        """Take the code back, in the background."""
        attempt = self._current()
        if attempt is not None:
            attempt.end()

    def stop(self, timeout=3):
        """No more codes. Waits a little for the server to know, while the session is still valid."""
        with self._lock:
            if self.stopping:
                return
            self.stopping = True
        self.end()
        attempt = self._current()
        if attempt is not None:
            attempt.join(timeout)
