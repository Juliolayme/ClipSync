"""A computer that is off and has files that the server keeps (docs/v1/HELD.md), and a slow way from the phone to the server.

Written from the document, for `device` parcels only, with the calculations of held_reference.py. The server is the real one.
"""
import base64
import json
import os
import socket
import sys
import threading
import time

import requests
import websocket

from peer import DESKTOP, RequestManager

sys.path.append(str(DESKTOP / "tests"))

import held_reference as ref  # noqa: E402
from keys_reference import b64u  # noqa: E402


def unb64u(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class SlowLine:
    """`pace`: seconds for each 64 KiB from the phone, so that something can happen in the middle."""

    def __init__(self, port, server):
        self.port, self.server, self.pace = port, server, 0
        listener = socket.create_server(("0.0.0.0", port))
        threading.Thread(target=self._serve, args=(listener,), daemon=True).start()

    def _serve(self, listener):
        while True:
            phone, _ = listener.accept()
            threading.Thread(target=self._connect, args=(phone,), daemon=True).start()

    def _connect(self, phone):
        with phone, socket.create_connection(("127.0.0.1", self.server)) as real:
            back = threading.Thread(target=self._copy, args=(real, phone, lambda size: None), daemon=True)
            back.start()
            self._copy(phone, real, lambda size: time.sleep(self.pace * size / 65536))
            back.join()

    @staticmethod
    def _copy(source, target, wait):
        try:
            while data := source.recv(65536):
                wait(len(data))
                target.sendall(data)
        except OSError:
            pass
        for end in (source, target):
            try:
                end.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class HeldComputer:
    """Off, apart from what it does here. `config` is that of a signed-in Peer, `key` what the account's devices share."""

    def __init__(self, port, config, key, name):
        self.address, self.key, self.name = f"http://localhost:{port}", key, name
        self.session = requests.Session()
        self.session.cookies.update(config.data["cookie"])
        # It was on once, so the server knows its name and that it can take such files.
        connection = websocket.create_connection(
            f"ws://localhost:{port}/filesharing", timeout=20, cookie=RequestManager.format_cookie(config.data["cookie"]))
        connection.send(json.dumps({"type": "HELLO", "version": 1, "name": name, "kind": "linux", "features": "resume folders held"}))
        connection.recv()
        connection.close()

    def _ask(self, method, path, **more):
        token = self.session.get(f"{self.address}/csrf-token", timeout=20).json()["token"]
        answer = self.session.request(method, self.address + path, headers={"X-CSRF-TOKEN": token}, timeout=60, **more)
        answer.raise_for_status()
        return answer

    def devices(self):
        return self._ask("GET", "/my-devices").json()["devices"]

    def phone(self):
        """Files have a connection of their own, which comes a moment later and says that the phone can take these."""
        end = time.time() + 30
        while time.time() < end:
            for device in self.devices():
                if device["kind"] == "android" and device["connected"] and device.get("held"):
                    return device
            time.sleep(1)
        raise RuntimeError("the phone is not connected for files")

    def _own_id(self):
        return next(device["id"] for device in self.devices() if device["current"])

    def waiting(self):
        """What the server has for this computer."""
        return self._ask("GET", "/held").json()["forMe"]

    def state(self, parcel):
        """What has become of one that this computer has sent."""
        return next((found["state"] for found in self._ask("GET", "/held").json()["mine"] if found["id"] == parcel), None)

    def send(self, files, to, name, folders=0):
        """`files`: {path: bytes}. Returns the id of the parcel."""
        parcel, key = os.urandom(16), os.urandom(32)
        plain = ref.plain_of(list(files.items()))
        note = {"v": 1, "key": b64u(key), "name": name, "count": len(files), "folders": folders,
                "bytes": sum(map(len, files.values())), "from": self.name}
        self._ask("POST", "/held", json={
            "id": b64u(parcel), "kind": "device", "to": to, "plainBytes": len(plain),
            "note": b64u(ref.seal_device_note(self.key, parcel, to, note, os.urandom(12)))})
        records = ref.seal_plain(key, plain, iter(lambda: os.urandom(12), None))
        for at in range(0, len(records), 8):
            self._ask("PUT", f"/held/{b64u(parcel)}/records/{at}", data=b"".join(records[at:at + 8]))
        self._ask("POST", f"/held/{b64u(parcel)}/ready")
        return b64u(parcel)

    def take(self):
        """The note and {path: bytes} of each parcel that waits."""
        taken, own = [], self._own_id()
        for parcel in self.waiting():
            note = ref.open_device_note(self.key, unb64u(parcel["id"]), own, unb64u(parcel["note"]))
            records = [self._ask("GET", f"/held/{parcel['id']}/records/{number}?count=1").content
                       for number in range(ref.records_of(parcel["plainBytes"]))]
            plain = ref.open_records(unb64u(note["key"]), records, parcel["plainBytes"])
            taken.append((note, dict(ref.read_plain(plain))))
            self._ask("POST", f"/held/{parcel['id']}/taken", json={"result": "saved"})
        return taken
