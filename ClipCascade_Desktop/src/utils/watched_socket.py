"""Notice a dead connection within half a minute, without cutting a slow transfer.

A computer that leaves its network is not told so: the connection looks open and
stays silent. websocket-client can look for that too, but takes up to two minutes,
and it cuts an upload that is merely slow, because no answer can come before the
upload has gone out.
"""
import logging
import selectors
import socket
import threading
import time

import websocket

from core.constants import CONNECTION_ASK_AFTER_SEC, CONNECTION_DEAD_AFTER_SEC

# How much may wait inside this computer. The rest is handed over as the other
# end takes it, which shows that it is there.
_SEND_BUFFER = 256 * 1024
_PIECE = 32 * 1024


class WatchedSocket:
    """Stands in for the socket of a connected WebSocketApp."""

    # Give this to run_forever. Windows does not wake a loop that waits for a
    # socket when another thread shuts it down, so the loop has to look by itself.
    RUN_OPTIONS = {"ping_timeout": 1}

    def __init__(self, web_socket_app):
        self._app = web_socket_app
        self._web_socket = web_socket = web_socket_app.sock
        self._socket = web_socket.sock
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, _SEND_BUFFER)
        # The system may choose another size; Linux doubles it.
        self._room = self._socket.getsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF) + _PIECE
        self._sent = self._sent_when_heard = 0
        self._alive_at = time.monotonic()
        self._dead = False
        self._closed = threading.Event()

    @classmethod
    def watch(cls, web_socket_app):
        """Call this from on_open, before the app starts to read."""
        watched = web_socket_app.sock.sock = cls(web_socket_app)
        threading.Thread(target=watched._watch, name="ConnectionWatch", daemon=True).start()

    def __getattr__(self, name):
        return getattr(self._socket, name)

    # What websocket-client calls --------------------------------------------

    def recv(self, size):
        data = self._socket.recv(size)
        if data:
            self._heard()
        return data

    def send(self, data):
        data = memoryview(data)
        position = 0
        while position < len(data):
            while not self._ready(selectors.EVENT_WRITE, 1):
                pass
            sent = self._socket.send(data[position:position + _PIECE])
            position += sent
            self._sent += sent
            if self._sent - self._sent_when_heard > self._room:
                # More than fits into this computer, so the other end has taken some of it.
                self._alive_at = time.monotonic()
        return len(data)

    def close(self):
        self._closed.set()
        self._socket.close()

    # Watching ---------------------------------------------------------------

    def _heard(self):
        self._sent_when_heard = self._sent
        self._alive_at = time.monotonic()

    def _ready(self, event, seconds):
        if self._dead or self._closed.is_set():
            raise ConnectionError("The connection is gone")
        with selectors.DefaultSelector() as selector:
            selector.register(self._socket, event)
            return bool(selector.select(seconds))

    def _watch(self):
        asked_at = 0
        try:
            while not self._closed.wait(min(1, CONNECTION_ASK_AFTER_SEC / 4)):
                now = time.monotonic()
                silent = now - self._alive_at
                if silent >= CONNECTION_DEAD_AFTER_SEC:
                    if self._ready(selectors.EVENT_READ, 0):
                        self._heard()  # It did answer. The app is still busy with what came before.
                        continue
                    logging.warning("Nothing heard from the server for %d s; connecting again", silent)
                    self._give_up()
                    return
                if silent >= CONNECTION_ASK_AFTER_SEC and now - asked_at >= CONNECTION_ASK_AFTER_SEC:
                    asked_at = now
                    self._ask()
        except (OSError, ValueError) as error:  # Closed at this very moment.
            logging.debug("Stopped watching a connection: %s", error)

    def _give_up(self):
        """End the loop that reads and any upload. The loop then closes the connection and says so."""
        self._dead = True
        self._app.keep_running = False
        # A TLS socket's own shutdown() would first say goodbye to nobody.
        socket.socket.shutdown(self._socket, socket.SHUT_RDWR)
        if not self._closed.wait(3):
            self._socket.close()  # Something still waits for data in the middle of a message.

    def _ask(self):
        """Send a ping, unless something is being sent anyway. Never waits."""
        lock = self._web_socket.lock
        if not lock.acquire(blocking=False):
            return
        try:
            if self._ready(selectors.EVENT_WRITE, 0):
                self._socket.send(websocket.ABNF.create_frame("", websocket.ABNF.OPCODE_PING).format())
        finally:
            lock.release()
