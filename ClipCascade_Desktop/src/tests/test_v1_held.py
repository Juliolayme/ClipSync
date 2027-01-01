"""Files that the server keeps for a device that is off (docs/v1/HELD.md): the vectors, and real endpoints over a stand-in server."""
import hashlib
import itertools
import json
import logging
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

import v1_support

v1_support.ensure_crypto()

import i18n  # noqa: E402
from account.keys import b64u, key_id, unb64u  # noqa: E402
from fake_held_server import FakeHeldServer, device_id  # noqa: E402
from files import folders, present, saving, signaling  # noqa: E402
from files.errors import TransferError  # noqa: E402
from files import service as files_service  # noqa: E402
from files.service import FileService  # noqa: E402
from held import client, content, notes, service, transfer  # noqa: E402
from held.service import HeldService  # noqa: E402
from test_v1_files import KEY, MIB, RawDevice, wait  # noqa: E402
from utils.pause import Pause  # noqa: E402
from v1_support import MemoryConfig  # noqa: E402

VECTORS = os.path.join(v1_support.SRC_DIR, "..", "..", "docs", "v1", "held_vectors.json")
PHONE = device_id("lan.phone")


class Folder(unittest.TestCase):
    def setUp(self):
        self.folder = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)

    def write(self, name, data=b""):
        path = os.path.join(self.folder, "source", *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as target:
            target.write(data)
        return path

    @staticmethod
    def read(folder):
        """{path: content} of everything in there; a part file would show too."""
        found = {}
        for top, _, names in os.walk(folder):
            for name in names:
                path = os.path.join(top, name)
                with open(path, "rb") as source:
                    found[os.path.relpath(path, folder).replace(os.sep, "/")] = source.read()
        return found


class TestVectors(Folder):
    def setUp(self):
        super().setUp()
        with open(VECTORS, encoding="utf-8") as source:
            self.vectors = json.load(source)

    def source(self, files):
        """`files` as (path, bytes)."""
        paths = [self.write(f"{number}", data) for number, (_, data) in enumerate(files)]
        source = content.Source([(name, len(data)) for name, data in files], paths)
        self.addCleanup(source.close)
        return source

    def save(self, plain, folder="saved"):
        root = os.path.join(self.folder, folder)
        os.makedirs(root)
        target = content.Target(root, len(plain))
        self.addCleanup(target.discard)
        for number in range(content.records_of(len(plain))):
            target.take(plain[number * content.PIECE:(number + 1) * content.PIECE])
        self.assertEqual(target.finished, len(target.files))
        return self.read(root)

    def test_sizes(self):
        for size in self.vectors["sizes"]:
            count = content.records_of(size["plainBytes"])
            self.assertEqual(count, size["records"], size)
            self.assertEqual(sum(content.record_bytes(size["plainBytes"], number) for number in {0, count - 1})
                             + max(0, count - 2) * (content.PIECE + content.OVERHEAD), size["heldBytes"], size)

    def test_contents(self):
        for number, case in enumerate(self.vectors["contents"]):
            files = [(path, unb64u(data) if data else b"") for path, data in case["files"]]
            key, nonce = unb64u(case["key"]), unb64u(case["firstNonce"])
            source = self.source(files)
            plain = source.piece(0)
            self.assertEqual(b64u(plain), case["plain"], case["name"])
            record = content.seal_piece(key, 0, True, plain, nonce)
            self.assertEqual([b64u(record)], case["records"], case["name"])
            self.assertEqual(self.save(content.open_record(key, 0, True, record), f"saved{number}"), dict(files))

    def test_a_large_file(self):
        case = self.vectors["large"]
        data = bytes((number * 31 + number // 256) % 256 for number in range(case["size"]))
        self.assertEqual(hashlib.sha256(data).hexdigest(), case["contentSha256"])
        source = self.source([(case["path"], data)])
        self.assertEqual(source.plain_bytes, case["plainBytes"])
        key, nonces = unb64u(case["key"]), [unb64u(nonce) for nonce in case["nonces"]]
        records = [content.seal_piece(key, number, number == len(nonces) - 1, source.piece(number), nonce)
                   for number, nonce in enumerate(nonces)]
        self.assertEqual([hashlib.sha256(record).hexdigest() for record in records], case["recordSha256"])
        plain = b"".join(content.open_record(key, number, number == len(records) - 1, record)
                         for number, record in enumerate(records))
        self.assertEqual(self.save(plain), {case["path"]: data})

    def test_records_that_were_changed(self):
        for case in self.vectors["badRecords"]:
            given = unb64u(case["key"]), case["n"], case["last"], unb64u(case["record"])
            if case["opens"]:
                content.open_record(*given)
                continue
            with self.assertRaises(ValueError, msg=case["name"]):
                content.open_record(*given)

    def test_lists_that_are_refused(self):
        for number, case in enumerate(self.vectors["badPlains"]):
            with self.assertRaises(TransferError, msg=case["name"]) as caught:
                self.save(unb64u(case["plain"]), f"bad{number}")
            self.assertEqual(caught.exception.reason, "damaged", case["name"])
            self.assertEqual(self.read(os.path.join(self.folder, f"bad{number}")), {}, case["name"])

    def test_notes(self):
        found, case = self.vectors["notes"], self.vectors["notes"]["device"]
        key, to = unb64u(case["accountKey"]), case["to"]
        plain = found["json"].encode()
        self.assertEqual(notes.seal_for_device(key, case["id"], to, plain, unb64u(found["nonce"])), case["note"])
        self.assertEqual(notes.open_for_device(key, case["id"], to, case["note"]), plain)
        note = notes.read(plain)
        self.assertEqual(
            notes.write(note["key"], note["name"], note["count"], note["folders"], note["bytes"], note["from"]), plain)
        for bad in case["bad"]:
            with self.assertRaises(ValueError, msg=bad["name"]):
                notes.open_for_device(unb64u(bad["accountKey"]), bad["id"], bad["to"], bad["note"])

    def test_notes_that_make_no_sense(self):
        note = json.loads(self.vectors["notes"]["json"])
        for change in ({"v": 2}, {"v": True}, {"key": "AAAA"}, {"name": 5}, {"name": ""}, {"count": 0}, {"count": 20_001},
                       {"bytes": -1}, {"folders": "1"}, {"from": None}):
            with self.assertRaises(ValueError, msg=change):
                notes.read(json.dumps({**note, **change}).encode())
        for plain in (b"[]", b"5", b"\xff", b"", b"[" * 100_000):
            with self.assertRaises(ValueError):
                notes.read(plain)
        shown = notes.read(json.dumps({**note, "name": "../a\u202egpj.exe", "from": "L\u202ean\n"}).encode())
        self.assertEqual((shown["name"], shown["from"]), (".._a_gpj.exe", "Lan"))


class TestContent(Folder):
    def test_any_piece_again_and_again(self):
        sizes = [0, 3 * content.PIECE // 2, 0, 0, 5, content.PIECE, 0]
        data = [os.urandom(size) for size in sizes]
        files = [(f"{number}", size) for number, size in enumerate(sizes)]
        source = content.Source(files, [self.write(f"{number}", part) for number, part in enumerate(data)])
        self.addCleanup(source.close)
        pieces = [source.piece(number) for number in range(content.records_of(source.plain_bytes))]
        self.assertEqual({len(piece) for piece in pieces[:-1]}, {content.PIECE})
        self.assertTrue(b"".join(pieces).endswith(b"".join(data)))
        for number in (0, 2, 1, 1, 0, 1, 2, len(pieces) - 1):
            self.assertEqual(source.piece(number), pieces[number], number)
        self.assertEqual(source.done(0)[1], 0, "not even the list")
        self.assertEqual(source.done(source.plain_bytes), (len(files), sum(sizes)))

    def test_a_boundary_exactly_between_two_files(self):
        front = 4 + len('[["a",1000000],["b",0],["c",7]]')
        data = [os.urandom(content.PIECE - front), b"", b"1234567"]
        files = [(name, len(part)) for name, part in zip("abc", data)]
        source = content.Source(files, [self.write(name, part) for name, part in zip("abc", data)])
        self.addCleanup(source.close)
        self.assertEqual(source.plain_bytes, content.PIECE + 7)
        self.assertEqual([source.piece(1), source.piece(0)[-5:], source.piece(1)], [data[2], data[0][-5:], data[2]])

    def test_a_file_that_changes(self):
        def change_size(path):
            with open(path, "ab") as target:
                target.write(b"more")

        def change_time(path):
            os.utime(path, (1, 1))

        for change in (change_size, change_time, os.remove):
            path = self.write("a.bin", os.urandom(3 * content.PIECE))
            source = content.Source([("a.bin", 3 * content.PIECE)], [path])
            source.piece(0)
            source.close()
            change(path)
            with self.assertRaises(TransferError) as caught:
                source.piece(1)
                source.piece(2)
                source.piece(3)
            source.close()
            self.assertEqual((caught.exception.reason, caught.exception.file),
                             ("unreadable" if change is os.remove else "changed", "a.bin"))

    def test_a_list_longer_than_a_piece(self):
        name = "n" * 200
        files = [(f"{name}{number}", 1) for number in range(12_000)]
        path = self.write("one", b"x")
        source = content.Source(files, [path] * len(files))
        self.assertGreater(len(source._front), 2 * content.PIECE)
        root = os.path.join(self.folder, "saved")
        os.mkdir(root)
        target = content.Target(root, source.plain_bytes)
        for number in range(content.records_of(source.plain_bytes)):
            self.assertEqual(os.listdir(root) == [], target.files is None)
            target.take(source.piece(number))
        self.assertEqual(len(os.listdir(root)), 12_000)
        source.close()

    def test_paths_that_lead_out_of_the_folder(self):
        for files in ([["../a", 1]], [["/a", 1]], [["a", 1], ["A", 1]], [["a/b", 1], ["a", 1]], [["C:\\a", 1]]):
            front = json.dumps(files).encode()
            plain = len(front).to_bytes(4, "big") + front + b"x" * len(files)
            target = content.Target(self.folder, len(plain))
            with self.assertRaises(TransferError, msg=files):
                target.take(plain)
            self.assertEqual(os.listdir(self.folder), [])


class HeldCase(Folder):
    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def setUp(self):
        super().setUp()
        self.addCleanup(i18n.set_language, "en")
        self.server = FakeHeldServer().start()
        self.addCleanup(self.server.stop)
        self.patch(signaling, "RECONNECT_WS_TIMER", 0.3)
        self.patch(transfer, "TRY_AGAIN_SEC", (0.05, 0.1))
        self.patch(transfer, "BUSY_SEC", 0.05)
        self.patch(service, "RETRY_SEC", (0.1,))
        self.ended = []

    def device(self, name="Máy bàn", login="lan", config=None, **settings):
        """The app on a computer. `config` is that of an earlier start."""
        folder = os.path.join(self.folder, login)
        os.makedirs(folder, exist_ok=True)
        config = config or MemoryConfig(**{
            "server_url": self.server.url, "cookie": {"JSESSIONID": login}, "cipher_enabled": True,
            "hashed_password": KEY, "receive_files": True, "device_name": name,
            "default_file_download_location": folder, **settings})
        device = FileService(config, on_end=lambda ended: self.ended.append((name, ended)))
        device.config, device.test_folder = config, folder
        device.pause = Pause(config)
        self.addCleanup(device.stop)
        self.add_held(device, login)
        self.addCleanup(device.held.stop)
        device.start()
        device.held.start()
        return device

    def add_held(self, device, login):
        HeldService(device.config, device, device.pause)

    def quit(self, device):
        device.held.stop()
        device.stop()

    def desk(self, **settings):
        """This computer, with a phone that is off."""
        self.server.sign_in("lan.phone", "Điện thoại", "android")
        desk = self.device(**settings)
        wait(lambda: desk.snapshot()["off"]["devices"], "the device that is off")
        return desk

    @staticmethod
    def last(device):
        found = device.transfers()
        return found[0] if found else {"phase": None, "reason": None}

    def send(self, device, *paths, to=PHONE):
        self.assertIsNone(device.send(to, list(paths)))

    def wait_held(self, device):
        wait(lambda: self.last(device)["phase"] in ("held", "ended"), "the server to have it")
        self.assertEqual((self.last(device)["phase"], self.last(device)["reason"]), ("held", None))

    def wait_end(self, device):
        wait(lambda: self.last(device)["phase"] == "ended", "the end")
        return self.last(device)["reason"]

    def there(self, state="ready"):
        return [parcel for parcel in self.server.parcels.values() if parcel.state == state]


class TestSending(HeldCase):
    def test_from_one_that_is_on_to_one_that_was_off(self):
        photo, film = os.urandom(3000), os.urandom(5 * MIB + 17)
        folder = os.path.dirname(self.write("Ảnh Đà Lạt/a.jpg", photo))
        self.write("Ảnh Đà Lạt/Ngày 1/film.mp4", film)
        self.write("Ảnh Đà Lạt/Ngày 1/trống", b"")
        single = self.write("ghi chú.txt", b"xin chao")
        desk = self.desk()
        self.send(desk, folder, single)
        self.wait_held(desk)
        waiting = self.last(desk)
        self.assertEqual([waiting[field] for field in ("name", "count", "folders", "total", "device", "direction")],
                         ["Ảnh Đà Lạt", 4, 1, len(photo) + len(film) + 8, "Điện thoại", "send"])
        self.assertEqual(present.status_text(waiting), "Waiting for Điện thoại to come on. 24 h left.")
        wait(lambda: self.ended, "the notice")
        self.assertEqual(present.notification(self.ended[0][1])[0], "The server has the files")
        # Nothing that the server has can be read there.
        kept = self.there()[0]
        for secret in ("Đà Lạt".encode(), b"film", b"xin chao", "Máy bàn".encode()):
            self.assertNotIn(secret, b"".join(kept.records) + unb64u(kept.asked["note"]))

        phone = self.device("Điện thoại", "lan.phone")
        self.assertEqual(self.wait_end(phone), "done")
        self.assertEqual(self.read(phone.test_folder), {
            "Ảnh Đà Lạt/a.jpg": photo, "Ảnh Đà Lạt/Ngày 1/film.mp4": film, "Ảnh Đà Lạt/Ngày 1/trống": b"",
            "ghi chú.txt": b"xin chao"})
        received = self.last(phone)
        self.assertEqual((received["device"], received["direction"], received["name"]), ("Máy bàn", "receive", "Ảnh Đà Lạt"))
        self.assertEqual(received["folder"], phone.test_folder, "where both of what was chosen are")
        self.assertIn("Sent while this device was off", present.status_text(received))
        self.assertIn("Sent while this device was off", present.notification(received)[1])
        self.assertEqual(self.wait_end(desk), "done")
        self.assertEqual(present.status_text(self.last(desk)), "Điện thoại has received it.")
        self.assertEqual(self.there("saved")[0].records, [])
        # It stays the same row, and only one.
        self.assertEqual([row["id"] for row in desk.transfers()], [waiting["id"]])

    def test_an_account_with_a_key_of_its_own(self):
        own = {"cipher_enabled": False, "hashed_password": None, "accountKey": b64u(KEY), "accountKeyId": key_id(KEY)}
        self.server.protection = {"v": 2, "keyId": key_id(KEY)}
        desk = self.desk(**own)
        self.send(desk, self.write("a.txt", b"abc"))
        self.wait_held(desk)
        phone = self.device("Điện thoại", "lan.phone", **own)
        self.assertEqual(self.wait_end(phone), "done")
        self.assertEqual(self.read(phone.test_folder), {"a.txt": b"abc"})

    def test_several_come_one_after_the_other_and_nothing_twice(self):
        desk = self.desk()
        for number in range(4):
            self.send(desk, self.write(f"{number}.txt", bytes([number]) * 10))
        wait(lambda: len(self.there()) == 4, "all four")
        phone = self.device("Điện thoại", "lan.phone")
        wait(lambda: len(self.there("saved")) == 4, "all four over there")
        self.assertEqual(self.read(phone.test_folder), {f"{number}.txt": bytes([number]) * 10 for number in range(4)})
        self.assertEqual([row["name"] for row in phone.transfers()], ["3.txt", "2.txt", "1.txt", "0.txt"])
        wait(lambda: all(row["reason"] == "done" for row in desk.transfers()), "hearing of it")

    def test_broken_lines(self):
        data = os.urandom(9 * MIB)
        path = self.write("a.bin", data)
        for how in ("before", "after"):
            with self.subTest(how):
                desk = self.desk()
                seen = {}

                def fault(method, path, how=how):
                    if method == "GET" and path == "/held":
                        return None
                    seen[method, path] = seen.get((method, path), 0) + 1
                    return how if seen[method, path] == 1 else None

                self.server.fault = fault  # The first try of everything fails.
                self.send(desk, path)
                self.wait_held(desk)
                self.assertEqual(len(self.there()), 1)
                self.server.fault = lambda method, path: None
                self.quit(desk)
                self.server.parcels.clear()

    def test_the_line_breaks_while_receiving(self):
        data = os.urandom(20 * MIB)
        desk = self.desk()
        self.send(desk, self.write("a.bin", data))
        self.wait_held(desk)
        breaks = itertools.cycle(["middle", "before", None])
        self.server.fault = lambda method, path: next(breaks) if "/records/" in path else None
        phone = self.device("Điện thoại", "lan.phone")
        self.assertEqual(self.wait_end(phone), "done")
        self.assertEqual(self.read(phone.test_folder), {"a.bin": data})
        asked = [path for method, path in self.server.asked if method == "GET" and "/records/" in path]
        self.assertGreater(len(asked), 4)

    def test_requests_grow_on_a_quick_line_and_shrink_on_a_slow_one(self):
        pace = client.Pace()
        grown = []
        for seconds in (1, 1, 1, 1, 10, 21, 21, 21, 21, 1):
            pace.took(seconds)
            grown.append(pace.records)
        self.assertEqual(grown, [2, 4, 8, 8, 8, 4, 2, 1, 1, 2])
        pace.broke()
        self.assertEqual(pace.records, 1)
        desk = self.desk()
        self.send(desk, self.write("a.bin", bytes(30 * MIB)))
        self.wait_held(desk)
        puts = [int(path.rpartition("/")[2]) for method, path in self.server.asked if method == "PUT"]
        self.assertEqual(puts, [0, 1, 3, 7, 15, 23])

    def test_the_server_goes_away_for_too_long(self):
        self.patch(transfer, "KEEP_TRYING_SEC", 0.5)
        desk = self.desk()
        self.server.fault = lambda method, path: "before" if method == "PUT" else None
        self.send(desk, self.write("a.bin", bytes(10)))
        self.assertEqual(self.wait_end(desk), "held_failed")
        self.assertEqual(self.server.parcels, {}, "and leaves nothing there")

    def test_a_line_that_large_requests_do_not_survive(self):
        """Or a proxy that lets none through. None of such a request counts, so the same size again would never do."""
        put = self.server._put
        largest = 3 * content.PIECE

        def fails(parcel, number, body, size):
            if len(body) > largest:
                raise ConnectionError
            return put(parcel, number, body, size)

        self.patch(self.server, "_put", fails)
        self.patch(self.server._http, "handle_error", lambda *args: None)
        desk = self.desk()
        self.send(desk, self.write("a.bin", bytes(12 * MIB)))
        self.wait_held(desk)

    def test_what_waits_for_the_network_does_not_hold_up_the_others(self):
        desk = self.desk()
        near = self.device("Máy tính", "lan.laptop")
        wait(lambda: desk.signals.devices and near.signals.own_id, "each other")
        self.server.fault = lambda method, path: "before" if path.startswith("/held") else None
        self.send(desk, self.write("a.bin", b"abc"))
        self.send(desk, self.write("b.bin", b"def"), to=near.signals.own_id)
        self.assertEqual(self.wait_end(desk), "done")
        self.assertEqual(self.read(near.test_folder), {"b.bin": b"def"})
        self.assertEqual([row["phase"] for row in desk.transfers()], ["ended", "paused"])
        self.server.fault = lambda method, path: None
        wait(lambda: desk.transfers()[1]["phase"] == "held", "its turn")

    def test_the_other_device_is_signed_out_on_the_way(self):
        desk = self.desk()

        def fault(method, path):
            if method == "PUT" and path.endswith("/1"):
                self.server.parcels[path.split("/")[2]].end("signedOut", self.server.now())

        self.server.fault = fault
        self.send(desk, self.write("a.bin", bytes(4 * MIB)))
        self.assertEqual(self.wait_end(desk), "held_signed_out")
        wait(lambda: not self.server.parcels, "nothing stays there")

    def test_a_server_that_was_restarted(self):
        desk = self.desk()
        cut = []

        def fault(method, path):
            if method == "PUT" and path.endswith("/3") and not cut:
                cut.append(self.server.drop_all())
                self.server.parcels.clear()  # It threw away what was not whole.
                return "before"

        self.server.fault = fault
        self.send(desk, self.write("a.bin", bytes(8 * MIB)))
        self.wait_held(desk)
        self.assertEqual(len(self.there()[0].records), 9)

    def test_refusals(self):
        desk = self.desk()
        path = self.write("a.bin", bytes(2 * MIB))
        off = {"accountBytes": 0, "hours": 24, "links": False}

        def refuse(**change):
            before = {name: getattr(self.server, name) for name in change}
            for name, value in change.items():
                setattr(self.server, name, value)
            count = len(desk.transfers())
            self.send(desk, path)
            wait(lambda: len(desk.transfers()) > count, "the next one")
            self.wait_end(desk)
            for name, value in before.items():
                setattr(self.server, name, value)
            return self.last(desk)

        small = {"accountBytes": 1 * MIB, "hours": 24, "links": False}
        for reason, change in (("held_too_large", {"held": small}), ("held_server_full", {"disk_full": True}),
                               ("held_used_up_day", {"traffic": 100}), ("held_off", {"held": off})):
            row = refuse(**change)
            self.assertEqual(row["reason"], reason)
            self.assertTrue(present.is_problem(row))
            self.assertNotIn("None", present.status_text(row))
        self.server.held = {**small, "accountBytes": 3 * MIB}
        self.send(desk, path)
        self.wait_held(desk)
        row = refuse()
        self.assertEqual(row["reason"], "held_full")
        self.assertEqual(present.status_text(row).replace("\u00a0", " "),
                         "The server already keeps 2 MB of your 2 GB. Cancel files that wait, or links, and try again.")
        self.server.logins["lan.phone"]["held"] = False
        self.assertEqual(refuse()["reason"], "held_cannot_take")
        del self.server.logins["lan.phone"]
        self.assertEqual(refuse()["reason"], "held_signed_out")

    def test_traffic_that_runs_out_on_the_way(self):
        desk = self.desk()
        self.server.traffic = 6 * MIB

        def fault(method, path):
            if method == "PUT" and path.endswith("/1"):
                self.server.traffic = 0

        self.server.fault = fault
        self.send(desk, self.write("a.bin", bytes(4 * MIB)))
        self.assertEqual(self.wait_end(desk), "held_used_up_day")
        self.assertEqual(self.server.parcels, {})

    def test_files_that_cannot_be_read(self):
        desk = self.desk()
        path = self.write("a.bin", bytes(3 * MIB))
        self.assertEqual(desk.send(PHONE, [path + "x"]), "unreadable")
        self.assertEqual(desk.send("A" * 22, [path]), "held_signed_out")
        self.server.fault = lambda method, asked: os.utime(path, (1, 1)) if asked.endswith("/1") else None
        with mock.patch.object(client.Pace, "took"):
            self.send(desk, path)
            self.assertEqual(self.wait_end(desk), "changed")
        self.assertEqual(self.last(desk)["file"], "a.bin")
        self.assertEqual(self.server.parcels, {})

    def test_a_busy_server_is_asked_again(self):
        desk = self.desk()
        self.server._busy["lan"] = 10
        self.send(desk, self.write("a.bin", b"abc"))
        time.sleep(0.3)
        self.assertEqual(self.last(desk)["reason"], None)
        self.server._busy["lan"] = 0
        self.wait_held(desk)
        self.patch(transfer, "KEEP_TRYING_SEC", 0.3)
        self.server._busy["lan"] = 10
        self.send(desk, self.write("b.bin", b"abc"))
        self.assertEqual(self.wait_end(desk), "held_failed", "but not for ever")


class TestWaiting(HeldCase):
    def test_one_that_is_on_and_does_not_take_it(self):
        desk = self.desk()
        self.send(desk, self.write("a.bin", b"abc"))
        self.wait_held(desk)
        self.device("Điện thoại", "lan.phone", receive_files=False)
        wait(lambda: self.last(desk)["on"], "it is on")
        self.assertEqual(present.status_text(self.last(desk)), "Waiting for Điện thoại to receive it. 24 h left.")

    def test_what_the_server_has_lost_is_said(self):
        """Also when this computer was asleep for so long that even the end is forgotten there."""
        desk = self.desk()
        self.send(desk, self.write("a.bin", b"abc"))
        self.wait_held(desk)
        self.server.parcels.clear()
        time.sleep(0.05)  # The clock of Windows goes in steps, and what is as new as the question does not count yet.
        desk.look()
        self.assertEqual(self.wait_end(desk), "held_lost")
        self.assertIn("If Điện thoại has not received them", present.notification(self.last(desk))[1])

    def test_a_server_that_was_switched_off_keeps_nothing(self):
        desk = self.desk()
        self.send(desk, self.write("a.bin", b"abc"))
        self.wait_held(desk)
        self.server.held = {"accountBytes": 0, "hours": 24}
        self.server.drop_all()
        self.assertEqual(self.wait_end(desk), "held_lost")

    def test_an_older_server_that_was_put_back_says_nothing(self):
        desk = self.desk()
        self.send(desk, self.write("a.bin", b"abc"))
        self.wait_held(desk)
        for held in (None, self.server.held):
            before = desk.signals.own_id
            self.server.held = held
            self.server.drop_all()
            wait(lambda: desk.signals.own_id not in (None, before), "the next connection")
            wait(lambda: (desk.held.refusal is None) == (held is not None), "knowing the server")
            time.sleep(0.3)
            self.wait_held(desk)
        self.device("Điện thoại", "lan.phone")
        self.assertEqual(self.wait_end(desk), "done")

    def test_without_encryption_nothing_is_said_to_be_lost(self):
        desk = self.desk()
        self.send(desk, self.write("a.bin", b"abc"))
        self.wait_held(desk)
        desk.config.data["cipher_enabled"] = False
        desk.look()
        time.sleep(0.3)
        self.wait_held(desk)

    def test_cancelling_in_the_moment_when_it_is_whole(self):
        desk = self.desk()
        keep = desk.held.keep

        def cancelled_first(upload):
            upload.cancel()
            return keep(upload)

        self.patch(desk.held, "keep", cancelled_first)
        self.send(desk, self.write("a.bin", b"abc"))
        self.assertEqual(self.wait_end(desk), "cancelled_here")
        self.assertEqual(self.server.parcels, {})

    def test_cancelling(self):
        desk = self.desk()
        self.send(desk, self.write("a.bin", b"abc"))
        self.wait_held(desk)
        desk.cancel(self.last(desk)["id"])
        self.assertEqual(self.wait_end(desk), "cancelled_here")
        self.assertEqual(self.server.parcels, {})
        self.assertIsNone(present.notification(self.last(desk)))

    def test_cancelling_too_late(self):
        """What the other device has already counts, not the wish."""
        desk = self.desk()
        self.send(desk, self.write("a.bin", b"abc"))
        self.wait_held(desk)
        with mock.patch.object(self.server, "_tell"):  # The word of it gets lost.
            phone = self.device("Điện thoại", "lan.phone")
            self.wait_end(phone)
            wait(lambda: self.there("saved"), "saved")
        desk.cancel(self.last(desk)["id"])
        self.assertEqual(self.wait_end(desk), "done")

    def test_cancelling_without_a_server(self):
        desk = self.desk()
        self.send(desk, self.write("a.bin", b"abc"))
        self.wait_held(desk)
        self.server.fault = lambda method, path: "before"
        desk.cancel(self.last(desk)["id"])
        time.sleep(0.3)
        self.assertEqual((self.last(desk)["phase"], self.last(desk)["reason"]), ("cancelling", None), "it is still there")
        self.assertIn("cancelling", present.status_text(self.last(desk)))
        self.server.fault = lambda method, path: None
        self.assertEqual(self.wait_end(desk), "cancelled_here")

    def test_cancelling_on_the_way(self):
        desk = self.desk()
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.server.fault = lambda method, path: gate.wait(5) and None if path.endswith("/1") else None
        self.send(desk, self.write("a.bin", bytes(5 * MIB)))
        wait(lambda: self.there("coming") and self.there("coming")[0].records, "the first record")
        desk.cancel(self.last(desk)["id"])
        gate.set()
        self.assertEqual(self.wait_end(desk), "cancelled_here")
        self.assertEqual(self.server.parcels, {})

    def test_the_ends(self):
        for state, reason in service.ENDS.items():
            desk = self.desk()
            self.ended.clear()
            self.send(desk, self.write("a.bin", b"abc"))
            self.wait_held(desk)
            wait(lambda: self.ended, "the notice that it waits")
            self.server._end(self.there()[0], state)
            self.assertEqual(self.wait_end(desk), reason)
            wait(lambda: len(self.ended) == 2, "the notice")
            self.assertIsNotNone(present.notification(self.ended[1][1]))
            # Cleared here, it is cleared there too, and does not come back.
            desk.clear_ended()
            wait(lambda: not self.server.parcels, "being forgotten")
            desk.look()
            time.sleep(0.1)
            self.assertEqual(desk.transfers(), [])
            self.quit(desk)

    def test_a_day_later(self):
        desk = self.desk()
        self.send(desk, self.write("a.bin", b"abc"))
        self.wait_held(desk)
        self.server.now = lambda: time.monotonic() + 22.5 * 3600
        desk.look()
        wait(lambda: present.status_text(self.last(desk)).endswith("2 h left."), "the hours")
        self.server.now = lambda: time.monotonic() + 24 * 3600 + 1
        desk.look()
        self.assertEqual(self.wait_end(desk), "held_expired")

    def test_the_other_device_is_signed_out(self):
        desk = self.desk()
        self.send(desk, self.write("a.bin", b"abc"))
        self.wait_held(desk)
        self.server.sign_out("lan.phone")
        self.assertEqual(self.wait_end(desk), "held_signed_out")
        wait(lambda: not desk.snapshot()["off"]["devices"], "it is no longer listed")

    def test_after_a_restart_of_the_app(self):
        desk = self.desk()
        for name in ("a.txt", "b.txt"):
            self.send(desk, self.write(name, b"abc"))
            wait(lambda: self.last(desk)["name"] == name and self.last(desk)["phase"] == "held", name)
        self.quit(desk)
        self.assertEqual(len(self.there()), 2, "what is whole goes on without its sender")
        wait(lambda: len(self.ended) == 2, "the notices that they wait")
        self.server._end(self.there()[0], "expired")
        self.ended.clear()
        desk = self.device(config=desk.config)
        wait(lambda: len(desk.transfers()) == 2, "both again")
        self.assertEqual(sorted((row["name"], row["reason"], row["device"]) for row in desk.transfers()),
                         [("a.txt", "held_expired", "Điện thoại"), ("b.txt", None, "Điện thoại")])
        wait(lambda: len(self.ended) == 1, "hearing of what happened meanwhile")
        self.quit(desk)
        desk = self.device(config=desk.config)
        wait(lambda: len(desk.transfers()) == 2, "both again")
        time.sleep(0.2)
        self.assertEqual(len(self.ended), 1, "but only once")

    def test_quitting_on_the_way(self):
        desk = self.desk()
        self.server.fault = lambda method, path: time.sleep(0.2) if method == "PUT" else None
        self.send(desk, self.write("a.bin", bytes(20 * MIB)))
        wait(lambda: self.there("coming") and self.there("coming")[0].records, "the first record")
        self.quit(desk)
        wait(lambda: not self.server.parcels, "nothing half stays there")

    def test_what_a_crash_left_goes_at_the_next_start(self):
        desk = self.desk()
        asked = {"id": "B" * 21 + "A", "kind": "device", "to": PHONE, "note": "AAAA", "plainBytes": 100}
        self.server._create(asked, "lan")
        desk.look()
        wait(lambda: not self.server.parcels, "being thrown away")
        self.assertEqual(desk.transfers(), [])

    def test_signing_in_again_leaves_no_rows_of_the_other_login(self):
        desk = self.desk()
        self.send(desk, self.write("a.bin", b"abc"))
        self.wait_held(desk)
        self.server.sign_out("lan")
        wait(lambda: desk.signals.state == "sign_in", "being signed out")
        wait(lambda: not desk.transfers(), "the rows")
        self.assertEqual(len(self.there()), 1, "it still reaches the phone")


class TestReceiving(HeldCase):
    def waiting(self, name="a.bin", data=b"abc", **settings):
        """Something waits for the phone."""
        desk = self.desk(**settings)
        self.send(desk, self.write(name, data))
        self.wait_held(desk)
        return desk

    def quiet(self, phone, seconds=0.4):
        time.sleep(seconds)
        self.assertEqual(self.read(phone.test_folder), {})

    def test_not_while_paused_or_switched_off(self):
        self.waiting()
        phone = self.device("Điện thoại", "lan.phone", receive_files=False)
        self.quiet(phone)
        phone.pause.begin()
        phone.set_receiving(True)
        self.quiet(phone)
        phone.pause.end()
        self.assertEqual(self.wait_end(phone), "done")

    def slowly(self, seconds=0.1):
        self.server.fault = lambda method, path: time.sleep(seconds) if method == "GET" and "/records/" in path else None

    def begun(self):
        """A phone in the middle of receiving."""
        phone = self.device("Điện thoại", "lan.phone")
        wait(lambda: self.last(phone).get("done"), "the beginning")
        return phone

    def test_a_pause_in_the_middle(self):
        data = os.urandom(20 * MIB)
        self.waiting(data=data)
        self.slowly()
        phone = self.begun()
        phone.pause.begin()
        wait(lambda: self.last(phone)["phase"] == "paused", "the pause")
        self.assertIn("sync or receiving files is paused", present.status_text(self.last(phone)))
        done = self.last(phone)["done"]
        time.sleep(0.3)
        self.assertEqual(self.last(phone)["done"], done)
        phone.pause.end()
        self.assertEqual(self.wait_end(phone), "done")
        self.assertEqual(self.read(phone.test_folder), {"a.bin": data})

    def test_receiving_is_switched_off_in_the_middle(self):
        data = os.urandom(20 * MIB)
        self.waiting(data=data)
        self.slowly()
        phone = self.begun()
        phone.set_receiving(False)
        wait(lambda: self.last(phone)["phase"] == "paused", "the pause")
        done = self.last(phone)["done"]
        time.sleep(0.3)
        self.assertEqual(self.last(phone)["done"], done)
        phone.set_receiving(True)
        self.assertEqual(self.wait_end(phone), "done")
        self.assertEqual(self.read(phone.test_folder), {"a.bin": data})

    def test_no_space_leaves_it_there(self):
        self.waiting()
        wait(lambda: self.ended, "the notice that it waits")
        with mock.patch.object(saving.shutil, "disk_usage", return_value=mock.Mock(free=1)):
            phone = self.device("Điện thoại", "lan.phone")
            self.assertEqual(self.wait_end(phone), "space_here")
            self.assertIn("The server still has the files", present.status_text(self.last(phone)))
            self.assertEqual(len(self.there()), 1)
            wait(lambda: len(self.ended) == 2, "the notice")
            before = phone.signals.own_id
            self.server.drop("Điện thoại")
            wait(lambda: phone.signals.own_id not in (None, before), "the next connection")
            time.sleep(0.5)
            self.assertEqual(len(self.ended), 2, "once is enough")
        self.server.drop("Điện thoại")
        wait(lambda: self.last(phone)["reason"] == "done", "the next connection")
        self.assertEqual(len(phone.transfers()), 1, "in the place of the first try")
        self.assertEqual(self.read(phone.test_folder), {"a.bin": b"abc"})

    def test_traffic_that_is_used_up_leaves_it_there(self):
        self.waiting()
        wait(lambda: self.ended, "the notice that it waits")
        self.server.traffic = 0
        phone = self.device("Điện thoại", "lan.phone")
        self.assertEqual(self.wait_end(phone), "held_used_up_day")
        self.assertEqual(present.status_text(self.last(phone)),
                         "Today's traffic through the server is used up. The server still has the files. They come later.")
        wait(lambda: len(self.ended) == 2, "the notice")
        before = phone.signals.own_id
        self.server.drop("Điện thoại")
        wait(lambda: phone.signals.own_id not in (None, before), "the next connection")
        time.sleep(0.5)
        self.assertEqual(len(self.ended), 2, "once is enough")
        self.server.traffic = None
        self.server.drop("Điện thoại")
        wait(lambda: self.last(phone)["reason"] == "done", "the next connection")
        self.assertEqual(self.read(phone.test_folder), {"a.bin": b"abc"})

    def test_a_folder_that_cannot_be_used(self):
        self.waiting()
        with mock.patch.object(saving, "prepare_folder", side_effect=TransferError("folder")):
            phone = self.device("Điện thoại", "lan.phone")
            self.assertEqual(self.wait_end(phone), "folder")
        self.assertEqual(len(self.there()), 1)

    def test_cancelling_here(self):
        desk = self.waiting(data=bytes(20 * MIB))
        self.slowly()
        phone = self.begun()
        phone.cancel(self.last(phone)["id"])
        self.assertEqual(self.wait_end(phone), "cancelled_here")
        self.assertEqual(self.wait_end(desk), "cancelled_there")
        self.assertEqual(self.read(phone.test_folder), {})
        self.assertEqual(len(phone.transfers()), 1)

    def test_cancelling_here_counts_when_nobody_heard_it(self):
        desk = self.waiting(data=bytes(20 * MIB))
        self.server.fault = lambda method, path: (
            "before" if path.endswith("/taken") else time.sleep(0.1) if "/records/" in path else None)
        phone = self.begun()
        phone.cancel(self.last(phone)["id"])
        self.assertEqual(self.wait_end(phone), "cancelled_here")
        wait(lambda: phone.config.data.get("held_over"), "being noted down")
        self.quit(phone)
        self.server.fault = lambda method, path: None
        phone = self.device(login="lan.phone", config=phone.config)
        self.assertEqual(self.wait_end(desk), "cancelled_there")
        self.assertEqual(self.read(phone.test_folder), {})

    def test_another_key(self):
        desk = self.waiting()
        phone = self.device("Điện thoại", "lan.phone", hashed_password=KEY[::-1])
        self.assertEqual(self.wait_end(desk), "held_unreadable")
        self.assertEqual(phone.transfers(), [], "there is nothing to show")

    def damage(self, times):
        """The second record comes wrong this often."""
        records, left = self.server._records, [times]

        def altered(parcel, number, query):
            status, answer = records(parcel, number, query)
            if number == 1 and left[0]:
                left[0] -= 1
                answer = bytes([answer[0] ^ 1]) + answer[1:]
            return status, answer

        self.patch(self.server, "_records", altered)

    def test_a_damaged_record_is_fetched_once_more(self):
        data = os.urandom(3 * MIB)
        self.waiting(data=data)
        self.damage(1)
        phone = self.device("Điện thoại", "lan.phone")
        self.assertEqual(self.wait_end(phone), "done")
        self.assertEqual(self.read(phone.test_folder), {"a.bin": data})

    def test_a_record_that_stays_damaged(self):
        desk = self.waiting(data=os.urandom(3 * MIB))
        self.damage(2)
        phone = self.device("Điện thoại", "lan.phone")
        self.assertEqual(self.wait_end(phone), "damaged")
        self.assertEqual(self.wait_end(desk), "held_damaged")
        self.assertEqual(self.read(phone.test_folder), {})

    def test_cancelled_there_meanwhile(self):
        desk = self.waiting(data=bytes(20 * MIB))
        self.slowly()
        phone = self.begun()
        desk.cancel(self.last(desk)["id"])
        self.assertEqual(self.wait_end(desk), "cancelled_here")
        self.assertEqual(self.wait_end(phone), "held_gone")
        self.assertEqual(self.read(phone.test_folder), {})

    def test_quitting_in_the_middle_and_starting_again(self):
        data = os.urandom(20 * MIB)
        self.waiting(data=data)
        self.slowly()
        phone = self.begun()
        self.quit(phone)
        self.assertEqual(self.read(phone.test_folder), {})
        self.assertEqual(len(self.there()), 1)
        phone = self.device(login="lan.phone", config=phone.config)
        self.assertEqual(self.wait_end(phone), "done")
        self.assertEqual(self.read(phone.test_folder), {"a.bin": data})

    def test_signed_out_in_the_middle(self):
        self.waiting(data=bytes(20 * MIB))
        self.slowly()
        phone = self.begun()
        self.server.sign_out("lan.phone")
        self.assertEqual(self.wait_end(phone), "signed_out")
        self.assertEqual(self.read(phone.test_folder), {})

    def test_a_server_that_gives_it_out_again(self):
        desk = self.waiting()
        parcel = self.there()[0]
        records = list(parcel.records)
        phone = self.device("Điện thoại", "lan.phone")
        self.assertEqual(self.wait_end(phone), "done")
        self.assertEqual(self.wait_end(desk), "done")
        for again in range(2):
            parcel.state, parcel.records = "ready", list(records)
            phone.look()
            wait(lambda: parcel.state == "saved", "being told")
            self.assertEqual(len(self.read(phone.test_folder)), 1)
            self.quit(phone)
            phone = self.device(login="lan.phone", config=phone.config)  # Also after a restart.
            wait(lambda: phone.signals.state == "ready", "connecting")

    def test_made_up_ends_do_not_make_it_forget_what_it_has_taken(self):
        desk = self.waiting()
        parcel = self.there()[0]
        records = list(parcel.records)
        phone = self.device("Điện thoại", "lan.phone")
        self.assertEqual(self.wait_end(phone), "done")
        self.assertEqual(self.wait_end(desk), "done")
        honest = self.server._list
        self.patch(self.server, "_list", lambda cookie: {**honest(cookie), "mine": [
            {"id": b64u(os.urandom(16)), "kind": "device", "to": PHONE, "note": "AAAA", "plainBytes": 9, "received": 1,
             "state": "saved", "secondsLeft": 9} for _ in range(service.REMEMBERED)]})
        phone.look()
        wait(lambda: len(phone.transfers()) > service.REMEMBERED, "the made-up ones")
        self.quit(phone)
        self.server._list = honest
        parcel.state, parcel.records = "ready", records
        phone = self.device(login="lan.phone", config=phone.config)
        wait(lambda: parcel.state == "saved", "being told")
        self.assertEqual(len(self.read(phone.test_folder)), 1)

    def test_the_word_that_it_is_saved_gets_lost(self):
        self.waiting()
        lost = []
        self.server.fault = lambda method, path: (
            lost.append(path) or "before" if path.endswith("/taken") and len(lost) < 3 else None)
        phone = self.device("Điện thoại", "lan.phone")
        self.assertEqual(self.wait_end(phone), "done")
        wait(lambda: self.there("saved"), "hearing of it in the end")
        self.assertEqual(len(self.read(phone.test_folder)), 1)


class TestWhatIsPossible(HeldCase):
    def off(self, device):
        found = device.snapshot()["off"]
        return found["refusal"], [(one["name"], one["held"]) for one in found["devices"]]

    def test_who_is_listed(self):
        self.server.sign_in("lan.old", "Máy cũ", "windows", held=False)
        self.server.sign_in("lan.web", "Chrome", "browser")
        self.server.sign_in("minh", "Máy của người khác", "android")
        desk = self.desk()
        self.assertEqual(self.off(desk), (None, [("Điện thoại", True), ("Máy cũ", False)]))
        phone = self.device("Điện thoại", "lan.phone")
        wait(lambda: len(self.off(desk)[1]) == 1, "it has come on")
        self.quit(phone)
        wait(lambda: len(self.off(desk)[1]) == 2, "it has gone")

    def test_old_logins_of_the_same_machine(self):
        """The last used one of a name and kind is most likely the one that comes back."""
        for number in range(3):
            self.server.sign_in(f"lan.phone{number}", "Điện thoại", "android")
        self.server.sign_in("lan.desk", "Máy bàn", files_service.KIND)
        self.server.sign_in("lan.tablet", "Máy bàn", "android")
        desk = self.desk()

        def listed():
            return [(one["name"], one["kind"], one["old"]) for one in desk.snapshot()["off"]["devices"]]

        self.assertEqual(listed(), [
            ("Điện thoại", "android", False), ("Máy bàn", "android", False), ("Máy bàn", files_service.KIND, True),
            ("Điện thoại", "android", True), ("Điện thoại", "android", True), ("Điện thoại", "android", True)])
        self.patch(files_service, "KIND", "android")
        self.device("Điện thoại", "lan.phone")
        wait(lambda: len(listed()) == 5, "it has come on")
        self.assertEqual([one for one in listed() if not one[2]], [("Máy bàn", "android", False)])

    def test_the_word_for_the_others(self):
        for encrypted in (True, False):
            other = RawDevice(self.server, user="lan.other")
            desk = self.device(cipher_enabled=encrypted)
            wait(lambda: desk.signals.devices, "each other")
            listed = other.read("DEVICES")["devices"]
            while len(listed) < 2:
                listed = other.read("DEVICES")["devices"]
            features = next(one["features"] for one in listed if one["id"] != other.id).split()
            self.assertEqual("held" in features, encrypted)
            self.assertTrue(self.server.logins["lan"]["held"], "for good")
            other.socket.close()
            self.quit(desk)

    def test_why_nothing_can_be_sent(self):
        for held, encrypted, reason in (
                (None, True, "held_old_server"), ({"accountBytes": 0, "hours": 24}, True, "held_off"),
                ({"accountBytes": "x", "hours": 24}, True, "held_old_server"),
                ({"accountBytes": 1 << 30, "hours": 24}, False, "held_encryption"),
                (None, False, "held_old_server")):
            self.server.held = held if held is None or type(held["accountBytes"]) is int else None
            desk = self.desk(cipher_enabled=encrypted)
            self.assertEqual(self.off(desk), (reason, [("Điện thoại", False)]))
            self.assertEqual(desk.send(PHONE, [self.write("a", b"")]), reason)
            self.quit(desk)

    def test_direct_transfers_go_on_as_before(self):
        desk = self.desk()
        self.assertEqual(desk.send("00000000-0000-4000-8000-000000000001", [self.write("a", b"")]), "gone")

    def test_nothing_private_in_the_log(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            desk = self.desk()
            self.send(desk, self.write("bí mật.txt", b"abc"))
            self.wait_held(desk)
            phone = self.device("Điện thoại", "lan.phone")
            self.wait_end(phone)
            self.wait_end(desk)
        text = "\n".join(logs.output)
        for private in ("bí mật", "Điện thoại", "Máy bàn", PHONE, device_id("lan"), b64u(KEY), self.folder):
            self.assertNotIn(private, text)


class TestRow(unittest.TestCase):
    """What is said about each. The window is in test_v1_ui.py."""

    def setUp(self):
        self.addCleanup(i18n.set_language, "en")

    def test_texts(self):
        row = {
            "id": "a", "direction": "send", "device": "Máy B", "name": "a.pdf", "count": 12, "total": 10 * MIB,
            "done": 5 * MIB, "folders": 1, "skipped": 0, "finished": 3, "phase": "moving", "reason": None, "way": "held",
            "rate": None, "left": None, "waits": None, "file": "a.pdf", "folder": None, "limit": 2 << 30, "used": None,
            "held": True, "held_back": False, "on": False}

        def said(**change):
            return present.status_text({**row, **change}).replace("\u00a0", " ")

        i18n.set_language("vi")
        self.assertEqual(said(), "Đang gửi lên máy chủ · Gửi đến Máy B · 3 / 12 tệp · 5 MB / 10 MB")
        self.assertEqual(said(phase="held", waits=3601), "Đang chờ Máy B bật lên. Còn 2 giờ.")
        self.assertEqual(said(phase="held", waits=0), "Đang chờ Máy B bật lên. Còn 1 giờ.")
        self.assertEqual(said(phase="held", waits=3600, on=True), "Đang chờ Máy B nhận. Còn 1 giờ.")
        self.assertEqual(said(reason="done"), "Máy B đã nhận.")
        self.assertEqual(said(reason="held_failed", file="x"),
                         "Chưa gửi được tệp lên máy chủ. Bạn kiểm tra mạng của máy này rồi gửi lại.",
                         "nothing of it stays there, so nothing about files that were sent before")
        self.assertEqual(
            said(direction="receive", reason="done", folder="/tệp", finished=12),
            "Nhận từ Máy B. Đã lưu vào /tệp · 12 tệp · Gửi lúc máy này đang tắt")
        self.assertEqual(
            said(direction="receive", phase="paused"),
            "Nhận từ Máy B · Gửi lúc máy này đang tắt · 3 / 12 tệp · đang chờ mạng, sẽ tự gửi tiếp")


if __name__ == "__main__":
    unittest.main()
