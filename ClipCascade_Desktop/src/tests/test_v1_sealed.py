"""Sealed packets in use: the clipboard through the server and directly, and messages about files (docs/v1/KEYS.md, section 5)."""
import asyncio
import json
import os
import threading
import time
import types
import unittest
import uuid
from unittest import mock

import v1_support

try:
    import aiortc  # noqa: F401
    import Crypto.PublicKey.ECC  # noqa: F401
    import pystray  # noqa: F401
    import xxhash  # noqa: F401
except Exception as error:  # Also a missing display.
    if v1_support.REAL_DEPS:
        raise
    raise unittest.SkipTest(f"needs the app's packages: {error}")

import i18n  # noqa: E402
import keys_reference as ref  # noqa: E402
from account import content, keys, packets  # noqa: E402
from core.config import Config  # noqa: E402
from files import signaling  # noqa: E402
from p2p import p2p_manager  # noqa: E402
from p2p.p2p_manager import P2PManager  # noqa: E402
from stomp_ws import stomp_manager  # noqa: E402
from stomp_ws.frame import Frame  # noqa: E402
from stomp_ws.stomp_manager import STOMPManager  # noqa: E402
from test_v1_files import FilesCase, RawDevice, wait  # noqa: E402
from utils import binary_protocol as binary  # noqa: E402

KEY, OTHER = bytes(range(50, 82)), bytes(range(82, 114))
LOGIN = {"accountKey": keys.b64u(KEY), "accountKeyId": keys.key_id(KEY), "cookie": {"JSESSIONID": "x"}}


class Clipboard:
    """Everything but the clipboard of this computer."""

    def __init__(self):
        self.arrived, self.previous_clipboard_hash = [], 0
        self.lock = threading.Lock()

    hash_clipboard = staticmethod(lambda payload, kind="text": hash(repr(payload)))
    has_clipboard_changed = staticmethod(lambda payload, kind: True)

    def content_to_clipboard(self, content, type_="text", is_current=lambda: True):
        with self.lock:
            self.arrived.append((type_, content))

    def on_copy(self, *args):
        pass

    cancel_preparation = stop = set_tray_ref = lambda self, *args: None


class Broker:
    """/clipsocket as far as packets need it. Takes the place of the class Client."""

    def __init__(self):
        self.clients, self.log = {}, []  # The log has every (headers, body) that was sent.
        broker = self

        class Client:
            def __init__(self, url, headers=None, on_close_callback=None, sslopt=None):
                self.on_close, self.connected, self.close_reason = on_close_callback, False, None
                self.ws = types.SimpleNamespace(close=self.lose)

            def connect(self, headers, timeout, connectCallback):
                self.headers, self.connected, self.id = headers, True, uuid.uuid4().hex
                connectCallback(None)

            def subscribe(self, destination, callback):
                self.callback = callback
                broker.clients[self.id] = self
                broker.announce()

            def send(self, destination, headers=None, body=None):
                broker.log.append((destination, headers, body))
                broker.pass_on(self, headers, body)

            def disconnect(self):
                self.connected = False
                if broker.clients.pop(getattr(self, "id", None), None):
                    broker.announce()

            def lose(self):
                self.disconnect()
                self.on_close()

        self.Client = Client
        self.revision = 0

    def announce(self):
        self.revision += 1
        body = json.dumps({
            "_cc_control": "relay-recipients", "version": 1, "epoch": "e", "revision": self.revision, "format": "ccb1",
            "recipients": [{"id": client.id, "binary": True, **(
                {"session": name} if (name := client.headers.get("x-clipcascade-session")) else {})}
                for client in self.clients.values()]})
        for client in list(self.clients.values()):
            client.callback(Frame("MESSAGE", {}, body))

    def pass_on(self, source, headers, body):
        for client_id in headers["x-clipcascade-recipients"].split(","):
            client = self.clients.get(client_id)
            if client is not None and client is not source:
                client.callback(Frame("MESSAGE", {}, body))


class TestThroughTheServer(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, "en")
        self.broker = Broker()
        patch = mock.patch.object(stomp_manager, "Client", self.broker.Client)
        patch.start()
        self.addCleanup(patch.stop)

    def device(self, **settings):
        config = Config(file_name="unused")
        config.data.update({**LOGIN, "server_url": "http://127.0.0.1:9", "websocket_url": "ws://x", **settings})
        manager = STOMPManager(config)
        manager.clipboard_manager = Clipboard()
        self.told = []
        manager.notification_manager.notify = lambda **notice: self.told.append(notice["message"])
        return self.connect(manager)

    def connect(self, manager):
        manager.is_connected = False
        connected, message = manager._connect_once()
        self.assertTrue(connected, message)
        self.broker.announce()  # Not all are connected when the first one hears of the others.
        return manager

    def test_every_kind_arrives_and_the_server_sees_none_of_it(self):
        one, two, three = self.device(), self.device(), self.device()
        contents = [("text", "Xin chào\n"), ("image", os.urandom(300_000)),
                    ("files", {"Báo cáo.txt": b"mot", "trống": b""})]
        for kind, payload in contents:
            one.send(payload, kind)
        for device in (two, three):
            self.assertEqual(device.clipboard_manager.arrived, contents)
        self.assertEqual(one.clipboard_manager.arrived, [])
        self.assertEqual(len(self.broker.log), 3, "one packet for all")
        for number, (destination, headers, body) in enumerate(self.broker.log, 1):
            self.assertEqual(destination, "/app/clipbinary")
            header, packet = binary.unpack(body)
            self.assertEqual((header["sealed"], header["encrypted"]), (2, True))
            opened = ref.open_packet(KEY, packet, header["type"], two._line.name, {})
            self.assertEqual(opened[1:], (one._line.name, number))
            self.assertNotIn(b"Xin ch", body)
            self.assertNotIn("Báo".encode(), body)

    def test_the_setting_without_encryption_has_no_effect(self):
        one, two = self.device(cipher_enabled=False), self.device()
        one.send("a")
        two.send("b")
        self.assertEqual((two.clipboard_manager.arrived, one.clipboard_manager.arrived), ([("text", "a")], [("text", "b")]))

    def test_a_long_list_of_files(self):
        one, two = self.device(), self.device()
        files = {f"một tên tệp khá dài để danh sách vượt quá 64 KiB, số {number:04}.txt": b"x" for number in range(1500)}
        one.send(files, "files")
        self.assertEqual(two.clipboard_manager.arrived, [("files", files)])
        with self.assertLogs(level="ERROR"):
            one.send({f"{number:04} " + "x" * 200: b"" for number in range(3000)}, "files")
        self.assertEqual(len(self.broker.log), 1)

    def test_nobody_there(self):
        one = self.device()
        one.send("a")
        self.assertEqual(self.broker.log, [])
        page = self.device(accountKey=None, hashed_password=bytes(32))  # No name: it could open nothing.
        one.send("b")
        self.assertEqual(self.broker.log, [])
        self.assertEqual(page.clipboard_manager.arrived, [])

    def test_a_packet_counts_once_and_never_on_another_connection(self):
        one, two = self.device(), self.device()
        one.send("một")
        one.send("hai")
        first, second = [body for _, _, body in self.broker.log]
        with self.assertLogs(level="WARNING"):
            for body in (first, second, first):
                two._receive(Frame("MESSAGE", {}, body), None, two._line)
        self.assertEqual(two.clipboard_manager.arrived, [("text", "một"), ("text", "hai")])
        name = two._line.name
        self.connect(two)
        self.assertNotEqual(two._line.name, name)
        two._receive(Frame("MESSAGE", {}, second), None, two._line)
        self.assertEqual(len(two.clipboard_manager.arrived), 2)
        self.assertEqual(self.told, [])
        one.send("ba")
        self.assertEqual(two.clipboard_manager.arrived[2:], [("text", "ba")])

    def test_everything_readable_and_everything_older_is_dropped(self):
        two = self.device(cipher_enabled=False)
        for body in ("đọc được", json.dumps({"payload": "đọc được", "type": "text"}), "[1]", "null",
                     binary.encode_frame(binary.encode_content("x", "text"), "text", {"contentSizeBytes": 1}),
                     binary.encode_frame(b"\x0c" + bytes(60), "text", {"contentSizeBytes": 1}, True),
                     binary.encode_frame(bytes(100), "text", {"contentSizeBytes": 1}, True, sealed=3), b"CCB1", b""):
            two._receive(Frame("MESSAGE", {}, body), None, two._line)
        self.assertEqual(two.clipboard_manager.arrived, [])
        self.assertEqual(set(two._line._dropped), {"form"})

    def test_what_the_frame_claims_is_looked_at_again(self):
        one, two = self.device(), self.device(max_clipboard_size_local_limit_bytes=100)
        one.send("x" * 500)
        packet = binary.unpack(self.broker.log[0][2])[1]
        small = binary.encode_frame(packet, "text", {"contentSizeBytes": 1}, True, sealed=2)
        image = binary.encode_frame(packet, "image", {"contentSizeBytes": 1}, True, sealed=2)
        for body in (image, small):
            two._receive(Frame("MESSAGE", {}, body), None, two._line)
        self.assertEqual(two.clipboard_manager.arrived, [])
        self.assertEqual(two._line._dropped, {"kind": 1})

    def test_another_key_is_told_once_for_each_connection(self):
        i18n.set_language("vi")
        two = self.device()
        three = self.device(accountKey=keys.b64u(OTHER), accountKeyId=keys.key_id(OTHER))
        for text in "abc":
            three.send(text)
        wait(lambda: self.told, "the notice")
        time.sleep(0.1)
        self.assertEqual(self.told, [i18n.t("notify_other_key")])
        self.assertEqual(two.clipboard_manager.arrived, [])

    def test_a_full_table_leads_to_a_new_connection(self):
        one, two = self.device(), self.device()
        two._line._last = {number.to_bytes(16, "big"): 1 for number in range(packets.MOST_SENDERS - 1)}
        lost = []
        two._start_reconnect = lambda: lost.append(True)
        one.send("a")
        self.assertEqual(two.clipboard_manager.arrived, [("text", "a")])
        self.assertFalse(two.client.connected)

    def test_a_newer_copy_stops_an_older_one_before_it_has_a_number(self):
        one, two = self.device(), self.device()
        real = content.pack

        def slow(*args):
            one._on_local_change()  # Somebody copies something else meanwhile.
            return real(*args)

        with mock.patch.object(content, "pack", slow):
            one.send("cũ")
        self.assertEqual((self.broker.log, one._line._number), ([], 0))
        one.send("mới")
        self.assertEqual(two.clipboard_manager.arrived, [("text", "mới")])

    def test_an_account_without_a_key_of_its_own_is_as_before(self):
        v1 = {"accountKey": None, "accountKeyId": None, "hashed_password": bytes(32)}
        one, two = self.device(**v1), self.device(**v1)
        self.assertNotIn("x-clipcascade-session", one.client.headers)
        one.send("một")
        self.assertEqual(two.clipboard_manager.arrived, [("text", "một")])
        header, packet = binary.unpack(self.broker.log[0][2])
        self.assertEqual(header, {"type": "text", "metadata": {"contentSizeBytes": 5}, "encrypted": True})
        self.assertEqual(packet[0], 12)


class TestDirectly(unittest.TestCase):
    def network(self, **devices):
        """Computers that found each other, over real channels."""
        managers = {}

        def pass_on(message):
            target = managers[message["toPeerId"]]
            target.schedule_task(target._on_ws_message_async(json.dumps(message)))

        self.told = []
        for name, settings in devices.items():
            config = Config(file_name="unused")
            config.data.update({**LOGIN, **settings})
            manager = managers[name] = P2PManager(config)
            self.addCleanup(manager.shutdown)
            manager.clipboard_manager = Clipboard()
            manager.notification_manager.notify = lambda **notice: self.told.append(notice["message"])
            manager.my_peer_id, manager.is_connected, manager.is_login_phase = name, True, False
            manager._line = packets.new_line(config)
            manager.ws_send = pass_on
        for name in reversed(devices):
            managers[name].schedule_task(managers[name]._handle_peer_list(list(devices))).result(20)
        wait(lambda: all(self.open_channels(manager) == len(devices) - 1 for manager in managers.values()), "the channels", 30)

        async def close(manager):
            manager.is_login_phase = True
            await asyncio.wait_for(manager._cleanup_peer_connections(), 10)

        for manager in managers.values():
            self.addCleanup(lambda manager=manager: manager.schedule_task(close(manager)).result(20))
        return list(managers.values())

    @staticmethod
    def open_channels(manager):
        manager._sync_live_connections_count()
        return manager.live_connections

    def test_every_kind_arrives_at_all(self):
        one, two, three = self.network(a={}, b={"cipher_enabled": False}, c={})
        contents = [("text", "Xin chào"), ("image", os.urandom(400_000)), ("files", {"Báo cáo.txt": b"mot"})]
        for kind, payload in contents:
            one.send(payload, kind)
            for device in (two, three):
                wait(lambda: (kind, payload) in device.clipboard_manager.arrived, kind)
        two.send("trả lời")
        wait(lambda: ("text", "trả lời") in one.clipboard_manager.arrived, "the way back")
        self.assertEqual(one.clipboard_manager.arrived, [("text", "trả lời")])
        self.assertEqual(one._line._number, 3)
        self.assertEqual(two._line._last, {one._line.name: 3})

    def test_a_name_that_comes_late(self):
        one, two = self.network(a={}, b={})
        channel, = one.data_channels.values()
        wait(lambda: getattr(channel, "_cc_name", None), "the name")
        name, channel._cc_name = channel._cc_name, None
        one.send("đợi")
        time.sleep(0.5)
        self.assertEqual(two.clipboard_manager.arrived, [])
        channel._cc_name = name
        wait(lambda: two.clipboard_manager.arrived == [("text", "đợi")], "the text")

        channel._cc_name = None
        with mock.patch.object(p2p_manager, "NAMES_WAIT_SEC", 0.1):
            one.send("không bao giờ")
            time.sleep(0.6)
        channel._cc_name = name
        one.send("sau đó")
        wait(lambda: len(two.clipboard_manager.arrived) == 2, "the next text")
        self.assertEqual(two.clipboard_manager.arrived[1], ("text", "sau đó"))

    def test_what_is_dropped(self):
        one, two = self.network(a={}, b={})
        sent = []
        channel, = one.data_channels.values()
        real = channel.send
        channel.send = lambda data: (sent.append(data), real(data))
        one.send("x" * 40_000)
        wait(lambda: two.clipboard_manager.arrived, "the text")
        pieces = [data for data in sent if isinstance(data, bytes)]
        self.assertEqual(len(pieces), 3)
        again = []
        for piece in pieces:  # The same packet as another transfer.
            header, payload = binary.unpack(piece)
            header["metadata"]["id"] = "another"
            again.append(binary.pack(header, payload))
        readable = binary.encode_content("đọc được", "text")
        metadata = {"id": "2", "index": 0, "totalFragments": 1, "isFragmented": False, "contentSizeBytes": 10}
        for data in (*again, json.dumps({"payload": "x", "type": "text"}), "nonsense", b"",
                     binary.encode_frame(readable, "text", metadata),
                     binary.encode_frame(readable, "text", metadata, True, sealed=2),
                     binary.encode_frame(readable, "text", {"contentSizeBytes": 10}, True, sealed=2)):
            two.loop.call_soon_threadsafe(two._receive, data, "a")
        wait(lambda: sum(two._line._dropped.values()) == 7, two._line._dropped)
        self.assertEqual(two._line._dropped, {"old": 1, "form": 6})
        self.assertEqual(len(two.clipboard_manager.arrived), 1)
        self.assertEqual(two.receiving_fragments, {}, "nothing waits for the rest of a packet that was sent again")

    def test_another_key(self):
        i18n.set_language("en")
        one, two = self.network(a={}, b={"accountKey": keys.b64u(OTHER), "accountKeyId": keys.key_id(OTHER)})
        for text in "ab":
            one.send(text)
        wait(lambda: self.told, "the notice")
        time.sleep(0.2)
        self.assertEqual(self.told, [i18n.t("notify_other_key")])
        self.assertEqual(two.clipboard_manager.arrived, [])


class TestMessagesAboutFiles(FilesCase):
    OWN_KEY = {"accountKey": keys.b64u(KEY), "accountKeyId": keys.key_id(KEY)}

    def setUp(self):
        super().setUp()
        self.server.protection = {"v": 2, "keyId": keys.key_id(KEY)}

    def test_files_arrive_and_the_server_reads_nothing(self):
        for way in ("tcp", "relay"):
            if way == "relay":
                self.only_relay()
            with self.subTest(way):
                self.server.messages.clear()
                one, two = self.pair(encrypted=False, key=None, **self.OWN_KEY)
                path = self.write("Báo cáo.pdf", os.urandom(700_000))
                self.send(one, two, path)
                self.assertEqual(self.finish(one, two), ("done", "done"))
                self.assertEqual(self.last(two)["way"], way)
                self.assertTrue(self.server.messages)
                self.assertTrue(all(body.keys() == {"sealed2"} for _, _, body in self.server.messages))
                one.stop()
                two.stop()

    def test_a_recorded_offer_does_nothing(self):
        one, two = self.pair(key=None, **self.OWN_KEY)
        self.send(one, two, self.write("a.txt", b"x"))
        self.finish(one, two)
        offer = next(body for source, _, body in self.server.messages if source == one.device_name)
        name = two.signals.line.session
        two.signals.reconnect()
        wait(lambda: two.signals.line is not None and two.signals.line.session != name and two.signals.devices, "connecting anew")
        before = len(two.transfers())
        other = RawDevice(self.server, user="lan")  # The server itself, say.
        wait(lambda: any(device["name"] == "Lạ" for device in two.signals.devices), "the stranger")
        two_id = two.signals.own_id
        for body in (offer, offer, {"op": "offer", "transfer": "x"}, {"sealed2": "?"}, {"sealed2": 5}, None):
            other.send(two_id, body)
        self.assertIsNone(other.silent_for(1), "nothing is answered")
        self.assertEqual(len(two.transfers()), before)
        self.assertEqual(two.signals.line._dropped, {"notForUs": 2, "form": 4})

    def test_a_device_with_another_key(self):
        told = []
        self.server.protection = None
        with mock.patch.object(signaling.protection, "check", return_value=False):
            one = self.device("Máy một", key=None, **self.OWN_KEY)
            two = self.device("Máy hai", key=None, accountKey=keys.b64u(OTHER), accountKeyId=keys.key_id(OTHER))
        two._on_other_key = told.append
        wait(lambda: one.signals.devices and two.signals.devices, "finding each other")
        for _ in range(3):
            one.send_body(two.signals.own_id, {"op": "cancel"})
        wait(lambda: told, "the notice")
        time.sleep(0.2)
        self.assertEqual(len(told), 1)

    def test_a_device_without_a_name_gets_nothing(self):
        one = self.device("Máy một", key=None, **self.OWN_KEY)
        other = RawDevice(self.server)
        wait(lambda: one.signals.devices, "the other")
        with self.assertRaises(ConnectionError):
            one.send_body(other.id, {"op": "cancel"})

    def test_a_login_that_is_worth_nothing_any_more(self):
        self.server.protection = {"v": 2, "keyId": keys.key_id(OTHER)}
        one = self.device("Máy một", key=None, **self.OWN_KEY)
        wait(lambda: one.signals.state == signaling.SIGN_IN, "the end")
        self.server.protection = None  # An older server was put back.
        one.signals.reconnect()
        wait(lambda: one.signals.state == signaling.NEEDS_UPDATE, "the word about the server")

    def test_when_the_login_ends_nothing_goes_on(self):
        one, two = self.pair(key=None, **self.OWN_KEY)
        self.slow_disk()
        self.send(one, two, self.write("a.bin", bytes(64 * 1024 * 1024)))
        wait(lambda: self.last(two)["done"], "the first data")
        name = two.signals.line.session
        two.end_all("signed_out")
        two.connect_anew()
        self.assertEqual(self.last(two)["reason"], "signed_out")
        wait(lambda: self.last(one)["reason"], "the other end", 40)
        wait(lambda: two.signals.line is not None and two.signals.line.session != name, "another connection")


if __name__ == "__main__":
    unittest.main()
