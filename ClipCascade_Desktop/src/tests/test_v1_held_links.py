"""Links to download and links with which others send files (docs/v1/HELD.md, section 6): the vectors, and real endpoints
over a stand-in server, with somebody without an account at the other end."""
import errno
import json
import logging
import os
import re
import time
import unittest
from unittest import mock

import v1_support

v1_support.ensure_crypto()

import held_reference  # noqa: E402
import i18n  # noqa: E402
from account.keys import unb64u  # noqa: E402
from fake_held_server import Refused  # noqa: E402
from files import present, saving  # noqa: E402
from files.panel import FilesPanel  # noqa: E402
from held import client, content, notes, transfer  # noqa: E402
from held.link_book import LinkBook, LinkStore  # noqa: E402
from held.links import is_here_only  # noqa: E402
from held.service import HeldService  # noqa: E402
from held_visitor import Visitor  # noqa: E402
from test_v1_files import MIB, wait  # noqa: E402
from test_v1_held import VECTORS, Folder, HeldCase  # noqa: E402
from utils import notification_manager, secret_storage  # noqa: E402
from utils.share_page import server_address  # noqa: E402
from v1_support import FakeCredentialStore  # noqa: E402

DAY = 86_400


class TestNotes(unittest.TestCase):
    def setUp(self):
        with open(VECTORS, encoding="utf-8") as source:
            self.found = json.load(source)["notes"]
        self.plain = self.found["json"].encode()

    def test_of_a_link(self):
        case = self.found["link"]
        self.assertEqual(
            notes.seal_for_link(case["secret"], case["id"], self.plain, unb64u(self.found["nonce"])), case["note"])
        self.assertEqual(notes.open_for_link(case["secret"], case["id"], case["note"]), self.plain)
        for bad in case["bad"]:
            with self.assertRaises(ValueError, msg=bad["name"]):
                notes.open_for_link(bad["secret"], bad["id"], bad["note"])

    def test_of_somebody_with_a_receive_link(self):
        case = self.found["inbox"]
        self.assertEqual(notes.public_key(case["private"]), case["public"])
        self.assertEqual(notes.open_for_inbox(case["private"], case["id"], case["inbox"], case["note"]), self.plain)
        for bad in case["bad"]:
            with self.assertRaises(ValueError, msg=bad["name"]):
                notes.open_for_inbox(bad["private"], bad["id"], bad["inbox"], bad["note"])
        for length in (0, 1, 64, 65, 66, 92, 93):
            with self.assertRaises(ValueError, msg=length):
                notes.open_for_inbox(case["private"], case["id"], case["inbox"], case["note"][:length * 4 // 3])

    def test_every_key_is_another_one(self):
        one, other = notes.new_private_key(), notes.new_private_key()
        self.assertNotEqual(one, other)
        self.assertEqual(len(unb64u(notes.public_key(one), 65)), 65)


class TestBook(Folder):
    def setUp(self):
        super().setUp()
        self.keys = FakeCredentialStore()
        patcher = mock.patch.object(secret_storage, "backend", return_value=self.keys)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.path = os.path.join(self.folder, "LINKS")

    def book(self):
        book = LinkBook(self.path)
        self.addCleanup(book.close)
        return book

    def test_it_is_there_after_a_restart_and_nobody_else_can_read_it(self):
        book = self.book()
        self.assertTrue(book.put("a" * 22, {"secret": "bí mật", "name": "Ảnh Đà Lạt"}))
        self.assertTrue(book.put("b" * 22, {"secret": "another"}))
        book.drop("b" * 22)
        book.close()
        with open(self.path, "rb") as source:
            content = source.read()
        for private in ("bí mật", "Ảnh Đà Lạt", "another"):
            self.assertNotIn(private.encode(), content)
            self.assertNotIn(json.dumps(private)[1:-1].encode(), content)
        again = self.book()
        self.assertEqual(again.entries(), {}, "nothing is opened before somebody asks")
        again.open()
        self.assertEqual(again.entries(), {"a" * 22: {"secret": "bí mật", "name": "Ảnh Đà Lạt"}})

    def test_who_only_looks_leaves_no_key_and_no_file(self):
        book = self.book()
        book.open()
        self.assertEqual((self.keys.entries, os.path.exists(self.path), book.is_kept), ({}, False, True))

    def test_the_password_store_is_locked_and_then_not_any_more(self):
        first = self.book()
        first.put("old", {"secret": "1"})
        first.close()
        self.keys.error = RuntimeError("locked")
        book = self.book()
        book.open()
        self.assertEqual((book.entries(), book.is_kept), ({}, False))
        self.assertFalse(book.put("new", {"secret": "2"}), "only this run of the app knows it")
        self.assertEqual(book.get("new"), {"secret": "2"})
        self.keys.error = None
        self.assertTrue(book.put("newer", {"secret": "3"}))
        self.assertEqual(book.entries().keys(), {"old", "new", "newer"})
        book.close()
        again = self.book()
        again.open()
        self.assertEqual(again.entries().keys(), {"old", "new", "newer"})

    def test_a_key_that_is_gone(self):
        first = self.book()
        first.put("old", {"secret": "1"})
        first.close()
        self.keys.entries.clear()
        book = self.book()
        book.open()
        self.assertTrue(book.put("new", {"secret": "2"}))
        self.assertEqual(book.entries().keys(), {"new"})
        self.assertEqual(len([name for name in os.listdir(self.folder) if name.startswith("LINKS.unreadable-")]), 1)

    def test_a_disk_that_takes_nothing(self):
        book = self.book()
        book.put("old", {"secret": "1"})
        with mock.patch.object(LinkStore, "put", side_effect=OSError):
            self.assertFalse(book.put("new", {"secret": "2"}))
        self.assertTrue(book.put("newer", {"secret": "3"}))
        book.close()
        again = self.book()
        again.open()
        self.assertEqual(again.entries().keys(), {"old", "new", "newer"}, "the next one saves all of them")


class LinkCase(HeldCase):
    def setUp(self):
        super().setUp()
        self.server.held = {"accountBytes": 2 << 30, "hours": 24, "links": True}
        self.keys = FakeCredentialStore()
        self.patch(secret_storage, "backend", lambda: self.keys)
        self.requested = []

    def device(self, name="Máy bàn", login="lan", config=None, **settings):
        device = super().device(name, login, config, **{"username": "lan", **settings})
        wait(lambda: device.signals.state == "ready", "the server")
        return device

    def add_held(self, device, login):
        device.book = LinkBook(os.path.join(self.folder, f"{login}.LINKS"))
        self.addCleanup(device.book.close)
        HeldService(device.config, device, device.pause, device.book, on_request=self.requested.append)

    def quit(self, device):
        super().quit(device)
        device.book.close()

    def make(self, device, *paths, seconds=DAY, downloads=0):
        """The link to these files."""
        made = device.held.links.send(list(paths), seconds, downloads)
        self.assertIsNone(made["reason"])
        wait(lambda: self.last(device)["phase"] == "ended", "the upload")
        self.assertEqual(self.last(device)["reason"], "done")
        wait(lambda: self.rows(device), "it is listed")
        return device.held.links.shown(made["id"])["text"]

    def make_inbox(self, device, seconds=DAY, most=1 << 30):
        made = device.held.links.create_inbox(seconds, most)
        self.assertIsNone(made["reason"])
        wait(lambda: self.rows(device), "it is listed")
        return device.held.links.shown(made["id"])["text"]

    @staticmethod
    def rows(device):
        return device.snapshot()["links"]["rows"]

    def wait_state(self, device, state):
        wait(lambda: [row["state"] for row in self.rows(device)] == [state], state)
        return self.rows(device)[0]

    @staticmethod
    def id_of(link):
        return link.partition("#")[2].split(",")[1]


class TestDownloadLinks(LinkCase):
    def test_a_folder_for_somebody_without_the_app(self):
        photo, film = os.urandom(3000), os.urandom(5 * MIB + 17)
        folder = os.path.dirname(self.write("Ảnh Đà Lạt/a.jpg", photo))
        self.write("Ảnh Đà Lạt/Ngày 1/film.mp4", film)
        desk = self.device()
        link = self.make(desk, folder)
        self.assertRegex(link, "^" + re.escape(self.server.url) + "/get#1,[A-Za-z0-9_-]{22},[A-Za-z0-9_-]{43}$")
        visitor = Visitor(self.server)
        self.assertEqual(visitor.download(link), {"Ảnh Đà Lạt/a.jpg": photo, "Ảnh Đà Lạt/Ngày 1/film.mp4": film})
        self.assertEqual([visitor.note[field] for field in ("name", "count", "folders", "bytes", "from")],
                         ["Ảnh Đà Lạt", 2, 1, len(photo) + len(film), "Máy bàn"])
        row = self.last(desk)
        self.assertEqual((row["way"], present.status_text(row)), ("link", "The link is ready."))
        wait(lambda: self.ended, "the notice")
        self.assertEqual(present.notification(self.ended[0][1]),
                         ("Your link is ready", "Open “My links” to copy the link for Ảnh Đà Lạt."))
        listed, = self.rows(desk)
        self.assertEqual((listed["name"], listed["own"], listed["state"]), ("Ảnh Đà Lạt", True, "ready"))
        self.assertEqual(present.link_status(listed).replace("\u00a0", " "), "2 files, 5 MB · 24 hours left")
        # Nothing that the server has can be read there, and it has never heard of the secret.
        kept, = self.there()
        secret = link.rpartition(",")[2]
        for private in ("Đà Lạt".encode(), "Máy bàn".encode(), secret.encode(), unb64u(secret)):
            self.assertNotIn(private, b"".join(kept.records) + unb64u(kept.asked["note"]))

    def test_encryption_is_not_needed(self):
        desk = self.device(cipher_enabled=False)
        link = self.make(desk, self.write("a.txt", b"abc"))
        self.assertEqual(Visitor(self.server).download(link), {"a.txt": b"abc"})

    def test_the_last_download(self):
        desk = self.device()
        link = self.make(desk, self.write("a.txt", b"abc"), seconds=3600, downloads=1)
        row, = self.rows(desk)
        self.assertIn("1 hour left · 1 download left", present.link_status(row))
        Visitor(self.server).download(link)
        row = self.wait_state(desk, "usedUp")
        self.assertEqual(present.link_status(row), "All downloads have been used.")
        self.assertIsNone(desk.held.links.shown(row["id"]))
        with self.assertRaises(Refused):
            Visitor(self.server).download(link)
        # It is said once, then it goes everywhere.
        desk.held.links.seen([row["id"]])
        wait(lambda: not self.server.parcels, "being thrown away")
        self.assertEqual((self.rows(desk), desk.book.entries()), ([], {}))

    def test_after_its_time(self):
        desk = self.device()
        self.make(desk, self.write("a.txt", b"abc"), seconds=3600)
        self.server.now = lambda: time.monotonic() + 3601
        desk.look()
        row = self.wait_state(desk, "expired")
        self.assertEqual((present.link_title(row), present.link_status(row)), ("a.txt", "Its time is over."))

    def test_after_a_restart(self):
        desk = self.device()
        link = self.make(desk, self.write("a.txt", b"abc"))
        self.quit(desk)
        desk = self.device(config=desk.config)
        wait(lambda: self.rows(desk) and self.rows(desk)[0]["own"], "the same link")
        self.assertEqual(desk.held.links.shown(self.id_of(link))["text"], link)
        self.assertEqual(desk.transfers(), [])

    def test_the_other_devices_of_the_account(self):
        desk = self.device()
        link = self.make(desk, self.write("a.txt", b"abc"))
        laptop = self.device("Máy xách tay", "lan.laptop")
        row = self.wait_state(laptop, "ready")
        self.assertEqual(present.link_title(row), "Link made on another device")
        self.assertIsNone(laptop.held.links.shown(row["id"]), "it has no secret")
        laptop.held.links.delete(row["id"])
        wait(lambda: not self.rows(laptop), "being gone")
        with self.assertRaises(Refused):
            Visitor(self.server).download(link)
        desk.look()
        row = self.wait_state(desk, "lost")
        self.assertEqual((present.link_title(row), present.link_status(row)),
                         ("a.txt", "It was deleted, or the server no longer has it."))
        desk.held.links.seen([row["id"]])
        wait(lambda: not self.rows(desk) and not desk.book.entries(), "saying it once")

    def test_how_it_ended_is_also_said_on_the_other_device(self):
        desk = self.device()
        link = self.make(desk, self.write("a.txt", b"abc"), downloads=1)
        laptop = self.device("Máy xách tay", "lan.laptop")
        Visitor(self.server).download(link)
        laptop.look()
        row = self.wait_state(laptop, "usedUp")
        laptop.held.links.seen([row["id"]])
        laptop.look()
        time.sleep(0.2)
        self.assertEqual(self.rows(laptop), [])
        self.wait_state(desk, "usedUp")

    def test_a_server_that_was_switched_off_has_none(self):
        desk = self.device()
        self.make(desk, self.write("a.txt", b"abc"))
        self.server.held = {**self.server.held, "accountBytes": 0}
        self.server.drop_all()
        row = self.wait_state(desk, "lost")
        desk.held.links.seen([row["id"]])
        desk.look()
        time.sleep(0.2)
        self.assertEqual((self.rows(desk), desk.book.entries()), ([], {}), "saying it once")

    def test_another_address_of_the_same_server(self):
        desk = self.device()
        link = self.make(desk, self.write("a.txt", b"abc"))
        desk.config.data["server_url"] = self.server.url.replace("127.0.0.1", "localhost")
        desk.look()
        wait(lambda: "localhost" in desk.held.links.shown(self.id_of(link))["text"], "the address that the app uses")

    def test_deleting(self):
        desk = self.device()
        links = [self.make(desk, self.write(f"{number}.txt", b"abc")) for number in range(3)]
        self.server.fault = lambda method, path: "before" if method == "DELETE" else None
        desk.held.links.delete(self.id_of(links[1]))
        self.assertIn("deleting", [row["state"] for row in self.rows(desk)], "until the server has heard of it")
        self.assertIsNone(desk.held.links.shown(self.id_of(links[1])))
        time.sleep(0.2)
        self.assertEqual(len(self.server.parcels), 3)
        self.server.fault = lambda method, path: None
        wait(lambda: len(self.server.parcels) == 2, "being gone")
        self.make_inbox(desk)
        wait(lambda: len(self.rows(desk)) == 3, "all of them")
        desk.held.links.delete_all()
        wait(lambda: not self.server.parcels and not self.server.inboxes, "being gone")
        wait(lambda: not self.rows(desk) and not desk.book.entries(), "nothing left here")

    def test_cancelling_on_the_way(self):
        desk = self.device()
        self.server.fault = lambda method, path: time.sleep(0.2) if method == "PUT" else None
        desk.held.links.send([self.write("a.bin", bytes(20 * MIB))], DAY, 0)
        wait(lambda: self.there("coming") and self.there("coming")[0].records, "the first record")
        self.assertIn("Sending to the server · Making a download link", present.status_text(self.last(desk)))
        self.assertEqual(self.rows(desk), [], "it is no link yet")
        desk.cancel(self.last(desk)["id"])
        self.assertEqual(self.wait_end(desk), "cancelled_here")
        wait(lambda: not self.server.parcels and not desk.book.entries(), "nothing is left")

    def test_what_a_crash_left_goes_at_the_next_start(self):
        desk = self.device()
        with mock.patch.object(client.HeldClient, "delete"), mock.patch.object(desk.held.links, "forget"):
            self.server.fault = lambda method, path: time.sleep(0.2) if method == "PUT" else None
            desk.held.links.send([self.write("a.bin", bytes(20 * MIB))], DAY, 0)
            wait(lambda: self.there("coming") and self.there("coming")[0].records, "the first record")
            self.quit(desk)
            time.sleep(0.5)
        self.assertEqual(len(self.there("coming")), 1)
        self.server.fault = lambda method, path: None
        desk = self.device(config=desk.config)
        wait(lambda: not self.server.parcels, "being thrown away")
        wait(lambda: not desk.book.entries(), "and forgotten")

    def test_broken_lines(self):
        seen = set()

        def fault(method, path):
            if (method, path) != ("GET", "/held") and (method, path) not in seen:
                seen.add((method, path))
                return "after"

        desk = self.device()
        self.server.fault = fault  # The first answer of each gets lost.
        data = os.urandom(9 * MIB)
        link = self.make(desk, self.write("a.bin", data))
        self.assertEqual(Visitor(self.server).download(link), {"a.bin": data})
        self.assertEqual(len(self.server.parcels), 1)

    def test_refusals_of_the_server(self):
        desk = self.device()
        path = self.write("a.bin", bytes(2 * MIB))
        for reason, change in (("link_too_large", {"held": {**self.server.held, "linkBytes": MIB}}),
                               ("held_server_full", {"disk_full": True}), ("held_used_up_day", {"traffic": 100}),
                               ("link_off", {"held": {**self.server.held, "links": False}})):
            before = {name: getattr(self.server, name) for name in change}
            for name, value in change.items():
                setattr(self.server, name, value)
            self.assertIsNotNone(desk.held.links.send([path], DAY, 0)["id"])
            self.assertEqual(self.wait_end(desk), reason)
            self.assertNotIn("None", present.status_text(self.last(desk)))
            for name, value in before.items():
                setattr(self.server, name, value)
            desk.clear_ended()
        wait(lambda: not desk.book.entries(), "no secret of these stays")
        self.assertEqual(desk.held.links.send([path + "x"], DAY, 0)["reason"], "unreadable")

    def test_too_large_is_said_with_the_limit_of_a_link(self):
        self.server.held["linkBytes"] = MIB
        desk = self.device()
        desk.held.links.send([self.write("a.bin", bytes(2 * MIB))], DAY, 0)
        self.assertEqual(self.wait_end(desk), "link_too_large")
        self.assertTrue(present.status_text(self.last(desk)).endswith("takes up to 1\u00a0MB."))
        self.assertEqual(desk.snapshot()["links"]["most"], 1536 * MIB, "a quarter of the room is never for strangers")

    def test_traffic_that_is_used_up_is_said(self):
        desk = self.device()
        self.make(desk, self.write("a.txt", b"abc"))
        self.server.traffic = 5
        desk.look()
        wait(lambda: desk.snapshot()["links"]["used_up"] == "day", "the reason why nobody can download now")


class TestWhatIsPossible(LinkCase):
    def test_why_no_link_can_be_made(self):
        for held, url, reason in (
                (None, None, "link_old_server"), ({"accountBytes": 0, "hours": 24, "links": True}, None, "held_off"),
                ({"accountBytes": 1 << 30, "hours": 24, "links": False}, None, "link_off"),
                ({"accountBytes": 1 << 30, "hours": 24}, None, "link_off"),
                ({"accountBytes": 1 << 30, "hours": 24, "links": True}, "http://192.168.1.5:8080", "link_http"),
                ({"accountBytes": 1 << 30, "hours": 24, "links": True}, "https://clip.test", None),
                ({"accountBytes": 1 << 30, "hours": 24, "links": True}, None, None)):
            self.server.held = held
            desk = self.device()
            if url:
                desk.config.data["server_url"] = url
            self.assertEqual(desk.snapshot()["links"]["refusal"], reason)
            if reason:
                self.assertEqual(desk.held.links.send([self.write("a", b"")], DAY, 0), {"id": None, "reason": reason})
                self.assertEqual(desk.held.links.create_inbox(DAY, 1 << 20), {"id": None, "reason": reason})
                self.assertTrue(present.reason_text(reason))
            desk.config.data["server_url"] = self.server.url
            self.quit(desk)

    def test_addresses(self):
        for address, here in (("http://localhost:8080", True), ("http://127.0.0.1:8080", True), ("http://[::1]:8080", True),
                              ("https://clip.test", False), ("http://192.168.1.5", False), ("http://localhost.evil", False)):
            self.assertEqual(is_here_only(address), here, address)
        self.assertEqual(server_address("https://lan:pw@clip.test:8443/app/?a=b#c"), "https://clip.test:8443/app")


class TestReceiveLinks(LinkCase):
    FILES = {"Hồ sơ/a.txt": b"abc", "Hồ sơ/Ảnh/b.jpg": bytes(range(256)) * 9000}

    def asked_for(self, device, count=1):
        wait(lambda: len(device.snapshot()["requests"]) == count, "the request")
        return device.snapshot()["requests"]

    def test_somebody_sends_files(self):
        desk = self.device()
        link = self.make_inbox(desk)
        self.assertRegex(link, "^" + re.escape(self.server.url) + "/give#1,[A-Za-z0-9_-]{22},[A-Za-z0-9_-]{87}$")
        Visitor(self.server).send(link, self.FILES, "Hoa")
        request, = self.asked_for(desk)
        self.assertEqual([request[field] for field in ("name", "count", "folders", "from")], ["Hồ sơ", 2, 1, "Hoa"])
        self.assertEqual(present.request_text(request).replace("\u00a0", " "), "From Hoa · 2 files, 2.2 MB")
        wait(lambda: self.requested, "the notice")
        self.assertEqual(present.request_notification(self.requested[0]), (
            "Somebody has sent you files", "Hoa: Hồ sơ. Open “Send files” in ClipCascade to receive or decline."))
        self.assertIn("1 waiting for you", present.link_status(self.rows(desk)[0]))
        time.sleep(0.3)
        self.assertEqual(self.read(desk.test_folder), {})
        self.assertFalse([path for method, path in self.server.asked if "/records/" in path], "nothing was fetched")

        desk.held.accept(request["id"])
        self.assertEqual(self.wait_end(desk), "done")
        self.assertEqual(self.read(desk.test_folder), self.FILES)
        row = self.last(desk)
        self.assertEqual((row["device"], row["way"]), ("Hoa", "link"))
        self.assertTrue(present.status_text(row).endswith("2 files · Sent with your link"))
        self.assertIn("Sent with your link", present.notification(row)[1])
        wait(lambda: not self.server.parcels, "the server throws it away")
        self.assertEqual((desk.snapshot()["requests"], len(self.requested)), ([], 1))

    def test_a_note_that_lies_makes_no_file(self):
        desk = self.device()
        link = self.make_inbox(desk)
        for lie in ({"bytes": 1}, {"count": 1}):
            Visitor(self.server).send(link, self.FILES, "Hoa", **lie)
            request, = self.asked_for(desk)
            self.assertGreater(request["size"], 9000 * 256, "what the server says counts, not the note")
            with mock.patch.object(content, "PartFile") as made:
                desk.held.accept(request["id"])
                self.assertEqual(self.wait_end(desk), "damaged")
            made.assert_not_called()
            wait(lambda: not self.server.parcels, "the server throws it away")
            desk.clear_ended()

    @staticmethod
    def mark_of(path):
        with open(f"{path}:Zone.Identifier", encoding="ascii") as mark:
            return mark.read()

    @unittest.skipUnless(os.name == "nt", "Only Windows has such a mark")
    def test_windows_warns_before_a_program_of_a_stranger_runs(self):
        desk = self.device()
        link = self.make_inbox(desk)
        Visitor(self.server).send(link, {"game.exe": b"MZ", "Hồ sơ/a.exe": bytes(2 * MIB)})
        request, = self.asked_for(desk)
        desk.held.accept(request["id"])
        self.assertEqual(self.wait_end(desk), "done")
        for name in ("game.exe", "Hồ sơ/a.exe"):
            self.assertEqual(self.mark_of(os.path.join(desk.test_folder, name)), "[ZoneTransfer]\nZoneId=3\n")
        # Not what comes from one's own devices, and a disk that cannot keep the mark is no error.
        for from_stranger, said in ((False, FileNotFoundError), (True, FileNotFoundError)):
            with mock.patch.object(saving, "open", create=True, side_effect=self.open_without_streams):
                part = saving.PartFile(desk.test_folder, "own.exe", 2, from_stranger=from_stranger)
            part.write(b"MZ")
            path = part.finish()
            with self.assertRaises(said):
                self.mark_of(path)

    @staticmethod
    def open_without_streams(path, *more, **options):
        if path.endswith("Zone.Identifier"):
            raise OSError(errno.EINVAL, "This disk has only files")
        return open(path, *more, **options)

    def test_not_wanted(self):
        desk = self.device()
        link = self.make_inbox(desk)
        for number in range(2):
            Visitor(self.server).send(link, {f"{number}.txt": b"abc"})
        first, second = self.asked_for(desk, 2)
        self.assertEqual(present.request_text(first).partition(" · ")[0], "From somebody with your link")
        desk.held.decline(first["id"])
        self.assertEqual([one["id"] for one in desk.snapshot()["requests"]], [second["id"]])
        wait(lambda: list(self.server.parcels) == [second["id"]], "the server throws it away")
        self.assertEqual((desk.transfers(), self.read(desk.test_folder)), ([], {}))

    def test_the_person_says_yes_while_sync_is_paused(self):
        desk = self.device(receive_files=False)
        desk.pause.begin()
        link = self.make_inbox(desk)
        Visitor(self.server).send(link, {"a.txt": b"abc"})
        request, = self.asked_for(desk)
        desk.held.accept(request["id"])
        self.assertEqual(self.wait_end(desk), "done")
        self.assertEqual(self.read(desk.test_folder), {"a.txt": b"abc"})

    def test_cancelling_it_on_the_way(self):
        desk = self.device()
        Visitor(self.server).send(self.make_inbox(desk), {"a.bin": bytes(20 * MIB)})
        self.server.fault = lambda method, path: time.sleep(0.1) if "/records/" in path else None
        request, = self.asked_for(desk)
        desk.held.accept(request["id"])
        wait(lambda: self.last(desk).get("done"), "the beginning")
        desk.cancel(request["id"])
        self.assertEqual(self.wait_end(desk), "cancelled_here")
        wait(lambda: not self.server.parcels, "the server throws it away")
        self.assertEqual((desk.snapshot()["requests"], self.read(desk.test_folder)), ([], {}))

    def test_no_space(self):
        desk = self.device()
        Visitor(self.server).send(self.make_inbox(desk), {"a.txt": b"abc"})
        request, = self.asked_for(desk)
        with mock.patch.object(saving.shutil, "disk_usage", return_value=mock.Mock(free=1)):
            desk.held.accept(request["id"])
            self.assertEqual(self.wait_end(desk), "space_here")
            self.assertIn("The server still has the files", present.status_text(self.last(desk)))
        self.assertEqual((len(self.server.parcels), desk.snapshot()["requests"]), (1, []), "the answer still counts")
        self.server.drop("Máy bàn")
        wait(lambda: self.last(desk)["reason"] == "done", "the next connection")
        self.assertEqual(self.read(desk.test_folder), {"a.txt": b"abc"})

    def test_it_goes_while_it_is_received(self):
        desk = self.device()
        Visitor(self.server).send(self.make_inbox(desk), {"a.bin": bytes(20 * MIB)}, "Hoa")
        self.server.fault = lambda method, path: time.sleep(0.1) if "/records/" in path else None
        request, = self.asked_for(desk)
        desk.held.accept(request["id"])
        wait(lambda: self.last(desk).get("done"), "the beginning")
        desk.held.links.delete_all()
        self.assertEqual(self.wait_end(desk), "held_gone")
        self.assertEqual(present.status_text(self.last(desk)),
                         "The server no longer has these files. Ask Hoa to send them again.")

    def test_after_a_restart(self):
        desk = self.device()
        link = self.make_inbox(desk)
        Visitor(self.server).send(link, self.FILES, "Hoa")
        wait(lambda: self.requested, "the notice")
        self.quit(desk)
        desk = self.device(config=desk.config)
        request, = self.asked_for(desk)
        time.sleep(0.2)
        self.assertEqual(len(self.requested), 1, "once for each")
        desk.held.accept(request["id"])
        self.assertEqual(self.wait_end(desk), "done")
        self.assertEqual(self.read(desk.test_folder), self.FILES)

    def test_notes_that_somebody_has_made_up(self):
        desk = self.device()
        link = self.make_inbox(desk)
        Visitor(self.server).send(link, {"a.txt": b"abc"}, count=0)
        self.server.leave(self.id_of(link), "M" * 21 + "A", "AAAA", 100, [bytes(128)])
        wait(lambda: not self.server.parcels, "the server throws them away")
        self.assertEqual((desk.snapshot()["requests"], desk.transfers(), self.requested), ([], [], []))
        self.assertEqual(desk.config.data.get("held_over", []), [], "they do not push out what counts")

    def test_names_are_cleaned(self):
        desk = self.device()
        Visitor(self.server).send(self.make_inbox(desk), {"a.txt": b"abc"}, "H\u202eoa\n" + "x" * 200, name="../a\u202egpj.exe")
        request, = self.asked_for(desk)
        self.assertEqual((request["name"], request["from"]), (".._a_gpj.exe", "Hoa" + "x" * 61))

    def test_a_name_that_no_window_can_draw(self):
        """One such request would keep the window from showing any other."""
        desk = self.device()
        link = self.make_inbox(desk)
        with mock.patch.object(held_reference, "compact", lambda value: json.dumps(value).encode()):  # Written out as six letters.
            for name in ("Hoa\ud800", "\u200b\u061c\udfff"):
                Visitor(self.server).send(link, {"a.txt": b"abc"}, name)
        self.assertEqual([one["from"] for one in self.asked_for(desk, 2)], ["Hoa", ""])

    def test_the_password_store_is_locked(self):
        self.keys.error = RuntimeError("locked")
        desk = self.device()
        self.assertEqual(desk.held.links.create_inbox(DAY, 1 << 30), {"id": None, "reason": "link_not_kept"})
        self.assertEqual((self.server.inboxes, desk.book.entries()), ({}, {}))
        # A link to download works all the same. It is only that the app forgets it.
        made = desk.held.links.send([self.write("a.txt", b"abc")], DAY, 0)
        self.assertEqual(self.wait_end(desk), "done")
        shown = desk.held.links.shown(made["id"])
        self.assertFalse(shown["is_kept"])
        self.assertEqual(Visitor(self.server).download(shown["text"]), {"a.txt": b"abc"})

    def test_the_password_store_is_locked_after_a_restart(self):
        desk = self.device()
        link = self.make_inbox(desk)
        self.quit(desk)
        Visitor(self.server).send(link, {"a.txt": b"abc"})
        self.keys.error = RuntimeError("locked")
        desk = self.device(config=desk.config)
        wait(lambda: self.rows(desk), "the link")
        time.sleep(0.2)
        self.assertEqual((desk.snapshot()["requests"], desk.snapshot()["links"]["is_kept"]), ([], False))
        self.assertEqual(len(self.server.parcels), 1, "nobody says that it cannot be read")
        self.keys.error = None
        desk.held.links.open_book()  # The person opens the page.
        desk.look()
        self.asked_for(desk)

    def test_what_the_server_refuses(self):
        desk = self.device()
        for _ in range(10):
            self.assertIsNone(desk.held.links.create_inbox(DAY, 1 << 20)["reason"])
        self.assertEqual(desk.held.links.create_inbox(DAY, 1 << 20)["reason"], "link_too_many")
        self.server.inboxes.clear()
        self.assertEqual(desk.held.links.create_inbox(DAY, 1 << 40)["reason"], "link_too_large")
        wait(lambda: not self.server.inboxes, "none was made")

    def test_answers_that_get_lost(self):
        desk = self.device()
        faults = iter(["after"])
        self.server.fault = lambda method, path: next(faults, None) if path == "/inboxes" else None
        self.make_inbox(desk)
        self.assertEqual(len(self.server.inboxes), 1, "the same one was asked for again")
        self.server.fault = lambda method, path: "before" if path == "/inboxes" else None
        self.assertEqual(desk.held.links.create_inbox(DAY, 1 << 20)["reason"], "link_no_answer")
        # The clock of Windows goes in steps, and a list as new as the link does not count yet.
        wait(lambda: desk.look() or len(desk.book.entries()) == 1, "the server has never heard of that one")
        self.assertEqual(len(self.rows(desk)), 1)

    def test_signing_out(self):
        desk = self.device()
        self.make_inbox(desk)
        link = self.make(desk, self.write("a.txt", b"abc"))
        desk.held.links.forget_inboxes()  # As the app does it.
        self.quit(desk)
        self.server.sign_out("lan")
        self.assertEqual(self.server.inboxes, {})
        # Signed in again on this computer: another login. The link to download belongs to the account.
        self.server.signed_out.discard("lan")
        again = self.device("Máy bàn", "lan2", username="lan")
        self.assertEqual(self.rows(again), [])
        again.config.data["cookie"] = {"JSESSIONID": "lan.again"}
        self.quit(again)
        desk.config.data["cookie"] = {"JSESSIONID": "lan.again"}
        desk = self.device(config=desk.config)
        wait(lambda: self.rows(desk) and self.rows(desk)[0]["own"], "the link")
        self.assertEqual([desk.held.links.shown(row["id"])["text"] for row in self.rows(desk)], [link])

    def test_another_account_of_this_computer(self):
        desk = self.device()
        link = self.make(desk, self.write("a.txt", b"abc"))
        self.quit(desk)
        minh = self.device(login="lan", config=type(desk.config)(**{
            **desk.config.data, "cookie": {"JSESSIONID": "minh"}, "username": "minh"}))
        time.sleep(0.3)
        self.assertEqual(self.rows(minh), [], "it is none of their business")
        self.assertEqual(len(minh.book.entries()), 1)
        self.quit(minh)
        desk = self.device(config=desk.config)
        wait(lambda: self.rows(desk) and self.rows(desk)[0]["own"], "it is still known")
        self.assertEqual(desk.held.links.shown(self.id_of(link))["text"], link)

    def test_after_its_time(self):
        desk = self.device()
        link = self.make_inbox(desk, seconds=3600)
        Visitor(self.server).send(link, {"a.txt": b"abc"})
        self.asked_for(desk)
        self.server.now = lambda: time.monotonic() + 3601
        desk.look()
        wait(lambda: self.rows(desk)[0]["left"] == 0, "the end")
        self.assertIn("takes no more files", present.link_status(self.rows(desk)[0]))
        desk.held.accept(desk.snapshot()["requests"][0]["id"])
        self.assertEqual(self.wait_end(desk), "done", "what waits stays")
        desk.look()
        self.wait_state(desk, "lost")

    def test_nothing_private_in_the_log(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            desk = self.device()
            inbox = self.make_inbox(desk)
            link = self.make(desk, self.write("bí mật.txt", b"abc"))
            Visitor(self.server).send(inbox, {"riêng tư.txt": b"abc"}, "Chị Hoa")
            desk.held.accept(self.asked_for(desk)[0]["id"])
            wait(lambda: self.last(desk)["name"] == "riêng tư.txt" and self.last(desk)["reason"], "the end")
        text = "\n".join(logs.output)
        for private in ("bí mật", "riêng tư", "Hoa", link.rpartition(",")[2], inbox.rpartition(",")[2], self.folder):
            self.assertNotIn(private, text)


class TestPanel(LinkCase):
    def test_the_window_gets_no_secret_before_it_asks(self):
        desk = self.device()
        copied = []
        panel = FilesPanel(desk, None, copy=copied.append)
        made = panel._answer({"op": "link", "paths": [self.write("a.txt", b"abc")], "seconds": DAY, "downloads": 5})
        self.assertEqual(self.wait_end(desk), "done")
        inbox = panel._answer({"op": "link_inbox", "seconds": DAY, "bytes": 1 << 20})
        wait(lambda: len(self.rows(desk)) == 2, "both")
        secrets = [entry["secret"] for entry in desk.book.entries().values()]
        state = repr(panel._answer({"op": "state"}))
        self.assertTrue(all(secret not in state for secret in secrets))
        self.assertTrue(panel._answer({"op": "link_copy", "id": made["id"]}))
        self.assertEqual(copied, [panel._answer({"op": "link_shown", "id": made["id"]})["text"]])
        self.assertFalse(panel._answer({"op": "link_copy", "id": "gone"}))
        self.assertNotIn(desk.book.get(inbox["id"])["secret"], panel._answer({"op": "link_shown", "id": inbox["id"]})["text"])
        panel._answer({"op": "link_delete", "id": inbox["id"]})
        panel._answer({"op": "links_delete"})
        wait(lambda: not self.server.parcels and not self.server.inboxes, "being gone")
        self.assertRaises(ValueError, panel._answer, {"op": "something"})

    def test_the_page_that_the_tray_asks_for(self):
        desk = self.device()
        panel = FilesPanel(desk, None, target=None)
        with mock.patch.object(panel, "_start_process", side_effect=RuntimeError):
            with self.assertLogs(level="ERROR"):
                panel.open(view="links")
        self.assertEqual(panel._answer({"op": "state"})["view"], "links")
        self.assertNotIn("view", panel._answer({"op": "state"}), "once")


class TestWords(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, "en")
        i18n.set_language("vi")

    def test_what_is_left(self):
        for seconds, text in ((0, "1 giờ"), (3601, "2 giờ"), (47 * 3600, "47 giờ"), (2 * DAY, "2 ngày"), (6.1 * DAY, "7 ngày")):
            self.assertEqual(present.lasts_text(seconds), text)

    def test_a_name_puts_no_link_into_a_notice(self):
        request = {"name": "a&b.txt", "count": 1, "folders": 0, "from": '<a href="https://x.example">Hoa</a>'}
        for platform, said in (
                (notification_manager.LINUX, '&lt;a href="https://x.example"&gt;Hoa&lt;/a&gt;: a&amp;b.txt.'),
                (notification_manager.WINDOWS, '<a href="https://x.example">Hoa</a>: a&b.txt.')):
            with mock.patch.multiple(notification_manager, create=True, PLATFORM=platform, LINUX_USE_CLI_UI=False), \
                    mock.patch.object(notification_manager, "notification", create=True) as system:
                notification_manager.NotificationManager(None).notify(*present.request_notification(request), preference=None)
            self.assertTrue(system.notify.call_args.kwargs["message"].startswith(said), platform)

    def test_rows(self):
        link = {"id": "a", "kind": "link", "own": True, "state": "ready", "name": "Ảnh Đà Lạt", "count": 12, "folders": 1,
                "size": 34 * MIB, "left": 23 * 3600, "downloads": 5, "downloads_left": 4}
        inbox = {"id": "b", "kind": "inbox", "own": True, "mine": True, "state": "ready", "left": 6.5 * DAY,
                 "used": 34 * MIB, "most": 1 << 30, "waiting": 2}

        def said(row, **change):
            return present.link_status({**row, **change}).replace("\u00a0", " ")

        self.assertEqual(said(link), "12 tệp, 34 MB · còn 23 giờ · còn 4 lượt tải")
        self.assertEqual(said(link, downloads=0), "12 tệp, 34 MB · còn 23 giờ")
        self.assertEqual(said(link, downloads_left=0), "12 tệp, 34 MB · còn 23 giờ · hết lượt tải")
        self.assertEqual(said(link, own=False, downloads=0), "34 MB · còn 23 giờ")
        self.assertEqual(said(link, state="deleting"), "Đang xóa…")
        self.assertEqual(said(inbox), "còn 7 ngày · đã nhận 34 MB / 1 GB · 2 lần gửi chờ bạn")
        self.assertEqual(said(inbox, left=0, waiting=0), "không nhận thêm · đã nhận 34 MB / 1 GB")
        self.assertEqual(present.link_title({**inbox, "mine": False, "own": False}), "Link nhận tệp của máy khác")

    def test_a_long_name_shows_its_end(self):
        name = f"Hóa đơn.pdf{' ' * 50}{'x' * 200}.exe"
        request = {"name": name, "count": 3, "folders": 0, "from": ""}
        self.assertEqual(present.title_line(request, 40, len), "Hóa đơn.pdf x…xxxxxxxxx.exe và 2 tệp nữa")
        self.assertEqual(present.title_line({**request, "name": "a.exe"}, 40, len), "a.exe và 2 tệp nữa")
        self.assertEqual(present.title_line(request, 1, len), "H…e và 2 tệp nữa")
        self.assertIn("xxx.exe và 2 tệp nữa. Mở", present.request_notification(request)[1])

    def test_the_tray(self):
        upload = {"direction": "send", "device": "", "phase": "moving", "reason": None, "way": "link"}
        self.assertEqual(present.tray_text([upload]), "Đang gửi tệp lên máy chủ để tạo link")
        self.assertEqual(present.tray_text([{**upload, "phase": "paused"}], 2), "Đang chờ mạng để tạo link")
        self.assertEqual(present.tray_text([], 1), "Có người gửi tệp cho bạn")
        self.assertEqual(present.tray_text([], 0), "")


if __name__ == "__main__":
    unittest.main()
