"""The path from one computer to the server, held by somebody who reads along: loses answers, gives its own, keeps
requests waiting, and sends what it has recorded once more. What a bad line, a hotel or a dishonest server can do."""
import re
import threading
from collections import deque

from harness import Network

_REQUEST = re.compile(rb"(GET|POST|PUT|DELETE) (\S+) HTTP/1\.1\r\n")
CLIPBOARD, FILES = "/clipsocket", "/filesharing"


def page(status, body, kind="text/html; charset=utf-8", *headers):
    """A whole answer."""
    body = body.encode()
    return "\r\n".join((f"HTTP/1.1 {status}", f"Content-Type: {kind}", f"Content-Length: {len(body)}",
                        "Connection: close", *headers, "", "")).encode() + body


class Middle(Network):
    def __init__(self, target_port):
        self.requests = []  # (method, path) of everything the app asked for.
        self.loses = set()  # Paths whose next answer does not arrive, though the server has done what was asked.
        self.closes = False  # Whether the line stays closed after that.
        self.answers = {}  # By path: what the app gets in place of the server's answer.
        self.waits = {}  # By path: called before a request goes on to the server.
        self._recorded = {CLIPBOARD: deque(maxlen=2000), FILES: deque(maxlen=2000)}
        self._live = {}  # By path: the present connection and the lock that keeps its messages whole.
        self._path = {}
        super().__init__(target_port)

    def _copy(self, pair, source, target, upstream):
        try:
            (self._up if upstream else self._down)(pair, source, target)
        except (OSError, ValueError):
            pass
        self._drop(pair)

    def _up(self, pair, app, server):
        while data := app.recv(65536):
            self._open.wait()
            found = _REQUEST.match(data)
            if found:
                path = found[2].split(b"?")[0].decode()
                self.requests.append((found[1].decode(), path))
                self._path[pair] = path
                if path in self.answers:
                    app.sendall(self.answers[path])
                    return
                if path in self.waits:
                    self.waits[path]()
            self.sent += len(data)
            server.sendall(data)

    def _down(self, pair, server, app):
        begun = b""
        while data := server.recv(65536):
            self._open.wait()
            path = self._path.get(pair)
            if path in self.loses:
                self.loses.discard(path)
                self.closed = self.closed or self.closes
                return
            if path not in self._recorded:
                app.sendall(data)
                continue
            begun += data
            if b"\r\n\r\n" not in begun:
                continue
            head, rest = begun.split(b"\r\n\r\n", 1)
            app.sendall(head + b"\r\n\r\n")
            if b" 101 " in head.split(b"\r\n")[0]:
                self._messages(pair, path, server, app, rest)
                return
            app.sendall(rest)
            begun = b""

    def _messages(self, pair, path, server, app, rest):
        lock = threading.Lock()
        self._live[path] = app, lock
        while True:
            while (end := _frame_end(rest)) is None or end > len(rest):
                data = server.recv(65536)
                if not data:
                    return
                self._open.wait()
                rest += data
            frame, rest = rest[:end], rest[end:]
            if frame[0] & 15 < 8:  # Not a ping, nor the end.
                self._recorded[path].append(frame)
            with lock:
                app.sendall(frame)

    # Once more ------------------------------------------------------------------------

    def mark(self, path):
        """Forget what was recorded there until now."""
        self._recorded[path].clear()

    def recorded(self, path):
        return list(self._recorded[path])

    def repeat(self, path, frames):
        """On the connection of now."""
        app, lock = self._live[path]
        for frame in frames:
            with lock:
                app.sendall(frame)


def _frame_end(data):
    """Where the first WebSocket frame from a server ends; None when that cannot be told yet."""
    if len(data) < 2:
        return None
    length, front = data[1] & 127, 2
    if length >= 126:
        more = 2 if length == 126 else 8
        if len(data) < 2 + more:
            return None
        length, front = int.from_bytes(data[2:2 + more], "big"), 2 + more
    return front + length
