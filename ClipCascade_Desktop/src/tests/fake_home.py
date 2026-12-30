"""A home network on this computer: 127.0.0.x are its devices. For the tests of finding a server (docs/v1/GROUP3.md)."""
import base64
import contextlib
import hashlib
import http.server
import ipaddress
import json
import socket
import socketserver
import threading
import urllib.request
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from finding import home_server, identity, search


def b64u(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Key:
    def __init__(self):
        self._private = ec.generate_private_key(ec.SECP256R1())
        self.public = self._private.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        self.id = b64u(hashlib.sha256(self.public).digest())

    def proof(self, nonce, address):
        text = f"clipcascade server v1\n{nonce}\n{address}".encode()
        return {"id": self.id, "publicKey": b64u(self.public),
                "signature": b64u(self._private.sign(text, ec.ECDSA(hashes.SHA256())))}


class Device:
    """A web server at an address of the network. Remembers what it was asked and which cookies it got."""

    def __init__(self, address, port=0):
        self.requests, self.secrets = [], []
        device = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _serve(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                device.requests.append(self.path.partition("?")[0])
                if self.headers.get("Cookie") or body:
                    device.secrets.append((self.path, self.headers.get("Cookie"), body))
                status, value, headers = device.answer(self.path, self.headers)
                raw = value if isinstance(value, bytes) else json.dumps(value).encode()
                self.send_response(status)
                for name, text in headers.items():
                    self.send_header(name, text)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = _serve

            def log_message(self, *args):
                pass

        class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True

        self._server = Server((address, port), Handler)
        self.address, self.port = self._server.server_address
        self.url = f"http://{address}:{self.port}"
        self.answers = None  # What it says in the network, as a function of the nonce.
        threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True).start()

    def answer(self, path, headers):
        """A printer, a router: something that is no ClipCascade server."""
        return 200, b"<html>Printer</html>", {}

    def announce(self, name, server_id, port=None, https=False):
        self.answers = lambda nonce: [{"a": "clipcascade", "v": 1, "n": nonce, "name": name, "id": server_id,
                                       "port": port or self.port, "https": https, "version": "3.13.0"}]
        return self

    def stop(self):
        self._server.shutdown()
        self._server.server_close()


class HomeServer(Device):
    def __init__(self, address, key, port=0, session="good", name="Máy của Lan"):
        self.key, self.session = key, session
        super().__init__(address, port)
        if key is not None:
            self.announce(name, key.id)

    def answer(self, path, headers):
        if path.startswith("/server-identity"):
            # Like the real one: only for its own address, whatever the request says.
            if self.key is None or headers["Host"] != f"{self.address}:{self.port}" or headers["X-ClipCascade-Find"] != "1":
                return 404, b"", {}
            return 200, self.key.proof(parse_qs(urlsplit(path).query)["n"][0], self.url), {}
        if f"JSESSIONID={self.session};" not in (headers.get("Cookie") or ""):
            return 302, b"", {"Location": f"{self.url}/login"}
        return 200, {"/server-mode": {"mode": "P2S"}, "/max-size": {"maxsize": 5}}.get(path, {}), {}


class Relay(Device):
    """The attack that matters: it says it is the real server and lets that one answer the question."""

    def __init__(self, address, real, host=None):
        self.real, self.host, self.passed_on = real, host, 0
        super().__init__(address)
        self.announce("Máy của Lan", real.key.id)

    def answer(self, path, headers):
        if not path.startswith("/server-identity"):
            return 200, {}, {}
        self.passed_on += 1
        request = urllib.request.Request(self.real.url + path, headers={"X-ClipCascade-Find": "1"})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=3) as answer:
            return 200, answer.read(), {}


@contextlib.contextmanager
def home_network(prefix=8):
    """Yields the list of devices that hear questions. Theirs are answered from their own address."""
    ear = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ear.bind(("127.0.0.1", 0))
    devices, questions = [], []

    def hear():
        while True:
            try:
                data, asker = ear.recvfrom(2048)
            except OSError:
                return
            if not data:
                return
            questions.append(data)
            nonce = json.loads(data)["n"]
            for device in list(devices):
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as mouth:
                    mouth.bind((device.address, 0))
                    for answer in device.answers(nonce) if device.answers else ():
                        mouth.sendto(answer if isinstance(answer, bytes) else json.dumps(answer).encode(), asker)

    thread = threading.Thread(target=hear, daemon=True)
    thread.start()
    networks = [ipaddress.ip_interface(f"127.0.0.1/{prefix}")]
    devices_view = mock.Mock(devices=devices, questions=questions, networks=networks)
    with mock.patch.object(search, "_HOME", [*search._HOME, ipaddress.ip_network("127.0.0.0/8")]), \
            mock.patch.object(search, "_EVERYBODY", "127.0.0.1"), mock.patch.object(search, "PORT", ear.getsockname()[1]), \
            mock.patch.object(search.look_around, "__defaults__", (None, ear.getsockname()[1])), \
            mock.patch.object(search, "ASK_AT_SEC", (0, 0.1)), mock.patch.object(search, "LISTEN_SEC", 0.4), \
            mock.patch.object(home_server, "own_addresses", return_value=["127.0.0.1"]), \
            mock.patch.object(search, "home_networks", lambda: list(networks)), \
            mock.patch.object(identity, "home_networks", lambda: list(networks)), \
            mock.patch.object(home_server, "home_networks", lambda: list(networks)):
        identity.forget_proofs()
        try:
            yield devices_view
        finally:
            with contextlib.suppress(OSError):
                ear.sendto(b"", ear.getsockname())
            thread.join(2)
            ear.close()
            identity.forget_proofs()
