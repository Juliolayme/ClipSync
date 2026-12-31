"""Pinned items on several devices (docs/v1/PINS.md): the rules, the table in the history, and real endpoints over a stand-in server."""
import base64
import copy
import itertools
import json
import os
import random
import tempfile
import time
import types
import unittest

import v1_support

v1_support.ensure_crypto()

from PIL import Image  # noqa: E402

from account.keys import b64u, key_id  # noqa: E402
from fake_file_server import FakeFileServer  # noqa: E402
from files.service import FileService  # noqa: E402
from history.service import HistoryService  # noqa: E402
from history.store import HERE, HistoryStore  # noqa: E402
from pins import rules, service  # noqa: E402
from pins.service import PinSync  # noqa: E402
from test_v1_files import KEY, RawDevice, wait  # noqa: E402
from test_v1_history import StoreCase, encoded, lying_photo, picture  # noqa: E402
from v1_support import MemoryConfig  # noqa: E402

VECTORS = os.path.join(v1_support.SRC_DIR, "..", "..", "docs", "v1", "pins_vectors.json")


class TestVectors(unittest.TestCase):
    def setUp(self):
        with open(VECTORS, encoding="utf-8") as source:
            self.vectors = json.load(source)

    def test_names_and_limits(self):
        for name in self.vectors["names"]:
            self.assertEqual(rules.name_of(name["kind"], base64.b64decode(name["content"])), name["id"])
        self.assertEqual(self.vectors["limits"], {
            "text": rules.MAX_TEXT, "image": rules.MAX_IMAGE, "images": rules.MAX_IMAGES, "pinned": rules.MAX_PINNED,
            "unpinned": rules.MAX_UNPINNED, "page": rules.PAGE, "part": rules.PART, "parts": rules.PARTS})

    def test_which_entry_counts(self):
        for case in self.vectors["take"]:
            table = {} if case["mine"] is None else {"x": copy.deepcopy(case["mine"])}
            number, pinned, *apart = case["theirs"]
            changed = rules.take(table, "x", number, pinned, 5, apart=bool(apart))
            self.assertEqual(table["x"], case["after"], case["what"])
            self.assertEqual(changed, case["believed"], case["what"])

    def test_what_a_person_does(self):
        do = {"pin": lambda table: rules.pin(table, "x", "a", 5), "unpin": lambda table: rules.unpin(table, "x"),
              "delete": lambda table: rules.unpin(table, "x", keep_row=False), "clear": rules.clear}
        for case in self.vectors["person"]:
            table = {} if case["mine"] is None else {"x": copy.deepcopy(case["mine"])}
            do[case["do"]](table)
            self.assertEqual(table["x"], case["after"], case["what"])

    def test_messages(self):
        for body in self.vectors["goodMessages"]:
            self.assertIsNotNone(rules.read(body), body)
        for body in self.vectors["badMessages"]:
            self.assertIsNone(rules.read(body), body)
        self.assertEqual(rules.read({"state": self.vectors["entries"]["in"]}), ("state", self.vectors["entries"]["kept"], None))
        self.assertEqual([rules.read({"state": [], "ask": ask})[2] for ask in (True, False, 1, "x")], [True, False, None, None])


class TestRules(unittest.TestCase):
    def test_all_devices_end_alike_whatever_the_order(self):
        for seed in range(300):
            chance = random.Random(seed)
            tables = [{} for _ in range(3)]
            for _ in range(12):
                table = chance.choice(tables)
                pin_id = chance.choice("ab")
                if pin_id in table and chance.random() < 0.5:
                    rules.unpin(table, pin_id)
                else:
                    rules.pin(table, pin_id, "row", 1)
                if chance.random() < 0.3:
                    self.tell(*chance.sample(tables, 2))
            for one, other in itertools.permutations(tables, 2):
                self.tell(one, other)
            for one, other in itertools.permutations(tables, 2):
                self.tell(one, other)
            known = [{pin_id: (entry["n"], entry["p"]) for pin_id, entry in table.items()} for table in tables]
            self.assertEqual(known[0], known[1])
            self.assertEqual(known[1], known[2])

    @staticmethod
    def tell(one, other, apart=False):
        for pin_id, number, flags, size in rules.as_state(one):
            rules.take(other, pin_id, number, flags & rules.PINNED, size, apart)

    def meet(self, one, other):
        for apart in (True, False):
            self.tell(one, other, apart)
            self.tell(other, one, apart)
        rules.compared(one)
        rules.compared(other)

    def test_devices_that_compare_as_they_do_end_alike_and_lose_no_new_pin(self):
        for seed in range(300):
            chance = random.Random(seed)
            tables = [{} for _ in range(3)]
            for _ in range(12):
                table, pin_id = chance.choice(tables), chance.choice("ab")
                (rules.unpin if pin_id in table and chance.random() < 0.5 else lambda *args: rules.pin(*args, "row", 1))(table, pin_id)
                if chance.random() < 0.3:
                    one, other = chance.sample(tables, 2)
                    new = {pin_id for table in (one, other) for pin_id, entry in table.items() if entry.get("new")}
                    self.meet(one, other)
                    for pin_id in new:
                        self.assertEqual((one[pin_id]["p"], other[pin_id]["p"]), (1, 1))
                        self.assertEqual(one[pin_id]["n"], other[pin_id]["n"])
            for _ in range(2):
                for one, other in itertools.combinations(tables, 2):
                    self.meet(one, other)
            known = [{pin_id: (entry["n"], entry["p"]) for pin_id, entry in table.items()} for table in tables]
            self.assertEqual(known[0], known[1])
            self.assertEqual(known[1], known[2])

    def test_limits(self):
        table = {}
        for number in range(rules.MAX_PINNED):
            self.assertTrue(rules.pin(table, f"t{number}", number, 1))
        self.assertFalse(rules.pin(table, "one too many", 1, 1))
        self.assertFalse(rules.take(table, "one too many", 1, 1, 1))
        self.assertTrue(rules.take(table, "one too many", 2, 0, 1))
        for pin_id in list(table)[:rules.MAX_PINNED]:
            rules.unpin(table, pin_id)
        self.assertEqual(len(table), rules.MAX_UNPINNED)
        self.assertNotIn("one too many", table)  # The change longest ago is forgotten first.

    def test_a_large_table_goes_out_in_several_messages_that_fit(self):
        state = [["t" + "A" * 43, 2 ** 31, 3, 10485760]] * 1100
        pages = rules.pages(state, ask=True)
        self.assertEqual([len(page["state"]) for page in pages], [500, 500, 100])
        self.assertEqual([page.get("ask") for page in pages], [None, None, True])
        self.assertLess(len(json.dumps(pages[0])), 45_000)
        self.assertEqual(rules.pages([]), [{"op": "pins", "state": []}])
        self.assertEqual(rules.pages([], ask=False), [{"op": "pins", "state": [], "ask": False}])

    def test_parts_make_the_content_again(self):
        content = random.Random(1).randbytes(300_001)
        got, at = b"", 0
        while at < len(content):
            answer = rules.parts("i" + "A" * 43, content, at, 60.5)
            self.assertLessEqual(len(answer), rules.PARTS)
            for body in answer:
                got += rules.read(body)[2]
            at = len(got)
        self.assertEqual(got, content)


class TestTable(StoreCase):
    def begin(self, account="lan", **options):
        store = self.open(**options)
        store.begin_pins(account)
        return store

    def known(self, store):
        return {entry_id: (entry["n"], entry["p"], entry["row"] is not None, entry["gone"]) for entry_id, entry in store.pins().items()}

    def test_pin_unpin_and_delete_count(self):
        store = self.begin()
        row = store.add_text("một")
        self.assertEqual(store.pins(), {})
        store.set_pinned(row, True)
        name = rules.name_of("text", "một".encode())
        self.assertEqual(self.known(store), {name: (1, 1, True, False)})
        store.set_pinned(row, False)
        self.assertEqual(self.known(store), {name: (2, 0, True, False)})
        store.set_pinned(row, True)
        store.delete(row)
        self.assertEqual(self.known(store), {name: (4, 0, False, False)})

    def test_what_was_pinned_before_the_update_is_taken_in(self):
        store = self.open()
        for text in ("một", "hai"):
            store.set_pinned(store.add_text(text), True)
        store.add_text("ba")
        store.close()
        self.assertEqual(len(self.begin().pins()), 2)

    def test_an_older_version_in_between(self):
        store = self.begin()
        rows = {text: store.add_text(text) for text in ("unpinned", "deleted", "pinned")}
        for row in rows.values():
            store.set_pinned(row, True)
        store.set_pinned(rows["pinned"], False)
        store.close()
        older = self.open()  # Without begin_pins() it does what 3.12.0 does.
        older.set_pinned(rows["unpinned"], False)
        older.set_pinned(rows["pinned"], True)
        older.delete(rows["deleted"])
        older.close()
        known = self.known(self.begin())
        self.assertEqual([known[rules.name_of("text", text.encode())] for text in rows],
                         [(2, 0, True, False), (1, 1, False, True), (3, 1, True, False)])

    def test_clearing_is_only_for_this_device(self):
        store = self.begin()
        store.set_pinned(store.add_text("một"), True)
        store.clear()
        name = rules.name_of("text", "một".encode())
        self.assertEqual(self.known(store), {name: (1, 1, False, True)})
        self.assertEqual(store.take_pins([[name, 1, 3, 4]]), [])  # The others still have it, and it stays away.
        store.take_pins([[name, 3, 3, 4]])  # Somebody pinned it anew.
        self.assertTrue(rules.is_wanted(store.pins()[name]))

    def test_what_is_kept_here_or_too_large_is_not_shared(self):
        store = self.begin()
        here, large = store.add_text("chỉ ở đây", marks=(HERE,)), store.add_text("a" * (rules.MAX_TEXT + 1))
        for row in (here, large):
            store.set_pinned(row, True)
        self.assertEqual(store.pins(), {})
        self.assertIsNone(store.stays_here(here))  # That was somebody's choice.
        self.assertEqual(store.stays_here(large), "too_large")
        real, rules.MAX_PINNED = rules.MAX_PINNED, 0
        self.addCleanup(setattr, rules, "MAX_PINNED", real)
        store.set_pinned(small := store.add_text("nhỏ"), True)
        self.assertEqual(store.stays_here(small), "too_many")
        store.set_pinned(small, False)
        rules.MAX_PINNED = real
        store.was_sent(here)
        self.assertEqual(len(store.pins()), 1)

    def test_pins_of_one_account_do_not_go_to_another(self):
        store = self.begin()
        row = store.add_text("của Lan")
        store.set_pinned(row, True)
        store.begin_pins("binh")
        self.assertEqual(store.pins(), {})
        store.set_pinned(store.add_text("của Bình"), True)
        self.assertEqual(len(store.pins()), 1)
        store.begin_pins("lan")
        self.assertEqual(list(store.pins()), [rules.name_of("text", "của Lan".encode())])

    def test_unpinned_under_one_account_and_pinned_under_another(self):
        store = self.begin()
        row = store.add_text("một")
        store.set_pinned(row, True)
        store.set_pinned(row, False)
        store.begin_pins("binh")
        store.set_pinned(row, True)
        store.begin_pins("lan")
        self.assertEqual(list(self.known(store).values()), [(2, 0, True, False)])

    def test_a_photo_of_a_phone_stays_the_file_that_it_is(self):
        """As a PNG it would be several times as large: too large to be kept, or to be given to a third device."""
        photo = encoded(Image.effect_noise((3000, 2400), 60).convert("RGB"), "JPEG")
        store = self.begin()
        first = store.add_image(photo)  # It came by the clipboard before, and is a PNG here.
        self.assertGreater(len(store.get(first)[1]), rules.MAX_IMAGE)
        name = rules.name_of("image", photo)
        for _ in range(2):
            store.take_pins([[name, 1, 3, len(photo)]])
            self.assertTrue(store.pin_arrived(name, photo, 0))
            self.assertEqual(store.pin_content(name)[0], photo)
            self.assertEqual(store.pins()[name]["size"], len(photo))
            self.assertEqual([(item["width"], item["height"], item["pinned"]) for item in store.list()], [(3000, 2400, True)])
            store = self.begin(path=None)  # And now where it was not.

    def test_a_photo_that_lies_on_its_side_is_shown_upright(self):
        photo, store = lying_photo(), self.begin()
        store.add_image(photo)
        name = rules.name_of("image", photo)
        store.take_pins([[name, 1, 3, len(photo)]])
        self.assertTrue(store.pin_arrived(name, photo, 0))
        self.assertEqual([(item["width"], item["height"], item["pinned"]) for item in store.list()], [(60, 20, True)])

    def test_a_pin_arrives(self):
        store = self.begin()
        store.add_text("cũ")
        name = rules.name_of("text", "mới".encode())
        store.take_pins([[name, 4, 3, 5]])
        self.assertTrue(store.pin_arrived(name, "mới".encode(), 3600))
        found = store.list()
        self.assertEqual([(item["text"], item["pinned"], item["source"]) for item in found],
                         [("mới", True, "remote"), ("cũ", False, "local")])
        self.assertGreater(found[1]["used_at"], found[0]["used_at"])
        self.assertEqual(store.pin_content(name)[0], "mới".encode())
        store.take_pins([[name, 5, 0, 5]])
        self.assertEqual([item["pinned"] for item in store.list()], [False, False])
        self.pass_days(20, store)
        self.assertEqual(self.texts(store), ["cũ", "mới"])
        self.pass_days(11, store)
        self.assertEqual(self.texts(store), [])
        store.take_pins([[name, 6, 3, 5]])  # It is no longer here, so it has to come again.
        self.assertTrue(rules.is_wanted(store.pins()[name]))

    def test_an_item_that_is_here_already_is_only_pinned(self):
        store = self.begin()
        row = store.add_text("mới")
        name = rules.name_of("text", "mới".encode())
        store.take_pins([[name, 1, 3, 5]])
        before = store.list()[0]["used_at"]
        self.assertTrue(store.pin_arrived(name, "mới".encode(), 0))
        self.assertEqual([(item["id"], item["pinned"], item["used_at"], item["source"]) for item in store.list()],
                         [(row, True, before, "local")])

    def test_the_same_picture_under_two_names(self):
        image = picture()
        files = {name: encoded(image, form) for name, form in (("bmp", "BMP"), ("png", "PNG"))}
        names = sorted(rules.name_of("image", content) for content in files.values())
        results = []
        for order in (("bmp", "png"), ("png", "bmp")):
            store = self.begin(path=None)
            for kind in order:
                name = rules.name_of("image", files[kind])
                store.take_pins([[name, 1, 3, len(files[kind])]])
                self.assertTrue(store.pin_arrived(name, files[kind], 0))
            self.assertEqual(len(store.list()), 1)
            self.assertTrue(store.list()[0]["pinned"])
            results.append({name: (known["n"], known["p"]) for name, known in store.pins().items()})
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0], {names[0]: (1, 1), names[1]: (2, 0)})

    def test_rubbish_is_not_asked_for_again(self):
        store = self.begin()
        for kind, content in (("image", b"no image"), ("text", b"\xff\xfe"), ("text", b" \n")):
            name = kind[0] + rules.digest(content)
            store.take_pins([[name, 1, 3, len(content)]])
            self.assertFalse(store.pin_arrived(name, content, 0))
            self.assertFalse(rules.is_wanted(store.pins()[name]))
        self.assertEqual(store.list(), [])

    def test_nothing_about_pins_is_readable_on_the_disk(self):
        store = self.begin()
        store.set_pinned(store.add_text("mật khẩu 123"), True)
        name = next(iter(store.pins()))
        self.assertNotIn(name[1:].encode(), self.disk())
        self.assertNotIn(base64.urlsafe_b64decode(name[1:] + "="), self.disk())
        self.assertNotIn(b"lan", self.disk())

    def test_a_table_that_cannot_be_read_unpins_nothing(self):
        store = self.begin()
        store.set_pinned(store.add_text("một"), True)
        store._db.execute("UPDATE meta SET value = x'00' WHERE name = 'pins'")
        store.close()
        self.assertEqual([entry[:2] for entry in self.known(self.begin()).values()], [(1, 1)])


class Device:
    def __init__(self, test, server, name, user="lan", **config):
        folder = tempfile.TemporaryDirectory()
        test.addCleanup(folder.cleanup)
        own_key = config.pop("own_key", None)
        self.config = MemoryConfig(**{
            "server_url": server.url, "username": user, "cookie": {"JSESSIONID": f"{user}.{name}"}, "cipher_enabled": True,
            "hashed_password": KEY, "ssl_ca_bundle": "", "device_name": name, "receive_files": True,
            "default_file_download_location": folder.name,
            **({"accountKey": b64u(own_key), "accountKeyId": key_id(own_key), "hashed_password": None} if own_key else {}),
            **config})
        self.pause = types.SimpleNamespace(active=False, listeners=[], add_listener=lambda call: self.pause.listeners.append(call))
        self.store = HistoryStore(None, os.urandom(32), time.time)
        self.history = HistoryService(self.config, "none", open_store=lambda path: (self.store, False))
        self.history.start()
        self.start()
        test.addCleanup(self.stop)

    def start(self):
        self.files = FileService(self.config)
        self.pins = PinSync(self.config, self.history, self.files, self.pause)
        self.files.start()
        self.pins.start()

    def stop(self):
        """Switched off. The history stays."""
        self.pins.stop()
        self.files.stop()
        self.history._listeners.clear()

    def set_paused(self, active):
        self.pause.active = active
        for call in self.pause.listeners:
            call()

    def add(self, content, pinned=True, marks=()):
        """Copy and pin it as a person does."""
        self.history.record("text" if isinstance(content, str) else "image", content, marks=marks)
        self.history.flush()
        row = max(self.store.list(), key=lambda item: item["used_at"])["id"]
        if pinned:
            self.history.set_pinned(row, True)
        return row

    def row(self, text):
        return next(item["id"] for item in self.store.list() if item.get("text") == text)

    @property
    def pinned(self):
        return {item.get("text", "image") for item in self.store.list() if item["pinned"]}

    @property
    def all(self):
        return {item.get("text", "image") for item in self.store.list()}


class PinsCase(unittest.TestCase):
    options = {}

    def setUp(self):
        self.server = FakeFileServer().start()
        self.addCleanup(self.server.stop)

    def device(self, name, **config):
        return Device(self, self.server, name, **{**self.options, **config})

    def two(self):
        return self.device("pc"), self.device("phone")

    def settle(self, seconds=0.4):
        time.sleep(seconds)


class TestSync(PinsCase):
    def test_pins_and_unpins_go_both_ways(self):
        pc, phone = self.two()
        pc.add("số tài khoản")
        wait(lambda: phone.pinned == {"số tài khoản"}, "the pin")
        phone.history.set_pinned(phone.row("số tài khoản"), False)
        wait(lambda: not pc.pinned, "the unpin")
        self.assertEqual((pc.all, phone.all), ({"số tài khoản"},) * 2)
        phone.add("từ điện thoại")
        wait(lambda: pc.pinned == {"từ điện thoại"}, "the way back")
        pc.history.delete(pc.row("từ điện thoại"))
        wait(lambda: not phone.pinned, "deleting unpins")
        self.assertIn("từ điện thoại", phone.all)

    def test_a_device_that_was_off(self):
        pc, phone = self.two()
        pc.add("một")
        wait(lambda: phone.pinned, "the pin")
        phone.stop()
        pc.add("hai")
        pc.history.set_pinned(pc.row("một"), False)
        self.settle()
        phone.start()
        wait(lambda: phone.pinned == {"hai"}, "what happened meanwhile")

    def test_changes_on_both_while_apart(self):
        pc, phone = self.two()
        for text in ("a", "b"):
            pc.add(text)
        wait(lambda: phone.pinned == {"a", "b"}, "the pins")
        phone.stop()
        pc.stop()
        pc.history.set_pinned(pc.row("a"), False)  # Once.
        phone.history.set_pinned(phone.row("a"), False)
        phone.history.set_pinned(phone.row("a"), True)  # Off and on again: the last word.
        phone.history.set_pinned(phone.row("b"), False)
        phone.add("c")
        pc.start()
        phone.start()
        wait(lambda: pc.pinned == phone.pinned == {"a", "c"}, "both alike")

    def test_a_new_pin_meets_an_old_unpin(self):
        """Neither saw the other: it stays pinned, also when it was pinned before the app was updated."""
        for first, second in (("pc", "phone"), ("phone", "pc")):
            with self.subTest(starts=first):
                devices = {name: self.device(name) for name in (first, second)}
                devices["phone"].stop()
                row = devices["pc"].add("một")
                devices["pc"].history.set_pinned(row, False)
                devices["pc"].stop()
                devices["phone"].add("một")
                devices[first].start()
                devices[second].start()
                wait(lambda: all(device.pinned == {"một"} for device in devices.values()), "the pin on both")
                devices["pc"].history.set_pinned(row, False)  # And now with everybody's knowledge.
                wait(lambda: not devices["phone"].pinned, "the unpin")
                self.settle()
                self.assertEqual(devices["pc"].pinned, set())
                for device in devices.values():
                    device.stop()

    def test_unpinning_a_pin_that_has_just_been_made(self):
        pc, phone = self.two()
        wait(lambda: phone.files.signals.devices and pc.files.signals.devices, "each other")
        self.settle()
        pc.add("một")
        wait(lambda: phone.pinned, "the pin")
        phone.history.set_pinned(phone.row("một"), False)
        wait(lambda: not pc.pinned, "the unpin")
        self.settle()
        self.assertEqual((pc.pinned, phone.pinned), (set(), set()))

    def test_a_switch_that_was_off_for_a_while(self):
        pc, phone = self.two()
        wait(lambda: phone.files.signals.devices and pc.files.signals.devices, "each other")
        for number, (name, sender, other) in enumerate((("send_clipboard", phone, pc), ("receive_clipboard", pc, phone))):
            phone.config.data[name] = False
            phone.pins.look()
            sender.add(f"mục {number}")
            self.settle()
            self.assertNotIn(f"mục {number}", other.pinned)
            phone.config.data[name] = True
            phone.pins.look()
            wait(lambda: f"mục {number}" in other.pinned, f"what waited for {name}")

    def test_a_failure_while_beginning(self):
        pc, phone = self.device("pc"), self.device("phone")
        phone.stop()
        pc.add("một")
        real, failures = phone.store.pins, []

        def pins():
            if not failures:
                failures.append(True)
                raise OSError("busy")
            return real()

        phone.store.pins = pins
        phone.start()
        wait(lambda: failures, "the failure")
        self.settle()
        phone.pins.look()
        wait(lambda: phone.pinned == {"một"}, "a new beginning")

    def test_a_photo_goes_through_a_computer_to_a_third_device(self):
        pc, phone = self.two()
        photo = encoded(Image.effect_noise((2600, 2200), 60).convert("RGB"), "JPEG")
        name = rules.name_of("image", photo)
        phone.store.take_pins([[name, 1, 1, len(photo)]])  # A phone keeps the file as it is.
        phone.store.pin_arrived(name, photo, 0)
        phone.pins.look()
        wait(lambda: pc.pinned, "the photo", 20)
        phone.stop()
        tablet = self.device("tablet")
        wait(lambda: tablet.pinned, "the photo from the computer", 20)
        self.assertEqual(tablet.store.pin_content(name)[0], photo)
        tablet.history.set_pinned(tablet.store.list()[0]["id"], False)
        phone.start()
        wait(lambda: not phone.pinned and not pc.pinned, "the unpin on all")

    def test_large_content_and_pictures(self):
        pc, phone = self.two()
        text = "dòng rất dài " * 40_000
        pc.add(text)
        pc.add(Image.effect_noise((700, 500), 90).convert("RGB"))
        wait(lambda: len(phone.pinned) == 2, "both")
        names = pc.store.pins()
        self.assertEqual(names.keys(), phone.store.pins().keys())
        for name in names:
            self.assertEqual(pc.store.pin_content(name)[0], phone.store.pin_content(name)[0])

    def test_a_third_device_gets_it_from_whoever_has_it(self):
        pc, phone = self.two()
        pc.add("một")
        wait(lambda: phone.pinned, "the second")
        pc.stop()
        tablet = self.device("tablet")
        wait(lambda: tablet.pinned == {"một"}, "the third")

    def test_the_way_of_a_content_breaks(self):
        pc, phone = self.two()
        real, broken = service.PinSync._on_part, []

        def on_part(pins, device_id, body, content):
            if not broken and body["at"] >= 60_000:
                broken.append(True)
                self.server.drop_all()
            real(pins, device_id, body, content)

        self.addCleanup(setattr, service.PinSync, "_on_part", real)
        service.PinSync._on_part = on_part
        pc.add("x" * 400_000)
        wait(lambda: phone.pinned, "the whole content after the break")
        self.assertTrue(broken)

    def test_an_answer_that_does_not_come(self):
        real = service.ANSWER_SEC
        self.addCleanup(setattr, service, "ANSWER_SEC", real)
        service.ANSWER_SEC = 0.3
        phone = self.device("phone")
        pc = self.device("pc")
        pc.pins._on_question = lambda *args: None  # Says that it has it and stays silent.
        pc.add("một")
        self.settle(1)
        tablet = self.device("tablet")
        tablet.add("một")
        wait(lambda: phone.pinned == {"một"}, "from the other one")

    def test_paused(self):
        pc, phone = self.two()
        wait(lambda: phone.files.signals.devices and pc.files.signals.devices, "each other")
        phone.set_paused(True)
        pc.add("một")
        phone.add("hai")
        self.settle()
        self.assertEqual((pc.pinned, phone.pinned), ({"một"}, {"hai"}))
        phone.set_paused(False)
        wait(lambda: pc.pinned == phone.pinned == {"một", "hai"}, "both after the pause")

    def test_switched_off_and_on(self):
        pc, phone = self.two()
        phone.pins.set_enabled(False)
        pc.add("một")
        self.settle()
        self.assertEqual(phone.pinned, set())
        phone.pins.set_enabled(True)
        wait(lambda: phone.pinned == {"một"}, "after switching on")

    def test_sending_or_receiving_off(self):
        pc, quiet = self.device("pc"), self.device("quiet", send_clipboard=False)
        deaf = self.device("deaf", receive_clipboard=False)
        quiet.add("của máy chỉ nhận")
        pc.add("một")
        deaf.add("của máy chỉ gửi")
        wait(lambda: quiet.pinned == {"của máy chỉ nhận", "một", "của máy chỉ gửi"}, "the one that only receives")
        wait(lambda: pc.pinned == {"một", "của máy chỉ gửi"}, "the ordinary one")
        self.settle()
        self.assertEqual(deaf.pinned, {"của máy chỉ gửi"})
        self.assertEqual(pc.pinned, {"một", "của máy chỉ gửi"})

    def test_pictures_off(self):
        pc, phone = self.device("pc"), self.device("phone", enable_image_sharing=False)
        pc.add(picture())
        pc.add("một")
        phone.add(picture((1, 2, 3)))
        wait(lambda: phone.pinned == {"một", "image"}, "the text")
        self.settle()
        self.assertEqual(len(pc.pinned), 2)
        self.assertEqual(sum(item["kind"] == "image" for item in pc.store.list()), 1)
        self.assertEqual(sum(item["kind"] == "image" for item in phone.store.list()), 1)

    def test_kept_here(self):
        pc, phone = self.two()
        pc.add("riêng", marks=(HERE,))
        pc.add("chung")
        wait(lambda: phone.pinned == {"chung"}, "the other one")
        self.settle()
        self.assertEqual(phone.all, {"chung"})

    def test_clearing_here_leaves_the_others_alone(self):
        pc, phone = self.two()
        pc.add("một")
        wait(lambda: phone.pinned, "the pin")
        phone.history.clear()
        self.settle()
        self.assertEqual((pc.pinned, phone.all), ({"một"}, set()))
        phone.stop()
        phone.start()
        self.settle()
        self.assertEqual(phone.all, set())

    def test_nothing_goes_out_in_the_clear(self):
        pc, phone = self.two()
        pc.add("bí mật")
        wait(lambda: phone.pinned, "the pin")
        self.assertTrue(self.server.messages)
        for _, _, body in self.server.messages:
            self.assertEqual(list(body), ["sealed2" if self.options else "sealed"])

    def test_other_accounts_hear_nothing(self):
        pc = self.device("pc")
        stranger = self.device("stranger", user="binh")
        pc.add("một")
        self.settle()
        self.assertEqual(stranger.all, set())


class TestSyncWithAnAccountKey(TestSync):
    """The same with an account that has a key of its own (docs/v1/KEYS.md)."""
    options = {"own_key": bytes(range(32, 64))}

    def setUp(self):
        super().setUp()
        self.server.protection = {"v": 2, "keyId": key_id(self.options["own_key"])}


class TestOthers(PinsCase):
    def test_a_device_with_an_older_version_hears_nothing(self):
        pc = self.device("pc")
        older = RawDevice(self.server, "cũ", features="resume folders")
        pc.add("một")
        self.settle()
        self.assertEqual(self.server.messages, [])
        older.send(pc.files.signals.own_id, {"op": "pins", "get": next(iter(pc.store.pins())), "at": 0})  # Not sealed.
        self.assertEqual(older.body()["op"], "decline")

    def test_without_encryption_nothing_is_shared_or_offered(self):
        pc, other = self.device("pc", cipher_enabled=False), self.device("other", cipher_enabled=False)
        pc.add("một")
        self.settle()
        self.assertEqual((other.all, self.server.messages), (set(), []))
        self.assertFalse(pc.pins.possible)

    def test_a_server_that_does_not_tell_what_devices_can_do(self):
        self.server.passes_features = False
        pc, phone = self.two()
        pc.add("một")
        self.settle()
        self.assertEqual((phone.all, self.server.messages), (set(), []))

    def test_messages_that_come_twice_or_make_no_sense(self):
        pc, phone = self.two()
        pc.add("một")
        wait(lambda: phone.pinned, "the pin")
        sender = pc.files.signals.own_id
        name = next(iter(pc.store.pins()))
        for body in ({"op": "pins"}, {"op": "pins", "state": [[name, 1, 3, 4]]}, {"op": "pins", "state": [None]},
                     {"op": "pins", "none": name}, rules.parts(name, "một".encode(), 0, 0)[0]):
            phone.pins.heard(sender, body)
        phone.add("vẫn chạy")
        wait(lambda: pc.pinned == {"một", "vẫn chạy"}, "it still works")

    def test_a_device_moves_to_an_account_key(self):
        """The table stays when the way of sealing changes."""
        pc, phone = self.two()
        pc.add("một")
        wait(lambda: phone.pinned, "the pin")
        own = bytes(range(32, 64))
        self.server.protection = {"v": 2, "keyId": key_id(own)}
        for device in (pc, phone):
            device.stop()
            device.config.data.update(accountKey=b64u(own), accountKeyId=key_id(own), hashed_password=None)
            device.start()
        phone.history.set_pinned(phone.row("một"), False)
        wait(lambda: not pc.pinned, "the unpin under the new key")


if __name__ == "__main__":
    unittest.main()
