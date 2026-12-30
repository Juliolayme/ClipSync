"""Sealed records over a direct connection or through the server. Both ways look the same to a transfer."""
import queue
import socket
import struct
import threading
import time
import uuid

from files import crypto
from files.errors import TransferError

BLOCK_BYTES = 256 * 1024
IDLE_SEC = 30
_TICK_SEC = 0.5  # No thread waits longer than this without looking whether the transfer has ended.
_MIN_SEALED, _MAX_SEALED = 1 + crypto.TAG_BYTES, 1 + BLOCK_BYTES + crypto.TAG_BYTES
# Twice what a sender may have on its way. More means it does not wait for this device.
_MAX_QUEUED = 8 * 1024 * 1024


class _Carrier:
    way = None

    def __init__(self, secret, transfer_id, role):
        out, back = ("data", "back") if role == crypto.SENDER else ("back", "data")
        self._sealer = crypto.RecordCipher(crypto.record_key(secret, transfer_id, self.way, out))
        self._opener = crypto.RecordCipher(crypto.record_key(secret, transfer_id, self.way, back))
        self._ended = threading.Event()
        self._moved_at = time.monotonic()
        self.idle_sec = IDLE_SEC  # How long nothing may move.

    def _moved(self):
        self._moved_at = time.monotonic()

    def check(self):
        """Raises when there is no point in waiting any longer."""
        if self._ended.is_set():
            raise ConnectionError("The transfer has ended")
        if time.monotonic() - self._moved_at > self.idle_sec:
            raise TransferError("stalled")

    def send(self, kind, content=b""):
        self._send(self._sealer.seal(bytes([kind]) + content))

    def receive(self):
        """The next record as (kind, content)."""
        sealed = self._receive()
        if not _MIN_SEALED <= len(sealed) <= _MAX_SEALED:
            raise TransferError("damaged")
        try:
            plain = self._opener.open(sealed)
        except ValueError as error:
            raise TransferError("damaged") from error
        return plain[0], plain[1:]

    @property
    def ended(self):
        return self._ended.is_set()

    def abort(self):
        """Make other threads stop waiting. Safe from any thread."""
        self._ended.set()

    def close(self):
        self.abort()


class TcpCarrier(_Carrier):
    way = "tcp"

    def __init__(self, connection, secret, transfer_id, role):
        super().__init__(secret, transfer_id, role)
        self._connection = connection
        connection.settimeout(_TICK_SEC)

    def _send(self, sealed):
        data = memoryview(struct.pack(">I", len(sealed)) + sealed)
        while data:
            self.check()
            try:
                data = data[self._connection.send(data):]
                self._moved()
            except TimeoutError:
                pass

    def _read(self, size):
        data = bytearray(size)
        view = memoryview(data)
        while view:
            self.check()
            try:
                count = self._connection.recv_into(view)
            except TimeoutError:
                continue
            if not count:
                raise ConnectionError("The other device closed the connection")
            view = view[count:]
            self._moved()
        return data

    def _receive(self):
        size, = struct.unpack(">I", self._read(4))
        if not _MIN_SEALED <= size <= _MAX_SEALED:
            raise TransferError("damaged")
        return self._read(size)

    def abort(self):
        super().abort()
        try:
            self._connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass  # Already gone.

    def close(self):
        self.abort()
        self._connection.close()


class RelayCarrier(_Carrier):
    way = "relay"

    def __init__(self, signals, device_id, secret, transfer_id, role):
        super().__init__(secret, transfer_id, role)
        self._signals = signals
        self._header = uuid.UUID(device_id).bytes + uuid.UUID(transfer_id).bytes
        self._arrived = queue.SimpleQueue()
        self._queued = 0
        self._lock = threading.Lock()

    def _send(self, sealed):
        self.check()
        self._signals.send_frame(self._header + sealed)
        self._moved()

    def feed(self, sealed):
        """A record from the server. Never waits, because everything else on that connection would wait too."""
        with self._lock:
            self._queued += len(sealed)
            if self._queued > _MAX_QUEUED:
                self.abort()
        if not self._ended.is_set():
            self._arrived.put(sealed)

    def abort(self):
        super().abort()
        self._arrived.put(ConnectionError("The transfer has ended"))  # Wakes receive().

    def hang_up(self, error):
        """Nothing more comes. receive() raises `error`, but only after the records that did arrive."""
        self._arrived.put(error)

    def _receive(self):
        while True:
            self.check()
            try:
                sealed = self._arrived.get(timeout=_TICK_SEC)
            except queue.Empty:
                continue
            if isinstance(sealed, Exception):
                raise sealed
            with self._lock:
                self._queued -= len(sealed)
            self._moved()
            return sealed
