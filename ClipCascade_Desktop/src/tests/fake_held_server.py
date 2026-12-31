"""A stand-in for the server that keeps files for a while: docs/v1/HELD.md, section 4, for `device` parcels.

Everything of fake_file_server.py is there too. A cookie is a login: "lan.phone" is a device of the user "lan".
Everything lies in memory. The real server is checked with the same steps in its own tests.

    server = FakeHeldServer().start()
    server.sign_in("lan.phone", "Điện thoại", "android")   # A login that is off and can take parcels
    server.fault = lambda method, path: "before"           # Hang up without doing it, "after" having done it,
                                                           # or "middle": half of an answer. None: as usual
    server.now = lambda: time.monotonic() + 86400          # A day later
"""
import base64
import hashlib
import json
import re
import sys
import time
from collections import Counter
from urllib.parse import parse_qs, urlsplit

from fake_file_server import TEXT, FakeFileServer

PIECE, OVERHEAD = 1 << 20, 28
MOST_JSON, MOST_NOTE, MOST_RECORDS = 8 << 10, 2_900, 8
HOUR = 3600
MOST_PARCELS, MOST_AT_A_TIME = 100, 4
ENDS = ("saved", "unreadable", "damaged", "declined")


def device_id(cookie):
    return base64.urlsafe_b64encode(hashlib.sha256(cookie.encode()).digest()[:16]).rstrip(b"=").decode()


def is_b64u(text, length=None):
    if not isinstance(text, str) or not re.fullmatch("[A-Za-z0-9_-]+", text):
        return False
    try:
        data = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except ValueError:
        return False
    return length in (None, len(data)) and base64.urlsafe_b64encode(data).rstrip(b"=").decode() == text


class _Refused(Exception):
    def __init__(self, status, reason, **more):
        super().__init__(reason)
        self.answer = status, {"reason": reason, **more}


class Parcel:
    def __init__(self, asked, sender, now):
        self.asked, self.sender, self.to = asked, sender, asked["to"]
        self.id, self.plain_bytes = asked["id"], asked["plainBytes"]
        self.count = -(-self.plain_bytes // PIECE)
        self.records = []
        self.state = "coming"
        self.since = now  # The last record, being ready, or the end.

    def size(self, number):
        """Of one record."""
        return OVERHEAD + min(PIECE, self.plain_bytes - number * PIECE)

    @property
    def held_bytes(self):
        return self.plain_bytes + OVERHEAD * self.count

    def end(self, state, now):
        self.state, self.since, self.records = state, now, []

    @property
    def is_open(self):
        return self.state in ("coming", "ready")

    def left(self, now):
        return max(0, round(self.since + (HOUR if self.state == "coming" else 24 * HOUR) - now))


class FakeHeldServer(FakeFileServer):
    def __init__(self, port=0, address="127.0.0.1"):
        super().__init__(port, address)
        self.held = {"accountBytes": 2048 << 20, "hours": 24, "links": False}  # None: an older server.
        self.disk_full = False
        self.traffic = None  # Bytes that may still pass today.
        self.now = time.monotonic
        self.fault = lambda method, path: None
        self.logins = {}  # Cookie: {"name", "kind", "held"}, the last used last.
        self.parcels = {}
        self.asked = []  # (method, path) of everything about parcels.
        self._busy = Counter()

    def info(self):
        return {**super().info(), **({"held": self.held} if self.held else {})}

    def sign_in(self, cookie, name, kind, held=True):
        """A login whose app is off. Returns its id."""
        with self._lock:
            self.logins[cookie] = {"name": name, "kind": kind, "held": held}
        return device_id(cookie)

    def sign_out(self, cookie):
        super().sign_out(cookie)
        with self._lock:
            self.logins.pop(cookie, None)
            for parcel in list(self.parcels.values()):
                if parcel.sender == cookie and parcel.state == "coming":
                    del self.parcels[parcel.id]
                elif parcel.to == device_id(cookie) and parcel.is_open:
                    self._end(parcel, "signedOut")

    def _on_text(self, client, message):
        if message["type"] == "HELLO":
            with self._lock:
                before = self.logins.pop(client.cookie, {"held": False})
                self.logins[client.cookie] = {
                    "name": message["name"], "kind": message["kind"],
                    "held": before["held"] or "held" in message.get("features", "").split()}
        super()._on_text(client, message)

    def _tell(self, cookie):
        with self._lock:
            for client in self._clients.values():
                if client.cookie == cookie:
                    self._pass_on(client, TEXT, {"type": "HELD"})

    def _tell_receiver(self, parcel):
        for cookie in self.logins:
            if device_id(cookie) == parcel.to:
                self._tell(cookie)

    def _end(self, parcel, state):
        if parcel.state == "coming":
            del self.parcels[parcel.id]
            return
        parcel.end(state, self.now())
        self._tell(parcel.sender)

    def look_at_the_clock(self):
        with self._lock:
            for parcel in list(self.parcels.values()):
                if not parcel.left(self.now()):
                    if parcel.state == "ready":
                        self._end(parcel, "expired")
                    else:
                        del self.parcels[parcel.id]

    # HTTP -------------------------------------------------------------------

    def _answer(self, handler):
        parts = urlsplit(handler.path)
        path = parts.path
        cookie = (re.search(r"JSESSIONID=([^;]*)", handler.headers.get("Cookie", "")) or [None, ""])[1]
        if not path.startswith(("/held", "/my-devices", "/csrf-token")) or path.startswith("/held") and self.held is None:
            return super()._answer(handler)
        size = handler.headers.get("Content-Length")
        body = handler.rfile.read(int(size or 0))
        method = handler.command
        if not cookie or cookie in self.signed_out or self.sessions is not None and cookie not in self.sessions:
            if method == "GET":
                return super()._answer(handler)
            return self._reply(handler, 403, b'{"status":403,"error":"Forbidden"}')
        if method != "GET" and handler.headers.get("X-CSRF-TOKEN") != f"token of {cookie}":
            return self._reply(handler, 403, b'{"status":403,"error":"Forbidden"}')
        if path == "/csrf-token":
            return self._reply(handler, 200, json.dumps({"token": f"token of {cookie}"}).encode())
        if path == "/my-devices":
            return self._reply(handler, 200, json.dumps(self._my_devices(cookie)).encode())
        self.asked.append((method, path))
        fault = self.fault(method, path)
        if fault == "before":
            return self._hang_up(handler)
        with self._lock:
            self._busy[cookie] += 1
        try:
            if self._busy[cookie] > MOST_AT_A_TIME:
                raise _Refused(429, "busy")
            self.look_at_the_clock()
            status, value = self._held(method, path, parse_qs(parts.query), body, size, cookie)
        except _Refused as refused:
            status, value = refused.answer
        finally:
            with self._lock:
                self._busy[cookie] -= 1
        if fault == "after":
            return self._hang_up(handler)
        raw = value if isinstance(value, bytes) else b"" if value is None else json.dumps(value).encode()
        if fault == "middle":
            handler.send_response(status)
            handler.send_header("Content-Length", str(len(raw)))
            handler.end_headers()
            handler.wfile.write(raw[:len(raw) // 2])
            return self._hang_up(handler)
        self._reply(handler, status, raw, "application/octet-stream" if isinstance(value, bytes) else "application/json")

    @staticmethod
    def _hang_up(handler):
        handler.close_connection = True
        try:
            handler.connection.shutdown(2)
        except OSError:
            pass

    def _my_devices(self, cookie):
        with self._lock:
            there = {client.cookie for client in self._clients.values()}
            devices = [
                {"id": device_id(one), "name": login["name"], "kind": login["kind"], "system": "",
                 "signedInAt": 1, "lastUsedAt": 2 + number, "connected": one in there, "current": one == cookie,
                 **({"held": True} if login["held"] and self.held is not None else {})}
                for number, (one, login) in enumerate(self.logins.items()) if one.split(".")[0] == cookie.split(".")[0]]
        devices.sort(key=lambda device: (not device["current"], not device["connected"], -device["lastUsedAt"]))
        return {"version": 1, "now": 1000, "devices": devices}

    def _held(self, method, path, query, body, size, cookie):
        if not self.held["accountBytes"]:
            raise _Refused(403, "off")
        with self._lock:
            if (method, path) == ("GET", "/held"):
                return 200, self._list(cookie)
            if (method, path) == ("POST", "/held"):
                return self._create(self._object(body), cookie)
            match = re.fullmatch(r"/held/([A-Za-z0-9_-]{22})(?:/(ready|taken|records/(\d{1,7})))?", path)
            if not match:
                raise _Refused(404, "gone")
            parcel = self.parcels.get(match[1])
            what = "records" if match[3] else match[2]
            sends = parcel is not None and parcel.sender == cookie
            receives = parcel is not None and parcel.to == device_id(cookie) and parcel.state != "coming"
            if (method, what) == ("DELETE", None):
                if sends:
                    del self.parcels[parcel.id]
                return 204, None
            if (method, what) == ("PUT", "records") and sends and parcel.state == "coming":
                return self._put(parcel, int(match[3]), body, size)
            if (method, what) == ("POST", "ready") and sends and parcel.is_open:
                return self._ready(parcel)
            if (method, what) == ("GET", "records") and receives and parcel.state == "ready":
                return self._records(parcel, int(match[3]), query)
            if (method, what) == ("POST", "taken") and receives:
                return self._taken(parcel, self._object(body))
        raise _Refused(404, "gone")

    @staticmethod
    def _object(body):
        try:
            found = json.loads(body) if len(body) <= MOST_JSON else None
        except ValueError:
            found = None
        if not isinstance(found, dict):
            raise _Refused(400, "form")
        return found

    def _used(self, user):
        return sum(parcel.held_bytes for parcel in self._open_of(user))

    def _open_of(self, user):
        return [parcel for parcel in self.parcels.values() if parcel.is_open and parcel.sender.split(".")[0] == user]

    def _spend(self, size):
        if self.traffic is not None:
            if size > self.traffic:
                raise _Refused(429, "usedUp", until="day")
            self.traffic -= size

    def _create(self, asked, cookie):
        user, limit = cookie.split(".")[0], self.held["accountBytes"]
        if (asked.keys() != {"id", "kind", "to", "note", "plainBytes"} or asked["kind"] != "device"
                or not is_b64u(asked["id"], 16) or not is_b64u(asked["to"], 16) or not is_b64u(asked["note"])
                or len(asked["note"]) > -(-MOST_NOTE * 4 // 3)
                or type(asked["plainBytes"]) is not int or not 5 <= asked["plainBytes"] < 2 ** 53):
            raise _Refused(400, "form")
        there = self.parcels.get(asked["id"])
        if there is not None:
            if there.asked != asked or there.sender != cookie:
                raise _Refused(409, "exists")
            return 200, {"received": len(there.records), "records": there.count}
        receiver = next((login for one, login in self.logins.items()
                         if device_id(one) == asked["to"] and one.split(".")[0] == user), None)
        if receiver is None:
            raise _Refused(404, "noDevice")
        if not receiver["held"]:
            raise _Refused(409, "cannotTake")
        parcel = Parcel(asked, cookie, self.now())
        if parcel.held_bytes > limit:
            raise _Refused(413, "tooLarge")
        if len(self._open_of(user)) >= MOST_PARCELS:
            raise _Refused(429, "tooMany")
        if self._used(user) + parcel.held_bytes > limit:
            raise _Refused(429, "full", usedBytes=self._used(user))
        if self.disk_full:
            raise _Refused(507, "serverFull")
        if self.traffic is not None and parcel.held_bytes > self.traffic:
            raise _Refused(429, "usedUp", until="day")
        self.parcels[parcel.id] = parcel
        return 201, {"received": 0, "records": parcel.count}

    def _put(self, parcel, number, body, size):
        there = len(parcel.records)
        if size is None:
            raise _Refused(411, "form")
        if number != there:
            raise _Refused(409, "other", received=there)
        records = []
        while body and len(records) < MOST_RECORDS and number + len(records) < parcel.count:
            length = parcel.size(number + len(records))
            if len(body) < length:
                break
            records.append(body[:length])
            body = body[length:]
        if body or not records:
            raise _Refused(400, "form")
        self._spend(sum(map(len, records)))
        parcel.records += records
        parcel.since = self.now()
        return 200, {"received": len(parcel.records)}

    def _ready(self, parcel):
        if len(parcel.records) != parcel.count:
            raise _Refused(409, "other", received=len(parcel.records))
        if parcel.state == "coming":
            parcel.state, parcel.since = "ready", self.now()
            self._tell_receiver(parcel)
        return 204, None

    def _records(self, parcel, number, query):
        count = query.get("count", ["1"])[0]
        if number >= parcel.count or count not in map(str, range(1, MOST_RECORDS + 1)):
            raise _Refused(400, "form")
        answer = b"".join(parcel.records[number:number + int(count)])
        self._spend(len(answer))
        return 200, answer

    def _taken(self, parcel, said):
        if said.keys() != {"result"} or said["result"] not in ENDS:
            raise _Refused(400, "form")
        if parcel.state == "ready":
            self._end(parcel, said["result"])
        return 204, None

    def _list(self, cookie):
        now, own = self.now(), device_id(cookie)
        return {
            **({} if self.traffic is None or self.traffic >= PIECE + OVERHEAD else {"usedUp": "day"}),
            "forMe": [
                {"id": parcel.id, "kind": "device", "note": parcel.asked["note"], "plainBytes": parcel.plain_bytes,
                 "secondsLeft": parcel.left(now)}
                for parcel in self.parcels.values() if parcel.to == own and parcel.state == "ready"],
            "mine": [
                {"id": parcel.id, "kind": "device", "to": parcel.to, "note": parcel.asked["note"],
                 "plainBytes": parcel.plain_bytes, "received": len(parcel.records), "state": parcel.state,
                 "secondsLeft": parcel.left(now)}
                for parcel in self.parcels.values() if parcel.sender == cookie],
            "inboxes": [], "usedBytes": self._used(cookie.split(".")[0]), "accountBytes": self.held["accountBytes"]}


if __name__ == "__main__":
    server = FakeHeldServer(int(sys.argv[1]) if len(sys.argv) > 1 else 8080, "0.0.0.0")
    print(f"Files that the server keeps on {server.url}")
    server._http.serve_forever()
