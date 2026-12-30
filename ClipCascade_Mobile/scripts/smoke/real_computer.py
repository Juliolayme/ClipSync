"""The desktop app's own code for sending files, on this machine and signed in to the real server.

An emulator can reach this machine, but this machine cannot reach the emulator.
A computer does not listen when the other device is a phone, so by itself every
transfer goes through the server. With `direct` on, adb carries the computer's
connection to the port the phone listens on; everything else is unchanged.
"""
import hashlib
import ipaddress
import subprocess
import tempfile
import time
from pathlib import Path

from peer import Peer  # Puts the desktop app's folder on the path too.

from files import network, transfer
from files.service import FileService


class RealComputer:
    def __init__(self, server, username, password, name, adb):
        self.adb, self.name, self.direct = adb, name, False
        self.slow_after = None  # So many bytes of a file go at once, then one piece every 8 seconds.
        folder = Path(tempfile.mkdtemp())
        self.outbox, self.received = folder / "outbox", folder / "received"
        self.outbox.mkdir()
        self.received.mkdir()
        config = self.config = Peer(server, username, password).config
        config.data.update(device_name=name, receive_files=True, default_file_download_location=str(self.received))
        self._through_adb()
        self._slow_down()
        self.service = FileService(config)
        self.service.start()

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
        return self._wait(lambda: self.service.signals.devices, "the phone in the list of the computer", seconds)[0]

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

    def send(self, name, content):
        path = self.outbox / name
        path.write_bytes(content)
        before = self.known()
        refused = self.service.send(self.phone()["id"], [str(path)])
        if refused is not None:
            raise RuntimeError(f"not sent: {refused}")
        return self.ended("send", before)

    def digest(self, name):
        return hashlib.sha256((self.received / name).read_bytes()).hexdigest()

    def stop(self):
        self.service.stop()
