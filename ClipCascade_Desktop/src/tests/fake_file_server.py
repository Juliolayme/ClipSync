"""A small stand-in for the server's file sharing, following docs/v1/FILE_SHARE.md. Standard library only.

The session cookie is the user: everyone with the same JSESSIONID is one user, and "lan.phone" is a device
of "lan" with a session of its own.
Tests set the attributes of FakeFileServer to make it misbehave. To try a
client by hand:

    python fake_file_server.py 8080
"""
import base64
import hashlib
import http.server
import json
import re
import struct
import sys
import threading
import unicodedata
import uuid

KINDS = ("windows", "mac", "linux", "android")
MAX_TEXT, MAX_BINARY = 64 * 1024, 300 * 1024
TEXT, BINARY, CLOSE, PING, PONG = 1, 2, 8, 9, 10


class _Client:
    def __init__(self, handler, user):
        self.handler, self.user = handler, user
        self.id = str(uuid.uuid4())
        self.name = self.kind = self.session = None
        self.features = ""
        self._lock = threading.Lock()

    def send(self, opcode, payload):
        if isinstance(payload, dict):
            payload = json.dumps(payload).encode()
        size = len(payload)
        head = bytes([0x80 | opcode]) + (
            bytes([size]) if size < 126 else struct.pack(">BH", 126, size) if size < 65536
            else struct.pack(">BQ", 127, size))
        with self._lock:
            self.handler.wfile.write(head + payload)

    def read(self):
        """One whole message as (opcode, payload)."""
        message, kind = b"", None
        while True:
            first, second = self._exactly(2)
            size = second & 0x7F
            if size == 126:
                size, = struct.unpack(">H", self._exactly(2))
            elif size == 127:
                size, = struct.unpack(">Q", self._exactly(8))
            if size > MAX_BINARY:
                raise ConnectionError("Message too large")
            mask, data = self._exactly(4), self._exactly(size)
            repeated = (mask * (size // 4 + 1))[:size]
            data = (int.from_bytes(data, "big") ^ int.from_bytes(repeated, "big")).to_bytes(size, "big")
            opcode = first & 0x0F
            if opcode >= CLOSE:
                return opcode, data
            kind, message = kind or opcode, message + data
            if first & 0x80:
                return kind, message

    def _exactly(self, size):
        data = self.handler.rfile.read(size)
        if len(data) < size:
            raise ConnectionError("The client is gone")
        return data


class FakeFileServer:
    def __init__(self, port=0, address="127.0.0.1"):
        self.relay_limit = 100 * 1024 * 1024
        self.old = False  # A server without the feature: 404, or its sign-in page with old = "login".
        self.passes_features = True  # Whether devices hear what the others can do; not from a server before 3.12.
        self.sessions = None  # The cookies that are signed in; None accepts every one.
        self.signed_out = set()  # Cookies. "lan.phone" is one device of the user "lan".
        self.knows_signing_out = True  # Whether the others are told; not from a server before 3.13.
        self.messages = []  # What was passed on: (from name, to name, body).
        self.protection = None  # What /account-protection says; None for a server that does not know it.
        self.on_frame = lambda sender, sealed: [sealed]  # What the relay makes of a record.
        self.relayed = {}  # Transfer id: bytes of records.
        self.used_up = False  # Whether the account may pass on nothing more today.
        self.refused = set()  # Transfer ids.
        self._clients = {}
        self._lock = threading.RLock()

        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            disable_nagle_algorithm = True

            def _serve(self):
                fake._answer(self)

            do_GET = do_POST = do_PUT = do_DELETE = _serve

            def log_message(self, *args):
                pass

        class Server(http.server.ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request, client_address):
                pass  # Clients that go away are part of the tests.

        self._http = Server((address, port), Handler)
        self.url = f"http://{address}:{self._http.server_port}"
        self._thread = threading.Thread(target=self._http.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self.drop_all()
        self._http.shutdown()
        self._http.server_close()

    def drop_all(self):
        """Cut every connection, as when the server restarts."""
        with self._lock:
            clients = list(self._clients.values())
        for client in clients:
            self._cut(client)

    def drop(self, name):
        """Cut one device's connection, as when its network fails."""
        with self._lock:
            client = next(client for client in self._clients.values() if client.name == name)
        self._cut(client)

    def sign_out(self, cookie):
        """As somebody does with this device on another one."""
        self.signed_out.add(cookie)
        with self._lock:
            clients = list(self._clients.values())
        for client in clients:
            if client.cookie == cookie:
                for other in clients:
                    if self.knows_signing_out and other.user == client.user and other.cookie != cookie:
                        self._pass_on(other, TEXT, {"type": "SIGNED_OUT", "id": client.id})
                self._pass_on(client, CLOSE, struct.pack("!H", 1008) + b"Session revoked")

    @staticmethod
    def _cut(client):
        try:
            client.handler.connection.shutdown(2)
        except OSError:
            pass

    def info(self):
        return {"version": 1, "relayLimitBytes": self.relay_limit}

    # HTTP -------------------------------------------------------------------

    def _answer(self, handler):
        user = re.search(r"JSESSIONID=([^;]*)", handler.headers.get("Cookie", ""))
        signed_in = (user is not None and user[1] and user[1] not in self.signed_out
                     and (self.sessions is None or user[1] in self.sessions))
        if handler.path.startswith("/login"):
            self._reply(handler, 200, b"<html>sign in</html>", "text/html")
        elif not signed_in or self.old == "login" and handler.path != "/server-mode":
            handler.send_response(302)
            handler.send_header("Location", "/login")
            handler.send_header("Content-Length", "0")
            handler.end_headers()
        elif handler.path == "/server-mode":
            self._reply(handler, 200, b'{"mode":"P2S"}')
        elif self.old:
            self._reply(handler, 404, b"")
        elif handler.path == "/account-protection" and self.protection:
            self._reply(handler, 200, json.dumps(self.protection).encode())
        elif handler.path == "/file-sharing":
            self._reply(handler, 200, json.dumps(self.info()).encode())
        elif handler.path == "/filesharing" and handler.headers.get("Upgrade", "").lower() == "websocket":
            key = handler.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
            handler.send_response(101)
            handler.send_header("Upgrade", "websocket")
            handler.send_header("Connection", "Upgrade")
            handler.send_header("Sec-WebSocket-Accept", base64.b64encode(hashlib.sha1(key.encode()).digest()).decode())
            handler.end_headers()
            handler.close_connection = True
            client = _Client(handler, user[1].split(".")[0])
            client.cookie = user[1]
            self._serve(client)
        else:
            self._reply(handler, 404, b"")

    @staticmethod
    def _reply(handler, status, body, kind="application/json"):
        handler.send_response(status)
        handler.send_header("Content-Type", kind)
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)

    # WebSocket --------------------------------------------------------------

    def _serve(self, client):
        client.handler.connection.settimeout(10)  # For the HELLO.
        try:
            while True:
                opcode, data = client.read()
                if opcode == CLOSE:
                    client.send(CLOSE, data)
                    return
                if opcode == PING:
                    client.send(PONG, data)
                elif opcode == TEXT:
                    if len(data) > MAX_TEXT:
                        raise ConnectionError("Text too large")
                    self._on_text(client, json.loads(data))
                elif opcode == BINARY:
                    self._on_binary(client, data)
        except (OSError, ValueError, KeyError):
            pass
        finally:
            with self._lock:
                if self._clients.pop(client.id, None):
                    self._announce(client.user)

    def _on_text(self, client, message):
        if message["type"] == "HELLO" and client.name is None and message["version"] == 1:
            client.handler.connection.settimeout(None)
            client.kind = message["kind"] if message["kind"] in KINDS else "linux"
            name = "".join(char for char in message["name"] if unicodedata.category(char) != "Cc").strip()[:64]
            client.name = name or client.kind
            client.features = message.get("features", "") if self.passes_features else ""
            client.session = message.get("session")
            client.send(TEXT, {"type": "WELCOME", "id": client.id})
            with self._lock:
                self._clients[client.id] = client
                self._announce(client.user)
        elif message["type"] == "MESSAGE" and client.name is not None:
            other = self._other(client, message["to"])
            if other is not None:
                self.messages.append((client.name, other.name, message["body"]))
                self._pass_on(other, TEXT, {"type": "MESSAGE", "from": client.id, "body": message["body"]})
        else:
            raise ConnectionError("Unexpected message")

    def _on_binary(self, client, data):
        target, transfer, sealed = str(uuid.UUID(bytes=data[:16])), str(uuid.UUID(bytes=data[16:32])), data[32:]
        other = self._other(client, target)
        if other is None or transfer in self.refused:
            return
        size = self.relayed[transfer] = self.relayed.get(transfer, 0) + len(sealed)
        if self.used_up or self.relay_limit >= 0 and size > self.relay_limit + 1024 * 1024:  # Room for the seals.
            self.refused.add(transfer)
            client.send(TEXT, {"type": "RELAY_REFUSED", "transfer": transfer, "limitBytes": self.relay_limit,
                               "usedUp": "day" if self.used_up else "transfer"})
            return
        for record in self.on_frame(client, sealed):
            self._pass_on(other, BINARY, uuid.UUID(client.id).bytes + data[16:32] + record)

    def _other(self, client, device_id):
        with self._lock:
            other = self._clients.get(device_id)
        if other is None or other.user != client.user:
            client.send(TEXT, {"type": "GONE", "id": device_id})
            return None
        return other

    def _pass_on(self, client, opcode, payload):
        try:
            client.send(opcode, payload)
        except OSError:
            self._cut(client)

    def _announce(self, user):
        with self._lock:
            clients = [client for client in self._clients.values() if client.user == user]
            devices = [{"id": client.id, "name": client.name, "kind": client.kind,
                        **({"features": client.features} if client.features else {}),
                        **({"session": client.session} if client.session else {})} for client in clients]
            for client in clients:
                self._pass_on(client, TEXT, {"type": "DEVICES", "devices": devices})


if __name__ == "__main__":
    server = FakeFileServer(int(sys.argv[1]) if len(sys.argv) > 1 else 8080, "0.0.0.0")
    print(f"File sharing on {server.url}")
    server._http.serve_forever()
