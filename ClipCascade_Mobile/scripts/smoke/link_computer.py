"""A computer that shows a code for a phone, and the part of the server that
brings the two together, written from docs/v1/LINK.md without the code of the
app. Everything else goes to the real server.
"""
import base64
import hashlib
import json
import os
import re
import socket
import threading
import time
from urllib.parse import quote

from Crypto.Cipher import AES

from file_peer import hkdf, pass_on
from peer import Peer


def b64u(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64u(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class LinkComputer:
    """Holds one code at a time. `state` is waiting, claimed, approved, done or gone."""

    def __init__(self, port, server, username, password):
        self.address = f"http://10.0.2.2:{port}"
        self.server, self.username, self.password = server, username, password
        self.shared_key = Peer(f"http://localhost:{server}", username, password).shared_key()
        self.state, self.requests, self.problems, self.box = "gone", [], [], None
        listener = socket.create_server(("0.0.0.0", port))
        threading.Thread(target=self._serve, args=(listener,), daemon=True).start()

    def new_code(self):
        """The link that the server's page opens after the phone has scanned the code."""
        secret, nonce = os.urandom(32), os.urandom(12)
        self.id, self.secret = b64u(os.urandom(16)), b64u(secret)
        cipher = AES.new(hkdf(secret, b"", "clipcascade link box v1"), AES.MODE_GCM, nonce=nonce)
        cipher.update(b"clipcascade link v1")
        self.box = b64u(nonce + b"".join(cipher.encrypt_and_digest(json.dumps({
            "v": 1, "username": self.username, "encryption": True, "key": base64.b64encode(self.shared_key).decode(),
            "salt": "", "hashRounds": 664937}).encode())))
        self.verifier = hashlib.sha256(hkdf(secret, b"", "clipcascade link claim v1")).digest()
        self.number, self.ticket, self.name, self.state = f"{int.from_bytes(os.urandom(4), 'big') % 10000:04}", None, None, "waiting"
        self.requests.clear()
        self.code = f"{self.address}/link#1,{self.id},{self.secret}"  # What the QR code says.
        return f"clipcascade://link?u={quote(self.address, safe='')}#1,{self.id},{self.secret}"

    def wait_claimed(self, timeout=30):
        end = time.time() + timeout
        while self.state != "claimed":
            if time.time() > end:
                raise RuntimeError(f"the phone did not come: {self.state}, {self.requests}")
            time.sleep(0.2)
        return self.name

    def _serve(self, listener):
        while True:
            connection, _ = listener.accept()
            threading.Thread(target=self._answer, args=(connection,), daemon=True).start()

    def _answer(self, connection):
        try:
            data = b""
            while b"\r\n\r\n" not in data:
                part = connection.recv(4096)
                if not part:
                    return
                data += part
            head, body = data.split(b"\r\n\r\n", 1)
            first = head.split(b"\r\n")[0].decode()
            self.requests.append(first)
            step = re.match(r"POST /device-links/([\w-]+)/(claim|finish) ", first)
            if step:
                headers = {name.strip().lower(): value.strip() for name, _, value in
                           (line.partition(":") for line in head.decode().split("\r\n")[1:])}
                while len(body) < int(headers.get("content-length", 0)):
                    body += connection.recv(4096)
                self._link(connection, step, headers, body)
                return
            if b"upgrade: websocket" not in head.lower():
                # One request for each connection, so that none for a link slips through.
                head = re.sub(rb"(?i)\r\nconnection: [^\r]*", b"", head) + b"\r\nConnection: close"
            pass_on(connection, head + b"\r\n\r\n" + body, self.server)
        except OSError:
            pass
        finally:
            connection.close()

    def _link(self, connection, step, headers, body):
        message = json.loads(body)
        if headers.get("x-clipcascade-link") != "1" or headers.get("content-type", "").split(";")[0] != "application/json":
            self.problems.append(f"headers of {step[2]}: {headers}")
        if "cookie" in headers:
            self.problems.append(f"the phone still sent a cookie with {step[2]}")
        if self.secret in body.decode():
            self.problems.append("the phone sent the secret")
        if step[1] != self.id or self.state == "gone":
            self._reply(connection, 410)
        elif step[2] == "claim":
            if hashlib.sha256(unb64u(message["claimKey"])).digest() != self.verifier:
                self._reply(connection, 403)
            elif self.ticket not in (None, message["ticket"]):
                self._reply(connection, 409)
            else:
                self.ticket, self.name, self.state = message["ticket"], message["name"], "claimed"
                if len(unb64u(self.ticket)) != 32 or message["kind"] != "android":
                    self.problems.append(f"claim: {message}")
                self._reply(connection, 200, {"number": self.number, "expiresInSeconds": 60})
        elif message != {"ticket": self.ticket} or self.state == "done":
            self._reply(connection, 410)
        elif self.state != "approved":
            self._reply(connection, 202, {"state": "waiting"})
        else:
            self.state = "done"
            session = Peer(f"http://localhost:{self.server}", self.username, self.password).config.data["cookie"]
            self._reply(connection, 200, {"username": self.username, "box": self.box},
                        [f"JSESSIONID={session['JSESSIONID']}; Path=/; HttpOnly"])

    @staticmethod
    def _reply(connection, status, content=None, cookies=()):
        body = b"" if content is None else json.dumps(content).encode()
        lines = [f"HTTP/1.1 {status} X", "Content-Type: application/json", f"Content-Length: {len(body)}", "Connection: close",
                 *(f"Set-Cookie: {cookie}" for cookie in cookies)]
        connection.sendall("\r\n".join(lines).encode() + b"\r\n\r\n" + body)
