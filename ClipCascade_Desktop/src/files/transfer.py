"""One transfer, from the offer to the end: the sending and the receiving side of docs/v1/FILE_SHARE.md.

A transfer works on a thread of its own. Any thread may end it; the first
reason counts. `hub` is the FileService it belongs to.
"""
import base64
import collections
import json
import logging
import os
import threading
import time

from files import crypto
from files.carrier import BLOCK_BYTES, RelayCarrier, TcpCarrier
from files.errors import CANCEL_REASONS, CANCELLED_THERE, DECLINED, TransferError
from files.network import CONNECT_TIMEOUT_SEC, Rendezvous, own_addresses
from files.saving import PartFile, prepare_folder

FILE_START, DATA, FILE_END, ALL_SENT, PROGRESS, ALL_SAVED = range(1, 7)
ANSWER_TIMEOUT_SEC = 20
WAIT_FOR_SENDER_SEC = 30
WINDOW_BYTES = 4 * 1024 * 1024  # Sent, but not yet reported as written.
PROGRESS_BYTES = 1024 * 1024
PROGRESS_SEC = 0.5
LOST_GRACE_SEC = 1.5  # A lost connection can come just before the message that says why.
GONE_GRACE_SEC = 0.5  # A server that stops can take the other device off its list just before it cuts this one off.
RATE_WINDOW_SEC = 5
COMPUTERS = ("windows", "mac", "linux")

WAITING, ASKING, CONNECTING, MOVING, ENDED = "waiting", "asking", "connecting", "moving", "ended"
DONE = "done"


def parse_endpoint(body):
    """The addresses and port in an offer or accept. Without a usable one, the other ways remain."""
    addresses, port = body.get("addresses"), body.get("port")
    if not isinstance(addresses, list) or type(port) is not int:
        return [], 0
    return [address for address in addresses if isinstance(address, str)], port


class _Ended(Exception):
    """Leaves the work after another thread has ended the transfer."""


class Transfer:
    direction = None

    def __init__(self, hub, device, transfer_id, secret, files):
        self.hub, self.device, self.id = hub, device, transfer_id
        self.files = files  # (name, size) in the offered order.
        self.total = sum(size for _, size in files)
        self.done = 0  # Bytes the receiving side has written.
        self.finished_files = 0
        self.current_file = None
        self.phase = WAITING
        self.reason = None  # Why it ended: DONE or a key under "files_end." in i18n.py.
        self.way = None
        self.folder = None
        self._secret = secret
        self._condition = threading.Condition()
        self._known_there = False  # Whether the other device has heard of this transfer.
        self._tell = False
        self._lost = None  # Why the relay ended: "connection" once this device's own is lost.
        self._rendezvous = None
        self._carrier = None
        self._rate_samples = collections.deque()
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self.run, name=f"Files-{self.direction}", daemon=True)
        self.thread.start()

    # Ending -----------------------------------------------------------------

    def end(self, reason, tell=True):
        """End it from any thread. `tell` says whether the other device still has to hear of it."""
        with self._condition:
            if self.reason is not None:
                return
            self.reason, self._tell = reason, tell and reason != DONE
            carrier, rendezvous = self._carrier, self._rendezvous
            self._condition.notify_all()
        if carrier is not None and reason != DONE:
            carrier.abort()
        if rendezvous is not None:
            rendezvous.close()
        self.hub.changed()

    def _fail(self, error):
        """End it for an error on one of its own threads."""
        if isinstance(error, TransferError):
            reason = error.reason
            if reason == "gone" and self._lost is not None:
                with self._condition:
                    self._condition.wait_for(lambda: self.reason or self._lost != "gone", GONE_GRACE_SEC)
                reason = self._lost
            self.end(reason)
        elif isinstance(error, OSError):
            with self._condition:
                self._condition.wait_for(lambda: self.reason, LOST_GRACE_SEC)
            self.end("connection")
        elif not isinstance(error, _Ended):
            logging.error("A file transfer failed unexpectedly", exc_info=error)
            self.end("connection")

    def run(self):
        """The whole life of the transfer. Returns when it is over and cleaned up."""
        try:
            self._check_ended()
            self._work()
            self.end(DONE)
        except Exception as error:
            self._fail(error)
        finally:
            self._clean_up()
            if self._rendezvous is not None:
                self._rendezvous.close()
            if self._carrier is not None:
                self._carrier.close()
            logging.info(
                "File transfer %s: %s, %d of %d files, %d of %d bytes, %s", self.direction, self.reason,
                self.finished_files, len(self.files), self.done, self.total, self.way or "no connection")
            if self._tell and self._known_there:
                # Whoever loses the relay notices by itself. A direct transfer outlives a new connection to the server.
                device_id = self.device["id"] if self.needs_server else self.hub.current_id(self.device)
                self._send_quietly({
                    "op": "cancel", "transfer": self.id, "reason": CANCEL_REASONS.get(self.reason, "error")}, device_id)
            self.phase = ENDED
            self.hub.transfer_ended(self)

    def _work(self):
        raise NotImplementedError

    def _clean_up(self):
        """Close what is left of the current file."""

    def _check_ended(self):
        if self.reason is not None:
            raise _Ended

    def _wait_for(self, condition, timeout):
        """Whether the condition came true in time. Leaves the work when the transfer has ended."""
        with self._condition:
            self._condition.wait_for(lambda: self.reason or condition(), timeout)
            self._check_ended()
            return condition()

    # Talking to the other device --------------------------------------------

    def _send_message(self, body, device_id=None):
        self.hub.send_body(device_id or self.device["id"], body)

    def _send_quietly(self, body, device_id=None):
        try:
            self._send_message(body, device_id)
        except OSError:
            pass  # It notices by itself.

    def on_message(self, body):
        """Something the other device said about this transfer. Runs on the signaling thread."""
        if body["op"] == "cancel":
            self.end(CANCELLED_THERE.get(body.get("reason"), "failed_there"), tell=False)

    def on_frame(self, sealed):
        carrier = self._carrier
        if isinstance(carrier, RelayCarrier):
            carrier.feed(sealed)

    def lose(self, reason):
        """The other device cannot be reached through the server any more."""
        carrier = self._carrier
        if self.phase == MOVING and isinstance(carrier, RelayCarrier):
            with self._condition:
                if self._lost != "connection":
                    self._lost = reason
                self._condition.notify_all()
            # The last record may have arrived just before.
            carrier.hang_up(TransferError(reason))
        else:
            self.end(reason, tell=False)

    @property
    def needs_server(self):
        """Whether losing the server, or the other device losing it, ends this transfer."""
        return self.phase in (ASKING, CONNECTING) or self.phase == MOVING and self.way == RelayCarrier.way

    def _start_rendezvous(self, role):
        # A phone always listens. A computer does so only for another computer,
        # so Windows shows its firewall question only when it matters.
        rendezvous = Rendezvous(self._secret, self.id, role, listen=self.device["kind"] in COMPUTERS)
        with self._condition:
            self._rendezvous = rendezvous
        return rendezvous

    def _take_carrier(self, carrier):
        with self._condition:
            self._carrier = carrier
        self._check_ended()
        self.way = carrier.way
        self._set_phase(MOVING)

    def _set_phase(self, phase):
        self.phase = phase
        self.hub.changed()

    # What the windows show --------------------------------------------------

    def _advance(self, done):
        self.done = done
        now = time.monotonic()
        with self._condition:
            samples = self._rate_samples
            if not samples or now - samples[-1][0] >= 0.25:
                samples.append((now, done))
            while len(samples) > 2 and now - samples[0][0] > RATE_WINDOW_SEC:
                samples.popleft()
        self.hub.changed(progress=True)

    def _rate(self):
        """Bytes per second over the last few seconds; None while that cannot be said."""
        with self._condition:
            samples = self._rate_samples
            elapsed = time.monotonic() - samples[0][0] if samples else 0
            return (self.done - samples[0][1]) / elapsed if elapsed >= 1 else None

    def snapshot(self):
        moving = self.phase == MOVING and self.reason is None
        rate = self._rate() if moving else None
        return {
            "id": self.id, "direction": self.direction, "device": self.device["name"],
            "name": self.files[0][0], "count": len(self.files), "total": self.total, "done": self.done,
            "finished": self.finished_files, "phase": self.phase, "reason": self.reason, "way": self.way,
            "rate": rate, "left": (self.total - self.done) / rate if rate else None,
            "file": self.files[self.current_file][0] if self.current_file is not None else self.files[0][0],
            "folder": self.folder, "limit": self.hub.signals.relay_limit,
        }


class Outgoing(Transfer):
    direction = "send"

    def __init__(self, hub, device, transfer_id, files, paths, known_by_name):
        super().__init__(hub, device, transfer_id, os.urandom(32), files)
        self._paths = paths
        self._known_by_name = known_by_name  # No other device looked like this one when it was chosen.
        self._answer = None  # The other device's "accept".
        self._unheard = None  # Why nobody will answer this offer: "gone", or "connection" for this device's own.
        self._sent = 0
        self._all_sent = self._all_saved = False
        self._reader = None
        self._stream = None

    def on_message(self, body):
        if body["op"] == "decline":
            self.end(DECLINED.get(body.get("reason"), "declined_invalid"), tell=False)
        elif body["op"] == "accept" and self._answer is None:
            with self._condition:
                self._answer = body
                self._condition.notify_all()
        else:
            super().on_message(body)

    def lose(self, reason):
        """Before the answer nothing has begun, so another offer can follow once the device is back.

        A device that quits ends its transfers first and leaves the list a moment later. The next
        one in the queue is offered just in between.
        """
        if self.phase == ASKING and self._answer is None and self._known_by_name:
            with self._condition:
                self._unheard = reason
                self._condition.notify_all()
        else:
            super().lose(reason)

    def _work(self):
        rendezvous, gone_id = None, None
        while rendezvous is None:
            self.device = self.hub.wait_for_device(self.device, self._known_by_name, self._wait_for, gone_id)
            rendezvous = self._offer()
            gone_id = self.device["id"] if self._unheard == "gone" else None
        self._set_phase(CONNECTING)
        self._take_carrier(self._connect(rendezvous))
        rendezvous.close()
        self._reader = threading.Thread(target=self._read_answers, name="Files-progress", daemon=True)
        self._reader.start()
        for index, (path, (_, size)) in enumerate(zip(self._paths, self.files)):
            self.current_file = index
            self._send_file(index, path, size)
        self.current_file = None
        self._all_sent = True
        self._carrier.send(ALL_SENT)
        self._wait_while_moving(lambda: self._all_saved)

    def _offer(self):
        """Ask the device. Returns None when it, or the server, went away before it could answer."""
        self._unheard = None
        self._set_phase(ASKING)
        rendezvous = self._start_rendezvous(crypto.SENDER)
        self._known_there = True
        try:
            self._send_message({
                "op": "offer", "transfer": self.id, "secret": base64.b64encode(self._secret).decode("ascii"),
                "files": [{"name": name, "size": size} for name, size in self.files],
                "addresses": own_addresses(), "port": rendezvous.port,
            })
        except OSError:
            if not self._wait_for(lambda: self._unheard, LOST_GRACE_SEC):
                raise
        if not self._wait_for(lambda: self._answer is not None or self._unheard, ANSWER_TIMEOUT_SEC):
            raise TransferError("no_answer")
        if self._answer is not None:
            return rendezvous
        # The device may have seen this offer, and takes none twice.
        rendezvous.close()
        self._known_there = False
        self.id, self._secret = self.hub.new_id(), os.urandom(32)
        self._set_phase(WAITING)
        return None

    def _connect(self, rendezvous):
        addresses, port = parse_endpoint(self._answer)
        connection = None
        if port or rendezvous.port:
            rendezvous.dial(addresses, port)
            connection = rendezvous.first(CONNECT_TIMEOUT_SEC)
        if connection is not None:
            return TcpCarrier(connection, self._secret, self.id, crypto.SENDER)
        self._check_ended()
        limit = self.hub.signals.relay_limit
        if not (limit == -1 or 0 < limit >= self.total):
            raise TransferError("unreachable")
        carrier = RelayCarrier(self.hub.signals, self.device["id"], self._secret, self.id, crypto.SENDER)
        self._send_message({"op": "relay", "transfer": self.id})
        return carrier

    def _wait_while_moving(self, condition):
        while not self._wait_for(condition, 0.5):
            self._carrier.check()

    def _send_file(self, index, path, size):
        digest = crypto.file_hash()
        try:
            self._stream = open(path, "rb", buffering=0)
        except OSError as error:
            raise TransferError("unreadable") from error
        self._carrier.send(FILE_START, crypto.compact_json({"index": index}).encode())
        left = size
        while left:
            block = self._read(min(BLOCK_BYTES, left))
            if not block:
                raise TransferError("changed")
            self._wait_while_moving(lambda: self._sent + len(block) - self.done <= WINDOW_BYTES)
            self._sent += len(block)
            self._carrier.send(DATA, block)
            digest.update(block)
            left -= len(block)
        if self._read(1):
            raise TransferError("changed")
        self._stream.close()
        self._carrier.send(FILE_END, digest.digest())
        self.finished_files += 1

    def _read(self, size):
        try:
            return self._stream.read(size)
        except OSError as error:
            raise TransferError("unreadable") from error

    def _read_answers(self):
        try:
            while True:
                kind, content = self._carrier.receive()
                if kind == PROGRESS and len(content) == 8:
                    done = int.from_bytes(content, "big")
                    if not self.done <= done <= self._sent:
                        raise TransferError("damaged")
                    with self._condition:
                        self.done = done
                        self._condition.notify_all()
                    self._advance(done)
                elif kind == ALL_SAVED and not content and self._all_sent:
                    with self._condition:
                        self.done, self._all_saved = self.total, True
                        self._condition.notify_all()
                    return
                else:
                    raise TransferError("damaged")
        except Exception as error:
            self._fail(error)

    def _clean_up(self):
        if self._stream is not None:
            self._stream.close()
        if self._reader is not None:
            if self.reason != DONE:
                self._carrier.abort()
            self._reader.join(2)


class Incoming(Transfer):
    direction = "receive"

    def __init__(self, hub, device, transfer_id, secret, files, endpoint, folder):
        super().__init__(hub, device, transfer_id, secret, files)
        self._endpoint = endpoint  # The sender's addresses and port.
        self.folder = folder
        self._known_there = True
        self._part = None
        self._reported = 0
        self._reported_at = 0

    def on_message(self, body):
        if body["op"] == "relay":
            carrier = RelayCarrier(self.hub.signals, self.device["id"], self._secret, self.id, crypto.RECEIVER)
            with self._condition:
                # Records can follow at once, so they need a place before this returns.
                if self._carrier is None:
                    self._carrier = carrier
        elif body["op"] == "cancel" and body.get("reason") == "error" and not self._has_met():
            self.end("unreachable", tell=False)  # The usual reason to give up this early.
        else:
            super().on_message(body)

    def _has_met(self):
        return self._carrier is not None or self._rendezvous is not None and self._rendezvous.met

    def _work(self):
        self._set_phase(CONNECTING)
        try:
            prepare_folder(self.folder, self.total)
        except TransferError as error:
            if error.reason == "space_here":
                self._send_quietly({"op": "decline", "transfer": self.id, "reason": "space"})
                self.end(error.reason, tell=False)
            raise
        rendezvous = self._start_rendezvous(crypto.RECEIVER)
        self._send_message({
            "op": "accept", "transfer": self.id, "addresses": own_addresses(), "port": rendezvous.port})
        rendezvous.dial(*self._endpoint)
        self._take_carrier(self._connect(rendezvous))
        rendezvous.close()
        self._receive_files()

    def _connect(self, rendezvous):
        """The way the sender chose: it shows by a first record, or by saying "relay"."""
        candidates, deadline = [], time.monotonic() + WAIT_FOR_SENDER_SEC
        try:
            while time.monotonic() < deadline:
                connection = rendezvous.first_with_data(candidates, 0.1)
                if connection is not None:
                    return TcpCarrier(connection, self._secret, self.id, crypto.RECEIVER)
                self._check_ended()
                if self._carrier is not None:
                    return self._carrier
            raise TransferError("stalled")
        finally:
            for connection in candidates:
                connection.close()

    def _receive_files(self):
        while True:
            kind, content = self._carrier.receive()
            self._check_ended()
            if kind == FILE_START and self._part is None and self.finished_files < len(self.files):
                self._check_index(content)
                self.current_file = self.finished_files
                self._part = PartFile(self.folder, *self.files[self.current_file])
            elif kind == DATA and self._part is not None and content:
                self._part.write(content)
                self._advance(self.done + len(content))
                self._report()
            elif kind == FILE_END and self._part is not None:
                self._part.finish(content)
                self._part = None
                self.finished_files += 1
                self._report(at_once=True)
            elif kind == ALL_SENT and self._part is None and self.finished_files == len(self.files):
                break
            else:
                raise TransferError("damaged")
        self.current_file = None
        # Free before the sender knows, because its next offer can come at once.
        self.end(DONE)
        self.hub.release(self)
        try:
            self._carrier.send(ALL_SAVED)
        except OSError:
            logging.warning("The files are saved, but the sender could not be told")

    def _check_index(self, content):
        try:
            index = json.loads(bytes(content))["index"]
        except (ValueError, KeyError, TypeError, RecursionError):
            index = None
        if index != self.finished_files:
            raise TransferError("damaged")

    def _report(self, at_once=False):
        now = time.monotonic()
        if (at_once or self.done - self._reported >= PROGRESS_BYTES or now - self._reported_at >= PROGRESS_SEC):
            self._reported, self._reported_at = self.done, now
            self._carrier.send(PROGRESS, self.done.to_bytes(8, "big"))

    def _clean_up(self):
        if self._part is not None:
            self._part.discard()
