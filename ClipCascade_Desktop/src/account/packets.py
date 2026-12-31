"""Sealed packets of an account with a key of its own, and what one connection knows about them (docs/v1/KEYS.md, section 5).

    line = Line(account_key)                         # One for each connection, with its name.
    line.send("text", names, content, hand_over)     # hand_over(packet) gives it to the connection.
    line.open(packet, "text")                        # The content; raises Dropped or OtherKey.
"""
import logging
import struct
import threading

from Crypto.Random import get_random_bytes

from account.keys import NONCE_BYTES, TAG_BYTES, b64u, key_id, seal, unb64u, unseal
from files.crypto import derive_key

VERSION = 2
KINDS = {"text": 1, "image": 2, "files": 3, "signal": 16}
SIGNAL = "signal"  # A message about files.
NAME_BYTES = 16
MOST_RECEIVERS = 256
MOST_NUMBER = 2 ** 53 - 1
MOST_SENDERS = 4096  # Then the device has to connect anew: the table is never shortened.
SESSION_HEADER = "x-clipcascade-session"
_NUMBER_AT = 26
_LIST_AT = 36  # After version, kind, key, sender, number and count.
_AAD = b"clipcascade sealed v2"
LONGEST_FRONT = _LIST_AT + NAME_BYTES * MOST_RECEIVERS


class Dropped(ValueError):
    """Not for this device, not now, or not from one of ours. `why` is the word of the test vectors."""

    def __init__(self, why):
        super().__init__(f"A packet was dropped ({why})")
        self.why = why


class OtherKey(Dropped):
    """The sender uses another key of this account. The person has to know that."""

    def __init__(self):
        super().__init__("otherKey")


def read_name(text):
    """What another device calls itself, or None for a device without a name."""
    try:
        return unb64u(text, NAME_BYTES)
    except ValueError:
        return None


class Line:
    """The name of this device on one connection, its counter and the numbers it has seen. They begin and end together."""

    def __init__(self, account_key):
        self.name = get_random_bytes(NAME_BYTES)
        self._key = derive_key(account_key, b"", b"clipcascade v2 sealed")
        self._key_id = unb64u(key_id(account_key), 8)
        self._sending = threading.Lock()  # Taking a number and handing over are one step, so that numbers leave in order.
        self._number = 0
        self._receiving = threading.Lock()  # Guards the two below.
        self._last = {}  # By sender: the highest number that was opened.
        self._dropped = {}  # How often, by the word for it.

    @property
    def session(self):
        """The name as it is written in headers and messages."""
        return b64u(self.name)

    def others(self, names):
        """Those that can receive something from here, each once: with a name, other than the own one, at most 256."""
        found = dict.fromkeys(name for name in names if name is not None and name != self.name)
        return list(found)[:MOST_RECEIVERS]

    # Sending ------------------------------------------------------------------------

    def seal(self, kind, receivers, plain):
        """The next packet. Only for a caller that hands over its packets in this order by itself."""
        self._number += 1
        front = b"".join((bytes([VERSION, KINDS[kind]]), self._key_id, self.name,
                          struct.pack(">QH", self._number, len(receivers)), *receivers))
        return front + seal(self._key, get_random_bytes(NONCE_BYTES), _AAD + front, plain)

    def send(self, kind, receivers, plain, hand_over, may_go=lambda: True):
        """Returns whether it was handed over. `may_go` is asked right before a number is taken."""
        with self._sending:
            if not may_go():
                return False
            hand_over(self.seal(kind, receivers, plain))
            return True

    # Receiving ----------------------------------------------------------------------

    def look(self, packet, kind, complete=True):
        """Everything that can be said before opening. Returns (sender, number, length of the front).

        With `complete` False it is only the first piece, at least LONGEST_FRONT and a little more, or all there is.
        """
        if len(packet) < _LIST_AT or packet[0] != VERSION:
            raise Dropped("form")
        number, count = struct.unpack_from(">QH", packet, _NUMBER_AT)
        front = _LIST_AT + NAME_BYTES * count
        if (not 1 <= count <= MOST_RECEIVERS or not 1 <= number <= MOST_NUMBER
                or len(packet) < front + (NONCE_BYTES + TAG_BYTES if complete else 0)):
            raise Dropped("form")
        if packet[1] != KINDS[kind]:
            raise Dropped("kind")
        if packet[2:10] != self._key_id:
            raise OtherKey()
        sender = bytes(packet[10:_NUMBER_AT])
        if sender == self.name:
            raise Dropped("own")
        if not any(packet[at:at + NAME_BYTES] == self.name for at in range(_LIST_AT, front, NAME_BYTES)):
            raise Dropped("notForUs")
        with self._receiving:
            if number <= self._last.get(sender, 0):
                raise Dropped("old")
        return sender, number, front

    def open(self, packet, kind):
        """The content, each packet once. Raises Dropped."""
        sender, number, front = self.look(packet, kind)
        view = memoryview(packet)
        try:
            content = unseal(self._key, _AAD + bytes(view[:front]), view[front:])
        except ValueError:
            raise Dropped("changed") from None
        with self._receiving:
            if number <= self._last.get(sender, 0):  # Two of them were being opened at once.
                raise Dropped("old")
            self._last[sender] = number
        return content

    @property
    def is_full(self):
        """Whether this connection has to be replaced by a new one, which begins with an empty table."""
        with self._receiving:
            return len(self._last) >= MOST_SENDERS

    def count_dropped(self, error):
        """Into the log, without the content. A server that sends rubbish cannot fill the disk with it."""
        with self._receiving:
            count = self._dropped[error.why] = self._dropped.get(error.why, 0) + 1
        if count & (count - 1) == 0:  # The 1st, 2nd, 4th, 8th …
            logging.warning("Dropped a sealed packet (%s, %d on this connection)", error.why, count)


def new_line(config):
    """For a connection of the present login; None when its account has no key of its own."""
    text = config.data.get("accountKey")
    return Line(unb64u(text, 32)) if text else None
