"""The part of the server that keeps files for a while, and a computer that sends such files and takes them.

Written from docs/v1/HELD.md, for `device` parcels only, with the calculations of held_reference.py. Everything else
goes to the real server, which also knows who asks. Once that server keeps files itself, only the computer is needed.
"""
import base64
import json
import os
import re
import socket
import sys
import threading
import time

import requests

from file_peer import pass_on, read_exactly
from peer import DESKTOP

sys.path.insert(0, str(DESKTOP / "tests"))

import held_reference as ref  # noqa: E402
from keys_reference import b64u  # noqa: E402

APPS = ("windows", "mac", "linux", "android", "computer")


def unb64u(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class HeldServer:
    def __init__(self, port, server):
        self.port, self.server = port, server
        self.parcels = {}
        self.pace = 0  # Seconds for each record, so that something can happen in the middle.
        self.phones = {}  # Device that is connected for files: what tells it that there is something new.
        self._lock = threading.RLock()
        listener = socket.create_server(("0.0.0.0", port))
        threading.Thread(target=self._serve, args=(listener,), daemon=True).start()

    def _serve(self, listener):
        while True:
            connection, _ = listener.accept()
            threading.Thread(target=self._answer, args=(connection,), daemon=True).start()

    def _answer(self, connection):
        try:
            head = b""
            while b"\r\n\r\n" not in head:
                part = connection.recv(1)
                if not part:
                    return
                head += part
            method, path = head.split(b" ", 2)[:2]
            headers = {name.lower(): value.strip() for name, _, value in (
                line.partition(":") for line in head.decode("latin-1").split("\r\n")[1:])}
            method, path, cookie = method.decode(), path.decode(), headers.get("cookie", "")
            if path == "/filesharing":
                self._pass_on_and_tell(connection, head, cookie)
            elif path in ("/file-sharing", "/my-devices"):
                self._reply(connection, *self._more(path, cookie))
            elif path.split("?")[0].split("/")[1] == "held":
                body = read_exactly(connection, int(headers.get("content-length", 0)))
                self._reply(connection, *self._held(method, path, body, cookie, "x-csrf-token" in headers))
            elif "upgrade" in headers:
                pass_on(connection, head, self.server)
            else:
                self._pass_on_once(connection, head, int(headers.get("content-length", 0)))
        except OSError:
            pass
        finally:
            connection.close()

    def _pass_on_once(self, connection, head, length):
        """The next request may be one that this answers, so it must not come over the same connection."""
        def closing(lines):
            return re.sub(rb"(?i)\r\nconnection:[^\r]*", b"", lines)[:-2] + b"Connection: close\r\n\r\n"

        with socket.create_connection(("127.0.0.1", self.server)) as real:
            real.sendall(closing(head) + read_exactly(connection, length))
            answer = b""
            while b"\r\n\r\n" not in answer:
                answer += read_exactly(real, 1)
            connection.sendall(closing(answer))
            while data := real.recv(65536):
                connection.sendall(data)

    @staticmethod
    def _reply(connection, status, body):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        connection.sendall(b"HTTP/1.1 %d OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % (status, len(body)) + body)

    def _more(self, path, cookie):
        """What the real server says, and what it does not know yet."""
        real = requests.get(f"http://127.0.0.1:{self.server}{path}", headers={"Cookie": cookie}, timeout=20, allow_redirects=False)
        if real.status_code != 200:
            return real.status_code, b""
        answer = real.json()
        if path == "/file-sharing":
            answer["held"] = {"accountBytes": 2048 << 20, "hours": 24, "links": False}
        for device in answer.get("devices", ()):
            device["held"] = device["kind"] in APPS
        return 200, answer

    def devices(self, cookie):
        return self._more("/my-devices", cookie)[1]["devices"]

    def _pass_on_and_tell(self, connection, head, cookie):
        """The WebSocket of a device. What the server sends goes through frame by frame, so that a word fits in between."""
        own, sending = next(device["id"] for device in self.devices(cookie) if device["current"]), threading.Lock()
        with socket.create_connection(("127.0.0.1", self.server)) as real:
            real.sendall(head)
            answer = b""
            while b"\r\n\r\n" not in answer:
                answer += read_exactly(real, 1)
            connection.sendall(answer)

            def tell():
                with sending:
                    connection.sendall(b"\x81\x0f" + b'{"type":"HELD"}')

            def copy():
                try:
                    while True:
                        frame = read_exactly(real, 2)
                        length = frame[1] & 127
                        if length > 125:
                            frame += (more := read_exactly(real, 2 if length == 126 else 8))
                            length = int.from_bytes(more, "big")
                        frame += read_exactly(real, length)
                        with sending:
                            connection.sendall(frame)
                except OSError:
                    connection.close()

            self.phones[own] = tell
            threading.Thread(target=copy, daemon=True).start()
            try:
                while data := connection.recv(65536):
                    real.sendall(data)
            finally:
                if self.phones.get(own) is tell:
                    del self.phones[own]

    def _tell(self, device):
        try:
            self.phones.get(device, lambda: None)()
        except OSError:
            pass

    def _held(self, method, path, body, cookie, has_token):
        me = next((device["id"] for device in self.devices(cookie) if device["current"]), None) if cookie else None
        if me is None or method != "GET" and not has_token:
            return 403, b""
        path, _, query = path.partition("?")
        found = re.fullmatch(r"/held(?:/([\w-]{22})(?:/(ready|taken|records/(\d+)))?)?", path)
        if "records" in path:
            time.sleep(self.pace * max(1, len(body) // ref.PIECE))
        with self._lock:
            if path == "/held":
                return (200, self._list(me)) if method == "GET" else self._create(json.loads(body), me)
            parcel = self.parcels.get(found[1])
            sends, receives = parcel and parcel["from"] == me, parcel and parcel["to"] == me
            what = f"{method} {(found[2] or '').split('/')[0]}"
            if what == "DELETE ":
                if sends:
                    del self.parcels[found[1]]
                    self._tell(parcel["to"])
                return 204, b""
            if what == "PUT records" and sends and parcel["state"] == "coming":
                return self._put(parcel, int(found[3]), body)
            if what == "POST ready" and sends and len(parcel["records"]) == ref.records_of(parcel["plainBytes"]):
                parcel["state"] = "ready"
                self._tell(parcel["to"])
                return 204, b""
            if what == "GET records" and receives and parcel["state"] == "ready":
                first = int(found[3])
                return 200, b"".join(parcel["records"][first:first + int(query.removeprefix("count="))])
            if what == "POST taken" and receives:
                parcel.update(state=json.loads(body)["result"], records=[])
                self._tell(parcel["from"])
                return 204, b""
        return 404, {"reason": "gone"}

    def _create(self, asked, me):
        parcel = self.parcels.setdefault(asked["id"], {**asked, "from": me, "state": "coming", "records": []})
        return 201, {"received": len(parcel["records"]), "records": ref.records_of(parcel["plainBytes"])}

    @staticmethod
    def _put(parcel, number, body):
        there, count = parcel["records"], ref.records_of(parcel["plainBytes"])
        if number != len(there):
            return 409, {"reason": "other", "received": len(there)}
        records = [body[at:at + ref.PIECE + ref.OVERHEAD] for at in range(0, len(body), ref.PIECE + ref.OVERHEAD)]
        length = ref.held_bytes(parcel["plainBytes"]) - sum(map(len, there))
        if not 1 <= len(records) <= 8 or number + len(records) > count or len(body) > length or (
                number + len(records) == count) != (len(body) == length):
            return 400, {"reason": "form"}
        there += records
        return 200, {"received": len(there)}

    def _list(self, me):
        def entry(parcel, *names):
            return {"secondsLeft": 86400, **{name: parcel[name] for name in ("id", "kind", "note", "plainBytes", *names)}}

        parcels = self.parcels.values()
        return {"forMe": [entry(parcel) for parcel in parcels if parcel["to"] == me and parcel["state"] == "ready"],
                "mine": [{**entry(parcel, "to", "state"), "received": len(parcel["records"])} for parcel in parcels if parcel["from"] == me],
                "inboxes": [], "usedBytes": 0, "accountBytes": 2048 << 20}


class HeldComputer:
    """A computer that is off, apart from what it does here. `config` is that of a signed-in Peer."""

    def __init__(self, port, config):
        self.address, self.key = f"http://localhost:{port}", config.data["hashed_password"]
        self.session = requests.Session()
        self.session.cookies.update(config.data["cookie"])

    def _ask(self, method, path, **more):
        token = self.session.get(f"{self.address}/csrf-token", timeout=20).json()["token"]
        answer = self.session.request(method, self.address + path, headers={"X-CSRF-TOKEN": token}, timeout=60, **more)
        answer.raise_for_status()
        return answer

    def devices(self):
        return self._ask("GET", "/my-devices").json()["devices"]

    def _own_id(self):
        return next(device["id"] for device in self.devices() if device["current"])

    def send(self, files, to, name, folders=0):
        """`files`: {path: bytes}. Returns the id of the parcel."""
        parcel, key = os.urandom(16), os.urandom(32)
        plain = ref.plain_of(list(files.items()))
        note = {"v": 1, "key": b64u(key), "name": name, "count": len(files), "folders": folders,
                "bytes": sum(map(len, files.values())), "from": "Máy tính thật"}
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
        for parcel in self._ask("GET", "/held").json()["forMe"]:
            note = ref.open_device_note(self.key, unb64u(parcel["id"]), own, unb64u(parcel["note"]))
            records = [self._ask("GET", f"/held/{parcel['id']}/records/{number}?count=1").content
                       for number in range(ref.records_of(parcel["plainBytes"]))]
            plain = ref.open_records(unb64u(note["key"]), records, parcel["plainBytes"])
            taken.append((note, dict(ref.read_plain(plain))))
            self._ask("POST", f"/held/{parcel['id']}/taken", json={"result": "saved"})
        return taken
