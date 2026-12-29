"""Sending files straight between the devices of one user. See docs/v1/FILE_SHARE.md.

    service = FileService(config)      # With a signed-in session in config.data.
    service.start()
    service.snapshot()                 # State, devices and transfers, as the window shows them.
    service.send(device_id, [path])    # None, or the reason why nothing was queued.
    service.stop()
"""
import base64
import logging
import os
import platform
import queue
import threading
import time
import uuid
from collections import deque

from Crypto.Random import get_random_bytes

from core.constants import MACOS, PLATFORM, WINDOWS
from files import crypto, saving
from files.devices import alike, find_again, is_only_one
from files.errors import TransferError
from files.signaling import READY, SignalConnection, clean_name, is_canonical_uuid
from files.transfer import ASKING, Incoming, Outgoing, parse_endpoint
from utils.binary_protocol import parse_safe_integral

MAX_FILES = 500
MAX_LIST_BYTES = 40_000  # Of the file list in one offer, which has to fit into 64 KiB once sealed.
OFFLINE_GRACE_SEC = 20
RETURN_GRACE_SEC = 15  # After a restart of the server, the other device can be a whole retry later than this one.
STOP_TIMEOUT_SEC = 3
MAX_KEPT = 50  # Ended transfers that stay in the list.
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


class FileService:
    def __init__(self, config, on_end=lambda transfer: None):
        self._config = config
        self._on_end = on_end  # on_end(snapshot) after each transfer that ran, on a thread of its own.
        self.signals = SignalConnection(
            config, lambda: (self.device_name, KIND), self._on_signal, self._on_frame, self._on_connection)
        self.stopping = False
        self._lock = threading.Lock()  # Guards the transfers and the ids already used.
        self._transfers = []  # Oldest first, the ended ones included.
        self._incoming = None  # The one that keeps this device busy.
        self._used_ids = deque(maxlen=1000)
        self._outbox = queue.SimpleQueue()
        self._listeners = []
        self._progress_at = 0
        self._told_at = {}  # Device id: when it heard that its messages cannot be read.
        self._rename_waiting = False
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

    def snapshot(self):
        return {
            "state": self.signals.state, "devices": self.signals.devices, "name": self.device_name,
            "receive": self._config.data["receive_files"], "folder": saving.receive_folder(self._config),
            "transfers": self.transfers(),
        }

    def rename(self, name):
        """An empty name means the computer's own. Returns False when it could not be saved."""
        if not self._config.save_preferences({"device_name": name_to_save(name)}):
            return False
        # The server hears a name only once per connection, and a file may be using this one.
        self._rename_waiting = True
        self._apply_name()
        self.changed()
        return True

    def _apply_name(self):
        with self._lock:
            if not self._rename_waiting or any(transfer.needs_server for transfer in self._transfers):
                return
            self._rename_waiting = False
        self.signals.reconnect()

    def set_receiving(self, enabled):
        saved = self._config.save_preferences({"receive_files": bool(enabled)})
        self.changed()
        return saved

    def cancel(self, transfer_id):
        with self._lock:
            transfer = next((found for found in self._transfers if found.id == transfer_id), None)
        if transfer is not None:
            transfer.end("cancelled_here")

    def clear_ended(self):
        with self._lock:
            self._transfers = [transfer for transfer in self._transfers if transfer.reason is None]
        self.changed()

    # Sending ----------------------------------------------------------------

    def send(self, device_id, paths):
        """Queue files for a device. Returns None, or the key of a text under "files_end."."""
        devices = self.signals.devices
        device = next((found for found in devices if found["id"] == device_id), None)
        if device is None:
            return "gone"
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
            self._add(transfer)
            self._outbox.put(transfer)
        self.changed()
        return None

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

    # Transfers --------------------------------------------------------------

    def _add(self, transfer):
        with self._lock:
            self._used_ids.append(transfer.id)
            self._transfers.append(transfer)
            ended = [found for found in self._transfers if found.reason is not None]
            for old in ended[:-MAX_KEPT]:
                self._transfers.remove(old)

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
        with self._lock:
            return next((transfer for transfer in self._transfers if transfer.id == transfer_id
                         and transfer.device["id"] == device_id and transfer.reason is None), None)

    def _find_direct(self, transfer_id, device_id):
        """A direct transfer goes on while the other device connects to the server again, with another id."""
        device = next((found for found in self.signals.devices if found["id"] == device_id), None)
        # With encryption on, its message could be opened, so it is one of the user's own.
        return next(iter(self._running(
            lambda transfer: transfer.id == transfer_id and not transfer.needs_server
            and (self._config.data["cipher_enabled"] or device is not None and alike(device, transfer.device)))), None)

    # What the other devices say ---------------------------------------------

    def send_body(self, device_id, body):
        """Raises ConnectionError when the server cannot be reached."""
        own_id = self.signals.own_id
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
        else:
            self._lose(lambda transfer: True, "connection")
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
        elif kind == "RELAY_REFUSED":
            for transfer in self._running(lambda transfer: transfer.id == message["transfer"]):
                transfer.end("too_large")

    def _on_frame(self, device_id, transfer_id, sealed):
        transfer = self._find(transfer_id, device_id)
        if transfer is not None:
            transfer.on_frame(sealed)

    def _on_body(self, device_id, body):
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
        if body.get("op") == "offer":
            self._on_offer(device_id, body)
        elif body.get("op") in ("accept", "decline", "relay", "cancel"):
            transfer = self._find(body.get("transfer"), device_id)
            if transfer is None and body["op"] == "cancel":
                transfer = self._find_direct(body.get("transfer"), device_id)
            if transfer is not None:
                transfer.on_message(body)

    def _say_unreadable(self, device_id):
        now = time.monotonic()
        if now - self._told_at.get(device_id, -NOTICE_EVERY_SEC) < NOTICE_EVERY_SEC:
            return
        self._told_at = {key: at for key, at in self._told_at.items() if now - at < NOTICE_EVERY_SEC}
        self._told_at[device_id] = now
        logging.warning("Another device's message about files could not be read: encryption differs")
        self.signals.send({"type": "MESSAGE", "to": device_id, "body": _CANNOT_READ})

    def _on_offer(self, device_id, body):
        transfer_id = body.get("transfer")
        if not is_canonical_uuid(transfer_id):
            return
        device = next((found for found in self.signals.devices if found["id"] == device_id), None)
        if device is None:
            return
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
            secret, files = offer
            transfer = Incoming(
                self, device, transfer_id, secret, files, parse_endpoint(body),
                saving.receive_folder(self._config))
            self._incoming = transfer
            self._add(transfer)
            transfer.start()
            return
        self.send_body(device_id, {"op": "decline", "transfer": transfer_id, "reason": reason})

    @staticmethod
    def _parse_offer(body):
        """The secret and the files as (safe name, size); None when anything about them is wrong."""
        try:
            secret = base64.b64decode(body["secret"], validate=True)
            names = [file["name"] for file in body["files"]]
            sizes = [parse_safe_integral(file["size"]) for file in body["files"]]
            if (len(secret) != 32 or not 1 <= len(names) <= MAX_FILES or None in sizes
                    or not saving.names_are_safe(names)):
                return None
            return secret, list(zip(map(saving.sanitize_os_filename, names), sizes))
        except (KeyError, TypeError, ValueError):
            return None
