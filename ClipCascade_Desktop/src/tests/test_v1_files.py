"""Sending files between devices: two real endpoints with a stand-in for the server, over TCP and through the relay."""
import ast
import base64
import errno
import ipaddress
import json
import logging
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import types
import unittest
import uuid
from unittest import mock

import v1_support

v1_support.ensure_crypto()

import i18n  # noqa: E402
import websocket  # noqa: E402
from fake_file_server import FakeFileServer  # noqa: E402
from files import carrier, crypto, devices, network, present, saving, service, signaling, transfer  # noqa: E402
from files.panel import FilesPanel  # noqa: E402
from files.service import FileService  # noqa: E402
from v1_support import MemoryConfig  # noqa: E402

VECTORS = os.path.join(v1_support.SRC_DIR, "..", "..", "docs", "v1", "file_share_vectors.json")
KEY = bytes(range(32))
MIB = 1024 * 1024


def wait(condition, what, seconds=20):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, f"timed out: {what}"
        time.sleep(0.01)


class TestVectors(unittest.TestCase):
    def setUp(self):
        if not v1_support.ensure_crypto():
            self.skipTest("needs the real AES")
        with open(VECTORS, encoding="utf-8") as source:
            self.vectors = json.load(source)

    def bytes(self, name):
        return base64.b64decode(self.vectors[name])

    def test_signals(self):
        shared, sender, receiver = self.bytes("shared_key"), self.vectors["from"], self.vectors["to"]
        self.assertEqual(crypto.derive_key(shared, b"", b"clipcascade files signal v1"), self.bytes("signal_key"))
        body = json.loads(self.vectors["body"])
        sealed = crypto.seal_body(shared, sender, receiver, body, self.bytes("nonce"))
        self.assertEqual(sealed, {"sealed": self.vectors["sealed"]})
        self.assertEqual(crypto.open_body(shared, sender, receiver, sealed), body)
        for wrong in ((KEY[::-1], sender, receiver, sealed), (shared, receiver, sender, sealed),
                      (shared, sender, receiver, body), (shared, sender, receiver, {"sealed": "AAAA"}),
                      (shared, sender, receiver, {"sealed": "?"}), (shared, sender, receiver, None)):
            with self.assertRaises(ValueError):
                crypto.open_body(*wrong)

    def test_proofs_and_keys(self):
        secret, transfer_id = self.bytes("secret"), self.vectors["transfer"]
        for name, role in (("sender", crypto.SENDER), ("receiver", crypto.RECEIVER)):
            for proof, make in (("connect_proof", crypto.connect_proof), ("accept_proof", crypto.accept_proof)):
                self.assertEqual(
                    make(secret, transfer_id, role), base64.b64decode(self.vectors[proof][name]), msg=(proof, name))
        for name, key in self.vectors["keys"].items():
            self.assertEqual(crypto.record_key(secret, transfer_id, *name.split()), base64.b64decode(key), msg=name)

    def test_records(self):
        key = crypto.record_key(self.bytes("secret"), self.vectors["transfer"], "tcp", "data")
        sealer, opener = crypto.RecordCipher(key), crypto.RecordCipher(key)
        for record in self.vectors["records"]:
            plain, sealed = base64.b64decode(record["plain"]), base64.b64decode(record["sealed"])
            self.assertEqual(sealer.seal(plain), sealed)
            self.assertEqual(opener.open(sealed), plain)
        with self.assertRaises(ValueError):
            opener.open(sealed)  # The same record again.


class RawDevice:
    """Another device whose every message the test decides."""

    def __init__(self, server, name="Lạ", kind="android", user="lan", features=""):
        self.socket = websocket.create_connection(
            server.url.replace("http", "ws") + "/filesharing", header=[f"Cookie: JSESSIONID={user}"], timeout=10)
        self.socket.send(json.dumps({"type": "HELLO", "version": 1, "name": name, "kind": kind,
                                     **({"features": features} if features else {})}))
        self.id = self.read("WELCOME")["id"]

    def read(self, kind):
        while True:
            opcode, data = self.socket.recv_data()
            if opcode == websocket.ABNF.OPCODE_TEXT and (message := json.loads(data))["type"] == kind:
                return message

    def body(self, op=None):
        while True:
            body = self.read("MESSAGE")["body"]
            if op is None or body.get("op") == op:
                return body

    def send(self, device_id, body):
        self.socket.send(json.dumps({"type": "MESSAGE", "to": device_id, "body": body}))

    def silent_for(self, seconds):
        self.socket.settimeout(seconds)
        try:
            return self.body()
        except websocket.WebSocketTimeoutException:
            return None
        finally:
            self.socket.settimeout(10)


class FilesCase(unittest.TestCase):
    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)
        return value

    def setUp(self):
        self.addCleanup(i18n.set_language, "en")
        # Stopped with the error log quiet: some tests end with connections cut.
        self.folder = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.server = FakeFileServer().start()
        self.addCleanup(self.server.stop)
        # Two devices on one computer meet at its loopback address, which is refused otherwise.
        self.patch(network, "_NEARBY", [*network._NEARBY, ipaddress.ip_network("127.0.0.0/8")])
        self.patch(transfer, "own_addresses", lambda: ["127.0.0.1"])
        self.patch(signaling, "RECONNECT_WS_TIMER", 0.3)
        self.ended = []

    def only_relay(self):
        self.patch(network, "is_nearby", lambda address: False)
        self.patch(transfer, "CONNECT_TIMEOUT_SEC", 0.2)

    def device(self, name, encrypted=True, key=KEY, kind=None, **settings):
        folder = os.path.join(self.folder, name)
        os.makedirs(folder, exist_ok=True)
        config = MemoryConfig(
            server_url=self.server.url, cookie={"JSESSIONID": "lan"}, cipher_enabled=encrypted, hashed_password=key,
            receive_files=True, device_name=name, default_file_download_location=folder, **settings)
        device = FileService(config, on_end=lambda ended: self.ended.append((name, ended)))
        device.test_folder, device.config = folder, config
        self.addCleanup(device.stop)
        if kind is not None:
            with mock.patch.object(service, "KIND", kind):
                device.start()
                wait(lambda: device.signals.state == "ready", "connecting")
        else:
            device.start()
        return device

    def pair(self, **options):
        one, two = self.device("Máy một", **options), self.device("Máy hai", **options)
        wait(lambda: one.signals.devices and two.signals.devices, "finding each other")
        return one, two

    def write(self, name, content=b"", size=None):
        folder = os.path.join(self.folder, "source")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "wb") as target:
            target.write(content)
            if size is not None:
                target.truncate(size)
        return path

    @staticmethod
    def id_of(sender, receiver):
        return next(device["id"] for device in sender.signals.devices if device["name"] == receiver.device_name)

    def send(self, sender, receiver, *paths):
        self.assertIsNone(sender.send(self.id_of(sender, receiver), list(paths)))

    @staticmethod
    def last(device):
        transfers = device.snapshot()["transfers"]
        return transfers[0] if transfers else {"phase": None, "reason": None, "done": 0}

    def finish(self, *devices):
        for device in devices:
            wait(lambda: self.last(device)["phase"] == "ended", "the end of the transfer")
        return tuple(self.last(device)["reason"] for device in devices)

    def files(self, device):
        """What is in its folder; a part file would show too. Only after a transfer: Windows locks what is open."""
        result = {}
        for name in os.listdir(device.test_folder):
            with open(os.path.join(device.test_folder, name), "rb") as source:
                result[name] = source.read()
        return result

    def slow_disk(self, seconds=0.05):
        write = saving.PartFile.write

        def slow(part, data):
            time.sleep(seconds)
            write(part, data)

        self.patch(saving.PartFile, "write", slow)


class TestTransfers(FilesCase):
    def test_files_arrive_whole_every_way(self):
        contents = {"Báo cáo quý 4.pdf": os.urandom(3 * MIB + 17), "trống.txt": b"", "một.bin": b"1",
                    "đúng khối.bin": os.urandom(carrier.BLOCK_BYTES)}
        paths = [self.write(name, content) for name, content in contents.items()]
        for way in ("tcp", "relay"):
            if way == "relay":
                self.only_relay()
            for encrypted in (True, False):
                with self.subTest(way=way, encrypted=encrypted):
                    self.server.messages.clear()
                    self.ended.clear()
                    one, two = self.pair(encrypted=encrypted)
                    self.send(one, two, *paths)
                    self.assertEqual(self.finish(one, two), ("done", "done"))
                    self.assertEqual(self.files(two), contents)
                    self.assertEqual([self.last(device)["way"] for device in (one, two)], [way, way])
                    self.assertEqual(self.last(one)["done"], sum(map(len, contents.values())))
                    wait(lambda: len(self.ended) == 2, "telling the user")
                    seen = json.dumps([body for _, _, body in self.server.messages], ensure_ascii=False)
                    self.assertEqual("Báo cáo" in seen, not encrypted, "the server reads names only without encryption")
                    one.stop()
                    two.stop()
                    shutil.rmtree(two.test_folder)

    def test_a_phone_is_reached_without_this_computer_listening(self):
        """Then Windows shows no question about its firewall."""
        listened = []
        listen = network.Rendezvous._listen
        self.patch(network.Rendezvous, "_listen", staticmethod(lambda: (listened.append(1), listen())[1]))
        phone, computer = self.device("Điện thoại", kind="android"), self.device("Máy", kind="windows")
        wait(lambda: phone.signals.devices and computer.signals.devices, "finding each other")
        path = self.write("a.txt", b"x")
        self.send(computer, phone, path)
        self.assertEqual(self.finish(computer, phone), ("done", "done"))
        self.assertEqual(len(listened), 1)  # The stand-in for the phone, which talks to a computer.
        self.send(phone, computer, path)
        wait(lambda: len(computer.snapshot()["transfers"]) == 2 and self.last(computer)["phase"] == "ended", "the way back")
        self.assertEqual(self.last(computer)["way"], "tcp")
        self.assertEqual(len(listened), 2)

    def test_both_directions_at_once_and_a_queue(self):
        one, two = self.pair()
        self.slow_disk(0.01)
        for number in range(3):
            self.send(one, two, self.write(f"{number}.bin", bytes([number]) * MIB))
            self.send(two, one, self.write(f"back {number}.bin", bytes([number]) * MIB))
        wait(lambda: all([found["reason"] for found in device.snapshot()["transfers"]] == ["done"] * 6
                         for device in (one, two)), "six transfers")
        self.assertEqual(sorted(self.files(two)), ["0.bin", "1.bin", "2.bin"])
        self.assertEqual(sorted(self.files(one)), ["back 0.bin", "back 1.bin", "back 2.bin"])

    def test_more_files_than_one_offer_holds(self):
        one, two = self.pair()
        paths = [self.write(f"{number:03} {'tên dài ' * (number % 20)}.txt", str(number).encode()) for number in range(520)]
        self.send(one, two, *paths)
        batches = len(one.snapshot()["transfers"])
        self.assertGreater(batches, 1)
        wait(lambda: [found["reason"] for found in two.snapshot()["transfers"]] == ["done"] * batches, "all files", 60)
        self.assertEqual(sorted(self.files(two).values()), sorted(str(number).encode() for number in range(520)))
        for _, _, body in self.server.messages:
            self.assertLess(len(json.dumps(body)), 60_000)

    def test_a_large_file_needs_no_memory(self):
        one, two = self.pair()
        path = self.write("phim.mkv", b"start", size=400 * MIB)
        before, most = memory_in_use(), 0
        self.send(one, two, path)
        while self.last(two)["phase"] != "ended":
            most = max(most, memory_in_use())
            self.assertIsNone(self.last(one)["reason"] if self.last(one)["reason"] != "done" else None)
            time.sleep(0.02)
        self.assertEqual(self.finish(one, two), ("done", "done"))
        self.assertEqual(os.path.getsize(os.path.join(two.test_folder, "phim.mkv")), 400 * MIB)
        print(f"\n400 MiB: {(most - before) / MIB:.0f} MiB more memory at most")
        self.assertLess(most - before, 60 * MIB)

    def test_a_direct_transfer_survives_the_loss_of_the_server(self):
        one, two = self.pair()
        self.slow_disk()
        self.send(one, two, self.write("a.bin", bytes(8 * MIB)))
        wait(lambda: self.last(two)["done"], "the first data")
        self.server.drop_all()
        self.assertEqual(self.finish(one, two), ("done", "done"))
        wait(lambda: one.signals.devices and two.signals.devices, "connecting again by itself")
        self.send(one, two, self.write("b.bin", b"b"))
        wait(lambda: "b.bin" in os.listdir(two.test_folder), "the next one")

    def relayed(self):
        """Two devices in the middle of a transfer that would go on for longer than any test looks at it."""
        one, two = self.pair()
        self.send(one, two, self.write("a.bin", bytes(40 * MIB)))
        wait(lambda: self.last(two)["done"], "the first data")
        return one, two

    def test_a_relayed_transfer_ends_with_the_server(self):
        """The server cuts one device after the other, so the second can hear first that the other one is gone."""
        self.server.passes_features = False  # Devices that can go on later are in test_v1_files_resume.py.
        self.only_relay()
        self.slow_disk()
        self.patch(transfer, "GONE_GRACE_SEC", 10)  # A busy machine can take its time between the two.
        for first in (None, "Máy một", "Máy hai"):
            with self.subTest(first=first):
                one, two = self.relayed()
                if first is not None:
                    self.server.drop(first)
                    time.sleep(0.2)
                self.server.drop_all()
                self.assertEqual(self.finish(one, two), ("connection", "connection"))
                self.assertEqual(self.files(two), {})
                one.stop()
                two.stop()

    def test_a_relayed_transfer_ends_when_one_device_is_gone(self):
        self.server.passes_features = False
        self.only_relay()
        self.slow_disk()
        for name, reasons in (("Máy một", ("connection", "gone")), ("Máy hai", ("gone", "connection"))):
            with self.subTest(name):
                one, two = self.relayed()
                self.server.drop(name)
                self.assertEqual(self.finish(one, two), reasons)
                self.assertEqual(self.files(two), {})
                one.stop()
                two.stop()

    def queue_behind_another(self, size=40 * MIB):
        """A second file waits while the first goes the direct way, which does not need the server."""
        one, two = self.pair()
        self.slow_disk()
        self.send(one, two, self.write("a.bin", bytes(size)))
        self.send(one, two, self.write("b.bin", b"b"))
        wait(lambda: self.last(two)["done"], "the first data")
        return one, two

    def test_the_queue_goes_on_after_the_server_restarted(self):
        one, two = self.queue_behind_another(12 * MIB)
        old_id = self.id_of(one, two)
        self.server.drop_all()
        wait(lambda: [found["phase"] for found in one.snapshot()["transfers"]] == ["ended"] * 2, "both")
        self.assertEqual([found["reason"] for found in one.snapshot()["transfers"]], ["done", "done"])
        self.assertNotEqual(self.id_of(one, two), old_id)
        self.assertEqual(self.files(two)["b.bin"], b"b")

    def test_the_queue_waits_a_little_for_a_device_that_is_away(self):
        one, two = self.queue_behind_another()
        two.stop()
        wait(lambda: one.snapshot()["transfers"][1]["phase"] == "ended", "the first one")
        time.sleep(0.5)
        self.assertEqual(self.last(one)["phase"], "waiting")
        two = self.device("Máy hai")
        self.assertEqual(self.finish(one), ("done",))
        self.assertEqual(self.files(two), {"b.bin": b"b"})

    def test_an_offer_nobody_could_answer_is_made_again(self):
        """The device, or the server, goes away between the offer and the answer."""
        one, content = self.device("Máy một"), self.write("a.bin", b"a")
        for end in ("device", "server"):
            with self.subTest(end):
                other = RawDevice(self.server, "Máy hai")
                wait(lambda: len(one.signals.devices) == 1, "the other one")
                self.assertIsNone(one.send(one.signals.devices[0]["id"], [content]))
                first = crypto.open_body(KEY, one.signals.own_id, other.id, other.body())
                if end == "server":
                    self.server.drop_all()
                other.socket.shutdown()
                wait(lambda: self.last(one)["phase"] == "waiting", "waiting again")
                wait(lambda: one.signals.state == "ready" and not one.signals.devices, "the connection again")
                other = RawDevice(self.server, "Máy hai")
                again = crypto.open_body(KEY, one.signals.own_id, other.id, other.body())
                self.assertEqual((again["op"], again["files"]), ("offer", first["files"]))
                # A device that only connected again would ignore an id it knows.
                self.assertFalse(again["transfer"] == first["transfer"] or again["secret"] == first["secret"])
                other.send(one.signals.own_id, crypto.seal_body(
                    KEY, other.id, one.signals.own_id, {"op": "decline", "transfer": again["transfer"], "reason": "off"},
                    bytes(12)))
                self.assertEqual(self.finish(one), ("declined_off",))
                other.socket.close()
                wait(lambda: not one.signals.devices, "the other one to leave")

    def test_an_offer_is_not_made_again_when_it_could_reach_the_wrong_one(self):
        one = self.device("Máy một")
        first, twin = RawDevice(self.server, "Máy hai"), RawDevice(self.server, "Máy hai")
        wait(lambda: len(one.signals.devices) == 2, "the others")
        self.assertIsNone(one.send(first.id, [self.write("a.bin", b"a")]))
        first.body()
        first.socket.shutdown()
        self.assertEqual(self.finish(one), ("gone",))
        self.assertIsNone(twin.silent_for(0.3))

    def test_the_queue_gives_up_on_a_device_that_stays_away(self):
        self.patch(service, "RETURN_GRACE_SEC", 0.5)
        one, two = self.queue_behind_another()
        two.stop()
        self.assertEqual(self.finish(one), ("gone",))

    def test_the_queue_never_goes_to_another_device_with_the_same_name(self):
        self.patch(service, "RETURN_GRACE_SEC", 0.5)
        one, two = self.pair()
        twin = RawDevice(self.server, "Máy hai", service.KIND)
        wait(lambda: len(one.signals.devices) == 2, "the other one")
        self.slow_disk()
        two_id = next(device["id"] for device in one.signals.devices if device["id"] != twin.id)
        for name, size in (("a.bin", 40 * MIB), ("b.bin", 1)):
            self.assertIsNone(one.send(two_id, [self.write(name, bytes(size))]))
        wait(lambda: self.last(two)["done"], "the first data")
        two.stop()
        self.assertEqual(self.finish(one), ("gone",))
        self.assertIsNone(twin.silent_for(0.3))


class TestRefusals(FilesCase):
    def send_one(self, sender, receiver, size=10):
        self.send(sender, receiver, self.write("a.bin", bytes(size)))
        return self.finish(sender)[0]

    def test_different_passwords_and_settings(self):
        for one, two in (({}, {"key": KEY[::-1]}), ({}, {"encrypted": False}), ({"encrypted": False}, {})):
            with self.subTest(one=one, two=two):
                sender, receiver = self.device("Máy một", **one), self.device("Máy hai", **two)
                wait(lambda: sender.signals.devices and receiver.signals.devices, "finding each other")
                self.assertEqual(self.send_one(sender, receiver), "encryption")
                self.assertEqual(self.files(receiver), {})
                self.assertEqual(receiver.snapshot()["transfers"], [])
                sender.stop()
                receiver.stop()

    def test_the_switch(self):
        one, two = self.pair()
        self.assertTrue(two.set_receiving(False))
        self.assertEqual(self.send_one(one, two), "declined_off")
        two.set_receiving(True)
        self.assertEqual(self.send_one(one, two), "done")

    def test_no_space(self):
        one, two = self.pair()
        with mock.patch.object(saving.shutil, "disk_usage", return_value=types.SimpleNamespace(free=9)):
            self.assertEqual(self.send_one(one, two), "space_there")
            self.assertEqual(self.finish(two), ("space_here",))

    def test_a_disk_that_fills_up(self):
        one, two = self.pair()

        class Full:
            def __init__(self, path, *args, **options):
                self.file = open(path, *args, **options)

            def write(self, data):
                raise OSError(errno.ENOSPC, "No space left on device")

            def close(self):
                self.file.close()

        with mock.patch.object(saving, "open", Full, create=True):
            self.assertEqual(self.send_one(one, two), "space_there")
        self.assertEqual(self.finish(two), ("space_here",))
        self.assertEqual(self.files(two), {})

    def test_a_folder_that_cannot_be_used(self):
        one, two = self.pair()
        two.config.data["default_file_download_location"] = ""
        occupied = self.write("ClipCascade", b"a file with the name of the folder")
        with mock.patch.object(saving, "get_downloads_folder", return_value=os.path.dirname(occupied)):
            self.assertEqual(self.send_one(one, two), "failed_there")
        self.assertEqual(self.finish(two), ("folder",))

    def test_the_limit_of_the_server(self):
        self.only_relay()
        for limit, size, expected in (
            (MIB, MIB, "done"), (MIB, MIB + 1, "unreachable"), (0, 1, "unreachable"), (0, 0, "unreachable"),
            (-1, 3 * MIB, "done"),
        ):
            with self.subTest(limit=limit, size=size):
                self.server.relay_limit = limit
                one, two = self.pair()
                self.assertEqual(self.send_one(one, two, size), expected)
                self.assertEqual(self.finish(two), (expected,))
                self.assertEqual(len(self.files(two)), expected == "done")
                one.stop()
                two.stop()
                shutil.rmtree(two.test_folder)

    def test_a_limit_lowered_meanwhile(self):
        self.only_relay()
        one, two = self.pair()
        self.server.relay_limit = 1
        self.assertEqual(self.send_one(one, two, 20 * MIB), "too_large")
        # Not the size of this file, but all that went through the server today.
        self.server.used_up = True
        self.assertEqual(self.send_one(one, two, MIB), "used_up")
        self.assertNotIn("MB", present.reason_text("used_up", limit=self.server.relay_limit))
        self.assertEqual(self.finish(two), ("failed_there",))
        self.assertEqual(self.files(two), {})

    def test_a_device_that_left(self):
        one, two = self.pair()
        device_id = self.id_of(one, two)
        two.stop()
        wait(lambda: not one.signals.devices, "noticing")
        self.assertEqual(one.send(device_id, [self.write("a.txt")]), "gone")
        self.assertEqual(one.snapshot()["transfers"], [])

    def test_files_that_cannot_be_read(self):
        one, two = self.pair()
        missing = os.path.join(self.folder, "missing")
        for paths in ([missing], [self.folder, missing]):
            self.assertEqual(one.send(self.id_of(one, two), paths), "unreadable")
        path = self.write("a.bin", b"x" * 10)
        for change, expected in (
            (lambda: os.remove(path), "unreadable"), (lambda: self.write("a.bin", b"x" * 9), "changed"),
            (lambda: self.write("a.bin", b"x" * 11), "changed"), (lambda: self.write("a.bin", b""), "changed"),
        ):
            self.write("a.bin", b"x" * 10)
            start = transfer.Outgoing._send_file

            def changed_first(outgoing, *args):
                change()
                start(outgoing, *args)

            with mock.patch.object(transfer.Outgoing, "_send_file", changed_first):
                self.send(one, two, path)
                self.assertEqual(self.finish(one, two), (expected, "failed_there"))
            self.assertEqual(self.files(two), {})


class TestCancelling(FilesCase):
    def test_either_side_while_it_runs(self):
        for way in ("tcp", "relay"):
            if way == "relay":
                self.only_relay()
            self.slow_disk()
            for who in (0, 1):
                with self.subTest(way=way, who=who):
                    devices = one, two = self.pair()
                    self.send(one, two, self.write("first.txt", b"kept"), self.write("a.bin", bytes(20 * MIB)))
                    wait(lambda: self.last(two)["done"] > MIB, "some data")
                    devices[who].cancel(self.last(devices[who])["id"])
                    self.assertEqual(self.finish(devices[who], devices[1 - who]), ("cancelled_here", "cancelled_there"))
                    self.assertEqual(self.files(two), {"first.txt": b"kept"}, "a finished file stays, a part does not")
                    self.assertEqual(self.last(two)["finished"], 1)
                    self.send(one, two, self.write("next.txt", b"n"))
                    wait(lambda: "next.txt" in os.listdir(two.test_folder), "the next one")
                    one.stop()
                    two.stop()
                    shutil.rmtree(two.test_folder)

    def test_before_it_starts(self):
        one, two = self.pair()
        self.slow_disk()
        self.send(one, two, self.write("a.bin", bytes(4 * MIB)))
        self.send(one, two, self.write("b.bin", b"b"))
        one.cancel(self.last(one)["id"])
        self.assertEqual(self.last(one)["reason"], "cancelled_here")
        wait(lambda: [found["phase"] for found in one.snapshot()["transfers"]] == ["ended"] * 2, "the first one")
        self.assertEqual(list(self.files(two)), ["a.bin"])
        self.assertEqual(len(two.snapshot()["transfers"]), 1, "the other device never heard of the second")

    def test_the_next_one_in_the_queue(self):
        """Its offer comes right after the cancel, while the other device may still be removing a large part file."""
        discard = saving.PartFile.discard
        self.patch(saving.PartFile, "discard", lambda part: (time.sleep(0.5), discard(part)))
        self.slow_disk()
        one, two = self.pair()
        self.send(one, two, self.write("a.bin", bytes(20 * MIB)))
        self.send(one, two, self.write("b.bin", b"b"))
        wait(lambda: self.last(two)["done"], "some data")
        one.cancel(one.snapshot()["transfers"][1]["id"])
        wait(lambda: [found["phase"] for found in one.snapshot()["transfers"]] == ["ended"] * 2, "both")
        self.assertEqual([found["reason"] for found in one.snapshot()["transfers"]], ["done", "cancelled_here"])
        wait(lambda: [found["phase"] for found in two.snapshot()["transfers"]] == ["ended"] * 2, "both there")
        self.assertEqual(self.files(two), {"b.bin": b"b"})

    def test_while_waiting_for_an_answer(self):
        one, other = self.device("Máy một", encrypted=False), RawDevice(self.server)
        wait(lambda: one.signals.devices, "finding it")
        self.assertIsNone(one.send(other.id, [self.write("a.txt", b"a")]))
        offer = other.body("offer")
        one.cancel(offer["transfer"])
        self.assertEqual(other.body(), {"op": "cancel", "transfer": offer["transfer"], "reason": "user"})
        self.assertEqual(self.finish(one), ("cancelled_here",))

    def test_while_connecting(self):
        self.patch(network, "is_nearby", lambda address: False)
        for who in (0, 1):
            devices = one, two = self.pair()
            self.send(one, two, self.write("a.txt", b"a"))
            wait(lambda: self.last(one)["phase"] == self.last(two)["phase"] == "connecting", "connecting")
            started = time.monotonic()
            devices[who].cancel(self.last(devices[who])["id"])
            self.assertEqual(self.finish(devices[who], devices[1 - who]), ("cancelled_here", "cancelled_there"))
            self.assertLess(time.monotonic() - started, 2)
            one.stop()
            two.stop()

    def test_after_connecting_to_the_server_again(self):
        """A direct transfer goes on meanwhile, but its devices have other ids then."""
        self.slow_disk()
        for encrypted in (True, False):
            for dropped in ("Máy một", "Máy hai", None):
                for who in (0, 1):
                    with self.subTest(encrypted=encrypted, dropped=dropped, who=who):
                        devices = one, two = self.pair(encrypted=encrypted)
                        self.send(one, two, self.write("a.bin", bytes(40 * MIB)))
                        wait(lambda: self.last(two)["done"], "some data")
                        old = {one.signals.own_id, two.signals.own_id}
                        changed = [device for device in devices if dropped in (None, device.device_name)]
                        self.server.drop(dropped) if dropped else self.server.drop_all()
                        wait(lambda: not old & {device.signals.own_id for device in changed}
                             and all(device.signals.devices and device.signals.devices[0]["id"] == other.signals.own_id
                                     for device, other in ((one, two), (two, one))), "finding each other again")
                        devices[who].cancel(self.last(devices[who])["id"])
                        self.assertEqual(
                            self.finish(devices[who], devices[1 - who]), ("cancelled_here", "cancelled_there"))
                        self.assertEqual(self.files(two), {})
                        one.stop()
                        two.stop()

    def test_only_the_same_device_may_after_connecting_again(self):
        self.slow_disk()
        for encrypted in (True, False):
            with self.subTest(encrypted=encrypted):
                one, two = self.pair(encrypted=encrypted)
                self.send(one, two, self.write("a.bin", bytes(40 * MIB)))
                wait(lambda: self.last(two)["done"], "some data")
                cancel = {"op": "cancel", "transfer": self.last(two)["id"], "reason": "user"}
                others = [RawDevice(self.server, "Máy ba", service.KIND), RawDevice(self.server, "Máy một", "android")]
                if encrypted:
                    others.append(RawDevice(self.server, "Máy một", service.KIND))  # The name alone is no proof then.
                for other in others:
                    other.send(two.signals.own_id, cancel)
                    self.assertEqual(other.silent_for(0.3) is not None, encrypted)
                self.assertIsNone(self.last(two)["reason"])
                again = RawDevice(self.server, "Máy một", service.KIND)
                if encrypted:
                    cancel = crypto.seal_body(KEY, again.id, two.signals.own_id, cancel, os.urandom(12))
                again.send(two.signals.own_id, cancel)
                self.assertEqual(self.finish(two), ("cancelled_there",))
                for other in (*others, again):
                    other.socket.close()
                one.stop()
                two.stop()

    def test_quitting(self):
        for way in ("tcp", "relay"):
            if way == "relay":
                self.only_relay()
            self.slow_disk()
            for who in (0, 1):
                devices = one, two = self.pair()
                self.send(one, two, self.write("a.bin", bytes(20 * MIB)))
                wait(lambda: self.last(two)["done"] > MIB, "some data")
                started = time.monotonic()
                devices[who].stop()
                self.assertLess(time.monotonic() - started, 4)
                self.assertEqual(self.finish(devices[1 - who]), ("cancelled_there",))
                self.assertEqual(self.files(two), {})
                devices[1 - who].stop()

    def test_quitting_without_a_server(self):
        self.server.stop()
        one = self.device("Máy một")
        time.sleep(0.3)
        started = time.monotonic()
        one.stop()
        self.assertLess(time.monotonic() - started, 2)


class TestDamage(FilesCase):
    def test_records_that_change_repeat_or_vanish(self):
        self.only_relay()

        def tamper(number, change):
            seen = []

            def on_frame(sender, sealed):
                seen.append(sealed)
                return change(sealed) if len(seen) == number else [sealed]

            return on_frame

        for name, change in {
            "changed": lambda sealed: [bytes([sealed[0] ^ 1]) + sealed[1:]],
            "repeated": lambda sealed: [sealed, sealed],
            "missing": lambda sealed: [],
            "short": lambda sealed: [sealed[:10]],
        }.items():
            for number in (1, 2, 4):
                with self.subTest(name, number=number):
                    one, two = self.pair()
                    self.server.on_frame = tamper(number, change)
                    self.send(one, two, self.write("a.bin", bytes(2 * MIB)))
                    # Either side can be the one that gets the bad record.
                    reasons = self.finish(one, two)
                    self.assertIn("damaged", reasons)
                    self.assertIn("failed_there", reasons)
                    self.assertEqual(self.files(two), {})
                    one.stop()
                    two.stop()

    def test_a_changed_record_on_a_direct_connection(self):
        one, two = self.pair()
        send = carrier.TcpCarrier._send

        def damaged(tcp, sealed):
            send(tcp, sealed[:-1] + bytes([sealed[-1] ^ 1]) if len(sealed) > 100_000 else sealed)

        self.patch(carrier.TcpCarrier, "_send", damaged)
        self.send(one, two, self.write("a.bin", bytes(MIB)))
        self.assertEqual(self.finish(one, two), ("failed_there", "damaged"))
        self.assertEqual(self.files(two), {})

    def test_a_sender_that_breaks_the_rules(self):
        """Right seals, wrong contents."""
        good = b"abc"
        digest = crypto.file_hash()
        digest.update(good)
        start, end = (1, b'{"index":0}'), (3, digest.digest())
        for name, records in {
            "wrong hash": [start, (2, good), (3, bytes(32))],
            "too much": [start, (2, good + b"d")],
            "too little": [start, (2, b"ab"), end],
            "no start": [(2, good)],
            "another file": [(1, b'{"index":1}')],
            "started twice": [start, start],
            "not JSON": [(1, b"\xff")],
            "empty data": [start, (2, b"")],
            "early end": [(4, b"")],
            "an unknown kind": [(9, b"")],
        }.items():
            with self.subTest(name):
                two = self.device("Máy hai", encrypted=False)
                other = RawDevice(self.server)
                wait(lambda: two.signals.devices, "finding it")
                transfer_id, secret = str(uuid.uuid4()), os.urandom(32)
                other.send(two.signals.own_id, {
                    "op": "offer", "transfer": transfer_id, "secret": base64.b64encode(secret).decode(),
                    "files": [{"name": "a.bin", "size": 3}], "addresses": [], "port": 0})
                other.body("accept")
                other.send(two.signals.own_id, {"op": "relay", "transfer": transfer_id})
                sealer = crypto.RecordCipher(crypto.record_key(secret, transfer_id, "relay", "data"))
                header = uuid.UUID(two.signals.own_id).bytes + uuid.UUID(transfer_id).bytes
                for kind, content in records:
                    other.socket.send_binary(header + sealer.seal(bytes([kind]) + content))
                self.assertEqual(self.finish(two), ("damaged",))
                self.assertEqual(self.files(two), {})
                two.stop()
                other.socket.close()

    def test_silence_ends_it(self):
        self.server.passes_features = False
        self.only_relay()
        self.patch(carrier, "IDLE_SEC", 0.6)
        self.patch(carrier, "_TICK_SEC", 0.1)
        one, two = self.pair()
        self.server.on_frame = lambda sender, sealed: []
        self.send(one, two, self.write("a.bin", bytes(8 * MIB)))
        self.assertIn("stalled", self.finish(one, two))
        self.assertEqual(self.files(two), {})

    def test_no_answer(self):
        self.patch(transfer, "ANSWER_TIMEOUT_SEC", 0.3)
        one, other = self.device("Máy một", encrypted=False), RawDevice(self.server)
        wait(lambda: one.signals.devices, "finding it")
        one.send(other.id, [self.write("a.txt", b"a")])
        self.assertEqual(self.finish(one), ("no_answer",))
        self.assertEqual(other.body("cancel")["reason"], "error")

    def test_a_receiver_whose_sender_never_connects(self):
        self.patch(transfer, "WAIT_FOR_SENDER_SEC", 0.3)
        two, other = self.device("Máy hai", encrypted=False), RawDevice(self.server)
        wait(lambda: two.signals.devices, "finding it")
        other.send(two.signals.own_id, TestOffers.offer())
        self.assertEqual(self.finish(two), ("stalled",))


class TestOffers(FilesCase):
    @staticmethod
    def offer(**values):
        return {"op": "offer", "transfer": str(uuid.uuid4()), "secret": base64.b64encode(bytes(32)).decode(),
                "files": [{"name": "a.txt", "size": 1}], "addresses": ["8.8.8.8", 5], "port": 50000, **values}

    def setUp(self):
        super().setUp()
        self.two = self.device("Máy hai", encrypted=False)
        self.other = RawDevice(self.server)
        wait(lambda: self.two.signals.devices, "finding it")

    def answer(self, body):
        self.other.send(self.two.signals.own_id, body)
        return self.other.body()

    def test_hostile_ones(self):
        file = {"name": "a.txt", "size": 1}
        for change in (
            {"files": []}, {"files": [file] * 501}, {"files": None}, {"files": ["a"]}, {"files": [{"name": "a"}]},
            {"files": [{"name": "a", "size": -1}]}, {"files": [{"name": "a", "size": True}]},
            {"files": [{"name": "a", "size": 1.5}]}, {"secret": "AAAA"}, {"secret": "?"}, {"secret": None},
            *({"files": [{"name": name, "size": 1}]} for name in (
                "", ".", "..", "../a", "a/b", "a\\b", "C:\\a", "a:b", "a\0b", "a\nb", "a\u202egpj.exe", 5, None,
                "\ud800")),
        ):
            with self.subTest(change=str(change)[:80]):
                body = self.offer(**change)
                self.assertEqual(self.answer(body), {"op": "decline", "transfer": body["transfer"], "reason": "invalid"})
        self.assertEqual(self.files(self.two), {})
        for nonsense in ({"op": "offer"}, self.offer(transfer="x"), self.offer(transfer=None), {"op": 5}, {},
                         {"op": "accept"}, {"op": "cancel", "transfer": []}, {"op": "relay", "transfer": "x"}):
            self.other.send(self.two.signals.own_id, nonsense)
        self.assertIsNone(self.other.silent_for(0.5))
        self.assertEqual(self.two.signals.state, "ready")

    def test_one_at_a_time_and_each_id_once(self):
        first = self.offer()
        self.assertEqual(self.answer(first)["op"], "accept")
        self.other.send(self.two.signals.own_id, first)
        second = self.offer()
        self.assertEqual(self.answer(second), {"op": "decline", "transfer": second["transfer"], "reason": "busy"})
        self.other.send(self.two.signals.own_id, {"op": "cancel", "transfer": first["transfer"], "reason": "user"})
        self.assertEqual(self.finish(self.two), ("cancelled_there",))
        self.other.send(self.two.signals.own_id, first)
        self.assertIsNone(self.other.silent_for(0.5), "a known id is ignored")
        self.assertEqual(self.answer(self.offer())["op"], "accept")

    def test_someone_else_cannot_touch_a_transfer(self):
        first = self.offer()
        self.answer(first)
        third = RawDevice(self.server, "Máy ba")
        third.send(self.two.signals.own_id, {"op": "cancel", "transfer": first["transfer"], "reason": "user"})
        third.socket.send_binary(uuid.UUID(self.two.signals.own_id).bytes + uuid.UUID(first["transfer"]).bytes + bytes(20))
        self.assertIsNone(self.other.silent_for(0.5))
        self.assertIsNone(self.last(self.two)["reason"])

    def test_an_unreadable_message_is_answered_once(self):
        unreadable = {"sealed": base64.b64encode(bytes(60)).decode()}
        self.assertEqual(self.answer(unreadable), {"op": "decline", "transfer": None, "reason": "encryption"})
        for body in (unreadable, "text", None, {"op": "decline", "transfer": None, "reason": "encryption"}):
            self.other.send(self.two.signals.own_id, body)
        self.assertIsNone(self.other.silent_for(0.5))

    def test_the_next_try_is_answered_again(self):
        """Otherwise the sender waits for nothing and then hears that this device did not answer."""
        unreadable = {"sealed": base64.b64encode(bytes(60)).decode()}
        now = time.monotonic()
        with mock.patch.object(service.time, "monotonic", side_effect=lambda: now):
            self.assertEqual(self.answer(unreadable)["reason"], "encryption")
            now += 2.9
            self.other.send(self.two.signals.own_id, unreadable)
            self.assertIsNone(self.other.silent_for(0.5))
            now += 0.2
            self.assertEqual(self.answer(unreadable)["reason"], "encryption")

    def test_a_flood_through_the_relay_does_not_pile_up(self):
        self.patch(carrier, "_MAX_QUEUED", MIB)
        self.slow_disk(0.5)
        body = self.offer(files=[{"name": "a.bin", "size": 100 * MIB}])
        self.answer(body)
        self.other.send(self.two.signals.own_id, {"op": "relay", "transfer": body["transfer"]})
        header = uuid.UUID(self.two.signals.own_id).bytes + uuid.UUID(body["transfer"]).bytes
        sealer = crypto.RecordCipher(crypto.record_key(bytes(32), body["transfer"], "relay", "data"))
        for kind, content in [(1, b'{"index":0}')] + [(2, bytes(carrier.BLOCK_BYTES))] * 8:
            self.other.socket.send_binary(header + sealer.seal(bytes([kind]) + content))
        self.assertEqual(self.finish(self.two), ("connection",))
        self.assertEqual(self.files(self.two), {})


class TestProof(FilesCase):
    def setUp(self):
        super().setUp()
        self.secret, self.transfer_id = os.urandom(32), str(uuid.uuid4())
        self.meeting = network.Rendezvous(self.secret, self.transfer_id, crypto.RECEIVER, listen=True)
        self.addCleanup(self.meeting.close)

    def dial(self, secret=None, transfer_id=None, role=crypto.SENDER):
        dialling = network.Rendezvous(secret or self.secret, transfer_id or self.transfer_id, role, listen=False)
        self.addCleanup(dialling.close)
        dialling.dial(["127.0.0.1"], self.meeting.port)
        return dialling.first(2)

    def test_only_the_right_one_gets_in(self):
        self.assertIsNone(self.dial(secret=os.urandom(32)))
        self.assertIsNone(self.dial(transfer_id=str(uuid.uuid4())))
        self.assertIsNone(self.dial(role=crypto.RECEIVER))
        connection = self.dial()  # It is still listening.
        connection.sendall(b"x")
        found, candidates, deadline = None, [], time.monotonic() + 5
        while found is None and time.monotonic() < deadline:
            found = self.meeting.first_with_data(candidates, 0.1)
        self.assertEqual(found.recv(1), b"x")
        connection.close()
        found.close()

    def test_someone_who_says_nothing_is_cut_off(self):
        self.patch(network, "PROOF_TIMEOUT_SEC", 0.3)
        with socket.create_connection(("127.0.0.1", self.meeting.port), timeout=5) as silent, \
                socket.create_connection(("127.0.0.1", self.meeting.port), timeout=5) as slow:
            slow.sendall(b"CCFS1")
            for connection in (silent, slow):
                self.assertEqual(connection.recv(1), b"")

    def test_a_listener_that_does_not_know_the_secret(self):
        with socket.create_server(("127.0.0.1", 0)) as impostor:
            dialling = network.Rendezvous(self.secret, self.transfer_id, crypto.SENDER, listen=False)
            dialling.dial(["127.0.0.1"], impostor.getsockname()[1])
            connection, _ = impostor.accept()
            with connection:
                connection.recv(100)
                connection.sendall(bytes(32))
                self.assertIsNone(dialling.first(0.5))
            dialling.close()

    def test_it_stops_listening(self):
        self.meeting.close()

        def refused():
            try:
                socket.create_connection(("127.0.0.1", self.meeting.port), timeout=0.2).close()
            except OSError:
                return True

        wait(refused, "closing the port")

    def test_only_nearby_addresses(self):
        self.patch(network, "_NEARBY", network._NEARBY[:-1])
        for address in ("192.168.1.5", "10.0.2.2", "172.31.0.1", "100.100.1.1", "169.254.1.1", "fd7a:115c::1", "fe80::1"):
            self.assertTrue(network.is_nearby(address), msg=address)
        for address in ("127.0.0.1", "8.8.8.8", "172.32.0.1", "100.128.0.1", "2001:4860::1", "::1", "0.0.0.0",
                        "::ffff:8.8.8.8", "example.com", ""):
            self.assertFalse(network.is_nearby(address), msg=address)

    def test_own_addresses(self):
        self.patch(network, "_NEARBY", network._NEARBY[:-1])
        adapters = [types.SimpleNamespace(ips=[
            types.SimpleNamespace(is_IPv4=":" not in ip, ip=ip if ":" not in ip else (ip, 0, 0))]) for ip in (
                "127.0.0.1", "169.254.3.4", "fe80::1", "fd00::1", "192.168.1.5", "8.8.8.8", "10.0.0.1",
                *(f"10.0.1.{number}" for number in range(9)))]
        with mock.patch.dict(sys.modules, ifaddr=types.SimpleNamespace(get_adapters=lambda: adapters)), \
                mock.patch.object(network, "_main_address", return_value=["10.0.0.1"]):
            found = network.own_addresses()
        self.assertEqual(found[:2], ["10.0.0.1", "192.168.1.5"])
        self.assertEqual(len(found), 8)
        for address in network.own_addresses():  # Of this very computer.
            self.assertTrue(network.is_nearby(address))


class TestSaving(FilesCase):
    def save(self, name, content=b"new"):
        part = saving.PartFile(self.folder, name, len(content))
        part.write(content)
        digest = crypto.file_hash()
        digest.update(content)
        return os.path.basename(part.finish(digest.digest()))

    def test_nothing_is_replaced(self):
        with open(os.path.join(self.folder, "a.tar.gz"), "wb") as old:
            old.write(b"old")
        self.assertEqual([self.save("a.tar.gz") for _ in range(3)], ["a.tar (1).gz", "a.tar (2).gz", "a.tar (3).gz"])
        with open(os.path.join(self.folder, "a.tar.gz"), "rb") as old:
            self.assertEqual(old.read(), b"old")
        long_name = "ế" * 85  # 255 bytes, the most there can be.
        self.assertEqual(len({self.save(long_name) for _ in range(3)}), 3)

    def test_two_files_with_one_name_in_one_transfer(self):
        one, two = self.pair()
        paths = []
        for folder in ("x", "y"):
            os.makedirs(os.path.join(self.folder, folder))
            paths.append(os.path.join(self.folder, folder, "a.txt"))
            with open(paths[-1], "w") as target:
                target.write(folder)
        self.send(one, two, *paths)
        self.finish(one, two)
        self.assertEqual(self.files(two), {"a.txt": b"x", "a (1).txt": b"y"})

    def test_awkward_names(self):
        secret = base64.b64encode(bytes(32)).decode()
        for name, expected in (("CON.txt", "_CON.txt"), ("a?.txt", "a_.txt"), ("a. ", "a"), ("x" * 300 + ".txt", None)):
            _, [(safe, _)], _ = FileService._parse_offer({"secret": secret, "files": [{"name": name, "size": 0}]})
            self.assertTrue(safe == expected or expected is None and len(safe) == 255 and safe.endswith(".txt"), msg=safe)

    def test_names_this_computer_allows_and_others_do_not(self):
        used = set()
        self.assertEqual(
            [saving.outgoing_name(f"folder{os.sep}{name}", used) for name in (
                "a:b.txt", "a_b.txt", "a\u202eb", "a\nb", "aux", "tên tệp.txt")],
            ["a_b.txt", "a_b (1).txt", "a_b", "a_b (1)", "_aux", "tên tệp.txt"])
        for name in used:
            self.assertTrue(saving.names_are_safe([name]))

    def test_leftovers_go_at_the_next_start(self):
        two = self.device("Máy hai")
        for name in (".clipcascade-1234.part", "của bạn.part"):
            with open(os.path.join(two.test_folder, name), "wb"):
                pass
        two.stop()
        self.device("Máy hai")
        wait(lambda: os.listdir(two.test_folder) == ["của bạn.part"], "cleaning up")

    def test_the_folder(self):
        with mock.patch.object(saving, "get_downloads_folder", return_value="downloads"):
            usual = os.path.join("downloads", "ClipCascade")
            for chosen, expected in (("", usual), (os.path.join(self.folder, "gone"), usual), (self.folder, self.folder)):
                config = MemoryConfig(default_file_download_location=chosen)
                self.assertEqual(saving.receive_folder(config), expected)


class TestConnection(FilesCase):
    def test_older_servers(self):
        for old in (True, "login"):
            self.server.old = old
            one = self.device("Máy một")
            wait(lambda: one.signals.state == "needs_update", "noticing")
            self.assertEqual(one.snapshot()["devices"], [])
            one.stop()

    def test_a_session_that_has_ended(self):
        self.server.sessions = {"someone else"}
        one = self.device("Máy một")
        wait(lambda: one.signals.state == "sign_in", "noticing")

    def test_a_server_that_comes_later(self):
        port = self.server._http.server_port
        self.server.stop()
        one = self.device("Máy một")
        time.sleep(0.5)
        self.assertEqual(one.signals.state, "connecting")
        self.server = FakeFileServer(port).start()
        self.addCleanup(self.server.stop)
        wait(lambda: one.signals.state == "ready", "connecting by itself")

    def test_only_devices_of_the_same_user(self):
        one, _ = self.device("Máy một", encrypted=False), RawDevice(self.server, user="minh")
        wait(lambda: one.signals.state == "ready", "connecting")
        self.assertEqual(one.signals.devices, [])

    def test_names(self):
        one, two = self.pair()
        self.assertTrue(two.rename("  Máy\n của\u202e Lan " + "x" * 100))
        wait(lambda: [device["name"] for device in one.signals.devices] == [two.device_name], "the new name")
        self.assertEqual(two.config.data["device_name"], two.device_name)
        self.assertEqual(len(two.device_name), 64)
        self.assertTrue(two.device_name.startswith("Máy của Lan"))
        two.rename("")
        self.assertEqual((two.config.data["device_name"], two.device_name), ("", service.computer_name()))
        wait(lambda: [device["name"] for device in one.signals.devices] == [service.computer_name()], "the usual name")

    def test_a_new_name_waits_for_the_transfer(self):
        self.only_relay()
        one, two = self.pair()
        self.slow_disk()
        self.send(one, two, self.write("a.bin", bytes(6 * MIB)))
        wait(lambda: self.last(two)["done"], "the first data")
        two.rename("Tên mới")
        self.assertEqual(self.finish(one, two), ("done", "done"))
        wait(lambda: [device["name"] for device in one.signals.devices] == ["Tên mới"], "the new name")

    def test_the_transfers_can_be_seen_while_the_folder_cannot_be_reached(self):
        one, two = self.pair()
        self.send(one, two, self.write("a.txt", b"a"))
        self.finish(one, two)
        shown = two.snapshot()["transfers"]
        with mock.patch.object(saving, "receive_folder", side_effect=AssertionError("looked for the folder")):
            self.assertEqual(two.transfers(), shown)

    def test_nothing_private_in_the_log(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            one, two = self.pair()
            self.send(one, two, self.write("bí mật.txt", b"x"))
            self.finish(one, two)
        text = "\n".join(logs.output)
        self.assertNotIn("bí mật", text)
        self.assertNotIn(KEY.hex(), text)


class TestPresentation(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, "en")

    def test_every_reason_has_its_text(self):
        folder = os.path.join(v1_support.SRC_DIR, "files")
        reasons = set()
        for name in os.listdir(folder):
            if name.endswith(".py"):
                with open(os.path.join(folder, name), encoding="utf-8") as source:
                    tree = ast.parse(source.read())
                for node in ast.walk(tree):
                    if (isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant)
                            and (getattr(node.func, "id", None) == "TransferError"
                                 or getattr(node.func, "attr", None) == "end")):
                        reasons.add(node.args[0].value)
        self.assertGreater(len(reasons), 8)
        for reason in reasons:
            self.assertIn(f"files_end.{reason}", i18n.STRINGS["en"])
        for phase in (transfer.WAITING, transfer.ASKING, transfer.CONNECTING, transfer.MOVING):
            self.assertIn(f"files_state.{phase}", i18n.STRINGS["en"])
        for state in (signaling.CONNECTING, signaling.NEEDS_UPDATE, signaling.SIGN_IN):
            self.assertIn(f"files_{state}_title", i18n.STRINGS["en"])

    def test_sizes_and_times(self):
        sizes = (0, 1, 1536, 1023 * 1024, MIB, int(1.5 * MIB), 100 * MIB, 5 * 1024 * MIB, 1 << 50)
        self.assertEqual([present.size_text(size).replace("\u00a0", " ") for size in sizes], [
            "0 KB", "1 KB", "2 KB", "1023 KB", "1 MB", "1.5 MB", "100 MB", "5 GB", "1024 TB"])
        self.assertEqual([present.left_text(seconds) for seconds in (0.2, 59, 90, 3599, 7300)], [
            "1 s left", "59 s left", "2 min left", "1 h 0 min left", "2 h 2 min left"])
        i18n.set_language("vi")
        self.assertEqual(present.size_text(int(1.5 * MIB)), "1,5\u00a0MB")

    def test_notifications(self):
        ended = {"direction": "receive", "device": "Máy Lan", "name": "a" * 200, "count": 1, "reason": "done",
                 "folder": "/downloads" * 40, "file": "a", "limit": 0, "finished": 1, "folders": 0, "skipped": 0}
        for language in i18n.LANGUAGES:
            i18n.set_language(language)
            title, message = present.notification(ended)
            self.assertEqual(title, i18n.t("notify_download_done"))
            self.assertLessEqual(len(message), 250)
            self.assertIsNone(present.notification({**ended, "reason": "cancelled_here"}))
            self.assertIn("Máy Lan", present.notification({**ended, "reason": "gone"})[1])
            self.assertEqual(
                present.notification({**ended, "direction": "send"})[0], i18n.t("files_sent_title"))

    def test_the_tray_shows_what_is_moving(self):
        moving = {"direction": "receive", "device": "Máy Lan", "phase": "moving", "reason": None, "done": 45, "total": 100}
        self.assertEqual(present.tray_text([{**moving, "phase": "waiting"}, moving]), "Receiving files from Máy Lan")
        self.assertEqual(present.tray_text([{**moving, "reason": "done"}]), "")


class TestDevices(unittest.TestCase):
    def test_finding_one_again(self):
        lan, lan_again, twin = ({"id": number, "name": "Lan", "kind": "android"} for number in "123")
        laptop = {"id": "4", "name": "Lan", "kind": "windows"}
        for listed, by_name, expected in (
            ([laptop, lan], True, lan), ([lan, twin], False, lan), ([laptop, lan_again], True, lan_again),
            ([lan_again, twin], True, None), ([lan_again], False, None), ([laptop], True, None), ([], True, None),
        ):
            with self.subTest(listed=listed, by_name=by_name):
                self.assertIs(devices.find_again(lan, listed, by_name), expected)


class TestPanel(unittest.TestCase):
    def test_what_the_window_may_ask(self):
        opened, files = threading.Event(), mock.Mock(stopping=False)
        files.send.side_effect = [None, "gone"]
        files.snapshot.return_value = {"transfers": [{"id": "1", "folder": v1_support.SRC_DIR}, {"id": "2", "folder": None}]}
        panel = FilesPanel(files, lambda folder: opened.set() if folder == v1_support.SRC_DIR else None)
        self.assertEqual([panel._answer({"op": "send", "device": "x", "paths": ["a"]}) for _ in range(2)], ["", "gone"])
        self.assertEqual([panel._answer({"op": "open", "id": name}) for name in ("1", "2", "3")], [True, False, False])
        self.assertTrue(opened.wait(5))
        with self.assertRaises(ValueError):
            panel._answer({"op": "other"})

    def test_a_window_that_does_not_ask_is_told_once(self):
        files = mock.Mock(stopping=False)
        panel = FilesPanel(files, None)
        panel.notify_changed = mock.Mock()
        changed = files.add_listener.call_args[0][0]
        changed()
        panel.notify_changed.assert_not_called()
        panel._answer({"op": "state"})
        for _ in range(3):
            changed()
        panel.notify_changed.assert_called_once_with()


def memory_in_use():
    if sys.platform == "win32":
        import win32api
        import win32process
        return win32process.GetProcessMemoryInfo(win32api.GetCurrentProcess())["WorkingSetSize"]
    if sys.platform == "linux":
        with open("/proc/self/statm") as source:
            return int(source.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    return 0


if __name__ == "__main__":
    unittest.main()
