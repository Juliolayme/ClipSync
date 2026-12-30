"""Whole folders: looking through them, the rules for paths, and sending them with the line cut now and then.

See docs/v1/NEXT3.md, section 3.
"""
import base64
import json
import os
import shutil
import sys
import time
import unicodedata
import unittest
import uuid
from unittest import mock

import v1_support

v1_support.ensure_crypto()

import i18n  # noqa: E402
from files import carrier, crypto, folders, network, present, saving, service, transfer  # noqa: E402
from files.errors import TransferError  # noqa: E402
from test_v1_files import MIB, FilesCase, RawDevice, wait  # noqa: E402
from test_v1_files_resume import NEXT_VECTORS, ResumeCase  # noqa: E402

NFC, NFD = "Ảnh Đà Lạt", unicodedata.normalize("NFD", "Ảnh Đà Lạt")


class TreeCase(FilesCase):
    def tree(self, files, name="Ảnh Đà Lạt", parent="source"):
        """A folder with these files, as {"path/in/it": content}."""
        top = os.path.join(self.folder, parent, name)
        os.makedirs(top, exist_ok=True)
        for path, content in files.items():
            path = folders.extended(os.path.join(top, *path.split("/")))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as target:
                target.write(content)
        return top

    @staticmethod
    def found(top):
        """What is in a folder: {"path/in/it": content}. Links show up as such."""
        result, top = {}, folders.extended(top)
        for folder, names, files in os.walk(top):
            for name in files:
                path = os.path.join(folder, name)
                with open(path, "rb") as source:
                    result[os.path.relpath(path, top).replace(os.sep, "/")] = source.read()
            if not names and not files:
                result[os.path.relpath(folder, top).replace(os.sep, "/") + "/"] = None
        return result


class TestLooking(TreeCase):
    def reason(self, *paths):
        with self.assertRaises(TransferError) as raised:
            folders.collect(paths)
        return raised.exception.reason

    def test_what_is_in_a_folder(self):
        top = self.tree({
            "b.txt": b"12", "a.txt": b"1", "Ngày 1/c.jpg": b"123", "Ngày 1/sâu/hơn/d": b"", "trống/.DS_Store": b"x",
            "Thumbs.db": b"x", "Ngày 1/DESKTOP.INI": b"x", ".ẩn": b"1234"})
        os.makedirs(os.path.join(top, "thư mục trống", "cũng trống"))
        numbers = []
        found = folders.collect([top], numbers.append)
        self.assertEqual(found.files, [
            ("Ảnh Đà Lạt/.ẩn", 4), ("Ảnh Đà Lạt/a.txt", 1), ("Ảnh Đà Lạt/b.txt", 2), ("Ảnh Đà Lạt/Ngày 1/c.jpg", 3),
            ("Ảnh Đà Lạt/Ngày 1/sâu/hơn/d", 0)])
        self.assertEqual((found.total, found.names, found.skipped), (10, ["Ảnh Đà Lạt"], 0))
        self.assertEqual(numbers[-1], 5)
        for path, (_, size) in zip(found.paths, found.files):
            self.assertEqual(os.path.getsize(path), size)
        self.assertEqual(folders.collect([top], open_each=False).files, found.files)
        self.assertGreaterEqual(found.list_bytes, len(crypto.compact_json(found.files).encode()) - 2)

    def test_folders_and_files_together(self):
        first, twin = self.tree({"a": b"1"}), self.tree({"A": b"2"}, parent="other", name="ảnh đà lạt")
        empty = self.tree({}, name="trống")
        beside = self.write("ảnh đà lạt", b"3") if sys.platform == "linux" else self.write("tệp", b"3")
        found = folders.collect([beside, first, empty, twin])
        self.assertEqual(len({name.partition("/")[0].lower() for name, _ in found.files}), 3)
        self.assertEqual(len(found.names), 2)
        folders.check_list([list(entry) for entry in found.files], 3)
        self.assertEqual(self.reason(empty), "empty")
        self.assertEqual(self.reason(first, os.path.join(self.folder, "missing")), "unreadable")
        self.assertEqual(folders.top_name(os.path.abspath(os.sep))[:1], os.path.abspath(os.sep)[:1].strip("/") or "C")

    @unittest.skipIf(sys.platform == "win32", "needs names and rights Windows does not have")
    def test_names_and_files_only_other_systems_have(self):
        top = self.tree({
            "a:b?.txt": b"1", "a_b_.txt": b"2", "README": b"3", "readme": b"4", "CON": b"5", "con.txt/x": b"6",
            f"{NFC}/1": b"7", f"{NFD}/2": b"8", "x\\y": b"9", "dòng\nmới": b"10", "đuôi.": b"11"})
        with open(os.fsencode(top) + b"/\xff\xfe", "wb"):
            pass  # Not a name in any language.
        os.mkfifo(os.path.join(top, "ống"))
        os.symlink("/etc", os.path.join(top, "liên kết"))
        os.symlink("/etc/passwd", os.path.join(top, "liên kết tệp"))
        os.symlink("nowhere", os.path.join(top, "hỏng"))
        found = folders.collect([top])
        self.assertEqual((len(found.files), found.skipped), (12, 4))
        checked = folders.check_list([list(entry) for entry in found.files], found.total)
        self.assertEqual(len(checked), 12)
        for name, _ in checked:
            self.assertTrue(all(saving.names_are_safe([part]) for part in name.split("/")), name)
        if os.getuid():
            for path in ("README", NFC):
                os.chmod(os.path.join(top, path), 0)
                self.addCleanup(os.chmod, os.path.join(top, path), 0o700)
            self.assertEqual(folders.collect([top]).skipped, 6)

    def test_a_link_chosen_itself_is_followed(self):
        top = self.tree({"a": b"1"})
        link = os.path.join(self.folder, "lối tắt")
        try:
            os.symlink(top, link, target_is_directory=True)
        except OSError:
            self.skipTest("this user may not make links")
        self.assertEqual(folders.collect([link]).files, [("lối tắt/a", 1)])

    def test_the_limits(self):
        deep = self.tree({"/".join(["x"] * 31): b"1"}, name="sâu")
        self.assertEqual(len(folders.collect([deep]).files), 1)
        self.tree({"/".join(["x"] * 30 + ["y", "z"]): b"1"}, name="sâu")
        self.assertEqual(self.reason(deep), "too_deep")
        long = self.tree({"/".join(["ế" * 60] * 6): b"1"}, name="dài")
        self.assertEqual(self.reason(long), "too_deep")
        few = self.tree({str(number): b"" for number in range(12)}, name="nhiều")
        with mock.patch.object(folders, "MAX_FILES", 12):
            self.assertEqual(len(folders.collect([few]).files), 12)
        with mock.patch.object(folders, "MAX_FILES", 11):
            self.assertEqual(self.reason(few), "too_many")
        with mock.patch.object(folders, "MAX_LIST_BYTES", 100):
            self.assertEqual(self.reason(few), "too_many")

    def test_twenty_thousand_files(self):
        top = self.tree({f"Ngày {number // 200}/ảnh chụp {number}.jpg": b"" for number in range(20_000)})
        times = [time.perf_counter()]
        for open_each in (False, True):
            found = folders.collect([top], open_each=open_each)
            times.append(time.perf_counter())
        self.assertEqual(len(found.files), 20_000)
        self.assertLess(found.list_bytes, folders.MAX_LIST_BYTES / 2)
        folders.check_list([list(entry) for entry in found.files], 0)
        times.append(time.perf_counter())
        looking, opening, checking = (after - before for before, after in zip(times, times[1:]))
        print(f"\n20,000 files: counted in {looking:.2f} s, with opening each in {opening:.2f} s, checked in {checking:.2f} s")
        self.assertLess(max(looking, checking), 10)

    def test_stopping(self):
        def stop(number):
            raise InterruptedError

        with self.assertRaises(InterruptedError):
            folders.collect([self.tree({"a": b""})], stop)


class TestPaths(unittest.TestCase):
    def setUp(self):
        with open(NEXT_VECTORS, encoding="utf-8") as source:
            self.paths = json.load(source)["paths"]

    def test_the_vectors(self):
        for path in self.paths["good"]:
            self.assertEqual("/".join(folders.split_path(path)), path)
            folders.check_list([[path, 1]], 1)
        for path in (*self.paths["bad"], None, 5, NFD, "a/\u202egpj.exe", "a/\ud800", "a:b", "//host/a", "a/ /../b/..",
                     "~/../../x", "C:", "\\\\?\\C:\\a", "a\x00"):
            self.assertIsNone(folders.split_path(path), msg=repr(path)[:80])
        for together in self.paths["bad_together"]:
            with self.assertRaises(TransferError, msg=together) as raised:
                folders.check_list([[path, 0] for path in together], 0)
            self.assertEqual(raised.exception.reason, "damaged")

    def test_lists_that_are_wrong(self):
        folders.check_list([["a/b/c", 1], ["a/b/d", 2], ["a/c", 0]], 3)
        for entries, total in (
            ([["a", 1]], 2), ([["a", -1]], -1), ([["a", True]], 1), ([["a", "1"]], 1), ([["a"]], 0), (["a"], 0),
            ([{"a": 1}], 1), ([["a", 1, 2]], 1), ([["a", 1.5]], 1.5), ([["a/b/c", 0], ["A/B", 0]], 0), ([None], 0),
        ):
            with self.subTest(entries=entries), self.assertRaises(TransferError):
                folders.check_list(entries, total)


class TestPlaces(TreeCase):
    def places(self, *paths):
        return folders.Places(self.folder, [(path, 0) for path in paths])

    def put(self, places, path):
        folder, name = places.find(path)
        with open(os.path.join(folder, name), "xb"):
            pass
        return os.path.relpath(os.path.join(folder, name), folders.extended(self.folder)).replace(os.sep, "/")

    def test_a_folder_of_its_own(self):
        os.makedirs(os.path.join(self.folder, NFC))
        self.write_here(f"{NFC} (1)")  # A file with that name counts too.
        places = self.places(f"{NFC}/a", f"{NFC}/b/c")
        self.assertEqual(places.shown, self.folder)
        self.assertEqual(self.put(places, f"{NFC}/a"), f"{NFC} (2)/a")
        self.assertEqual(self.put(places, f"{NFC}/b/c"), f"{NFC} (2)/b/c")
        self.assertEqual(places.shown, os.path.join(self.folder, f"{NFC} (2)"))
        two = self.places("x/a", "y")
        self.put(two, "x/a")
        self.assertEqual(two.shown, self.folder, "one folder and a file beside it")
        self.assertEqual(two.find("y"), (folders.extended(self.folder), "y"))

    def write_here(self, name):
        with open(os.path.join(self.folder, name), "wb"):
            pass

    def test_names_that_become_the_same_here(self):
        paths = ["t/CON", "t/_CON", "t/a?", "t/a*", "t/a_", "t/b. ", "t/b", "t/NUL.txt/x", "t/x/1", "t/X/2", "t/com1/a",
                 "t/" + "ế" * 300, "t/" + "ế" * 301, "t/.gitignore", "t/.a?", "t/.a_", "t/...", "t/..b"]
        folders.check_list([[path, 0] for path in paths], 0)
        places = self.places(*paths)
        made = [self.put(places, path) for path in paths]
        self.assertEqual(len({path.lower() for path in made}), len(paths), made)
        self.assertEqual(made[:4], ["t/_CON", "t/_CON (1)", "t/a_", "t/a_ (1)"])
        self.assertEqual(made[7], "t/_NUL.txt/x")
        self.assertEqual(made[13:], ["t/.gitignore", "t/.a_", "t/.a_ (1)", "t/file", "t/..b"])
        for path in made:
            self.assertFalse(path.split("/")[1].upper().split(".")[0] in ("CON", "NUL", "COM1"), path)

    def test_links_that_lie_there(self):
        outside = os.path.join(self.folder, "bên ngoài")
        inside = os.path.join(self.folder, "nhận")
        os.mkdir(outside)
        os.mkdir(inside)
        make_link(outside, os.path.join(inside, "Ảnh"))
        places = folders.Places(inside, [("Ảnh/a", 0), ("Ảnh/b/c", 0)])
        folder, _ = places.find("Ảnh/a")
        self.assertEqual(os.path.basename(folder), "Ảnh (1)")
        # And one that takes the place of a folder while files arrive, at the top or further down.
        places.find("Ảnh/b/c")
        os.rmdir(os.path.join(folder, "b"))
        make_link(outside, os.path.join(folder, "b"))
        with self.assertRaises(TransferError) as raised:
            places.find("Ảnh/b/c")
        self.assertEqual(raised.exception.reason, "folder")
        remove_link(os.path.join(folder, "b"))
        places.find("Ảnh/b/c")  # Somebody removed the folder: it is made again.
        self.assertTrue(os.path.isdir(os.path.join(folder, "b")))
        self.assertEqual(os.listdir(outside), [])

    @unittest.skipUnless(os.name == "nt", "a limit of Windows")
    def test_the_spelling_for_long_paths(self):
        for usual, long in (("C:\\a\\b", "\\\\?\\C:\\a\\b"), ("\\\\nas\\x\\y", "\\\\?\\UNC\\nas\\x\\y")):
            self.assertEqual(folders.extended(usual), long)
            self.assertEqual(folders.extended(long), long)
            self.assertEqual(folders.plain(long), usual)


def make_link(target, link):
    """On Windows a junction, which every user may make."""
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(target, link)
    else:
        os.symlink(target, link, target_is_directory=True)


def remove_link(link):
    os.rmdir(link) if os.name == "nt" else os.remove(link)


class TestSending(TreeCase, ResumeCase):
    CONTENTS = {"a.txt": b"1", "Ngày 1/b.jpg": bytes(700_000), "Ngày 1/trống": b"", "Ngày 1/trống 2": b"",
                "Ngày 2/sâu/hơn/nữa/c.bin": bytes(range(256)) * 9000, "z": b"end"}

    def arrive(self, one, two, *paths, name=NFC, contents=None):
        self.send(one, two, *paths)
        self.assertEqual(self.finish(one, two), ("done", "done"))
        self.assertEqual(self.found(os.path.join(two.test_folder, name)), contents or self.CONTENTS)

    def test_every_way(self):
        top = self.tree(self.CONTENTS)
        for way in ("tcp", "relay"):
            if way == "relay":
                self.only_relay()
            for encrypted in (True, False):
                with self.subTest(way=way, encrypted=encrypted):
                    self.server.messages.clear()
                    self.ended.clear()
                    one, two = self.pair(encrypted=encrypted)
                    self.arrive(one, two, top)
                    shown = self.last(two)
                    self.assertEqual((shown["name"], shown["count"], shown["finished"], shown["folders"], shown["way"]),
                                     (NFC, 6, 6, 1, way))
                    self.assertEqual(shown["folder"], os.path.join(two.test_folder, NFC))
                    self.assertEqual(self.last(one)["finished"], 6)
                    self.assertEqual(self.last(one)["done"], self.last(one)["total"])
                    self.arrive(one, two, top, name=f"{NFC} (1)")  # Once more, beside the first.
                    self.assertEqual(self.found(os.path.join(two.test_folder, NFC)), self.CONTENTS)
                    if not encrypted:
                        offer = next(body for _, _, body in self.server.messages if body["op"] == "offer")
                        self.assertEqual((offer["files"], offer["list"]), ([], {
                            "count": 6, "bytes": shown["total"], "name": NFC, "folders": 1}))
                    wait(lambda: len(self.ended) == 4, "telling the user")
                    one.stop()
                    two.stop()
                    shutil.rmtree(two.test_folder)

    def test_folders_and_files_in_one_transfer(self):
        one, two = self.pair()
        tops = [self.tree({"1": b"1"}, name="một"), self.write("lẻ.txt", b"new"), self.tree({"2": b"2"}, name="hai")]
        with open(os.path.join(two.test_folder, "lẻ.txt"), "wb") as old:
            old.write(b"old")
        self.send(one, two, *tops)
        self.assertEqual(self.finish(one, two), ("done", "done"))
        self.assertEqual(self.found(two.test_folder), {
            "một/1": b"1", "hai/2": b"2", "lẻ.txt": b"old", "lẻ (1).txt": b"new"})
        self.assertEqual(len(two.snapshot()["transfers"]), 1)
        self.assertEqual(present.title_text(self.last(two)), "một and 1 more folder")
        self.assertEqual(self.last(two)["folder"], two.test_folder)
        # What stays in the list of the window no longer holds up to 20,000 names.
        self.assertEqual([kept._transfers[-1].files for kept in (one, two)], [None, None])

    def test_cut_now_and_then(self):
        top = self.tree(self.CONTENTS)
        total = sum(map(len, self.CONTENTS.values()))
        for limits in ([0], [60], [100, 200], [400_000], [700_300, 50], [total + 100]):  # 0 to 200: inside of the list.
            with self.subTest(limits=limits):
                one, two = self.pair()
                self.wire.broken, self.wire.limits = 0, list(limits)
                self.arrive(one, two, top)
                self.assertEqual(self.wire.broken, len(limits))
                one.stop()
                two.stop()
                shutil.rmtree(two.test_folder)

    def test_cut_after_each_file(self):
        """Also between the two that are empty, which end at the same number of bytes."""
        top = self.tree(self.CONTENTS)
        one, two = self.pair()
        finish = saving.PartFile.finish
        self.patch(saving.PartFile, "finish", lambda part, digest: (finish(part, digest), self.wire.cut()))
        self.arrive(one, two, top)
        self.assertGreaterEqual(self.wire.broken, 4)

    def test_a_long_list_that_is_cut(self):
        contents = {f"thư mục có tên rất dài {number // 100}/{'tên ' * 30}{number}.txt": b"%d" % number
                    for number in range(4000)}
        top = self.tree(contents)
        one, two = self.pair()
        lists = []
        take = transfer.Incoming._take_list
        self.patch(transfer.Incoming, "_take_list", lambda *args: (lists.append(1), take(*args)))
        self.wire.limits = [400_000]
        self.arrive(one, two, top, contents=contents)
        self.assertGreaterEqual(len(lists), 5, "it came again from the start")

    def test_who_cannot_take_folders(self):
        top = self.tree({"a": b"1"})
        one, other = self.device("Máy một"), RawDevice(self.server, "Máy cũ")
        wait(lambda: one.signals.devices, "finding it")
        self.assertEqual(one.send(other.id, [top]), "folders_there")
        self.assertIn("Máy cũ", present.reason_text("folders_there", device="Máy cũ"))
        self.server.passes_features = False
        other.socket.shutdown()
        self.server.drop_all()
        two = self.device("Máy hai")
        wait(lambda: two.signals.devices and [found["name"] for found in one.signals.devices] == ["Máy hai"], "the others")
        self.assertEqual(one.send(self.id_of(one, two), [top]), "folders_server")
        self.assertEqual(one.snapshot()["transfers"], [])
        self.send(one, two, self.write("a.txt", b"a"))
        self.assertEqual(self.finish(one, two), ("done", "done"))

    def test_the_device_is_another_version_when_its_turn_comes(self):
        one, two = self.pair()
        self.slow_disk()
        self.send(one, two, self.write("a.bin", bytes(8 * MIB)), )
        self.send(one, two, self.tree({"a": b"1"}))
        wait(lambda: self.last(two)["done"], "the first one")
        self.server.passes_features = False
        self.server.drop_all()
        self.assertEqual(self.finish(one), ("folders_server",))

    def test_what_is_wrong_shows_in_the_list(self):
        one, two = self.pair()
        self.send(one, two, self.tree({}, name="trống"))
        self.assertEqual(self.finish(one), ("empty",))
        with mock.patch.object(folders, "MAX_FILES", 1):
            self.send(one, two, self.tree({"a": b"", "b": b""}, name="nhiều"))
            self.assertEqual(self.finish(one), ("too_many",))
        self.assertEqual(two.snapshot()["transfers"], [])

    def test_cancel_while_counting(self):
        one, two = self.pair()
        opened = folders._size_when_opened
        self.patch(folders, "_size_when_opened", lambda path: (time.sleep(0.01), opened(path))[1])
        self.send(one, two, self.tree({str(number): b"" for number in range(1000)}))
        wait(lambda: self.last(one)["phase"] == "counting" and self.last(one)["count"], "counting")
        self.assertIn("counting", present.status_text(self.last(one)))
        one.cancel(self.last(one)["id"])
        self.assertEqual(self.finish(one), ("cancelled_here",))
        self.assertEqual(two.snapshot()["transfers"], [])

    def test_cancel_keeps_what_is_finished(self):
        one, two = self.pair()
        self.slow_disk()
        self.send(one, two, self.tree({"a": b"kept", "b": bytes(20 * MIB)}))
        wait(lambda: self.last(two)["done"] > MIB, "some data")
        self.assertIn("1 / 2 files", present.status_text(self.last(two)))
        two.cancel(self.last(two)["id"])
        self.assertEqual(self.finish(one, two), ("cancelled_there", "cancelled_here"))
        self.assertEqual(self.found(two.test_folder), {f"{NFC}/a": b"kept"})

    def test_the_limit_of_the_server_counts_what_is_around_the_files(self):
        self.only_relay()
        content = {str(number): bytes(100) for number in range(300)}
        for limit, expected in ((30_000 + 128 * 300, "unreachable"), (30_000 + 128 * 300 + 12_000, "done")):
            self.server.relay_limit = limit
            one, two = self.pair()
            self.send(one, two, self.tree(content))
            self.assertEqual(self.finish(one)[0], expected)
            one.stop()
            two.stop()

    def test_not_too_much_on_the_way(self):
        """The server closes a connection for which too much waits, and small records count more than their size."""
        self.only_relay()
        self.patch(transfer, "WINDOW_FILES", 50)
        one, two = self.pair()
        waiting, most = [0], []

        def on_frame(sender, sealed):
            if sender.name == "Máy một":
                waiting[0] += 1
                most.append(waiting[0])
            return [sealed]

        self.server.on_frame = on_frame
        receive = carrier.RelayCarrier.receive

        def taken(relay):
            record = receive(relay)
            if relay._sealer is not None and record[0] in (1, 2, 3):
                waiting[0] -= 1
                time.sleep(0.0005)
            return record

        self.patch(carrier.RelayCarrier, "receive", taken)
        content = {f"{number:04}": b"x" * (number % 3) for number in range(1500)}
        self.arrive(one, two, self.tree(content), contents=content)
        self.assertLess(max(most), 50 * 3 + 20)

    @unittest.skipUnless(os.name == "nt" or sys.platform == "linux", "not measured there")
    def test_long_paths(self):
        content = {"/".join([f"thư mục có tên dài {number}" for number in range(12)] + ["tệp cuối cùng.txt"]): b"x"}
        one, two = self.pair()
        top = self.tree(content)
        self.assertGreater(len(top) + len(next(iter(content))), 260)
        self.arrive(one, two, top, contents=content)
        shutil.rmtree(folders.extended(two.test_folder))
        shutil.rmtree(folders.extended(top))

    def test_many_small_files(self):
        """Measured, because an app that does not answer for seconds would look broken. 20,000 are sent end to end."""
        content = {f"{number // 200:03}/IMG_{number:05}.jpg": b"%05d" % number for number in range(5000)}
        top = self.tree(content)
        one, two = self.pair()
        started, longest = time.monotonic(), 0
        self.send(one, two, top)
        self.assertLess(time.monotonic() - started, 0.5, "the window waits for this answer")
        while self.last(two)["phase"] != "ended":
            before = time.monotonic()
            for device in (one, two):
                device.snapshot()
            longest = max(longest, time.monotonic() - before)
            time.sleep(0.01)
            self.assertLess(before - started, 100)
        self.assertEqual(self.finish(one, two), ("done", "done"))
        print(f"\n5000 files: {time.monotonic() - started:.1f} s, asking for the state took at most {longest * 1000:.0f} ms")
        self.assertEqual(sum(len(files) for _, _, files in os.walk(two.test_folder)), 5000)
        self.assertLess(longest, 0.5)


class TestHostileSenders(ResumeCase):
    def receiver(self, entries, count=None, total=None, name="x", number=1, records=()):
        two, other = self.device("Máy hai", encrypted=False), RawDevice(self.server, features="folders")
        wait(lambda: two.signals.devices, "finding it")
        secret, transfer_id = os.urandom(32), str(uuid.uuid4())
        other.send(two.signals.own_id, {
            "op": "offer", "transfer": transfer_id, "secret": base64.b64encode(secret).decode(), "files": [],
            "list": {"count": len(entries) if count is None else count, "name": name, "folders": number,
                     "bytes": sum(size for _, size in entries) if total is None else total}, "addresses": [], "port": 0})
        answer = other.body()
        if answer["op"] == "accept":
            other.send(two.signals.own_id, {"op": "relay", "transfer": transfer_id})
            sealer = crypto.RecordCipher(crypto.record_key(secret, transfer_id, "relay", "data"))
            header = uuid.UUID(two.signals.own_id).bytes + uuid.UUID(transfer_id).bytes
            for kind, content in records or [(7, json.dumps(entries).encode()), (1, b'{"index":0}'), (2, b"x")]:
                other.socket.send_binary(header + sealer.seal(bytes([kind]) + content))
        self.addCleanup(other.socket.close)
        return two, answer

    def test_offers(self):
        for change in ({"count": 0}, {"count": 20_001}, {"count": -1}, {"count": True}, {"count": "1"}, {"total": -1},
                       {"name": ".."}, {"name": "a/b"}, {"name": 5}, {"name": ""}, {"number": 0}, {"number": None}):
            with self.subTest(change=change):
                two, answer = self.receiver([["x/a", 1]], **change)
                self.assertEqual((answer["op"], answer["reason"]), ("decline", "invalid"))
                self.assertEqual(two.snapshot()["transfers"], [])
                two.stop()

    def test_a_hidden_folder_keeps_its_name(self):
        two, answer = self.receiver([[".config/a", 1]], name=".config")
        self.assertEqual(answer["op"], "accept")
        self.assertEqual(self.last(two)["name"], ".config")

    def test_no_space(self):
        self.patch(saving.shutil, "disk_usage", lambda folder: mock.Mock(free=9))
        two, answer = self.receiver([["x/a", 10]])
        self.assertEqual(answer["reason"], "space")

    def test_lists(self):
        good = json.dumps([["x/a", 1]]).encode()
        cases = {path: {"entries": [[path, 1]]} for path in (
            "../a", "x/../../a", "/etc/a", "C:/a", "x\\..\\..\\a", "x//a", NFD, "x/a\0", "./a")}
        cases |= {
            "the sum": {"entries": [["x/a", 1]], "total": 2}, "twice": {"entries": [["x/a", 1], ["X/A", 1]]},
            "too many": {"entries": [["x/a", 1], ["x/b", 1]], "count": 1},
            "too few": {"entries": [["x/a", 1]], "count": 2},
            "no list": {"entries": [["x/a", 1]], "records": [(1, b'{"index":0}')]},
            "a list twice": {"entries": [["x/a", 1]], "records": [(7, good), (7, good)]},
            "nothing in it": {"entries": [["x/a", 1]], "records": [(7, b"[]")]},
            "deep": {"entries": [["x/a", 1]], "records": [(7, b"[" * 200_000)]},
            "no JSON": {"entries": [["x/a", 1]], "records": [(7, b"\xff")]},
        }
        for name, case in cases.items():
            with self.subTest(name):
                two, _ = self.receiver(**case)
                self.assertEqual(self.finish(two), ("damaged",))
                self.assertEqual(os.listdir(two.test_folder), [])
                self.assertEqual(sorted(os.listdir(self.folder)), ["Máy hai"])
                two.stop()


class TestWords(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, "en")

    def test_how_a_folder_is_written(self):
        shown = {"direction": "receive", "device": "Máy Lan", "name": NFC, "count": 12_345, "folders": 1, "skipped": 0,
                 "finished": 1234, "phase": "moving", "reason": None, "done": 5 * MIB, "total": 9 * MIB, "rate": None,
                 "left": None, "waits": None, "file": "x", "folder": "C:\\Tải về\\Ảnh Đà Lạt", "limit": 0}
        i18n.set_language("vi")
        self.assertEqual(present.status_text(shown).replace("\u00a0", " "),
                         "Nhận từ Máy Lan · 1.234 / 12.345 tệp · 5 MB / 9 MB")
        paused = {**shown, "phase": "paused", "waits": 541}
        self.assertEqual(present.status_text(paused).split(" · ")[1:3:2] + present.status_text(paused).split(" · ")[2:],
                         ["1.234 / 12.345 tệp", "đang chờ mạng, sẽ tự gửi tiếp", "chờ thêm tối đa 9 phút"])
        self.assertEqual(present.tray_text([paused]), "Đang chờ mạng để nhận tiếp từ Máy Lan")
        self.assertEqual(present.tray_text([paused, {**shown, "device": "B"}]), "Đang nhận tệp từ B")
        done = {**shown, "phase": "ended", "reason": "done", "finished": 12_345}
        self.assertEqual(present.status_text(done), "Nhận từ Máy Lan. Đã lưu vào C:\\Tải về\\Ảnh Đà Lạt · 12.345 tệp")
        self.assertEqual(present.notification(done)[1], "“Ảnh Đà Lạt” từ Máy Lan nằm trong C:\\Tải về\\Ảnh Đà Lạt")
        self.assertEqual(present.status_text({**done, "direction": "send", "skipped": 2}),
                         "Đã gửi đến Máy Lan · 12.345 tệp. Bỏ qua 2 mục vì là liên kết hoặc không đọc được.")


if __name__ == "__main__":
    unittest.main()
