"""The desktop app's own code for sending files, on this machine and signed in to the real server.

An emulator can reach this machine, but this machine cannot reach the emulator.
A computer does not listen when the other device is a phone, so by itself every
transfer goes through the server. With `direct` on, adb carries the computer's
connection to the port the phone listens on; everything else is unchanged.
"""
import hashlib
import ipaddress
import os
import subprocess
import tempfile
import time
from pathlib import Path

from peer import Peer  # Puts the desktop app's folder on the path too.

from files import carrier, network, saving, transfer
from files.service import FileService
from history.service import HistoryService
from history.store import HistoryStore
from pins.service import PinSync


class RealComputer:
    def __init__(self, server, username, password, name, adb, pins=False):
        self.adb, self.name, self.direct = adb, name, False
        self.slow_after = None  # So many bytes of a file go at once, then one piece every 8 seconds.
        folder = Path(tempfile.mkdtemp())
        self.outbox, self.received = folder / "outbox", folder / "received"
        self.outbox.mkdir()
        self.received.mkdir()
        config = self.config = Peer(server, username, password).config
        config.data.update(device_name=name, receive_files=True, default_file_download_location=str(self.received))
        self._through_adb()
        self.pace = 0  # Seconds for each piece of a file, so that something can happen in the middle.
        self._takes_its_time(carrier._Carrier, "send", lambda content: len(content) > 1000)
        self._takes_its_time(saving.PartFile, "write", lambda data: True)
        self._slow_down()
        self.service = FileService(config)
        self._ids = []  # Of the phone, the newest at the end. The server may list the one before for two minutes.
        self.service.add_listener(self._look)
        self.history = None
        if pins:
            self._share_pins(HistoryStore(None, os.urandom(32)))
        self.service.start()

    def _share_pins(self, store):
        """A history that lasts as long as this object, and what the app does with it."""
        self.history = HistoryService(self.config, "nowhere", open_store=lambda path: (store, False))
        self.history.start()
        self.pins = PinSync(self.config, self.history, self.service)
        self.pins.start()

    def pin(self, content, pinned=True):
        """A text, or a picture as the bytes of its file."""
        kind = "text" if isinstance(content, str) else "image"
        store = self.history.store()
        row = store.add_text(content) if kind == "text" else store.add_image(content)
        self.history.set_pinned(row, pinned)

    def pinned(self):
        return {item.get("text", "image") for item in self.history.list() if item["pinned"]}

    def _takes_its_time(self, owner, name, matters):
        action = getattr(owner, name)

        def slowly(this, *values):
            if self.pace and matters(values[-1]):
                time.sleep(self.pace)
            return action(this, *values)

        setattr(owner, name, slowly)

    def _look(self):
        self._ids += [device["id"] for device in self.service.signals.devices if device["id"] not in self._ids]

    def _through_adb(self):
        dial = network.Rendezvous.dial
        network._NEARBY.append(ipaddress.ip_network("127.0.0.0/8"))

        def dial_phone(rendezvous, addresses, port):
            if self.direct and port:
                forwarded = subprocess.run(
                    [self.adb, "forward", "tcp:0", f"tcp:{port}"], check=True, capture_output=True, text=True, timeout=20)
                addresses, port = ["127.0.0.1"], int(forwarded.stdout)
            dial(rendezvous, addresses, port)

        network.Rendezvous.dial = dial_phone

    def _slow_down(self):
        """A bar that never stands still keeps Android's tool from reading the screen."""
        read = transfer.Outgoing._read

        def slowly(outgoing, size):
            if self.slow_after is not None and outgoing.done >= self.slow_after:
                time.sleep(8)
            return read(outgoing, size)

        transfer.Outgoing._read = slowly

    @staticmethod
    def _wait(condition, what, seconds):
        deadline = time.monotonic() + seconds
        while not (value := condition()):
            if time.monotonic() > deadline:
                raise RuntimeError(f"not after {seconds} s: {what}")
            time.sleep(0.05)
        return value

    def phone(self, seconds=60):
        """The only other device, once it is there."""
        self._wait(lambda: self.service.signals.devices, "the phone in the list of the computer", seconds)
        self._look()
        return max(self.service.signals.devices, key=lambda device: self._ids.index(device["id"]))

    def _newest(self, direction, after):
        return next((found for found in self.service.snapshot()["transfers"]
                     if found["direction"] == direction and found["id"] not in after), None)

    def known(self):
        return {found["id"] for found in self.service.snapshot()["transfers"]}

    def ended(self, direction, after, seconds=90):
        """The transfer that is not in `after`, once it is over."""
        return self._wait(
            lambda: (found := self._newest(direction, after)) and found["phase"] == "ended" and found,
            f"the end of a transfer ({direction})", seconds)

    def write(self, files):
        """{path: bytes} into the folder this computer sends from. Returns the topmost ones."""
        for name, content in files.items():
            path = self.outbox / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        return [str(self.outbox / top) for top in dict.fromkeys(name.split("/")[0] for name in files)]

    def begin(self, paths):
        """Returns what was known before, for ended() and moving()."""
        before = self.known()
        refused = self.service.send(self.phone()["id"], paths)
        if refused is not None:
            raise RuntimeError(f"not sent: {refused}")
        return before

    def send(self, name, content):
        return self.ended("send", self.begin(self.write({name: content})))

    def moving(self, direction, after, least, seconds=60):
        """Until so many bytes are written on the other side."""
        def look():
            found = self._newest(direction, after)
            if found and found["reason"]:
                raise RuntimeError(f"ended early: {found}")
            return found and found["done"] >= least and found

        return self._wait(look, f"{least} bytes of a transfer ({direction})", seconds)

    def paused(self, direction, after, seconds=45):
        return self._wait(lambda: (found := self._newest(direction, after)) and found["phase"] == "paused" and found,
                          f"waiting for the network ({direction})", seconds)

    def has(self, top):
        """{path: bytes} of what has arrived there, with everything that is hidden."""
        return {path.relative_to(self.received).as_posix(): path.read_bytes()
                for path in (self.received / top).rglob("*") if path.is_file()}

    def digest(self, name):
        return hashlib.sha256((self.received / name).read_bytes()).hexdigest()

    def stop(self):
        if self.history is not None:
            self.pins.stop()
        self.service.stop()
