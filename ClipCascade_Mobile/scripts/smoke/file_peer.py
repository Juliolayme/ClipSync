"""A computer that sends files to the phone and takes files from it, written
from docs/v1/FILE_SHARE.md and NEXT3.md without the code of the app, and the
part of the server that brings the two together. Everything else goes to the real server.
"""
import base64
import hashlib
import hmac
import json
import queue
import socket
import struct
import threading
import time
import uuid

from Crypto.Cipher import AES

CHUNK = 256 * 1024
START, DATA, END, ALL_SENT, PROGRESS, ALL_SAVED, LIST = range(1, 8)
FEATURES = "resume folders"
# Neither side hears anything for so long: the line is broken. Also at once when the phone is back under a new id.
SILENCE, SILENCE_OF_A_NEW_ID = 30, 3


def read_exactly(connection, count):
    data = b""
    while len(data) < count:
        part = connection.recv(count - len(data))
        if not part:
            raise ConnectionError("closed")
        data += part
    return data


def pass_on(connection, head, port):
    """To the real server, with everything that follows on this connection."""
    with socket.create_connection(("127.0.0.1", port)) as real:
        real.sendall(head)

        def copy(source, target):
            try:
                while data := source.recv(65536):
                    target.sendall(data)
                target.shutdown(socket.SHUT_WR)
            except OSError:
                pass

        back = threading.Thread(target=copy, args=(real, connection), daemon=True)
        back.start()
        copy(connection, real)
        back.join()


def hkdf(key, salt, info):
    return hmac.digest(hmac.digest(salt or bytes(32), key, "sha256"), info.encode() + b"\1", "sha256")


class Records:
    def __init__(self, secret, transfer, way, direction):
        self.key = hkdf(secret, transfer.bytes, f"clipcascade files {way} {direction} v1")
        self.count = 0

    def _cipher(self):
        self.count += 1
        return AES.new(self.key, AES.MODE_GCM, nonce=struct.pack(">IQ", 0, self.count - 1))

    def seal(self, kind, content=b""):
        return b"".join(self._cipher().encrypt_and_digest(bytes([kind]) + content))

    def open(self, sealed):
        plain = self._cipher().decrypt_and_verify(sealed[:-16], sealed[-16:])
        return plain[0], plain[1:]


class Tcp:
    way = "tcp"

    def __init__(self, connection):
        self.connection = connection

    def send(self, record):
        self.connection.sendall(struct.pack(">I", len(record)) + record)

    def close(self):
        try:
            self.connection.shutdown(socket.SHUT_RDWR)  # Closing alone does not wake up who is sending.
        except OSError:
            pass
        self.connection.close()

    def receive(self):
        return read_exactly(self.connection, struct.unpack(">I", read_exactly(self.connection, 4))[0])


class Broken(Exception):
    """The line, not the transfer."""


class Ended(Exception):
    """The phone says why."""


class Computer:
    """Also plays the server: `phone` is the WebSocket of the phone, if there is one."""

    def __init__(self, port, server, shared_key, address="10.0.2.2"):
        self.server, self.address = server, address
        self.key = hkdf(shared_key, b"", "clipcascade files signal v1")
        self.id, self.phone_id, self.phone, self.phone_name = str(uuid.uuid4()), None, None, None
        self.messages, self.relayed, self.writing = queue.Queue(), {}, threading.Lock()
        self.features = FEATURES  # empty for an older app
        self.passes_words = True  # False for an older server
        self.phone_features, self.log, self.sessions = "", [], []
        self.hurry = threading.Event()
        # The transfer from the phone that goes on here, and those that have ended well: (secret, number of files).
        self.taking, self.taken, self.deciding = None, {}, threading.Lock()
        listener = socket.create_server(("0.0.0.0", port))
        threading.Thread(target=self._serve, args=(listener,), daemon=True).start()

    # The server's part

    def _serve(self, listener):
        while True:
            connection, _ = listener.accept()
            threading.Thread(target=self._answer, args=(connection,), daemon=True).start()

    def _answer(self, connection):
        try:
            head = b""
            while b"\r\n\r\n" not in head:
                part = connection.recv(4096)
                if not part:
                    return
                head += part
            if not head.startswith(b"GET /file"):
                pass_on(connection, head, self.server)
                return
            # The phone keeps this connection for its next request.
            while head.startswith(b"GET /file-sharing "):
                answer = b'{"version":1,"relayLimitBytes":104857600}'
                connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(answer) + answer)
                head = b""
                while b"\r\n\r\n" not in head:
                    head += read_exactly(connection, 1)
            if head.startswith(b"GET /filesharing "):  # Anything else the phone asks again on another connection.
                self._web_socket(connection, head)
        except OSError:
            pass
        finally:
            connection.close()

    def _web_socket(self, connection, head):
        key = next(line.split(b":", 1)[1].strip() for line in head.split(b"\r\n") if line.lower().startswith(b"sec-websocket-key:"))
        accept = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
        connection.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
        while True:
            first, second = read_exactly(connection, 2)
            length = second & 127
            if length > 125:
                length = int.from_bytes(read_exactly(connection, 2 if length == 126 else 8), "big")
            mask = read_exactly(connection, 4)
            data = read_exactly(connection, length)
            pad = (mask * (length // 4 + 1))[:length]
            data = (int.from_bytes(data, "big") ^ int.from_bytes(pad, "big")).to_bytes(length, "big")
            kind = first & 15
            if kind == 8:  # a connection that only breaks off does not count as gone
                if self.phone is connection:
                    self.phone = None
                return
            if kind == 9:
                self._frame(connection, 10, data)
            elif kind == 2:
                assert data[:16] == uuid.UUID(self.id).bytes
                self.relayed_for(data[16:32]).put(data[32:])
            elif kind == 1:
                self._message(connection, json.loads(data))

    def relayed_for(self, session):
        return self.relayed.setdefault(session, queue.Queue())

    def _frame(self, connection, kind, data):
        size = len(data)
        length = bytes([size]) if size < 126 else b"\x7e" + struct.pack(">H", size) if size < 65536 else b"\x7f" + struct.pack(">Q", size)
        with self.writing:
            connection.sendall(bytes([128 | kind]) + length + data)

    def _message(self, connection, message):
        if message["type"] == "HELLO":
            self.phone_id, self.phone, self.phone_name = str(uuid.uuid4()), connection, message["name"]
            self.log.append(f"{time.strftime('%H:%M:%S')} the phone is there under a new id")
            self.phone_features, self.phone_kind = message.get("features", ""), message["kind"]
            self._frame(connection, 1, json.dumps({"type": "WELCOME", "id": self.phone_id}).encode())
            self.announce()
        elif message["type"] == "MESSAGE":
            assert message["to"] == self.id and list(message["body"]) == ["sealed"], message
            sealed = base64.b64decode(message["body"]["sealed"])
            cipher = AES.new(self.key, AES.MODE_GCM, nonce=sealed[:12])
            cipher.update(f"{self.phone_id}|{self.id}".encode())
            self.take(json.loads(cipher.decrypt_and_verify(sealed[12:-16], sealed[-16:])))

    def take(self, message):
        """Something the phone says. Asked about a transfer that nobody waits for any more, the computer answers at once."""
        with self.deciding:
            if message["op"] != "resume" or message["transfer"] == self.taking:
                self.messages.put(message)
                return
        transfer, session = uuid.UUID(message["transfer"]), uuid.UUID(message["as"])
        if str(transfer) not in self.taken:
            self.tell(op="cancel", transfer=str(transfer), reason="error")
            return
        # Everything was saved, and only the word of it got lost.
        secret, count = self.taken[str(transfer)]
        if message["proof"] == self._proof(secret, b"resume", transfer, session):
            self.log.append(f"{time.strftime('%H:%M:%S')} asked again, all was saved")
            self.tell(op="resumed", transfer=str(transfer), **{"as": str(session)}, index=count, offset=0, done=True,
                      proof=self._proof(secret, b"resumed", transfer, session, count, 0), addresses=[], port=0)

    def _has_taken(self, transfer, secret, count):
        """All is saved. What the phone still asks about it is answered by take()."""
        with self.deciding:
            self.taking, self.taken[str(transfer)] = None, (secret, count)
            others = []
            while not self.messages.empty():
                if (message := self.messages.get_nowait())["op"] != "resume":
                    others.append(message)
            for message in others:
                self.messages.put(message)

    def announce(self):
        devices = [{"id": self.id, "name": "Máy tính thử", "kind": "windows", "features": self.features},
                   {"id": self.phone_id, "name": self.phone_name, "kind": self.phone_kind, "features": self.phone_features}]
        for device in devices:
            if not self.passes_words or not device["features"]:
                del device["features"]
        self._frame(self.phone, 1, json.dumps({"type": "DEVICES", "devices": devices}).encode())

    # The computer's part

    def tell(self, **body):
        cipher = AES.new(self.key, AES.MODE_GCM, nonce=(nonce := uuid.uuid4().bytes[:12]))
        cipher.update(f"{self.id}|{self.phone_id}".encode())
        sealed = nonce + b"".join(cipher.encrypt_and_digest(json.dumps(body).encode()))
        self._frame(self.phone, 1, json.dumps({"type": "MESSAGE", "from": self.id, "body": {"sealed": base64.b64encode(sealed).decode()}}).encode())

    def hear(self, op, timeout=30):
        message = self.messages.get(timeout=timeout)
        assert message["op"] == op, message
        return message

    def _meet(self, listener, secret, transfer, other_role, timeout=15):
        """The phone connects to this computer; the other way round the emulator is out of reach."""
        listener.settimeout(timeout)
        connection, _ = listener.accept()
        connection.settimeout(60)
        proof = hmac.digest(secret, b"connect" + transfer.bytes + bytes([other_role]), "sha256")
        assert read_exactly(connection, 54) == b"CCFS1" + transfer.bytes + bytes([other_role]) + proof
        connection.sendall(hmac.digest(secret, b"accept" + transfer.bytes + bytes([other_role]), "sha256"))
        return Tcp(connection)

    def _accept(self, listener, secret, session, other_role, timeout=8):
        """A proven connection for this session, or None when none comes in time."""
        try:
            return self._meet(listener, secret, session, other_role, timeout)
        except (OSError, AssertionError):
            return None

    @staticmethod
    def _proof(secret, word, transfer, session, *numbers):
        return base64.b64encode(hmac.digest(
            secret, word + transfer.bytes + session.bytes + b"".join(struct.pack(">q", number) for number in numbers), "sha256")).decode()

    def send(self, files, relay=False, slow_after=None, folder=None, pace=None):
        """`files` is [(name, bytes)]; with `folder`, its name, the names are paths. Returns 'saved', or why the
        phone did not take them. After `slow_after` bytes only one piece follows every 10 seconds until `hurry` is set, because the
        screen of the emulator cannot be read while numbers change all the time. `pace` is the wait after each piece.
        When the line breaks, it goes on over another one."""
        transfer, secret = uuid.uuid4(), hashlib.sha256(uuid.uuid4().bytes).digest()
        listener = socket.create_server(("0.0.0.0", 0))
        what = {"files": [{"name": name, "size": len(data)} for name, data in files]}
        if folder:
            what = {"files": [], "list": {"count": len(files), "bytes": sum(len(data) for _, data in files), "name": folder, "folders": 1}}
        self.tell(op="offer", transfer=str(transfer), secret=base64.b64encode(secret).decode(), addresses=[self.address],
                  port=0 if relay else listener.getsockname()[1], **what)
        answer = self.messages.get(timeout=30)
        if answer["op"] == "decline":
            return answer["reason"]
        assert answer["op"] == "accept" and answer["transfer"] == str(transfer), answer
        if relay:
            self.tell(op="relay", transfer=str(transfer))
            carrier = Relay(self, transfer)
        else:
            carrier = self._meet(listener, secret, transfer, other_role=2)
        listener.close()
        session, index, offset = transfer, -1 if folder else 0, 0
        self.sessions, self.log = [str(transfer)], []
        self.hurry.clear()
        try:
            while True:
                try:
                    self._send_over(carrier, secret, session, files, index, offset, slow_after, pace)
                    return "saved"
                except (Broken, OSError) as error:
                    self.log.append(f"{time.strftime('%H:%M:%S')} broken: {error}")
                    if "resume" not in self.phone_features:
                        raise
                    found = self._resume_sending(transfer, secret, relay)
                    if found is None:
                        return "saved"
                    carrier, session, index, offset = found
                    self.log.append(f"{time.strftime('%H:%M:%S')} goes on at {index}, {offset} by {carrier.way}")
        except Ended as end:
            return str(end)

    def _said(self, op=None):
        """What the phone has said, if anything. A cancel ends everything."""
        try:
            message = self.messages.get_nowait()
        except queue.Empty:
            return None
        if message["op"] == "cancel":
            raise Ended(message["reason"])
        return message if message["op"] == op else None

    def _resume_sending(self, transfer, secret, relay):
        end = time.time() + 600
        while time.time() < end:
            session = uuid.uuid4()
            listener = socket.create_server(("0.0.0.0", 0))
            try:
                self.tell(op="resume", transfer=str(transfer), **{"as": str(session)}, proof=self._proof(secret, b"resume", transfer, session),
                          addresses=[self.address], port=0 if relay else listener.getsockname()[1])
            except (OSError, AttributeError):
                pass  # the phone is not there
            answer, until = None, time.time() + 3
            while time.time() < until and not answer:
                answer = self._said("resumed")
                if answer and answer["as"] != str(session):
                    answer = None
                time.sleep(0.02)
            if answer:
                index, offset = answer["index"], answer["offset"]
                assert answer["transfer"] == str(transfer) and answer["proof"] == self._proof(secret, b"resumed", transfer, session, index, offset)
                self.sessions.append(str(session))
                if answer.get("done"):
                    return None
                carrier = None if relay else self._accept(listener, secret, session, 2)
                if not carrier and (relay or self.relays):
                    self.tell(op="relay", transfer=str(session))
                    carrier = Relay(self, session)
                if carrier:
                    listener.close()
                    return carrier, session, index, offset
            listener.close()
        raise Ended("the phone did not come back")

    relays = True

    def _send_over(self, carrier, secret, session, files, index, offset, slow_after, pace):
        out, back = (Records(secret, session, carrier.way, direction) for direction in ("data", "back"))
        sizes = [len(data) for _, data in files]
        sent = sum(sizes[:max(0, index)]) + offset
        written, saved, broken, heard = [sent], threading.Event(), threading.Event(), [time.time()]
        phone_id = self.phone_id

        def listen():
            try:
                while not saved.is_set():
                    kind, content = back.open(carrier.receive())
                    heard[0] = time.time()
                    if kind == ALL_SAVED:
                        saved.set()
                    else:
                        assert kind == PROGRESS
                        written[0] = int.from_bytes(content, "big")
            except (OSError, Broken):
                broken.set()

        def check():
            if saved.is_set():
                return
            if self._said() is None and broken.is_set():
                # The reason may still be on its way.
                time.sleep(0.5)
                self._said()
                raise Broken("closed")
            if time.time() - heard[0] > (SILENCE if self.phone_id == phone_id else SILENCE_OF_A_NEW_ID):
                raise Broken("silent")

        def watch():
            """Sending itself may be what hangs."""
            while not saved.is_set() and not broken.wait(0.5):
                if sent > written[0] and time.time() - heard[0] > 2 + (SILENCE if self.phone_id == phone_id else SILENCE_OF_A_NEW_ID):
                    carrier.close()
                    return

        threading.Thread(target=listen, daemon=True).start()
        threading.Thread(target=watch, daemon=True).start()
        try:
            if index < 0:
                entries = [[name, len(data)] for name, data in files]
                for start in range(0, len(entries), 1000):
                    carrier.send(out.seal(LIST, json.dumps(entries[start:start + 1000], ensure_ascii=False).encode()))
            for number in range(max(0, index), len(files)):
                data = files[number][1]
                begin = offset if number == index else 0
                carrier.send(out.seal(START, json.dumps({"index": number, **({"offset": begin} if begin else {})}).encode()))
                for start in range(begin, len(data), CHUNK):
                    part = data[start:start + CHUNK]
                    while sent + len(part) - written[0] > 4 * 1024 * 1024:
                        time.sleep(0.01)
                        check()
                    heard[0] = max(heard[0], time.time() - 1) if sent == written[0] else heard[0]
                    carrier.send(out.seal(DATA, part))
                    sent += len(part)
                    if pace:
                        time.sleep(pace)
                    if slow_after is not None and sent >= slow_after:
                        until = time.time() + 10
                        while time.time() < until and not self.hurry.is_set():
                            time.sleep(0.05)
                            heard[0] = time.time()
                            check()
                check()
                carrier.send(out.seal(END, hashlib.sha256(data).digest()))
            carrier.send(out.seal(ALL_SENT))
            while not saved.wait(0.02):
                check()
        finally:
            carrier.close()
        if written[0] != sent or sent != sum(sizes):
            raise RuntimeError(f"the phone wrote {written[0]} of {sent} bytes")

    def receive(self, timeout=60, pace=None, slow_after=None):
        """Takes the next offer of the phone. Returns [(name, bytes)]. `pace` and `slow_after` are those of send().
        When the line breaks, it goes on over another one."""
        self.hurry.clear()
        offer = self.hear("offer", timeout)
        transfer, secret = uuid.UUID(offer["transfer"]), base64.b64decode(offer["secret"])
        self.taking = str(transfer)
        try:
            return self._receive(offer, transfer, secret, pace, slow_after)
        finally:
            self.taking = None

    def _receive(self, offer, transfer, secret, pace, slow_after):
        listener = socket.create_server(("0.0.0.0", 0))
        self.tell(op="accept", transfer=str(transfer), addresses=[self.address], port=listener.getsockname()[1])
        carrier, session = self._meet(listener, secret, transfer, other_role=1), transfer
        self.sessions, self.log, self.offered = [str(transfer)], [], offer
        # What has arrived: finished files, and the one that is under way.
        state = {"list": None if "list" in offer else [(file["name"], file["size"]) for file in offer["files"]],
                 "files": [], "open": None, "total": 0}
        while True:
            try:
                self._receive_over(carrier, secret, session, state, offer, pace, slow_after)
                return state["files"]
            except (Broken, OSError) as error:
                self.log.append(f"{time.strftime('%H:%M:%S')} broken: {error}")
                carrier.close()
                if state["list"] is None:
                    state.pop("part", None)
            carrier, session = self._resume_receiving(transfer, secret, state)
            self.log.append(f"{time.strftime('%H:%M:%S')} goes on at {len(state['files'])} by {carrier.way}")

    question = None

    def _resume_receiving(self, transfer, secret, state):
        end = time.time() + 600
        while time.time() < end:
            # Only the newest question still waits for an answer.
            message, self.question = self.question, None
            while newer := self._said("resume"):
                message = newer
            if message is None:
                time.sleep(0.02)
                continue
            session = uuid.UUID(message["as"])
            assert message["transfer"] == str(transfer) and str(session) not in self.sessions, "a session was used twice"
            assert message["proof"] == self._proof(secret, b"resume", transfer, session)
            self.sessions.append(str(session))
            index = -1 if state["list"] is None else len(state["files"])
            offset = len(state["open"]) if state["open"] is not None else 0
            with socket.create_server(("0.0.0.0", 0)) as listener:
                try:
                    self.tell(op="resumed", transfer=str(transfer), **{"as": str(session)}, index=index, offset=offset,
                              proof=self._proof(secret, b"resumed", transfer, session, index, offset),
                              addresses=[self.address], port=listener.getsockname()[1])
                except (OSError, AttributeError):
                    continue  # the phone has gone once more, and asks again
                carrier = self._accept(listener, secret, session, 1, timeout=3)
            if carrier:
                return carrier, session
        raise Ended("the phone did not come back")

    def _receive_over(self, carrier, secret, session, state, offer, pace, slow_after):
        records, back = (Records(secret, session, carrier.way, direction) for direction in ("data", "back"))
        arrived = queue.Queue()

        def listen():
            try:
                while True:
                    arrived.put(carrier.receive())
            except (OSError, Broken) as error:
                arrived.put(error)

        threading.Thread(target=listen, daemon=True).start()
        started, heard = False, time.time()
        while True:
            try:
                record = arrived.get(timeout=0.1)
                heard = time.time()
            except queue.Empty:
                # The phone asks where to go on, which says that this line is gone.
                self.question = self._said("resume")
                if self.question or time.time() - heard > SILENCE:
                    raise Broken("the phone asked" if self.question else "silent")
                continue
            if isinstance(record, Exception):
                raise Broken("closed")
            kind, content = records.open(record)
            files = state["files"]
            if kind == LIST:
                state["part"] = state.get("part", []) + [tuple(entry) for entry in json.loads(content)]
                assert state["list"] is None and len(content) <= CHUNK
                if len(state["part"]) == offer["list"]["count"]:
                    state["list"] = state.pop("part")
                    assert sum(size for _, size in state["list"]) == offer["list"]["bytes"]
            elif kind == START:
                offset = len(state["open"]) if state["open"] is not None else 0
                assert not started and json.loads(content) == {"index": len(files), **({"offset": offset} if offset else {})}
                started, state["open"] = True, state["open"] if state["open"] is not None else bytearray()
            elif kind == DATA:
                assert started
                state["open"].extend(content)
                state["total"] += len(content)
                if pace:
                    time.sleep(pace)
                if slow_after is not None and state["total"] >= slow_after:
                    until = time.time() + 10
                    while time.time() < until and not self.hurry.is_set():
                        time.sleep(0.05)
                        self.question = self._said("resume")
                        if self.question:
                            raise Broken("the phone asked")
                    heard = time.time()
            elif kind == END:
                name, size = state["list"][len(files)]
                assert started and content == hashlib.sha256(state["open"]).digest() and len(state["open"]) == size
                files.append((name, bytes(state["open"])))
                started, state["open"] = False, None
            if kind in (DATA, END):
                carrier.send(back.seal(PROGRESS, struct.pack(">Q", state["total"])))
            if kind == ALL_SENT:
                assert len(files) == len(state["list"])
                self._has_taken(uuid.UUID(offer["transfer"]), secret, len(files))
                self.last_word(carrier, back.seal(ALL_SAVED))
                return


    @staticmethod
    def last_word(carrier, record):
        """Whether or not the phone hears it: everything is here."""
        try:
            carrier.send(record)
        except (OSError, Broken):
            pass


class Relay:
    way = "relay"

    def __init__(self, computer, transfer):
        self.computer, self.phone = computer, computer.phone
        self.session = transfer.bytes
        self.ids = uuid.UUID(computer.id).bytes + transfer.bytes

    def send(self, record):
        if self.computer.phone is not self.phone:
            raise Broken("the phone is not there any more")
        self.computer._frame(self.phone, 2, self.ids + record)

    def receive(self):
        while self.computer.phone is self.phone:
            try:
                return self.computer.relayed_for(self.session).get(timeout=0.2)
            except queue.Empty:
                pass
        raise Broken("the phone is not there any more")

    def close(self):
        pass
