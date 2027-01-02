"""A transfer goes on after the line broke: real sockets that a small proxy cuts, and a stand-in for the server.

See docs/v1/NEXT3.md, section 2. The cases without a broken line are in test_v1_files.py.
"""
import base64
import json
import os
import random
import socket
import threading
import time
import unittest
import uuid
from unittest import mock

import v1_support

v1_support.ensure_crypto()

from files import carrier, crypto, network, present, saving, service, transfer  # noqa: E402
from test_v1_files import MIB, VECTORS, FilesCase, RawDevice, wait  # noqa: E402

NEXT_VECTORS = os.path.join(os.path.dirname(VECTORS), "next3_vectors.json")
PROOF_BYTES = network._HELLO_BYTES + 32  # What goes over a direct connection before the first record.


class Wire:
    """The network between two devices, for direct connections. Breaks after a number of bytes, or when told to."""

    def __init__(self):
        self.limits = []  # For each connection that carries records: after how many bytes it breaks.
        self.broken = 0
        self.frozen = threading.Event()
        self.closed = False  # Nobody gets through at all.
        self._pairs = set()
        self._lock = threading.Lock()

    def port_to(self, port):
        """A port that leads to this one."""
        listener = socket.create_server(("127.0.0.1", 0))
        listener.settimeout(15)
        threading.Thread(target=self._accept, args=(listener, port), daemon=True).start()
        return listener.getsockname()[1]

    def cut(self):
        with self._lock:
            pairs, self._pairs = self._pairs, set()
        for ends in pairs:
            for end in ends:
                try:
                    end.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
        self.broken += bool(pairs)

    def _accept(self, listener, port):
        with listener:
            try:
                one, _ = listener.accept()
                one.settimeout(None)
                if self.closed:
                    one.close()
                    return
                other = socket.create_connection(("127.0.0.1", port), timeout=5)
                other.settimeout(None)
            except OSError:
                return
        ends = one, other
        with self._lock:
            self._pairs.add(ends)
        count = {"bytes": 0, "limit": None, "broken": False}
        for source, target in (ends, ends[::-1]):
            threading.Thread(target=self._copy, args=(ends, source, target, count), daemon=True).start()

    def _copy(self, ends, source, target, count):
        try:
            while data := source.recv(65536):
                while self.frozen.is_set():
                    time.sleep(0.01)
                with self._lock:
                    count["bytes"] += len(data)
                    records = count["bytes"] - PROOF_BYTES
                    if records > 0 and count["limit"] is None:
                        count["limit"] = self.limits.pop(0) if self.limits else float("inf")
                if records > 0 and records > count["limit"]:
                    data = data[:max(0, len(data) - int(records - count["limit"]))]
                    if data:
                        target.sendall(data)
                    with self._lock:
                        self.broken += not count["broken"]  # The other direction may be just as far.
                        count["broken"] = True
                    break
                target.sendall(data)
        except OSError:
            pass
        with self._lock:
            self._pairs.discard(ends)
        for end in ends:
            try:
                end.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def removed(path):
    """Windows removes no file that is open, and the sender compares it at each try."""
    try:
        os.remove(path)
        return True
    except PermissionError:
        return False


class ResumeCase(FilesCase):
    def setUp(self):
        super().setUp()
        self.wire = Wire()
        dial = network.Rendezvous.dial
        self.patch(network.Rendezvous, "dial", lambda meeting, addresses, port: port and dial(
            meeting, addresses, self.wire.port_to(port)))
        self.patch(transfer, "ASK_AGAIN_SEC", (0.4,))
        self.phases = {}

    def device(self, name, **options):
        device = super().device(name, **options)
        seen = self.phases.setdefault(name, [])

        def look():
            for found in device.transfers():
                if not seen or seen[-1] != found["phase"]:
                    seen.append(found["phase"])

        device.add_listener(look)
        return device

    def some_files(self):
        contents = {"Báo cáo.pdf": os.urandom(300_000), "trống.txt": b"", "một.bin": b"1",
                    "phim.mkv": os.urandom(6 * MIB + 17), "cuối.bin": os.urandom(2 * MIB)}
        return contents, [self.write(name, content) for name, content in contents.items()]

    def arrives(self, one, two, contents, paths, way=None):
        self.send(one, two, *paths)
        self.assertEqual(self.finish(one, two), ("done", "done"))
        self.assertEqual(self.files(two), contents)
        if way is not None:
            self.assertEqual([self.last(device)["way"] for device in (one, two)], [way, way])
        for device in (one, two):
            last = self.last(device)
            self.assertEqual((last["done"], last["finished"]), (last["total"], len(paths)))

    def cut_when_file_ends(self, number, cut):
        """Just after the receiver has given this file its name."""
        finish, seen = saving.PartFile.finish, []

        def finished(part, digest):
            finish(part, digest)
            seen.append(part)
            if len(seen) == number:
                cut()

        self.patch(saving.PartFile, "finish", finished)

    def paused(self, *devices, seconds=20):
        for device in devices:
            wait(lambda: self.last(device)["phase"] == "paused", "the pause", seconds)

    def crash(self, device):
        """The process is gone without a word."""
        device.stopping = True
        for found in list(device._transfers):
            found.resumes = False
            found.end("connection", tell=False)
        device._outbox.put(None)
        device.signals.stop(2)


class TestDirect(ResumeCase):
    def test_cut_after_some_bytes(self):
        contents, paths = self.some_files()
        total = sum(map(len, contents.values()))
        for limits in ([0], [10], [1000], [300_100], [2 * MIB], [total - 1000], [0, 0], [MIB, 100, 3 * MIB]):
            with self.subTest(limits=limits):
                one, two = self.pair()
                self.wire.broken, self.wire.limits = 0, list(limits)
                self.arrives(one, two, contents, paths, "tcp")
                self.assertEqual(self.wire.broken, len(limits))
                self.assertIn("paused", self.phases["Máy một"])
                self.ended.clear()
                self.leave(one, two)

    def leave(self, *devices):
        for device in devices:
            device.stop()
            for name in os.listdir(device.test_folder):
                os.remove(os.path.join(device.test_folder, name))

    def test_cut_between_files(self):
        contents, paths = self.some_files()
        for number in (1, 2, 4, 5):  # 5 is the last: everything is written, and "all sent" is still on its way.
            with self.subTest(number=number):
                one, two = self.pair()
                self.cut_when_file_ends(number, self.wire.cut)
                self.arrives(one, two, contents, paths, "tcp")
                self.leave(one, two)

    def test_only_the_word_that_all_is_saved_gets_lost(self):
        contents, paths = self.some_files()
        one, two = self.pair()
        release = two.release
        two.release = lambda found: (self.wire.cut(), release(found))
        self.arrives(one, two, contents, paths)
        self.assertIn("paused", self.phases["Máy một"])
        self.assertNotIn("paused", self.phases["Máy hai"])
        self.assertEqual(len(two.snapshot()["transfers"]), 1)
        wait(lambda: len(self.ended) == 2, "telling the user, once on each side")

    def test_after_a_while_the_receiver_has_forgotten(self):
        contents, paths = self.some_files()
        self.patch(service, "REMEMBER_SEC", 0)
        one, two = self.pair()
        release = two.release
        two.release = lambda found: (self.wire.cut(), release(found))
        self.send(one, two, *paths)
        self.assertEqual(self.finish(one, two), ("forgotten", "done"))

    def test_many_times_and_both_ways_at_once(self):
        chance = random.Random(5)
        one, two = self.pair()
        self.wire.limits = [chance.randrange(3 * MIB) for _ in range(12)]
        contents = {name: os.urandom(12 * MIB + number) for number, name in enumerate(("đi.bin", "về.bin"))}
        self.send(one, two, self.write("đi.bin", contents["đi.bin"]))
        self.send(two, one, self.write("về.bin", contents["về.bin"]))
        for device in (one, two):
            wait(lambda: [found["reason"] for found in device.snapshot()["transfers"]] == ["done"] * 2, "both", 60)
        self.assertEqual({**self.files(one), **self.files(two)}, contents)
        self.assertGreater(self.wire.broken, 6)

    def test_silence_is_a_broken_line_too(self):
        self.patch(carrier, "IDLE_SEC", 1)
        self.patch(carrier, "_TICK_SEC", 0.1)
        contents, paths = self.some_files()
        self.slow_disk(0.02)
        one, two = self.pair()
        self.send(one, two, *paths)
        wait(lambda: self.last(two)["done"] > 500_000, "some data")
        self.wire.frozen.set()
        self.paused(one, two)
        self.wire.cut()
        self.wire.frozen.clear()
        self.assertEqual(self.finish(one, two), ("done", "done"))
        self.assertEqual(self.files(two), contents)

    def test_back_under_another_id_the_old_line_is_given_up(self):
        """A phone that goes from Wi-Fi to mobile data. Its old connection would look alive for half a minute."""
        self.patch(transfer, "NEW_ID_SILENCE_SEC", 0.5)
        one, two = self.pair()
        path = self.write("a.bin", os.urandom(40 * MIB))
        self.patch(saving.PartFile, "write", lambda part, data, write=saving.PartFile.write: (time.sleep(0.005), write(part, data)))
        self.send(one, two, path)
        wait(lambda: self.last(one)["done"] > MIB, "moving")
        self.wire.frozen.set()
        time.sleep(1.5)
        self.assertEqual(self.last(one)["phase"], "moving", "it could still be slow")
        self.assertEqual(self.last(one)["way"], "tcp")
        self.server.drop("Máy hai")
        wait(lambda: "paused" in self.phases["Máy một"], "noticing", 8)
        self.wire.frozen.clear()
        self.assertEqual(self.finish(one, two), ("done", "done"))

    def test_under_another_id_itself_it_gives_up_a_silent_line(self):
        """The same when this computer is the one that has another network."""
        self.patch(transfer, "NEW_ID_SILENCE_SEC", 0.5)
        one, two = self.pair()
        path = self.write("a.bin", os.urandom(40 * MIB))
        self.slow_disk(0.005)
        self.send(one, two, path)
        wait(lambda: self.last(one)["done"] > MIB, "moving")
        self.wire.frozen.set()
        self.server.drop("Máy một")
        wait(lambda: "paused" in self.phases["Máy một"], "noticing", 8)
        self.wire.frozen.clear()
        self.assertEqual(self.finish(one, two), ("done", "done"))

    def test_everything_is_gone_for_a_while(self):
        contents, paths = self.some_files()
        self.slow_disk(0.02)
        one, two = self.pair()
        self.send(one, two, *paths)
        self.send(one, two, self.write("b.bin", b"b"))
        wait(lambda: self.last(two)["done"] > 500_000, "some data")
        self.wire.closed = True
        self.server.drop_all()
        self.wire.cut()
        self.paused(two)
        wait(lambda: one.snapshot()["transfers"][1]["phase"] == "paused", "the pause")
        shown = two.snapshot()["transfers"][0]
        self.assertGreater(shown["done"], 0)
        self.assertTrue(590 < shown["waits"] <= 600, shown["waits"])
        self.assertIsNone(shown["rate"])
        self.assertEqual(present.tray_text(two.transfers()), "Waiting for the network to receive from Máy một")
        self.assertIn("waiting for the network, will go on by itself", present.status_text(shown))
        self.assertEqual(self.ended, [], "nobody is told about a pause")
        time.sleep(1)
        self.wire.closed = False
        wait(lambda: [found["reason"] for found in one.snapshot()["transfers"]] == ["done"] * 2, "both transfers")
        wait(lambda: self.last(two)["phase"] == "ended", "both there")
        self.assertEqual(self.files(two), {**contents, "b.bin": b"b"})

    def test_a_large_file_is_not_read_again(self):
        one, two = self.pair()
        self.slow_disk(0.01)
        read, amount = transfer.Outgoing._read, []

        def counted(outgoing, size):
            data = read(outgoing, size)
            amount.append(len(data))
            return data

        self.patch(transfer.Outgoing, "_read", counted)
        self.wire.limits = [20 * MIB, 5 * MIB]
        content = os.urandom(30 * MIB)
        self.arrives(one, two, {"a.bin": content}, [self.write("a.bin", content)])
        self.assertEqual(self.wire.broken, 2)
        self.assertLess(sum(amount), 30 * MIB + 2 * (transfer.WINDOW_BYTES + MIB), "only what was on its way")

    def test_reading_the_start_again_when_there_is_no_hash(self):
        """It takes longer than the other device listens, so the next try has to find the hash ready."""
        self.patch(transfer, "READ_AGAIN_SEC", 0)
        self.patch(transfer.Outgoing, "_keep_hash", lambda *_: None)
        one, two = self.pair()
        self.wire.limits = [9 * MIB]
        content = os.urandom(15 * MIB)
        ready = transfer.Outgoing._check_point
        answers = []
        self.patch(transfer.Outgoing, "_check_point",
                   lambda outgoing, *point: answers.append(ready(outgoing, *point)) or (len(answers) > 1))
        self.arrives(one, two, {"a.bin": content}, [self.write("a.bin", content)])
        self.assertGreaterEqual(len(answers), 2)


class TestRelay(ResumeCase):
    def setUp(self):
        super().setUp()
        self.only_relay()

    def cut_at_frames(self, numbers, cut):
        """This one record and everything after it on the same connection is lost."""
        seen, numbers, lost, on_binary = [], set(numbers), set(), type(self.server)._on_binary

        def passes(client, data):
            use = data[16:32]
            if use in lost:
                return
            seen.append(use)
            if len(seen) in numbers:
                lost.add(use)
                cut()
            else:
                on_binary(self.server, client, data)

        self.server._on_binary = passes

    def test_the_server_restarts(self):
        contents, paths = self.some_files()
        for frames in ([1], [2], [4], [12], [20, 30], [58]):
            with self.subTest(frames=frames):
                one, two = self.pair()
                self.cut_at_frames(frames, self.server.drop_all)
                self.arrives(one, two, contents, paths, "relay")
                self.assertIn("paused", self.phases["Máy một"])
                TestDirect.leave(self, one, two)
                self.phases.clear()

    def test_one_side_loses_its_network(self):
        contents, paths = self.some_files()
        for name in ("Máy một", "Máy hai"):
            for encrypted in (True, False):
                with self.subTest(name, encrypted=encrypted):
                    one, two = self.pair(encrypted=encrypted)
                    self.cut_at_frames([9], lambda: self.server.drop(name))
                    self.arrives(one, two, contents, paths, "relay")
                    TestDirect.leave(self, one, two)

    def ghosts(self):
        """A function that cuts the connection of a device without the server noticing: the old id stays in the list."""
        ghost = {}

        def leave_a_ghost(name="Máy hai"):
            client = next(found for found in self.server._clients.values() if found.name == name)
            ghost.update({client.id: client})
            self.server._cut(client)

        announce = self.server._announce

        def with_the_ghost(user):
            with self.server._lock:
                present = {**self.server._clients}
                self.server._clients.update(ghost)
                announce(user)
                self.server._clients = {key: found for key, found in self.server._clients.items() if key in present}

        self.server._announce = with_the_ghost
        self.server._pass_on, pass_on = lambda client, *data: client.id in ghost or pass_on(client, *data), self.server._pass_on
        other = self.server._other
        self.server._other = lambda client, device_id: ghost.get(device_id) or other(client, device_id)
        return leave_a_ghost

    def test_a_connection_the_server_still_believes_in(self):
        """The receiver comes back under a new id while the old one is still listed. Nobody answers there."""
        self.patch(carrier, "IDLE_SEC", 1)  # The sender only notices that nothing moves.
        self.patch(carrier, "_TICK_SEC", 0.1)
        contents, paths = self.some_files()
        one, two = self.pair()
        self.cut_at_frames([9], self.ghosts())
        self.arrives(one, two, contents, paths, "relay")
        self.assertEqual(len(one.signals.devices), 2)

    def test_another_id_while_they_look_for_a_line(self):
        """A second change of network right after the first. Nobody would hear "relay", and that cost half a minute."""
        contents, paths = self.some_files()
        for name in ("Máy một", "Máy hai"):
            with self.subTest(name=name):
                one, two = self.pair()
                leave, connect, tries = self.ghosts(), transfer.Outgoing._connect, []

                def changes_once_more(outgoing, meeting, addresses, port, use, index=None):
                    """The answer has come, the line is still to be made."""
                    if index is not None:
                        tries.append(use)
                        if len(tries) == 1:
                            before = one.signals.own_id, [device["id"] for device in one.signals.devices]
                            leave(name)
                            wait(lambda: one.signals.state == "ready" and one.signals.devices and before != (
                                one.signals.own_id, [device["id"] for device in one.signals.devices]), "the new id")
                    return connect(outgoing, meeting, addresses, port, use, index)

                with mock.patch.object(transfer.Outgoing, "_connect", changes_once_more):
                    self.cut_at_frames([9], self.server.drop_all)
                    self.arrives(one, two, contents, paths, "relay")
                self.assertEqual(len(tries), 2)
                TestDirect.leave(self, one, two)

    def test_records_of_an_old_connection_are_ignored(self):
        contents, paths = self.some_files()
        one, two = self.pair()
        kept, on_binary = [], self.server._on_binary

        def late(client, data):
            if len(kept) < 12:
                kept.append((client, data))
                if len(kept) == 12:
                    self.server.drop("Máy một")
            elif len(data) > 1000:  # A long way into the next connection, the old records come once more.
                for other, old in kept[:12]:
                    for found in list(self.server._clients.values()):
                        if found.name == "Máy hai":
                            self.server._pass_on(found, 2, uuid.UUID(client.id).bytes + old[16:])
            return on_binary(client, data)

        self.server._on_binary = late
        self.arrives(one, two, contents, paths, "relay")

    def test_what_is_left_counts_for_the_limit(self):
        """A file that was too large for the server goes on through it once enough has arrived directly."""
        self.patch(network, "is_nearby", lambda address: address == "127.0.0.1")
        self.patch(transfer, "CONNECT_TIMEOUT_SEC", 1)
        self.server.relay_limit = 3 * MIB
        content = os.urandom(6 * MIB)
        one, two = self.pair()

        def cut():
            self.wire.closed = True
            self.wire.cut()

        write, seen = saving.PartFile.write, []

        def counted(part, data):
            write(part, data)
            seen.append(len(data))
            if sum(seen) == 4 * MIB:
                cut()

        self.patch(saving.PartFile, "write", counted)
        self.arrives(one, two, {"a.bin": content}, [self.write("a.bin", content)], "relay")

    def test_from_direct_to_the_server_and_back(self):
        self.patch(network, "is_nearby", lambda address: address == "127.0.0.1")
        self.patch(transfer, "CONNECT_TIMEOUT_SEC", 1)
        content = os.urandom(20 * MIB)
        one, two = self.pair()
        ways = []
        write = saving.PartFile.write

        def step(part, data):
            time.sleep(0.01)
            write(part, data)
            ways.append(self.last(two)["way"])
            if part.written == 5 * MIB:
                self.wire.closed = True
                self.wire.cut()
            elif part.written == 10 * MIB:
                self.wire.closed = False
                self.server.drop_all()

        self.patch(saving.PartFile, "write", step)
        self.arrives(one, two, {"a.bin": content}, [self.write("a.bin", content)], "tcp")
        self.assertEqual([way for number, way in enumerate(ways) if way != ways[number - 1] or not number],
                         ["tcp", "relay", "tcp"])

    def test_the_budget_of_the_server_is_used_up(self):
        """Then only a direct way helps, and the transfer waits for one."""
        self.patch(transfer, "CONNECT_TIMEOUT_SEC", 0.5)
        content = os.urandom(8 * MIB)
        one, two = self.pair()

        def cut():
            self.server.used_up = True
            self.server.drop_all()

        self.cut_at_frames([10], cut)
        self.send(one, two, self.write("a.bin", content))
        first = one._transfers[-1].id
        wait(lambda: self.server.refused - {first}, "the server to refuse")
        self.paused(one)
        time.sleep(1.5)
        self.assertEqual(self.last(one)["phase"], "paused")
        self.assertEqual(len(self.server.refused - {first}), 1, "it asks the server no more")
        self.patch(network, "is_nearby", lambda address: address == "127.0.0.1")
        self.assertEqual(self.finish(one, two), ("done", "done"))
        self.assertEqual(self.files(two), {"a.bin": content})


class TestEnding(ResumeCase):
    def break_it(self, one, two, *more, reachable=False):
        """In the middle of a transfer, with nobody able to reach anybody."""
        self.slow_disk(0.02)
        self.send(one, two, self.write("a.bin", bytes(40 * MIB)))
        wait(lambda: self.last(two)["done"], "some data")
        self.wire.closed = True
        if not reachable:
            for device in (one, two):
                url = device.config.data["server_url"]
                device.config.data["server_url"] = "http://127.0.0.1:9"
                self.addCleanup(device.config.data.update, server_url=url)
            self.server.drop_all()
        self.wire.cut()
        self.paused(one, two)

    def back(self, *devices):
        for device in devices:
            device.config.data["server_url"] = self.server.url

    def test_cancel_while_nobody_is_there(self):
        for who in (0, 1):
            with self.subTest(who=who):
                devices = one, two = self.pair()
                self.break_it(one, two)
                devices[who].cancel(self.last(devices[who])["id"])
                self.assertEqual(self.finish(devices[who]), ("cancelled_here",))
                time.sleep(0.3)
                self.assertEqual(self.last(devices[1 - who])["phase"], "paused", "it cannot know yet")
                self.back(one, two)
                self.assertEqual(self.finish(devices[1 - who]), ("cancelled_there",))
                self.assertEqual(self.files(two), {})
                self.wire.closed = False
                self.send(one, two, self.write("b.bin", b"b"))
                wait(lambda: self.last(two)["reason"] == "done", "the next one")  # Before that Windows locks the file.
                self.assertEqual(self.files(two), {"b.bin": b"b"})
                one.stop()
                two.stop()
                os.remove(os.path.join(two.test_folder, "b.bin"))

    def test_cancel_while_the_server_is_there(self):
        for who in (0, 1):
            self.server.relay_limit = 0
            devices = one, two = self.pair()
            self.break_it(one, two, reachable=True)
            started = time.monotonic()
            devices[who].cancel(self.last(devices[who])["id"])
            self.assertEqual(self.finish(devices[who], devices[1 - who]), ("cancelled_here", "cancelled_there"))
            self.assertLess(time.monotonic() - started, 2)
            self.wire.closed = False
            one.stop()
            two.stop()

    def test_it_waits_only_so_long(self):
        self.patch(transfer, "PAUSE_SEC", 1.5)
        one, two = self.pair()
        self.break_it(one, two)
        self.assertEqual(self.finish(one, two), ("waited", "waited"))
        self.assertEqual(self.files(two), {})
        wait(lambda: len(self.ended) == 2, "telling the user")
        self.assertIn("10 minutes", present.notification(self.ended[0][1])[1])

    def test_a_line_that_moves_nothing_does_not_wait_for_ever(self):
        self.patch(transfer, "PAUSE_SEC", 2)
        self.wire.limits = [0] * 1000
        one, two = self.pair()
        self.send(one, two, self.write("a.bin", bytes(MIB)))
        self.assertIn(self.finish(one)[0], ("waited", "failed_there"))
        self.assertGreater(self.wire.broken, 1)

    def test_the_receiver_was_restarted(self):
        one, two = self.pair()
        self.break_it(one, two)
        self.assertEqual(len(os.listdir(two.test_folder)), 1)
        self.crash(two)
        with open(os.path.join(two.test_folder, ".clipcascade-0123.part"), "wb"):
            pass  # What a killed process leaves.
        two = self.device("Máy hai")
        self.back(one)
        self.assertEqual(self.finish(one), ("forgotten",))
        self.assertIn("Máy hai", present.status_text(self.last(one)))
        wait(lambda: not os.listdir(two.test_folder), "removing the part file")
        self.assertEqual(two.snapshot()["transfers"], [])

    def test_the_sender_was_restarted(self):
        """What it offers next is taken at once, not declined for ten minutes."""
        one, two = self.pair()
        self.break_it(one, two)
        self.crash(one)
        self.back(two)
        self.wire.closed = False
        one = self.device("Máy một")
        wait(lambda: one.signals.devices, "finding each other")
        self.send(one, two, self.write("b.bin", b"b"))
        self.assertEqual(self.finish(one, two), ("done", "done"))
        self.assertEqual([found["reason"] for found in two.snapshot()["transfers"]], ["done", "forgotten"])
        self.assertEqual(self.files(two), {"b.bin": b"b"})

    def test_another_device_finds_it_busy(self):
        one, two = self.pair()
        self.break_it(one, two, reachable=True)
        three = self.device("Máy ba")
        wait(lambda: len(three.signals.devices) == 2, "the others")
        self.send(three, two, self.write("b.bin", b"b"))
        self.assertEqual(self.finish(three), ("declined_busy",))
        self.assertIsNone(self.last(two)["reason"])

    def test_a_file_that_changed_meanwhile(self):
        for change in ("time", "size", "gone"):
            with self.subTest(change):
                one, two = self.pair()
                self.break_it(one, two, reachable=True)
                path = os.path.join(self.folder, "source", "a.bin")
                if change == "time":
                    os.utime(path, ns=(1, 1))
                elif change == "size":
                    os.truncate(path, 41 * MIB)
                else:
                    wait(lambda: removed(path), "nobody to look at it just now")
                self.wire.closed = False
                self.assertEqual(
                    self.finish(one, two), ("unreadable" if change == "gone" else "changed", "failed_there"))
                self.assertEqual(self.files(two), {})
                one.stop()
                two.stop()

    def test_quitting_while_it_waits(self):
        for who in (0, 1):
            devices = one, two = self.pair()
            self.break_it(one, two, reachable=True)
            started = time.monotonic()
            devices[who].stop()
            self.assertLess(time.monotonic() - started, 4)
            self.assertEqual(self.finish(devices[1 - who]), ("cancelled_there",))
            self.assertEqual(self.files(two), {})
            self.wire.closed = False
            devices[1 - who].stop()

    def test_a_new_name_waits_until_the_end(self):
        """The other device looks for the old one."""
        one, two = self.pair()
        self.break_it(one, two)
        two.rename("Tên mới")
        self.back(one, two)
        self.wire.closed = False
        self.assertEqual(self.finish(one, two), ("done", "done"))
        wait(lambda: [device["name"] for device in one.signals.devices] == ["Tên mới"], "the new name")

    def test_an_older_device_or_server_changes_nothing(self):
        self.server.passes_features = False
        one, two = self.pair(encrypted=False)
        self.wire.limits = [MIB]
        self.send(one, two, self.write("a.bin", bytes(4 * MIB)))
        self.assertLessEqual(set(self.finish(one, two)), {"connection", "failed_there"})
        self.assertEqual(self.files(two), {})
        self.assertEqual({body["op"] for _, _, body in self.server.messages}, {"offer", "accept", "cancel"})
        self.assertNotIn("paused", self.phases["Máy một"] + self.phases["Máy hai"])


class TestProtocol(ResumeCase):
    """One side follows no rules."""

    def setUp(self):
        super().setUp()
        with open(NEXT_VECTORS, encoding="utf-8") as source:
            self.vectors = json.load(source)
        self.secret, self.transfer_id = base64.b64decode(self.vectors["secret"]), self.vectors["transfer"]

    def test_the_vectors(self):
        secret, use = self.secret, self.vectors["as"]

        def text(proof):
            return base64.b64encode(proof).decode()

        self.assertEqual(text(crypto.resume_proof(secret, self.transfer_id, use)), self.vectors["resume_proof"])
        for case in self.vectors["resumed_proofs"]:
            self.assertEqual(text(crypto.resumed_proof(
                secret, self.transfer_id, use, case["index"], case["offset"])), case["proof"])
        for name, role in (("sender", crypto.SENDER), ("receiver", crypto.RECEIVER)):
            self.assertEqual(text(crypto.connect_proof(secret, use, role)), self.vectors["connect_proof"][name])
            self.assertEqual(text(crypto.accept_proof(secret, use, role)), self.vectors["accept_proof"][name])
        for name, key in self.vectors["keys"].items():
            self.assertEqual(text(crypto.record_key(secret, use, *name.split())), key, msg=name)

    def receiver_in_the_middle(self, size=1000):
        """A receiver that got half of a file from a sender this test plays."""
        two = self.device("Máy hai", encrypted=False)
        other = RawDevice(self.server, features="resume folders")
        wait(lambda: two.signals.devices, "finding it")
        other.send(two.signals.own_id, {
            "op": "offer", "transfer": self.transfer_id, "secret": self.vectors["secret"],
            "files": [{"name": "a.bin", "size": size}], "addresses": [], "port": 0})
        other.body("accept")
        other.send(two.signals.own_id, {"op": "relay", "transfer": self.transfer_id})
        self.records(two, other, self.transfer_id, (1, b'{"index":0}'), (2, bytes(size // 2)))
        wait(lambda: self.last(two)["done"] == size // 2, "the first half")
        return two, other

    def records(self, two, other, use, *records):
        sealer = crypto.RecordCipher(crypto.record_key(self.secret, use, "relay", "data"))
        header = uuid.UUID(two.signals.own_id).bytes + uuid.UUID(use).bytes
        for kind, content in records:
            other.socket.send_binary(header + sealer.seal(bytes([kind]) + content))

    def resume(self, use, **values):
        proof = crypto.resume_proof(self.secret, self.transfer_id, use if values.get("proof") is None else str(uuid.uuid4()))
        return {"op": "resume", "transfer": self.transfer_id, "as": use, "addresses": [], "port": 0,
                **values, "proof": values.get("proof") or base64.b64encode(proof).decode()}

    def test_a_receiver_goes_on_only_for_the_right_one(self):
        two, other = self.receiver_in_the_middle()
        use = str(uuid.uuid4())
        good = self.resume(use)
        for wrong in ({**good, "proof": "AAAA"}, {**good, "proof": None}, {**good, "proof": good["proof"][:-4]},
                      {**good, "proof": "é\ud800"}, {**good, "as": str(uuid.uuid4())}, {**good, "as": 5}, {**good, "as": "x"},
                      self.resume(self.transfer_id)):  # The id of the transfer again would give the keys it had.
            other.send(two.signals.own_id, wrong)
        self.assertIsNone(other.silent_for(0.5))
        self.assertEqual(self.last(two)["phase"], "moving", "a wrong word breaks no line")
        other.send(two.signals.own_id, good)
        answer = other.body("resumed")
        self.assertEqual((answer["transfer"], answer["as"], answer["index"], answer["offset"]),
                         (self.transfer_id, use, 0, 500))
        self.assertEqual(base64.b64decode(answer["proof"]), crypto.resumed_proof(self.secret, self.transfer_id, use, 0, 500))
        self.assertEqual(self.last(two)["phase"], "paused")
        # The same try again, from whoever has listened: no second connection with the same keys.
        other.send(two.signals.own_id, good)
        self.assertIsNone(other.silent_for(0.5))
        other.send(two.signals.own_id, {"op": "relay", "transfer": self.transfer_id})  # A late word about the old one.
        digest = crypto.file_hash()
        digest.update(bytes(1000))
        other.send(two.signals.own_id, {"op": "relay", "transfer": use})
        self.records(two, other, use, (1, b'{"index":0,"offset":500}'), (2, bytes(500)), (3, digest.digest()), (4, b""))
        self.assertEqual(self.finish(two), ("done",))
        self.assertEqual(self.files(two), {"a.bin": bytes(1000)})
        # All is saved. Whoever asks again hears so, once for each try.
        use = str(uuid.uuid4())
        for _ in range(2):
            other.send(two.signals.own_id, self.resume(use))
        answer = other.body("resumed")
        self.assertEqual((answer["done"], answer["index"], answer["offset"]), (True, 1, 0))
        self.assertIsNone(other.silent_for(0.5))
        other.send(two.signals.own_id, {**self.resume(use), "transfer": str(uuid.uuid4())})
        self.assertEqual(other.body()["op"], "cancel")

    def test_the_line_breaks_before_the_first_record(self):
        """The sender may be moving already: its word that it goes through the server got lost with the line."""
        two, other = self.device("Máy hai", encrypted=False), RawDevice(self.server, features="resume")
        wait(lambda: two.signals.devices, "finding it")
        self.secret, self.transfer_id = os.urandom(32), str(uuid.uuid4())
        other.send(two.signals.own_id, {
            "op": "offer", "transfer": self.transfer_id, "secret": base64.b64encode(self.secret).decode(),
            "files": [{"name": "a.bin", "size": 3}], "addresses": [], "port": 0})
        other.body("accept")
        before = two.signals.own_id
        self.server.drop("Máy hai")
        wait(lambda: two.signals.own_id not in (None, before) and two.signals.devices, "being back")
        use = str(uuid.uuid4())
        other.send(two.signals.own_id, self.resume(use))
        answer = other.body()
        self.assertEqual((answer["op"], answer.get("index"), answer.get("offset")), ("resumed", 0, 0))
        other.send(two.signals.own_id, {"op": "relay", "transfer": use})
        digest = crypto.file_hash()
        digest.update(b"abc")
        self.records(two, other, use, (1, b'{"index":0}'), (2, b"abc"), (3, digest.digest()), (4, b""))
        self.assertEqual(self.finish(two), ("done",))
        self.assertEqual(self.files(two), {"a.bin": b"abc"})

    def test_a_sender_that_goes_on_elsewhere(self):
        for name, first in {
            "another place": (1, b'{"index":0,"offset":499}'), "from the start": (1, b'{"index":0}'),
            "another file": (1, b'{"index":1,"offset":500}'), "no start": (2, bytes(10)), "the end": (4, b""),
            "not a number": (1, b'{"index":0,"offset":"500"}'), "a list": (7, b'[["a",1]]'),
        }.items():
            with self.subTest(name):
                two, other = self.receiver_in_the_middle()
                use = str(uuid.uuid4())
                other.send(two.signals.own_id, self.resume(use))
                other.body("resumed")
                other.send(two.signals.own_id, {"op": "relay", "transfer": use})
                self.records(two, other, use, first)
                self.assertEqual(self.finish(two), ("damaged",))
                self.assertEqual(self.files(two), {})
                two.stop()
                other.socket.close()

    def test_a_receiver_that_lies(self):
        """It names places that cannot be, or somebody else answers in its name."""
        one, other = self.device("Máy một", encrypted=False), RawDevice(self.server, features="resume")
        wait(lambda: one.signals.devices, "finding it")
        self.patch(transfer, "ASK_AGAIN_SEC", (3,))
        self.only_relay()
        for index, offset, expected in ((0, 100, None), (0, 5 * MIB, "damaged"), (1, 1, "damaged"), (-1, 0, "damaged")):
            with self.subTest(index=index, offset=offset):
                self.assertIsNone(one.send(other.id, [self.write("a.bin", bytes(5 * MIB))]))
                offer = other.body("offer")
                secret, transfer_id = base64.b64decode(offer["secret"]), offer["transfer"]
                other.send(one.signals.own_id, {"op": "accept", "transfer": transfer_id, "addresses": [], "port": 0})
                other.body("relay")
                wait(lambda: one._transfers[-1]._sent >= MIB, "moving")
                self.server.drop("Máy một")
                asked = other.body("resume")
                self.assertEqual(base64.b64decode(asked["proof"]), crypto.resume_proof(secret, transfer_id, asked["as"]))
                answer = {"op": "resumed", "transfer": transfer_id, "as": asked["as"], "index": index, "offset": offset,
                          "addresses": [], "port": 0}
                good = base64.b64encode(crypto.resumed_proof(secret, transfer_id, asked["as"], index, offset)).decode()
                for wrong in ({"proof": "AAAA"}, {}, {"proof": good, "offset": offset + 1}, {"proof": good, "index": 2},
                              {"proof": good, "as": str(uuid.uuid4())}, {"proof": good, "index": True}):
                    other.send(one.signals.own_id, {**answer, **wrong})
                time.sleep(0.2)
                self.assertEqual(self.last(one)["phase"], "paused")
                other.send(one.signals.own_id, {**answer, "proof": good})
                if expected is None:
                    self.assertEqual(other.body()["op"], "relay")
                    wait(lambda: self.last(one)["phase"] == "moving", "going on")
                    self.assertEqual(self.last(one)["done"], 100)
                    one.cancel(transfer_id)
                    other.body("cancel")
                    expected = "cancelled_here"
                self.assertEqual(self.finish(one), (expected,))

    def test_asking_takes_longer_when_nobody_answers(self):
        self.patch(transfer, "ASK_AGAIN_SEC", (0.2, 0.2, 0.8))
        one, other = self.device("Máy một", encrypted=False), RawDevice(self.server, features="resume")
        wait(lambda: one.signals.devices, "finding it")
        self.only_relay()
        self.assertIsNone(one.send(other.id, [self.write("a.bin", bytes(5 * MIB))]))
        offer = other.body("offer")
        other.send(one.signals.own_id, {"op": "accept", "transfer": offer["transfer"], "addresses": [], "port": 0})
        other.body("relay")
        wait(lambda: self.last(one)["phase"] == "moving", "moving")
        self.server.drop("Máy một")
        asked = [(other.body("resume")["as"], time.monotonic()) for _ in range(5)]
        self.assertEqual(len({use for use, _ in asked}), 5, "each try has an id of its own")
        gaps = [after[1] - before[1] for before, after in zip(asked, asked[1:])]
        self.assertLess(max(gaps[:2]), 0.6)
        self.assertGreater(min(gaps[2:]), 0.7)


if __name__ == "__main__":
    unittest.main()
