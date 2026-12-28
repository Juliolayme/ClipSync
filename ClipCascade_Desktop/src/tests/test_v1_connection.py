"""How soon a dead connection is noticed, and that a slow one is left alone. Real sockets on this computer."""
import base64
import hashlib
import socket
import ssl
import struct
import tempfile
import threading
import time
import unittest
from unittest import mock

import v1_support

try:
    import websocket  # noqa: F401
except ImportError:
    if v1_support.REAL_DEPS:
        raise
    raise unittest.SkipTest("needs websocket-client")

from core import constants  # noqa: E402
from stomp_ws.client import Client  # noqa: E402
from test_v1_login_errors import make_certificate  # noqa: E402
from utils import watched_socket  # noqa: E402


class Server:
    """Just enough of a WebSocket server. It answers pings, until it is told to stop reading."""

    def __init__(self, bytes_per_second=None, tls=None):
        self.tls = tls
        self.bytes_per_second = bytes_per_second
        self.frozen = threading.Event()
        self.pings = self.received = 0
        self.messages = []
        self.answer_pings = True
        self._listener = socket.socket()
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16 * 1024)
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen()
        self.url = f"{'wss' if tls else 'ws'}://127.0.0.1:{self._listener.getsockname()[1]}"
        self.connection = None
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _read(self, size):
        data = b""
        while len(data) < size:
            while self.frozen.is_set():
                time.sleep(0.01)
            if self.bytes_per_second and size > 1000:
                time.sleep(4096 / self.bytes_per_second)
            part = self.connection.recv(min(4096, size - len(data)))
            if not part:
                raise ConnectionError
            data += part
            self.received += len(part)
        return data

    def send(self, opcode, data):
        size = bytes([len(data)]) if len(data) < 126 else b"\x7f" + struct.pack("!Q", len(data))
        self.connection.sendall(bytes([0x80 | opcode]) + size + data)

    def _serve(self):
        try:
            self.connection, _ = self._listener.accept()
            if self.tls:
                self.connection = self.tls.wrap_socket(self.connection, server_side=True)
            request = b""
            while not request.endswith(b"\r\n\r\n"):
                request += self.connection.recv(4096)
            key = request.split(b"Sec-WebSocket-Key: ")[1].split(b"\r\n")[0]
            accept = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
            self.connection.sendall(
                b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                b"Sec-WebSocket-Accept: " + accept + b"\r\n\r\n")
            while True:
                first, second = self._read(2)
                size = second & 0x7F
                if size > 125:
                    size = struct.unpack("!H" if size == 126 else "!Q", self._read(2 if size == 126 else 8))[0]
                mask = self._read(4)
                data = self._read(size)
                if size < 1000:
                    data = bytes(byte ^ mask[place % 4] for place, byte in enumerate(data))
                opcode = first & 0x0F
                if opcode == 9:
                    self.pings += 1
                    if self.answer_pings:
                        self.send(10, data)
                elif opcode == 8:
                    self.send(8, data)
                    return
                elif data.startswith(b"CONNECT"):
                    self.send(1, b"CONNECTED\nversion:1.1\n\n\0")
                else:
                    self.messages.append(len(data))
        except OSError:
            pass

    def close(self):
        self.frozen.clear()
        self._listener.close()
        if self.connection is not None:
            self.connection.close()


class TestConnection(unittest.TestCase):
    """The real waiting times are shortened thirtyfold; what is compared stays the same."""

    ASK, DEAD = 0.33, 1.0

    def connect(self, sslopt=None, **options):
        for name, value in (
                ("CONNECTION_ASK_AFTER_SEC", self.ASK), ("CONNECTION_DEAD_AFTER_SEC", self.DEAD),
                ("_TICK_SEC", 1 / 30), ("_SEND_BUFFER", 16 * 1024), ("_PIECE", 4 * 1024)):
            patcher = mock.patch.object(watched_socket, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.server = Server(**options)
        self.addCleanup(self.server.close)
        self.lost_at = []
        client = Client(self.server.url, sslopt=sslopt, on_close_callback=lambda: self.lost_at.append(time.monotonic()))
        client.connect(timeout=5000)
        self.addCleanup(client.disconnect)
        return client

    def wait_for_loss(self, seconds):
        deadline = time.monotonic() + seconds
        while not self.lost_at and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(self.lost_at, f"still called connected after {seconds} s")

    def test_real_times(self):
        """Noticed within 40 s, with more than one question before giving up."""
        self.assertLessEqual(constants.CONNECTION_DEAD_AFTER_SEC, 35)
        self.assertLessEqual(2 * constants.CONNECTION_ASK_AFTER_SEC, constants.CONNECTION_DEAD_AFTER_SEC)

    def test_a_silently_dead_connection_is_noticed(self):
        client = self.connect()
        time.sleep(self.DEAD * 1.5)
        self.assertFalse(self.lost_at)
        self.server.frozen.set()
        started = time.monotonic()
        self.wait_for_loss(self.DEAD * 2)
        self.assertGreater(self.lost_at[0] - started, self.DEAD * 0.6)
        self.assertFalse(client.connected)

    def test_small_copies_into_a_dead_connection_do_not_hide_it(self):
        """They only pile up inside this computer."""
        client = self.connect()
        self.server.frozen.set()
        started = time.monotonic()
        while not self.lost_at and time.monotonic() - started < self.DEAD * 3:
            try:
                client.send("/app/cliptext", body="x" * 200)
            except Exception:
                break
            time.sleep(0.05)
        self.wait_for_loss(self.DEAD)
        self.assertLess(self.lost_at[0] - started, self.DEAD * 2)

    def test_an_upload_into_a_dead_connection_ends(self):
        client = self.connect()
        self.server.frozen.set()
        started = time.monotonic()
        with self.assertRaises(Exception):
            client.send("/app/cliptext", body="x" * 8_000_000)
        self.wait_for_loss(self.DEAD * 2)
        self.assertLess(self.lost_at[0] - started, self.DEAD * 3)

    def test_a_connection_that_dies_in_the_middle_of_a_message_is_noticed(self):
        self.connect()
        self.server.answer_pings = False
        self.server.connection.sendall(b"\x81\x7f" + struct.pack("!Q", 100_000) + b"x" * 5000)
        self.wait_for_loss(self.DEAD * 2)

    def test_a_slow_large_upload_is_not_cut(self):
        size = 600_000
        client = self.connect(bytes_per_second=200_000)
        started = time.monotonic()
        client.send("/app/cliptext", body="x" * size)
        while not self.server.messages and time.monotonic() - started < 30 and not self.lost_at:
            time.sleep(0.05)
        took = time.monotonic() - started
        self.assertFalse(self.lost_at, f"cut after {took:.1f} s although the server was reading all the time")
        self.assertGreater(took, self.DEAD * 2, "the upload was too quick to prove anything")
        self.assertGreater(self.server.messages[0], size)
        time.sleep(self.DEAD * 1.5)
        self.assertFalse(self.lost_at, "cut after the upload")

    def test_a_slow_large_download_is_not_cut(self):
        self.connect()
        self.server.answer_pings = False
        message = b"MESSAGE\nsubscription:none\n\n" + b"x" * 300_000 + b"\0"
        self.server.connection.sendall(b"\x81\x7f" + struct.pack("!Q", len(message)))
        for start in range(0, len(message), 10_000):
            self.server.connection.sendall(message[start:start + 10_000])
            time.sleep(self.DEAD / 10)
        self.assertFalse(self.lost_at)

    def test_a_busy_app_is_not_a_dead_connection(self):
        """While the app works on what arrived, the answers wait in the socket."""
        client = self.connect()
        client.subscriptions["one"] = lambda frame: time.sleep(self.DEAD * 2)
        self.server.send(1, b"MESSAGE\nsubscription:one\nmessage-id:1\n\nx\0")
        time.sleep(self.DEAD * 2.5)
        self.assertFalse(self.lost_at)
        self.assertGreater(self.server.pings, 0)

    def test_the_same_with_encryption(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        certificate, key = make_certificate(folder.name)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate, key)
        size = 400_000
        client = self.connect(tls=context, sslopt={"ca_certs": certificate}, bytes_per_second=150_000)
        client.send("/app/cliptext", body="x" * size)
        deadline = time.monotonic() + 30
        while not self.server.messages and time.monotonic() < deadline and not self.lost_at:
            time.sleep(0.05)
        self.assertGreater(self.server.messages[0], size)
        time.sleep(self.DEAD * 1.5)
        self.assertFalse(self.lost_at, "a slow upload was cut")
        self.server.frozen.set()
        started = time.monotonic()
        with self.assertRaises(Exception):
            client.send("/app/cliptext", body="x" * 8_000_000)
        self.wait_for_loss(self.DEAD * 2)
        self.assertLess(self.lost_at[0] - started, self.DEAD * 3)

    def test_nothing_keeps_running_after_the_end(self):
        client = self.connect()
        client.disconnect()
        deadline = time.monotonic() + 5
        while any(thread.name == "ConnectionWatch" for thread in threading.enumerate()):
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        self.assertEqual(self.lost_at, [], "stopping on purpose is not a loss")


if __name__ == "__main__":
    unittest.main()
