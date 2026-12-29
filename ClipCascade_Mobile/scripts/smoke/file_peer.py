"""A computer that sends files to the phone and takes files from it, written
from docs/v1/FILE_SHARE.md without the code of the app, and the part of the
server that brings the two together. Everything else goes to the real server.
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
START, DATA, END, ALL_SENT, PROGRESS, ALL_SAVED = range(1, 7)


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

    def receive(self):
        return read_exactly(self.connection, struct.unpack(">I", read_exactly(self.connection, 4))[0])


class Computer:
    """Also plays the server: `phone` is the WebSocket of the phone, if there is one."""

    def __init__(self, port, server, shared_key, address="10.0.2.2"):
        self.server, self.address = server, address
        self.key = hkdf(shared_key, b"", "clipcascade files signal v1")
        self.id, self.phone_id, self.phone, self.phone_name = str(uuid.uuid4()), None, None, None
        self.messages, self.relayed, self.writing = queue.Queue(), queue.Queue(), threading.Lock()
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
                self.relayed.put(data[32:])
            elif kind == 1:
                self._message(connection, json.loads(data))

    def _frame(self, connection, kind, data):
        size = len(data)
        length = bytes([size]) if size < 126 else b"\x7e" + struct.pack(">H", size) if size < 65536 else b"\x7f" + struct.pack(">Q", size)
        with self.writing:
            connection.sendall(bytes([128 | kind]) + length + data)

    def _message(self, connection, message):
        if message["type"] == "HELLO":
            self.phone_id, self.phone, self.phone_name = str(uuid.uuid4()), connection, message["name"]
            devices = [{"id": self.id, "name": "Máy tính thử", "kind": "windows"},
                       {"id": self.phone_id, "name": message["name"], "kind": message["kind"]}]
            for answer in ({"type": "WELCOME", "id": self.phone_id}, {"type": "DEVICES", "devices": devices}):
                self._frame(connection, 1, json.dumps(answer).encode())
        elif message["type"] == "MESSAGE":
            assert message["to"] == self.id and list(message["body"]) == ["sealed"], message
            sealed = base64.b64decode(message["body"]["sealed"])
            cipher = AES.new(self.key, AES.MODE_GCM, nonce=sealed[:12])
            cipher.update(f"{self.phone_id}|{self.id}".encode())
            self.messages.put(json.loads(cipher.decrypt_and_verify(sealed[12:-16], sealed[-16:])))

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

    def _meet(self, listener, secret, transfer, other_role):
        """The phone connects to this computer; the other way round the emulator is out of reach."""
        listener.settimeout(15)
        connection, _ = listener.accept()
        connection.settimeout(40)
        proof = hmac.digest(secret, b"connect" + transfer.bytes + bytes([other_role]), "sha256")
        assert read_exactly(connection, 54) == b"CCFS1" + transfer.bytes + bytes([other_role]) + proof
        connection.sendall(hmac.digest(secret, b"accept" + transfer.bytes + bytes([other_role]), "sha256"))
        return Tcp(connection)

    def send(self, files, relay=False, slow_after=None):
        """`files` is [(name, bytes)]. Returns 'saved', or why the phone did not take them.
        After `slow_after` bytes only one piece follows every 10 seconds, because
        the screen of the emulator cannot be read while numbers change all the time."""
        transfer, secret = uuid.uuid4(), hashlib.sha256(uuid.uuid4().bytes).digest()
        listener = socket.create_server(("0.0.0.0", 0))
        self.tell(op="offer", transfer=str(transfer), secret=base64.b64encode(secret).decode(), addresses=[self.address],
                  files=[{"name": name, "size": len(data)} for name, data in files], port=0 if relay else listener.getsockname()[1])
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
        out, back = (Records(secret, transfer, carrier.way, direction) for direction in ("data", "back"))
        written, saved = [0], threading.Event()

        def listen():
            while not saved.is_set():
                kind, content = back.open(carrier.receive())
                if kind == ALL_SAVED:
                    saved.set()
                else:
                    assert kind == PROGRESS
                    written[0] = int.from_bytes(content, "big")

        threading.Thread(target=listen, daemon=True).start()
        sent = 0
        for index, (_, data) in enumerate(files):
            carrier.send(out.seal(START, json.dumps({"index": index}).encode()))
            for start in range(0, len(data), CHUNK):
                part = data[start:start + CHUNK]
                while sent + len(part) - written[0] > 4 * 1024 * 1024:
                    time.sleep(0.01)
                    if not self.messages.empty():
                        return self.hear("cancel")["reason"]
                carrier.send(out.seal(DATA, part))
                sent += len(part)
                if slow_after is not None and sent >= slow_after:
                    try:
                        return self.hear("cancel", 10)["reason"]
                    except queue.Empty:
                        pass
            carrier.send(out.seal(END, hashlib.sha256(data).digest()))
        carrier.send(out.seal(ALL_SENT))
        if not saved.wait(30) or written[0] != sent:
            raise RuntimeError(f"the phone wrote {written[0]} of {sent} bytes")
        return "saved"

    def receive(self, timeout=60):
        """Takes the next offer of the phone. Returns [(name, bytes)]."""
        offer = self.hear("offer", timeout)
        transfer, secret = uuid.UUID(offer["transfer"]), base64.b64decode(offer["secret"])
        listener = socket.create_server(("0.0.0.0", 0))
        self.tell(op="accept", transfer=str(transfer), addresses=[self.address], port=listener.getsockname()[1])
        carrier = self._meet(listener, secret, transfer, other_role=1)
        records, back = (Records(secret, transfer, "tcp", direction) for direction in ("data", "back"))
        files, total = [], 0
        while True:
            kind, content = records.open(carrier.receive())
            if kind == START:
                assert json.loads(content) == {"index": len(files)}
                files.append((offer["files"][len(files)]["name"], bytearray()))
            elif kind == DATA:
                files[-1][1].extend(content)
                total += len(content)
            elif kind == END:
                assert content == hashlib.sha256(files[-1][1]).digest() and len(files[-1][1]) == offer["files"][len(files) - 1]["size"]
            if kind in (DATA, END):
                carrier.send(back.seal(PROGRESS, struct.pack(">Q", total)))
            if kind == ALL_SENT:
                carrier.send(back.seal(ALL_SAVED))
                assert len(files) == len(offer["files"])
                return [(name, bytes(data)) for name, data in files]


class Relay:
    way = "relay"

    def __init__(self, computer, transfer):
        self.computer = computer
        self.ids = uuid.UUID(computer.id).bytes + transfer.bytes

    def send(self, record):
        self.computer._frame(self.computer.phone, 2, self.ids + record)

    def receive(self):
        return self.computer.relayed.get()
