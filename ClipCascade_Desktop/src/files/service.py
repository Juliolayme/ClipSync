"""Sending files straight between the devices of one user. See docs/v1/FILE_SHARE.md.

    service = FileService(config)      # With a signed-in session in config.data.
    service.start()
    service.snapshot()                 # State, devices and transfers, as the window shows them.
    service.send(device_id, [path])    # None, or the reason why nothing was queued.
    service.stop()
"""
import base64
import json
import logging
import os
import platform
import queue
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field

from Crypto.Random import get_random_bytes

from account.keys import b64u, unb64u
from account.packets import SIGNAL, Dropped, OtherKey
from core.constants import MACOS, PLATFORM, WINDOWS
from files import crypto, folders, saving
from files.devices import alike, find_again, is_only_one
from files.errors import TransferError
from files.signaling import (
    FEATURES, FOLDERS, HELD, PINS, READY, RESUME, SIGN_IN, SignalConnection, clean_name, is_canonical_uuid)
from files.transfer import ASKING, MOVING, PAUSED, Incoming, Outgoing, parse_endpoint
from utils.binary_protocol import parse_safe_integral

MAX_FILES = 500
MAX_LIST_BYTES = 40_000  # Of the file list in one offer, which has to fit into 64 KiB once sealed.
OFFLINE_GRACE_SEC = 20
RETURN_GRACE_SEC = 15  # After a restart of the server, the other device can be a whole retry later than this one.
STOP_TIMEOUT_SEC = 3
MAX_KEPT = 50  # Ended transfers that stay in the list.
REMEMBER_SEC = 900  # How long the sender can still ask what became of a transfer.
PROGRESS_EVERY_SEC = 0.25
NOTICE_EVERY_SEC = 3
KIND = {WINDOWS: "windows", MACOS: "mac"}.get(PLATFORM, "linux")
_CANNOT_READ = {"op": "decline", "transfer": None, "reason": "encryption"}


def computer_name():
    return clean_name(platform.node().removesuffix(".local"))


def name_to_save(name):
    """The setting for a typed name; empty for the computer's own, which then follows when that changes."""
    name = clean_name(name)
    return "" if name == computer_name() else name


@dataclass
class _Farewell:
    """The end of a transfer, for a device that may only hear of it once it is there again."""
    device: dict
    body: dict
    until: float
    told: set = field(default_factory=set)


class FileService:
    def __init__(self, config, on_end=lambda transfer: None, on_other_key=lambda error: None):
        self._config = config
        self._on_other_key = on_other_key  # Another device uses another key. Once for each connection.
        self._told_line = None  # The connection on which that was said.
        self._on_end = on_end  # on_end(snapshot) after each transfer that ran, on a thread of its own.
        self.signals = SignalConnection(
            config, self._describe, self._on_signal, self._on_frame, self._on_connection, self._features)
        self.pins = None  # Hears what other devices say about pinned items (pins/service.py).
        self.held = None  # Sends to devices that are off, and receives what came meanwhile (held/service.py).
        self.stopping = False
        self._lock = threading.Lock()  # Guards the transfers and the ids already used.
        self._transfers = []  # Oldest first, the ended ones included.
        self._incoming = None  # The one that keeps this device busy.
        self._received = []  # Every incoming transfer for as long as its sender may ask about it.
        self._farewells = []
        self._used_ids = deque(maxlen=1000)
        self._outbox = queue.SimpleQueue()
        self._listeners = []
        self._progress_at = 0
        self._told_at = {}  # Device id: when it heard that its messages cannot be read.
        self._rename_waiting = False
        self._announced_name = None  # What the others know this one as.
        self._sender = threading.Thread(target=self._send_queued, name="FilesQueue", daemon=True)

    def start(self):
        threading.Thread(target=self._remove_leftovers, name="FilesLeftovers", daemon=True).start()
        self.signals.start()
        self._sender.start()

    def _remove_leftovers(self):
        # Also in the usual folder, in case another one has been chosen since.
        for folder in {saving.receive_folder(self._config), saving.default_folder()}:
            saving.remove_leftovers(folder)

    def stop(self):
        """End everything, for signing out and quitting. Takes a few seconds at most."""
        if self.stopping:
            return
        self.stopping = True
        deadline = time.monotonic() + STOP_TIMEOUT_SEC
        self._outbox.put(None)
        active = self._running(lambda transfer: True)
        # Each tells the other device, which can take a while on a slow line.
        enders = [threading.Thread(target=transfer.end, args=("cancelled_here",), daemon=True) for transfer in active]
        for ender in enders:
            ender.start()
        for thread in enders + [transfer.thread for transfer in active if transfer.thread is not None]:
            thread.join(max(0, deadline - time.monotonic()))
        if self._sender.is_alive():
            self._sender.join(max(0, deadline - time.monotonic()))
        self.signals.stop(max(0.5, deadline - time.monotonic()))

    def end_all(self, reason):
        """The login that these transfers belong to is over. connect_anew() then goes on with what is in the settings."""
        for transfer in self._running(lambda transfer: True):
            transfer.end(reason, tell=False)

    def connect_anew(self):
        self.signals.reconnect()

    # For the window and the tray --------------------------------------------

    def add_listener(self, listener):
        """Call `listener` after changes, on whatever thread made them."""
        self._listeners.append(listener)

    def changed(self, progress=False):
        if progress:
            now = time.monotonic()
            if now - self._progress_at < PROGRESS_EVERY_SEC:
                return
            self._progress_at = now
        for listener in self._listeners:
            listener()

    @property
    def device_name(self):
        return clean_name(self._config.data["device_name"]) or computer_name()

    def transfers(self):
        """The newest first. Never waits for a disk, unlike snapshot(), which looks for the folder."""
        with self._lock:
            transfers = list(self._transfers)
        return [transfer.snapshot() for transfer in reversed(transfers)]

    def requests(self):
        """What somebody has sent with a link from here and waits for an answer."""
        return self.held.requests() if self.held is not None else []

    def snapshot(self):
        return {
            "state": self.signals.state, "devices": self.signals.devices, "name": self.device_name,
            "receive": self._config.data["receive_files"], "folder": saving.receive_folder(self._config),
            "transfers": self.transfers(),
            "off": self.held.snapshot() if self.held is not None else {"refusal": None, "devices": []},
            "links": self.held.links.snapshot() if self.held is not None else {
                "refusal": "link_old_server", "most": 0, "is_kept": True, "used_up": None, "rows": []},
            "requests": self.requests(),
        }

    def _describe(self):
        # Asked for only here, on a thread of its own: Windows can take many seconds to tell a computer's name.
        if self._announced_name is None:
            self._announced_name = self.device_name
        return self._announced_name, KIND

    def _features(self):
        # These two only when messages are sealed.
        more = [word for word, user in ((PINS, self.pins), (HELD, self.held)) if user is not None and self.encrypts]
        return " ".join([FEATURES, *more])

    def rename(self, name):
        """An empty name means the computer's own. Returns False when it could not be saved."""
        if not self._config.save_preferences({"device_name": name_to_save(name)}):
            return False
        # The server hears a name only once per connection. A file may be using this connection,
        # or go on after it broke, and then the other device looks for the old name.
        self._rename_waiting = True
        self._apply_name()
        self.changed()
        return True

    def _apply_name(self):
        with self._lock:
            if not self._rename_waiting or any(
                    transfer.needs_name for transfer in self._transfers if transfer.reason is None):
                return
            self._rename_waiting = False
            self._announced_name = self.device_name
        self.signals.reconnect()

    def set_receiving(self, enabled):
        saved = self._config.save_preferences({"receive_files": bool(enabled)})
        self.changed()
        return saved

    def cancel(self, transfer_id):
        with self._lock:
            transfer = next((found for found in self._transfers if found.id == transfer_id), None)
        if transfer is not None:
            transfer.cancel()

    def clear_ended(self):
        with self._lock:
            ended = [transfer for transfer in self._transfers if transfer.reason is not None]
        self._forget(ended)
        self.changed()

    def _forget(self, transfers):
        for transfer in transfers:
            transfer.forget()
        self.drop({transfer.id for transfer in transfers})

    def look(self):
        """Ask the server again which devices are off and what it keeps."""
        if self.held is not None:
            self.held.look()

    # Sending ----------------------------------------------------------------

    def send(self, device_id, paths):
        """Queue files and folders for a device. Returns None, or the key of a text under "files_end."."""
        devices = self.signals.devices
        device = next((found for found in devices if found["id"] == device_id), None)
        if device is None:
            # One that is off goes by the id of its login, which is no UUID.
            return "gone" if self.held is None or is_canonical_uuid(device_id) else self.held.send(device_id, paths)
        if any(map(os.path.isdir, paths)):
            return self._send_folders(device, devices, paths)
        files = []
        try:
            for path in paths:
                if not os.path.isfile(path):
                    return "unreadable"
                files.append((path, os.path.getsize(path)))
        except OSError:
            return "unreadable"
        for batch in self._batches(files):
            transfer = Outgoing(
                self, device, str(uuid.uuid4()), [(name, size) for _, name, size in batch],
                [path for path, _, _ in batch], known_by_name=is_only_one(device, devices))
            self._queue(transfer)
        return None

    def _send_folders(self, device, devices, paths):
        """One transfer for everything that was chosen. What is in there is only known when it begins."""
        if FOLDERS not in device["features"]:
            return "folders_there" if self.signals.passes_features else "folders_server"
        if not all(os.path.isdir(path) or os.path.isfile(path) for path in paths):
            return "unreadable"
        self._queue(Outgoing(
            self, device, str(uuid.uuid4()), None, None, known_by_name=is_only_one(device, devices), chosen=list(paths)))
        return None

    def _queue(self, transfer):
        """It has its turn after everything that was to be sent before."""
        self.add(transfer)
        self._outbox.put(transfer)
        self.changed()

    @staticmethod
    def _batches(files):
        """As few offers as possible, each within the limits. Usually one."""
        batch, used_names, length = [], set(), 0
        for path, size in files:
            name = saving.outgoing_name(path, used_names)
            needed = len(crypto.compact_json({"name": name, "size": size}).encode()) + 1
            if batch and (len(batch) == MAX_FILES or length + needed > MAX_LIST_BYTES):
                yield batch
                batch, used_names, length = [], {name.lower()}, 0
            batch.append((path, name, size))
            length += needed
        if batch:
            yield batch

    def _send_queued(self):
        for transfer in iter(self._outbox.get, None):
            transfer.run()

    def new_id(self):
        transfer_id = str(uuid.uuid4())
        with self._lock:
            self._used_ids.append(transfer_id)
        return transfer_id

    def wait_for_device(self, device, by_name, wait_for, gone_id=None):
        """The device as it is listed now. `wait_for` is the transfer's own, so that ending the transfer ends this.

        `gone_id` is known to be no longer there, even if the list still has it.
        """
        def find():
            found = find_again(device, self.signals.devices, by_name)
            return None if found is None or found["id"] == gone_id else found

        deadline = time.monotonic() + OFFLINE_GRACE_SEC
        while self.signals.state != READY:
            if time.monotonic() > deadline:
                raise TransferError("connection")
            wait_for(lambda: self.signals.state == READY, 0.5)
        deadline = time.monotonic() + RETURN_GRACE_SEC
        while (found := find()) is None:
            if time.monotonic() > deadline:
                raise TransferError("gone" if self.signals.state == READY else "connection")
            wait_for(find, 0.5)
        return found

    def current_id(self, device):
        """Where to reach a device that may have connected again."""
        return (find_again(device, self.signals.devices, by_name=True) or device)["id"]

    def devices_to_resume(self, device):
        """Every device that could be this one. It may be listed under its old id too, until the server notices."""
        return [found for found in self._could_be(device) if RESUME in found["features"]]

    def _could_be(self, device):
        listed = self.signals.devices if self.signals.state == READY else []
        return [found for found in listed if found["id"] == device["id"] or alike(found, device)]

    def tell(self, device, body, seconds):
        """Say how a transfer ended, now and for this long also when the device comes back."""
        farewell = _Farewell(device, body, time.monotonic() + seconds)
        with self._lock:
            self._farewells.append(farewell)
        self._say_farewells()

    def _say_farewells(self):
        now = time.monotonic()
        with self._lock:
            self._farewells = [farewell for farewell in self._farewells if farewell.until > now]
            waiting = [(farewell, found["id"]) for farewell in self._farewells
                       for found in self._could_be(farewell.device) if found["id"] not in farewell.told]
            for farewell, device_id in waiting:
                farewell.told.add(device_id)
        for farewell, device_id in waiting:
            try:
                self.send_body(device_id, farewell.body)
            except OSError:
                farewell.told.discard(device_id)

    # Transfers --------------------------------------------------------------

    def add(self, transfer):
        with self._lock:
            self._used_ids.append(transfer.id)
            self._transfers.append(transfer)
            if transfer.direction == "receive":
                self._received = [found for found in self._received if found.ended_at is None
                                  or time.monotonic() - found.ended_at < REMEMBER_SEC] + [transfer]
            too_many = [found for found in self._transfers if found.reason is not None][:-MAX_KEPT]
        self._forget(too_many)

    def everything(self):
        """The transfers themselves, oldest first."""
        with self._lock:
            return list(self._transfers)

    def add_older(self, transfers):
        """From before this app was started, oldest first."""
        with self._lock:
            self._transfers[:0] = transfers

    def replace(self, transfer, other):
        with self._lock:
            self._transfers[self._transfers.index(transfer)] = other
        self.changed()

    def drop(self, ids):
        with self._lock:
            self._transfers = [transfer for transfer in self._transfers if transfer.id not in ids]

    def release(self, transfer):
        """The next offer may come."""
        with self._lock:
            if self._incoming is transfer:
                self._incoming = None

    def transfer_ended(self, transfer):
        self.release(transfer)
        self._apply_name()
        self.changed()
        if not self.stopping:
            threading.Thread(target=self._on_end, args=(transfer.snapshot(),), daemon=True).start()

    def _find(self, transfer_id, device_id):
        return next(iter(self._running(
            lambda transfer: transfer.id == transfer_id and transfer.device["id"] == device_id)), None)

    def _find_connection(self, use, device_id):
        """The transfer whose present connection has this id."""
        return None if use is None else next(iter(self._running(
            lambda transfer: transfer.use == use and transfer.device["id"] == device_id)), None)

    def _find_again(self, transfer_id, device_id):
        """A transfer can go on while the other device connects to the server again, with another id."""
        device = next((found for found in self.signals.devices if found["id"] == device_id), None)
        # With encryption on, its message could be opened, so it is one of the user's own.
        return next(iter(self._running(
            lambda transfer: transfer.id == transfer_id and (transfer.resumes or not transfer.needs_server)
            and (self.encrypts or device is not None and alike(device, transfer.device)))), None)

    # What the other devices say ---------------------------------------------

    @property
    def encrypts(self):
        return bool(self._config.data.get("accountKey") or self._config.data["cipher_enabled"])

    def send_body(self, device_id, body):
        """Raises ConnectionError when the server cannot be reached."""
        own_id, line = self.signals.own_id, self.signals.line
        if self._config.data.get("accountKey") or line is not None:
            name = self.signals.name_of(device_id)
            if line is None or name is None:
                raise ConnectionError("Not connected, or the other device can open nothing")
            line.send(SIGNAL, [name], crypto.compact_json(body).encode(), lambda packet: self.signals.send(
                {"type": "MESSAGE", "to": device_id, "body": {"sealed2": b64u(packet)}}, line))
            return
        if self._config.data["cipher_enabled"]:
            if own_id is None:
                raise ConnectionError("Not connected to the server")
            body = crypto.seal_body(
                self._config.data["hashed_password"], own_id, device_id, body, get_random_bytes(12))
        self.signals.send({"type": "MESSAGE", "to": device_id, "body": body})

    def _on_connection(self):
        if self.signals.state == READY:
            present = {device["id"] for device in self.signals.devices}
            self._lose(lambda transfer: transfer.device["id"] not in present, "gone")
        elif self.signals.state == SIGN_IN:
            # Also those that go straight to the other device: this one no longer belongs to the account.
            for transfer in self._running(lambda transfer: True):
                transfer.end("signed_out", tell=False)
        else:
            self._lose(lambda transfer: True, "connection")
        for transfer in self._running(lambda transfer: transfer.phase in (MOVING, PAUSED)):
            transfer.devices_changed()
        self._say_farewells()
        self.changed()

    def _running(self, condition):
        with self._lock:
            return [transfer for transfer in self._transfers if transfer.reason is None and condition(transfer)]

    def _lose(self, condition, reason):
        for transfer in self._running(lambda transfer: transfer.needs_server and condition(transfer)):
            transfer.lose(reason)

    def _on_signal(self, kind, message):
        if self.stopping:
            return
        if kind == "MESSAGE":
            self._on_body(message["from"], message["body"])
        elif kind == "GONE":
            self._lose(lambda transfer: transfer.device["id"] == message["id"], "gone")
        elif kind == "SIGNED_OUT":
            self._on_signed_out(message["id"])
        elif kind == "HELD":
            self.look()
        elif kind == "RELAY_REFUSED":
            for transfer in self._running(lambda transfer: transfer.use == message["transfer"]):
                transfer.on_relay_refused("too_large" if message.get("usedUp", "transfer") == "transfer" else "used_up")

    def _on_signed_out(self, device_id):
        """The user has signed this device out. It does not come back, so nothing waits for it or goes on without the server."""
        devices = self.signals.devices
        device = next((found for found in devices if found["id"] == device_id), None)
        by_name = device is not None and is_only_one(device, devices)  # It may have connected again since.
        for transfer in self._running(lambda transfer: transfer.device["id"] == device_id
                                      or by_name and alike(device, transfer.device)):
            transfer.end("signed_out_there", tell=False)

    def _on_frame(self, device_id, transfer_id, sealed):
        transfer = self._find_connection(transfer_id, device_id)
        if transfer is not None:
            transfer.on_frame(sealed)

    def _open_sealed(self, line, body):
        """The message, or None for everything that is dropped. Nobody gets an answer to that."""
        try:
            if not isinstance(body, dict) or body.keys() != {"sealed2"}:
                raise Dropped("form")
            try:
                packet = unb64u(body["sealed2"])
            except ValueError:
                raise Dropped("form") from None
            content = line.open(packet, SIGNAL)
        except Dropped as error:
            line.count_dropped(error)
            if isinstance(error, OtherKey) and self._told_line is not line:
                self._told_line = line
                self._on_other_key(error)
            return None
        if line.is_full:
            self.signals.reconnect()  # Begins another table of senders.
        try:
            message = json.loads(content)
        except (ValueError, RecursionError):
            message = None
        return message if isinstance(message, dict) else None

    def _on_body(self, device_id, body):
        line = self.signals.line
        if line is not None:
            message = self._open_sealed(line, body)
            if message is not None:
                self._on_message(device_id, message)
            return
        if body == _CANNOT_READ:
            for transfer in self._running(
                    lambda transfer: transfer.device["id"] == device_id and transfer.phase == ASKING):
                transfer.end("encryption", tell=False)
            return
        try:
            if self._config.data["cipher_enabled"]:
                body = crypto.open_body(
                    self._config.data["hashed_password"], device_id, self.signals.own_id, body)
            if not isinstance(body, dict) or "sealed" in body:
                raise ValueError("Not a readable body")
        except (ValueError, RecursionError):
            self._say_unreadable(device_id)
            return
        self._on_message(device_id, body)

    def _on_message(self, device_id, body):
        if body.get("op") == "offer":
            self._on_offer(device_id, body)
        elif body.get("op") == "resume":
            self._on_resume(device_id, body)
        elif body.get("op") == "pins":
            if self.pins is not None and self.encrypts:
                self.pins.heard(device_id, body)
        elif body.get("op") in ("accept", "decline", "relay", "resumed", "cancel"):
            find = self._find_connection if body["op"] == "relay" else self._find
            transfer = find(body.get("transfer"), device_id)
            if transfer is None and body["op"] in ("resumed", "cancel"):
                transfer = self._find_again(body.get("transfer"), device_id)
            if transfer is not None:
                transfer.on_message(body, device_id)

    def _say_unreadable(self, device_id):
        now = time.monotonic()
        if now - self._told_at.get(device_id, -NOTICE_EVERY_SEC) < NOTICE_EVERY_SEC:
            return
        self._told_at = {key: at for key, at in self._told_at.items() if now - at < NOTICE_EVERY_SEC}
        self._told_at[device_id] = now
        logging.warning("Another device's message about files could not be read: encryption differs")
        self.signals.send({"type": "MESSAGE", "to": device_id, "body": _CANNOT_READ})

    def _on_resume(self, device_id, body):
        """The sender of a transfer lost the line and wants to go on. Its own id can be a new one."""
        transfer_id = body.get("transfer")
        if not is_canonical_uuid(transfer_id) or not is_canonical_uuid(body.get("as")):
            return
        device = next((found for found in self.signals.devices if found["id"] == device_id), None)
        if device is None:
            return
        with self._lock:
            transfer = next((found for found in self._received if found.id == transfer_id
                             and (found.ended_at is None or time.monotonic() - found.ended_at < REMEMBER_SEC)), None)
        if transfer is None:  # This app has been restarted since.
            self.send_body(device_id, {"op": "cancel", "transfer": transfer_id, "reason": "error"})
        else:
            transfer.on_resume(body, device)

    def _begins_anew(self, transfer, device):
        """Whether the sender of a paused transfer offers another one. It would not, if it still had the first."""
        return (transfer is not None and transfer.reason is None and transfer.phase == PAUSED
                and (transfer.device["id"] == device["id"]
                     or alike(transfer.device, device) and is_only_one(device, self.signals.devices)))

    def _on_offer(self, device_id, body):
        transfer_id = body.get("transfer")
        if not is_canonical_uuid(transfer_id):
            return
        device = next((found for found in self.signals.devices if found["id"] == device_id), None)
        if device is None:
            return
        if transfer_id not in self._used_ids and self._begins_anew(self._incoming, device):
            self._incoming.end("forgotten", tell=False)
        with self._lock:
            if transfer_id in self._used_ids:
                return
            self._used_ids.append(transfer_id)
            # One that has ended may still be cleaning up when the sender's next offer comes.
            busy = self._incoming is not None and self._incoming.reason is None
        offer = self._parse_offer(body)
        if not self._config.data["receive_files"]:
            reason = "off"
        elif offer is None:
            reason = "invalid"
        elif busy:
            reason = "busy"
        else:
            secret, files, listed = offer
            transfer = Incoming(
                self, device, transfer_id, secret, files, parse_endpoint(body),
                saving.receive_folder(self._config), listed)
            self._incoming = transfer
            self.add(transfer)
            transfer.start()
            return
        self.send_body(device_id, {"op": "decline", "transfer": transfer_id, "reason": reason})

    @staticmethod
    def _parse_offer(body):
        """The secret, the files as (safe name, size), and for a folder, whose files follow in a list,
        (count, bytes, name, folders); None when anything about them is wrong."""
        try:
            secret = base64.b64decode(body["secret"], validate=True)
            if body["files"] == [] and "list" in body:
                listed = body["list"]
                count, size, number = (parse_safe_integral(listed[key]) for key in ("count", "bytes", "folders"))
                if (len(secret) != 32 or not count or count > folders.MAX_FILES or size is None or not number
                        or not saving.names_are_safe([listed["name"]])):
                    return None
                return secret, None, (count, size, folders.Names().add(listed["name"]), number)
            names = [file["name"] for file in body["files"]]
            sizes = [parse_safe_integral(file["size"]) for file in body["files"]]
            if (len(secret) != 32 or not 1 <= len(names) <= MAX_FILES or None in sizes
                    or not saving.names_are_safe(names)):
                return None
            return secret, list(zip(map(saving.sanitize_os_filename, names), sizes)), None
        except (KeyError, TypeError, ValueError):
            return None
