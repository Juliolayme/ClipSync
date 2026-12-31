"""Connection-scoped recipient snapshots; no clipboard contents or encryption keys."""
import re
import time
from threading import Lock

CONTROL = "relay-recipients"
TTL_SECONDS = 60


def split_recipients(snapshot):
    peers = snapshot.get("recipients")
    if snapshot.get("format") != "ccb1" or not isinstance(peers, list) or len(peers) > 256:
        return None
    if not all(isinstance(peer, dict) and isinstance(peer.get("id"), str)
               and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", peer["id"])
               and type(peer.get("binary")) is bool for peer in peers):
        return None
    if len({peer["id"] for peer in peers}) != len(peers):
        return None
    return {flag: [peer["id"] for peer in peers if peer["binary"] == flag] for flag in (False, True)}


def named_recipients(snapshot):
    """{name of a connection: its id} for accounts with a key of their own; None for a snapshot that is not right.

    Those without a name can open nothing: the web page, or an app that does not know such accounts.
    """
    from account.packets import read_name

    if split_recipients(snapshot) is None:
        return None
    found = ((read_name(peer.get("session")), peer["id"]) for peer in snapshot["recipients"] if peer["binary"])
    return {name: peer_id for name, peer_id in found if name is not None}


class RelayRecipients:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = Lock()
        self.reset()

    def reset(self):
        with self._lock:
            self._state = None

    def accept(self, message):
        """Consume reserved controls even if invalid; never treat them as clipboard data."""
        if not isinstance(message, dict) or message.get("_cc_control") != CONTROL:
            return False
        revision = message.get("revision")
        epoch = message.get("epoch")
        if (message.get("version") != 1 or type(revision) is not int or not 0 <= revision <= 2 ** 53 - 1
                or not isinstance(epoch, str) or not 1 <= len(epoch) <= 128):
            return True
        with self._lock:
            if self._state is not None:
                old_epoch, old_revision = self._state[:2]
                if epoch != old_epoch or revision <= old_revision:
                    return True
            plan = split_recipients(message)
            # Invalid/oversized snapshots invalidate the old membership, allowing safe fallback.
            self._state = (epoch, revision, self._clock(), plan, message)
        return True

    def _current(self):
        """(plan, snapshot), or None. The lock is held."""
        if self._state is None:
            return None
        _, _, received, plan, snapshot = self._state
        return None if plan is None or self._clock() - received >= TTL_SECONDS else (plan, snapshot)

    def get(self):
        with self._lock:
            current = self._current()
            # Callers can adapt a representation without mutating the shared snapshot.
            return None if current is None else {flag: list(peers) for flag, peers in current[0].items()}

    def named(self):
        with self._lock:
            current = self._current()
        return None if current is None else named_recipients(current[1])
