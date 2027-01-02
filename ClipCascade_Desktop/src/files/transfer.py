"""One transfer, from the offer to the end: the sending and the receiving side of docs/v1/FILE_SHARE.md.

A transfer works on a thread of its own. Any thread may end it; the first
reason counts. `hub` is the FileService it belongs to.

Between two devices that both can, a transfer outlives its connection: it
pauses, the sender asks to go on, and both continue over a new connection
with what the receiver has already written.
"""
import base64
import collections
import hmac
import itertools
import json
import logging
import os
import threading
import time
import uuid

from files import crypto, folders
from files.carrier import BLOCK_BYTES, RelayCarrier, TcpCarrier
from files.errors import CANCEL_REASONS, CANCELLED_THERE, DECLINED, LINE_LOST, TransferError
from files.network import CONNECT_TIMEOUT_SEC, Rendezvous, own_addresses
from files.saving import PartFile, prepare_folder
from files.signaling import FOLDERS, RESUME

FILE_START, DATA, FILE_END, ALL_SENT, PROGRESS, ALL_SAVED, FILE_LIST = range(1, 8)
ANSWER_TIMEOUT_SEC = 20
WAIT_FOR_SENDER_SEC = 30
WINDOW_BYTES = 4 * 1024 * 1024  # Sent, but not yet reported as written.
WINDOW_FILES = 2000  # The same in files. The server takes 256 bytes for each record that waits, however small.
PROGRESS_BYTES = 1024 * 1024
PROGRESS_SEC = 0.5
LOST_GRACE_SEC = 1.5  # A lost connection can come just before the message that says why.
GONE_GRACE_SEC = 0.5  # A server that stops can take the other device off its list just before it cuts this one off.
RATE_WINDOW_SEC = 5
COMPUTERS = ("windows", "mac", "linux")

PAUSE_SEC = 600  # How long both sides keep a transfer without a connection.
PAUSE_GRACE_SEC = 0.3  # A cancel can come just after the line has gone.
ASK_AGAIN_SEC = (3, 3, 3, 6, 12)  # Longer after some tries, for a line on which an answer takes a while.
READ_AGAIN_BYTES = 4 * 1024 * 1024  # So much of a file is read again at once, so no hash is kept for it.
NEW_ID_SILENCE_SEC = 3  # Instead of 30, once one of the two is there under another id: the old line is most likely dead.
READ_AGAIN_SEC = 3  # Reading for longer lets the other device wait too long for the connection.
RELAY_BYTES_PER_FILE = 128  # Around each file of a folder, for the server's limit.

WAITING, COUNTING, ASKING, CONNECTING, MOVING, PAUSED, ENDED = (
    "waiting", "counting", "asking", "connecting", "moving", "paused", "ended")
DONE = "done"


def parse_endpoint(body):
    """The addresses and port in an offer or accept. Without a usable one, the other ways remain."""
    addresses, port = body.get("addresses"), body.get("port")
    if not isinstance(addresses, list) or type(port) is not int:
        return [], 0
    return [address for address in addresses if isinstance(address, str)], port


def _is_proof(text, expected):
    """In constant time, whatever the other device sent."""
    return isinstance(text, str) and hmac.compare_digest(text.encode(errors="replace"), base64.b64encode(expected))


class _Ended(Exception):
    """Leaves the work after another thread has ended the transfer."""


class Transfer:
    direction = None
    folder = None  # Where received files are.

    def __init__(self, hub, device, transfer_id, secret, files, *, count=None, total=None, name=None, folder_count=0):
        self.hub, self.device, self.id = hub, device, transfer_id
        self.files = files  # (name, size) in the offered order. None while the list of a folder is not known.
        self.folder_count = folder_count  # Folders that were chosen; 0 for files alone.
        self.count = len(files) if files is not None else count
        self.total = sum(size for _, size in files) if files is not None else total
        self.name = files[0][0] if name is None else name
        self.done = 0  # Bytes the receiving side has written.
        self.finished_files = 0
        self.current_file = None
        self.skipped = 0
        self.phase = WAITING
        self.reason = None  # Why it ended: DONE or a key under "files_end." in i18n.py.
        self.ended_at = None
        self.way = None
        self.use = transfer_id  # What the current connection goes by: the transfer's id, later one for each try.
        self.resumes = False  # Whether both devices can go on after the line broke.
        self._secret = secret
        self._condition = threading.Condition()
        self._known_there = False  # Whether the other device has heard of this transfer.
        self._agreed = False  # Whether the receiver has accepted.
        self._tell = False
        self._lost = None  # Why the relay ended: "connection" once this device's own is lost.
        self._met = False  # Whether there has been a connection with the other device.
        self._meetings = []  # Where connections can come in, usually one.
        self._carrier = None
        self._rate_samples = collections.deque()
        self._paused_until = 0
        self._paused_with = None  # What had arrived when the time to wait began.
        self._news = 0  # Counts what can end the waiting.
        self._wrong_file = None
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
            self.reason, self._tell, self.ended_at = reason, tell and reason != DONE, time.monotonic()
            carrier, meetings = self._carrier, list(self._meetings)
            self._condition.notify_all()
        if carrier is not None and reason != DONE:
            carrier.abort()
        for meeting in meetings:
            meeting.close()
        self.hub.changed()

    def cancel(self):
        """By the person here."""
        self.end("cancelled_here")

    def forget(self):
        """It has ended and is no longer in the list."""

    def _fail(self, error):
        """End it for an error on one of its own threads."""
        if isinstance(error, TransferError):
            reason, self._wrong_file = error.reason, error.file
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
            for meeting in self._meetings:
                meeting.close()
            if self._carrier is not None:
                self._carrier.close()
            logging.info(
                "File transfer %s: %s, %d of %d files, %d of %d bytes, %s", self.direction, self.reason,
                self.finished_files, self.count, self.done, self.total, self.way or "no connection")
            if self._tell and self._known_there:
                body = {"op": "cancel", "transfer": self.id, "reason": CANCEL_REASONS.get(self.reason, "error")}
                if self.resumes and self._agreed:
                    # It would wait for this one, so it hears of it whenever it is there again.
                    self.hub.tell(self.device, body, PAUSE_SEC)
                else:
                    # Whoever loses the relay notices by itself. A direct transfer outlives a new connection to the server.
                    self._send_quietly(
                        body, self.device["id"] if self.needs_server else self.hub.current_id(self.device))
            self._let_go()
            self.phase = ENDED
            self.hub.transfer_ended(self)

    def _work(self):
        raise NotImplementedError

    def _clean_up(self):
        """Close what is left of the current file."""

    def _let_go(self):
        """The end stays in the list for long, and a folder can have 20,000 files."""
        self._wrong_file = self._file_shown()
        self.files = None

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

    def on_message(self, body, device_id):
        """Something the other device said about this transfer. Runs on the signaling thread."""
        if body["op"] == "cancel":
            self.end(CANCELLED_THERE.get(body.get("reason"), "failed_there"), tell=False)

    def on_frame(self, sealed):
        carrier = self._carrier
        if isinstance(carrier, RelayCarrier):
            carrier.feed(sealed)

    def on_relay_refused(self, reason):
        """The server passes nothing more on for this connection."""
        self.end(reason)

    def lose(self, reason):
        """The other device cannot be reached through the server any more."""
        carrier = self._carrier
        if isinstance(carrier, RelayCarrier) and (self.phase == MOVING or self.resumes):
            with self._condition:
                if self._lost != "connection":
                    self._lost = reason
                self._condition.notify_all()
            # The last record may have arrived just before.
            carrier.hang_up(TransferError(reason))
        elif not (self.resumes and self._has_begun()):
            self.end(reason, tell=self.resumes and self._agreed)

    @property
    def needs_server(self):
        """Whether losing the server, or the other device losing it, matters to this transfer now."""
        return (self.phase in (ASKING, CONNECTING)
                or self.phase in (MOVING, PAUSED) and isinstance(self._carrier, RelayCarrier))

    @property
    def needs_name(self):
        """Whether the other device could not find this one again under another name."""
        return self.needs_server or self.resumes and self.phase in (MOVING, PAUSED)

    def _has_met(self):
        return self._met or self._carrier is not None or any(meeting.met for meeting in self._meetings)

    def _has_begun(self):
        """Whether the other device may be in the middle of it, so that it is worth going on."""
        return self._has_met()

    def _meet(self, use, role, device):
        # A phone always listens. A computer does so only for another computer,
        # so Windows shows its firewall question only when it matters.
        meeting = Rendezvous(self._secret, use, role, listen=device["kind"] in COMPUTERS)
        with self._condition:
            self._meetings = [found for found in self._meetings if not found.closed] + [meeting]
            ended = self.reason is not None
        if ended:  # end() may have looked just before.
            meeting.close()
        return meeting

    def _take_carrier(self, carrier):
        with self._condition:
            self._carrier, self._met = carrier, True
            self._rate_samples.clear()
        self._check_ended()
        self.way = carrier.way
        self._set_phase(MOVING)

    def _set_phase(self, phase):
        self.phase = phase
        self.hub.changed()

    # While the line is broken -----------------------------------------------

    def _goes_on_after(self, error):
        """Whether this error only means a broken line, and the two can go on over another one."""
        return (self.resumes and self.reason is None and self._has_begun()
                and (isinstance(error, OSError) or isinstance(error, TransferError) and error.reason in LINE_LOST))

    def _pause(self):
        with self._condition:
            carrier, self._carrier = self._carrier, None
            self._met, self._lost, self.use = True, None, None
        if carrier is not None:
            carrier.close()
        arrived = self._arrived()
        if arrived != self._paused_with:  # A line that breaks again and again without moving anything is not enough.
            self._paused_with, self._paused_until = arrived, time.monotonic() + PAUSE_SEC
        self._wait_for(self._can_go_on, PAUSE_GRACE_SEC)
        logging.info("File transfer %s: the line broke after %d of %d bytes", self.direction, self.done, self.total)
        self._set_phase(PAUSED)

    def _arrived(self):
        return self.done, self.finished_files, self.files is not None

    def _can_go_on(self):
        return False

    def _left_to_wait(self):
        left = self._paused_until - time.monotonic()
        if left <= 0:
            raise TransferError("waited")
        return left

    def devices_changed(self):
        with self._condition:
            self._news += 1
            self._condition.notify_all()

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

    def _file_shown(self):
        if self._wrong_file is not None:
            return self._wrong_file
        current, files = self.current_file, self.files
        return files[current][0] if current is not None and files is not None else self.name

    def snapshot(self):
        running = self.reason is None
        rate = self._rate() if running and self.phase == MOVING else None
        return {
            "id": self.id, "direction": self.direction, "device": self.device["name"],
            "name": self.name, "count": self.count, "total": self.total, "done": self.done,
            "folders": self.folder_count, "skipped": self.skipped,
            "finished": self.finished_files, "phase": self.phase, "reason": self.reason, "way": self.way,
            "rate": rate, "left": (self.total - self.done) / rate if rate else None,
            "waits": max(0, self._paused_until - time.monotonic()) if running and self.phase == PAUSED else None,
            "file": self._file_shown(), "folder": self.folder, "limit": self.hub.signals.relay_limit,
        }


class Outgoing(Transfer):
    direction = "send"

    def __init__(self, hub, device, transfer_id, files, paths, known_by_name, chosen=None):
        """Either `files` with their `paths`, or `chosen`: files and folders that are looked through when it begins."""
        options = {} if chosen is None else {
            "count": 0, "total": 0, "folder_count": sum(map(os.path.isdir, chosen)),
            "name": folders.top_name(next(filter(os.path.isdir, chosen)))}
        super().__init__(hub, device, transfer_id, os.urandom(32), files, **options)
        self._paths, self._chosen = paths, chosen
        self._known_by_name = known_by_name  # No other device looked like this one when it was chosen.
        self._list_bytes = 0
        self._answer = None  # The other device's "accept".
        self._unheard = None  # Why nobody will answer this offer: "gone", or "connection" for this device's own.
        self._sent = 0
        self._all_sent = self._all_saved = False
        self._reader = None
        self._stream = None
        self._file_ends = []  # For each file, how many bytes there are up to its end.
        self._ended_files = 0  # Sent to the end, while `finished_files` have been reported as written.
        self._heard_of_progress = False
        self._stamps = {}  # Index: size and time of change, once a file has been opened.
        self._hashes = collections.deque()  # (bytes before it, index, offset, hash so far), to begin again there.
        self._relay_used_up = False
        self._tries = {}  # What the receiver can answer now: {use: device}.
        self._resumed = None  # Its answer: (use, body).
        self._asked = set()  # Ids of the devices that were asked during this pause.
        self._strangers = set()  # Those that do not know this transfer.
        self._then = None, set()  # This device's id and every one that could be the receiver, when they began to agree on a line.
        self._meeting = None  # Where a connection for the present try can come in.

    def on_message(self, body, device_id):
        if body["op"] == "decline":
            self.end(DECLINED.get(body.get("reason"), "declined_invalid"), tell=False)
        elif body["op"] == "accept" and self._answer is None:
            with self._condition:
                self._answer, self._agreed = body, True
                self._condition.notify_all()
        elif body["op"] == "resumed":
            self._on_resumed(body)
        elif body["op"] == "cancel" and body.get("reason") == "error" and device_id in self._asked:
            with self._condition:
                self._strangers.add(device_id)
                self._condition.notify_all()
        else:
            super().on_message(body, device_id)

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

    def _take_carrier(self, carrier):
        super()._take_carrier(carrier)
        self.devices_changed()  # It may have happened before there was a carrier.

    def _ids_now(self):
        return {device["id"] for device in self.hub.devices_to_resume(self.device)}

    def _arrange(self):
        """Just before the other device hears how this one can be reached."""
        self._then = self.hub.signals.own_id, self._ids_now()

    def _is_outdated(self):
        """Whether one of the two is connected to the server under another id since then.

        What they agreed on does not hold any more: under the new id nobody hears "relay", and who has
        another id most likely has another network too.
        """
        own_id, ids = self._then
        present = self.hub.signals.own_id
        return present is not None and (present != own_id or bool(self._ids_now() - ids - {self.device["id"]}))

    def devices_changed(self):
        super().devices_changed()
        carrier, meeting = self._carrier, self._meeting
        if self.resumes and self._is_outdated():
            if carrier is not None:
                carrier.idle_sec = NEW_ID_SILENCE_SEC
            elif meeting is not None:
                meeting.close()

    def on_relay_refused(self, reason):
        if not self.resumes or self.use == self.id:
            super().on_relay_refused(reason)  # Not even a first connection: the user hears about the limit at once.
        else:
            self._relay_used_up = True
            carrier = self._carrier
            if carrier is not None:
                carrier.abort()

    def _work(self):
        if self._chosen is not None:
            self._look_through_folders()
        self._file_ends = list(itertools.accumulate(size for _, size in self.files))
        meeting, gone_id = None, None
        while meeting is None:
            self.device = self.hub.wait_for_device(self.device, self._known_by_name, self._wait_for, gone_id)
            meeting = self._offer()
            gone_id = self.device["id"] if self._unheard == "gone" else None
        self._set_phase(CONNECTING)
        carrier = self._connect(meeting, *parse_endpoint(self._answer), self.id)
        meeting.close()
        if carrier is None:
            raise TransferError("unreachable")
        point = (-1 if self.folder_count else 0), 0
        while True:
            self._take_carrier(carrier)
            try:
                self._send_from(*point)
                return
            except (OSError, TransferError) as error:
                if not self._goes_on_after(error):
                    raise
            finally:
                self._stop_sending()
            self._pause()
            carrier, point = self._resume()
            if carrier is None:
                self._finish()  # Everything was saved, only the word of it was lost.
                return

    def _look_through_folders(self):
        def counted(number):
            self._check_ended()
            self.count = number
            self.hub.changed(progress=True)

        self._set_phase(COUNTING)
        found = folders.collect(self._chosen, counted)
        self.files, self._paths = found.files, found.paths
        self.count, self.total, self.skipped = len(found.files), found.total, found.skipped
        self._list_bytes = found.list_bytes
        self.folder_count = max(1, len(found.names))  # It is a list also when only the files beside have remained.
        self.name = found.names[0] if found.names else found.files[0][0]

    def _offer(self):
        """Ask the device. Returns None when it, or the server, went away before it could answer."""
        self._unheard = None
        features = self.device["features"]
        if self.folder_count and FOLDERS not in features:
            raise TransferError("folders_there" if self.hub.signals.passes_features else "folders_server")
        self.resumes = RESUME in features
        self._set_phase(ASKING)
        self.use = self.id
        meeting = self._meet(self.id, crypto.SENDER, self.device)
        self._arrange()
        self._known_there = True
        offer = {
            "op": "offer", "transfer": self.id, "secret": base64.b64encode(self._secret).decode("ascii"),
            "files": [{"name": name, "size": size} for name, size in self.files] if not self.folder_count else [],
            "addresses": own_addresses(), "port": meeting.port,
        }
        if self.folder_count:
            offer["list"] = {
                "count": self.count, "bytes": self.total, "name": self.name, "folders": self.folder_count}
        try:
            self._send_message(offer)
        except OSError:
            if not self._wait_for(lambda: self._unheard, LOST_GRACE_SEC):
                raise
        if not self._wait_for(lambda: self._answer is not None or self._unheard, ANSWER_TIMEOUT_SEC):
            raise TransferError("no_answer")
        if self._answer is not None:
            return meeting
        # The device may have seen this offer, and takes none twice.
        meeting.close()
        self._known_there = False
        self.id, self._secret = self.hub.new_id(), os.urandom(32)
        self._set_phase(WAITING)
        return None

    def _connect(self, meeting, addresses, port, use, index=None):
        """A connection straight to the other device or through the server; None when neither is possible."""
        connection = None
        if port or meeting.port:
            meeting.dial(addresses, port)
            connection = meeting.first(CONNECT_TIMEOUT_SEC)
        if connection is not None:
            return TcpCarrier(connection, self._secret, use, crypto.SENDER)
        self._check_ended()
        if index is not None and self._is_outdated():
            return None
        limit = self.hub.signals.relay_limit
        if self._relay_used_up or not (limit == -1 or 0 < limit >= self._weight(index)):
            return None
        carrier = RelayCarrier(self.hub.signals, self.device["id"], self._secret, use, crypto.SENDER)
        self._send_message({"op": "relay", "transfer": use})
        return carrier

    def _weight(self, index):
        """How much of the server's limit takes what is left, from this file on. None: from the start."""
        weight = self.total - self.done
        if self.folder_count:
            weight += RELAY_BYTES_PER_FILE * (self.count - max(0, index or 0))
            if index is None or index < 0:
                weight += self._list_bytes
        return weight

    # Sending ----------------------------------------------------------------

    def _wait_while_moving(self, condition):
        carrier = self._carrier
        while not self._wait_for(lambda: carrier.ended or condition(), 0.5) or not condition():
            carrier.check()

    def _send_from(self, index, offset):
        """Everything from this place on; index -1 is the list of a folder."""
        self._all_sent = self._heard_of_progress = False
        self._ended_files = self.finished_files = max(0, index)
        self.done = self._sent = self._before(index) + offset
        self._reader = threading.Thread(target=self._read_answers, args=(self._carrier,), name="Files-progress", daemon=True)
        self._reader.start()
        if index < 0:
            self._send_list()
            index = 0
        for number in range(index, self.count):
            self.current_file = number
            self._send_file(number, offset if number == index else 0)
        self.current_file = None
        self._all_sent = True
        self._carrier.send(ALL_SENT)
        self._wait_while_moving(lambda: self._all_saved)

    def _before(self, index):
        return self._file_ends[index - 1] if index > 0 else 0

    def _send_list(self):
        part = bytearray()
        for name, size in self.files:
            entry = crypto.compact_json([name, size]).encode()
            if len(part) + len(entry) + 2 > BLOCK_BYTES:
                self._carrier.send(FILE_LIST, bytes(part) + b"]")
                part.clear()
            part += b"," if part else b"["
            part += entry
        self._carrier.send(FILE_LIST, bytes(part) + b"]")

    def _send_file(self, index, offset):
        size = self.files[index][1]
        digest = self._hash_until(index, offset)
        self._open(index)
        self._stream.seek(offset)
        self._carrier.send(FILE_START, crypto.compact_json(
            {"index": index, "offset": offset} if offset else {"index": index}).encode())
        self._keep_hash(index, offset, digest)
        while offset < size:
            block = self._read(min(BLOCK_BYTES, size - offset))
            if not block:
                raise TransferError("changed")
            self._wait_while_moving(lambda: self._may_send(len(block)))
            self._sent += len(block)
            self._carrier.send(DATA, block)
            digest.update(block)
            offset += len(block)
            self._keep_hash(index, offset, digest)
        if self._read(1):
            raise TransferError("changed")
        self._stream.close()
        self._wait_while_moving(lambda: self._ended_files - self.finished_files < WINDOW_FILES)
        self._ended_files += 1
        self._carrier.send(FILE_END, digest.digest())

    def _may_send(self, size):
        window = WINDOW_BYTES
        if self.folder_count and not self._heard_of_progress:
            window = max(size, window - self._list_bytes)  # The list may still be on its way too.
        return self._sent + size - self.done <= window

    def _open(self, index):
        """Open a file, which has to be the same as the time before."""
        try:
            self._stream = open(self._paths[index], "rb", buffering=0)
            found = os.fstat(self._stream.fileno())
        except OSError as error:
            raise TransferError("unreadable") from error
        stamp = found.st_size, found.st_mtime_ns
        if stamp != self._stamps.setdefault(index, stamp) or found.st_size != self.files[index][1]:
            raise TransferError("changed")

    def _read(self, size):
        try:
            return self._stream.read(size)
        except OSError as error:
            raise TransferError("unreadable") from error

    def _keep_hash(self, index, offset, digest):
        """So that a large file need not be read again from the start when the line breaks."""
        if offset >= READ_AGAIN_BYTES:
            self._hashes.append((self._before(index) + offset, index, offset, digest.copy()))
        while self._hashes and self._hashes[0][0] < self.done:
            self._hashes.popleft()

    def _hash_until(self, index, offset):
        """The hash of the start of a file."""
        kept = next((digest for _, *place, digest in self._hashes if place == [index, offset]), None)
        if kept is not None:
            return kept.copy()
        digest = crypto.file_hash()
        if offset:
            self._open(index)
            for start in range(0, offset, BLOCK_BYTES):
                self._check_ended()
                block = self._read(min(BLOCK_BYTES, offset - start))
                if not block:
                    raise TransferError("changed")
                digest.update(block)
            self._stream.close()
        return digest

    def _read_answers(self, carrier):
        try:
            while True:
                kind, content = carrier.receive()
                if kind == PROGRESS and len(content) == 8:
                    done = int.from_bytes(content, "big")
                    if not self.done <= done <= self._sent:
                        raise TransferError("damaged")
                    with self._condition:
                        self.done, self._heard_of_progress = done, True
                        self._count_files(done)
                        self._condition.notify_all()
                    self._advance(done)
                elif kind == ALL_SAVED and not content and self._all_sent:
                    with self._condition:
                        self._finish()
                        self._condition.notify_all()
                    return
                else:
                    raise TransferError("damaged")
        except Exception as error:
            if not self._goes_on_after(error):
                self._fail(error)
            carrier.abort()
            with self._condition:
                self._condition.notify_all()

    def _count_files(self, done):
        """How many files are written. The receiver only says how many bytes, once more at the end of each file."""
        number = self.finished_files
        while number < self._ended_files and self._file_ends[number] < done:
            number += 1
        if number < self._ended_files and self._file_ends[number] == done:
            number += 1  # Only one: files of zero bytes after it end at the same place, and each has its own report.
        self.finished_files = number

    def _finish(self):
        self.done, self.finished_files, self._all_saved = self.total, self.count, True

    def _stop_sending(self):
        if self._stream is not None:
            self._stream.close()
        if self._reader is not None:
            if self._carrier is not None and not self._all_saved:
                self._carrier.abort()
            self._reader.join(2)

    # Going on ---------------------------------------------------------------

    def _on_resumed(self, body):
        """The receiver's answer to a try. Anything late, repeated or not proven is ignored."""
        use, index, offset = body.get("as"), body.get("index"), body.get("offset")
        with self._condition:
            if (not isinstance(use, str) or use.lower() not in self._tries or self._resumed is not None
                    or type(index) is not int or type(offset) is not int
                    or not -1 <= index <= self.count or not 0 <= offset <= self.total
                    or not _is_proof(body.get("proof"), crypto.resumed_proof(
                        self._secret, self.id, use, index, offset))):
                return
            self._resumed = use.lower(), body
            self._condition.notify_all()

    def _resume(self):
        """Ask until the two can go on. Returns the connection and the place; no connection when all was saved."""
        unanswered = 0
        while True:
            left, news = self._left_to_wait(), self._news
            there = self.hub.devices_to_resume(self.device)
            asked = [device for device in there if device["id"] not in self._strangers]
            if there and not asked:
                raise TransferError("forgotten")
            if not asked:
                self._wait_for(lambda: self._news != news, min(left, ASK_AGAIN_SEC[0]))
                continue
            again_at = time.monotonic() + ASK_AGAIN_SEC[0]
            answer = self._ask_to_resume(asked, ASK_AGAIN_SEC[min(unanswered, len(ASK_AGAIN_SEC) - 1)])
            if answer is None:
                unanswered += 1
                continue
            unanswered = 0
            use, self.device, meeting, body = answer
            try:
                point = body["index"], body["offset"]
                if body.get("done") is True and body["index"] == self.count:
                    return None, None
                if not self._check_point(*point):
                    continue  # Reading the file took so long that nobody listens any more. Next time it is quick.
                self.use, self._meeting = use, meeting
                carrier = None if self._is_outdated() else self._connect(
                    meeting, *parse_endpoint(body), use, body["index"])
                if carrier is not None:
                    self._asked = set()
                    return carrier, point
            except OSError:
                pass  # The server has gone once more.
            finally:
                self._meeting = None
                meeting.close()
            self.use = None
            self._wait_for(self._is_outdated, max(0, again_at - time.monotonic()))

    def _ask_to_resume(self, devices, seconds):
        """Ask every device that could be the one, each under an id of its own."""
        meetings, answered, ids = {}, None, {device["id"] for device in devices}
        self._arrange()

        def others():
            return self._is_outdated() or ids != {device["id"] for device in self.hub.devices_to_resume(self.device)} - self._strangers

        try:
            tries = {str(uuid.uuid4()): device for device in devices}
            for use, device in tries.items():
                meetings[use] = self._meet(use, crypto.SENDER, device)
            with self._condition:
                self._tries, self._resumed = tries, None
                self._asked = self._asked | ids
            for use, device in tries.items():
                self._send_quietly({
                    "op": "resume", "transfer": self.id, "as": use,
                    "proof": base64.b64encode(crypto.resume_proof(self._secret, self.id, use)).decode("ascii"),
                    "addresses": own_addresses(), "port": meetings[use].port}, device["id"])
            self._wait_for(lambda: self._resumed is not None or others(), seconds)
            with self._condition:
                self._tries = {}
                if self._resumed is None:
                    return None
                answered, body = self._resumed
            return answered, tries[answered], meetings[answered], body
        finally:
            for use, meeting in meetings.items():
                if use != answered:
                    meeting.close()

    def _check_point(self, index, offset):
        """Make ready to go on there. Returns False when that took too long for this try."""
        if (index < 0 and not self.folder_count or offset > (self.files[index][1] if 0 <= index < self.count else 0)
                or self._before(index) + offset > self._sent):
            raise TransferError("damaged")
        self.done = self._before(index) + offset
        if not offset:
            self._hashes.clear()
            return True
        self.current_file = index
        started = time.monotonic()
        self._hashes = collections.deque([(self.done, index, offset, self._hash_until(index, offset))])
        self._open(index)  # Also when nothing had to be read: it has to be the same file still.
        self._stream.close()
        return time.monotonic() - started < READ_AGAIN_SEC

    def _clean_up(self):
        self._stop_sending()

    def _let_go(self):
        super()._let_go()
        self._paths, self._file_ends, self._stamps, self._hashes = None, [], {}, collections.deque()


class Incoming(Transfer):
    direction = "receive"

    def __init__(self, hub, device, transfer_id, secret, files, endpoint, folder, listed=None):
        """`listed` is (count, bytes, name, folders) when the files follow later in a list."""
        options = {} if listed is None else dict(zip(("count", "total", "name", "folder_count"), listed))
        super().__init__(hub, device, transfer_id, secret, files, **options)
        self._endpoint = endpoint  # The sender's addresses and port.
        self._root = folder
        self._known_there = self._agreed = True
        self._accepted = False
        self.resumes = RESUME in device["features"]
        self._part = None
        self._starts_again = False  # Whether the sender still has to say where it goes on.
        self._entries = []  # Of the list, until all have come.
        self._places = None
        self._reported = 0
        self._reported_at = 0
        self._used = {uuid.UUID(transfer_id)}  # Ids of connections. The same one again would give the same keys.
        self._request = None  # The sender's latest wish to go on: (use, endpoint, device).

    @property
    def folder(self):
        places = self._places
        return places.shown if places is not None else self._root

    def on_message(self, body, device_id):
        if body["op"] == "relay":
            with self._condition:
                # Records can follow at once, so they need a place before this returns.
                if self._carrier is None and body["transfer"] == self.use:
                    self._carrier = RelayCarrier(
                        self.hub.signals, self.device["id"], self._secret, self.use, crypto.RECEIVER)
        elif body["op"] == "cancel" and body.get("reason") == "error" and not self._has_met():
            self.end("unreachable", tell=False)  # The usual reason to give up this early.
        else:
            super().on_message(body, device_id)

    def _has_begun(self):
        # The first record of the sender, or its word that it goes through the server, can have got lost.
        return self._accepted or self._has_met()

    def on_relay_refused(self, reason):
        carrier = self._carrier
        if not self.resumes or self.use == self.id:
            super().on_relay_refused(reason)
        elif carrier is not None:
            carrier.abort()

    def on_resume(self, body, device):
        """The sender wants to go on. Runs on the signaling thread, also after the end."""
        use = body["as"].lower()
        if not _is_proof(body.get("proof"), crypto.resume_proof(self._secret, self.id, use)):
            return
        with self._condition:
            if uuid.UUID(use) in self._used:
                return
            self._used.add(uuid.UUID(use))
            reason, carrier = self.reason, self._carrier
            if reason is None and self.resumes:
                self._request, self._met = (use, parse_endpoint(body), device), True
                self._condition.notify_all()
        if reason is None:
            if self.resumes and carrier is not None:
                carrier.abort()  # The sender knows better that this line is of no use.
        elif reason == DONE:
            self._send_quietly({**self._resumed_body(use, self.count, 0, [], 0), "done": True}, device["id"])
        else:
            self._send_quietly({
                "op": "cancel", "transfer": self.id, "reason": CANCEL_REASONS.get(reason, "error")}, device["id"])

    def _resumed_body(self, use, index, offset, addresses, port):
        proof = crypto.resumed_proof(self._secret, self.id, use, index, offset)
        return {"op": "resumed", "transfer": self.id, "as": use, "proof": base64.b64encode(proof).decode("ascii"),
                "index": index, "offset": offset, "addresses": addresses, "port": port}

    def _work(self):
        self._set_phase(CONNECTING)
        try:
            prepare_folder(self._root, self.total)
        except TransferError as error:
            if error.reason == "space_here":
                self._send_quietly({"op": "decline", "transfer": self.id, "reason": "space"})
                self.end(error.reason, tell=False)
            raise
        find_line = self._first_line
        while True:
            try:
                self._take_carrier(find_line())
                self._receive_files()
                return
            except (OSError, TransferError) as error:
                if not self._goes_on_after(error):
                    raise
            self._pause()
            find_line = self._next_line

    def _first_line(self):
        meeting = self._meet(self.id, crypto.RECEIVER, self.device)
        try:
            self._accepted = True  # First, because the line can break as soon as the other one has read it.
            try:
                self._send_message({
                    "op": "accept", "transfer": self.id, "addresses": own_addresses(), "port": meeting.port})
            except BaseException:
                self._accepted = False
                raise
            meeting.dial(*self._endpoint)
            return self._find_line(meeting, self.id, time.monotonic() + WAIT_FOR_SENDER_SEC)
        finally:
            self._met = self._has_met()
            meeting.close()

    def _find_line(self, meeting, use, deadline):
        """The way the sender chose: it shows by a first record, or by saying "relay"."""
        candidates = []
        try:
            while time.monotonic() < deadline:
                connection = meeting.first_with_data(candidates, 0.1)
                if connection is not None:
                    return TcpCarrier(connection, self._secret, use, crypto.RECEIVER)
                self._check_ended()
                if self._carrier is not None:
                    return self._carrier
                if self._request is not None:
                    raise ConnectionError("The sender begins anew")
            raise TransferError("stalled")
        finally:
            for connection in candidates:
                connection.close()

    def _can_go_on(self):
        return self._request is not None

    def _next_line(self):
        """Wait until the sender asks, say from where, and take its connection."""
        while True:
            if not self._wait_for(self._can_go_on, self._left_to_wait()):
                continue
            with self._condition:
                (use, endpoint, self.device), self._request = self._request, None
                self._carrier, self.use = None, use
            if self.files is None:
                self._entries = []  # The list comes once more from its start.
            self._starts_again = self._part is not None
            meeting = self._meet(use, crypto.RECEIVER, self.device)
            try:
                self._send_message(self._resumed_body(
                    use, -1 if self.files is None else self.finished_files,
                    self._part.written if self._part is not None else 0, own_addresses(), meeting.port))
                meeting.dial(*endpoint)
                return self._find_line(meeting, use, max(self._paused_until, time.monotonic() + WAIT_FOR_SENDER_SEC))
            except OSError:
                pass  # The server has gone, or the sender asks again.
            finally:
                meeting.close()

    def _receive_files(self):
        while True:
            kind, content = self._carrier.receive()
            self._check_ended()
            if kind == FILE_LIST and self.files is None:
                self._take_list(content)
            elif kind == FILE_START and self.files is not None and self._may_start():
                self._check_start(content)
                self.current_file = self.finished_files
                if self._part is None:
                    self._part = self._new_part()
                self._starts_again = False
            elif self._part is None or self._starts_again:
                if kind == ALL_SENT and self._part is None and self.finished_files == self.count:
                    break
                raise TransferError("damaged")
            elif kind == DATA and content:
                self._part.write(content)
                self._advance(self.done + len(content))
                self._report()
            elif kind == FILE_END:
                self._part.finish(content)
                self._part = None
                self.finished_files += 1
                self._report(at_once=True)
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

    def _take_list(self, content):
        try:
            entries = json.loads(bytes(content))
        except (ValueError, RecursionError):
            entries = None
        if not isinstance(entries, list) or not entries or len(self._entries) + len(entries) > self.count:
            raise TransferError("damaged")
        self._entries += entries
        if len(self._entries) == self.count:
            files = folders.check_list(self._entries, self.total)
            self._places = folders.Places(os.path.realpath(self._root), files)
            self.files, self._entries = files, []

    def _may_start(self):
        return self._starts_again or self._part is None and self.finished_files < self.count

    def _new_part(self):
        path, size = self.files[self.finished_files]
        if self._places is None:
            return PartFile(self._root, path, size)
        return PartFile(self._root, path, size, find_place=lambda: self._places.find(path))

    def _check_start(self, content):
        try:
            start = json.loads(bytes(content))
            place = start["index"], start.get("offset", 0)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            place = None
        if place != (self.finished_files, self._part.written if self._part is not None else 0):
            raise TransferError("damaged")

    def _report(self, at_once=False):
        now = time.monotonic()
        if (at_once or self.done - self._reported >= PROGRESS_BYTES or now - self._reported_at >= PROGRESS_SEC):
            self._reported, self._reported_at = self.done, now
            self._carrier.send(PROGRESS, self.done.to_bytes(8, "big"))

    def _clean_up(self):
        if self._part is not None:
            self._part.discard()

    def _let_go(self):
        super()._let_go()
        self._root, self._places, self._entries = self.folder, None, []
