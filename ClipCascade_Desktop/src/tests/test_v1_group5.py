"""Content that may be sensitive, and deletions that can be taken back: the rules, the clock, the network, the menu."""
import base64
import json
import logging
import sqlite3
import time
import unittest
from unittest import mock

import test_v1_history
import test_v1_pause
import test_v1_pins
import test_v1_tray
import v1_support

v1_support.ensure_crypto()

import i18n  # noqa: E402
from history import store as store_module  # noqa: E402
from history.store import HERE, MAX_ITEMS, SECRET_AGE_SEC, UNDO_SEC, HistoryStore  # noqa: E402
from pins import rules  # noqa: E402
from utils import sensitive  # noqa: E402
from utils.notification_manager import NotificationManager  # noqa: E402
from utils.withheld import Withheld  # noqa: E402

DAY = test_v1_history.DAY
KEY = test_v1_history.KEY
CODE = "Mã OTP của bạn là 482913"
OTHER_CODE = "482914 is your verification code"
CARD = "4242 4242 4242 4242"  # Published for tests.


class StoreCase(test_v1_history.StoreCase):
    def setUp(self):
        super().setUp()
        self.seconds = 1000.0  # The clock that nobody can set.

    def open(self, judge=sensitive.kind_of, path=True, **options):
        store = HistoryStore(self.path if path is True else path, KEY, self.clock, lambda: self.seconds)
        store.use_judge(judge)
        self.stores.append(store)
        return store

    def secrets(self, store):
        return [item.get("secret") for item in store.list()]

    def item(self, store, row_id):
        return next((item for item in store.list() if item["id"] == row_id), None)

    def write_as_before(self, store, text, **columns):
        """A row as the version before this one writes it, which marks nothing."""
        judge, store._judge = store._judge, None
        row_id = store.add_text(text)
        store._judge = judge
        for name, value in columns.items():
            store._db.execute(f"UPDATE items SET {name} = ? WHERE id = ?", (value, row_id))
        return row_id


class TestSensitiveItems(StoreCase):
    def test_hidden_in_all_that_the_list_says(self):
        store = self.open()
        code, card = store.add_text(CODE), store.add_text(CARD, "remote", (HERE,))
        store.add_text("bình thường")
        for ready in (False, True):
            store.keep_ready(ready)
            for query in ("", "the", "otp"):
                said = repr(store.list(query, {"card": "Có thể là số thẻ", "otp": "Có thể là mã OTP"}))
                self.assertNotIn("4829", said)
                self.assertNotIn("4242", said)
            self.assertEqual(self.secrets(store), [None, "card", "otp"])
            for query in ("482913", "4242", "ma otp cua ban"):
                self.assertEqual(store.list(query), [])
            self.assertEqual([item["id"] for item in store.list("ma otp", {"otp": "Có thể là mã OTP"})], [code])
        self.assertTrue(self.item(store, card)["here"])
        self.assertEqual(self.item(store, card)["source"], "remote")
        self.assertEqual(store.get(code), ("text", CODE), "copying it works as always")

    def test_ten_minutes_after_the_last_use(self):
        store = self.open()
        code = store.add_text(CODE)
        left = self.item(store, code)["ends_at"] - self.clock.now
        self.assertTrue(SECRET_AGE_SEC - 10 < left <= SECRET_AGE_SEC, left)
        self.clock.now += SECRET_AGE_SEC - 60
        self.assertTrue(0 < store.next_end() <= 60)
        self.assertEqual(store.add_text(CODE), code)
        self.clock.now += SECRET_AGE_SEC - 60
        self.assertIsNotNone(self.item(store, code))
        store.keep_ready(True)
        store.list(".")
        self.clock.now += 60
        self.assertTrue(store.tidy())
        self.assertIsNone(store.get(code))
        self.assertEqual(store._ready, {"preview": {}, "search": {}}, "not in memory either")
        self.assertIsNone(store.next_end())

    def test_other_items_keep_their_thirty_days(self):
        store = self.open()
        store.add_text("giữ lại")
        store.add_image(test_v1_history.picture())
        store.add_text(CODE)
        self.clock.now += SECRET_AGE_SEC + 60
        store.list()
        self.pass_days(28, store)
        self.assertEqual(self.texts(store), ["image", "giữ lại"])

    def test_closed_meanwhile(self):
        store = self.open()
        code, pinned = store.add_text(CODE), store.add_text(CARD)
        store.set_pinned(pinned, True)
        store.close()
        self.clock.now += SECRET_AGE_SEC - 60
        store = self.open()
        self.assertIsNotNone(self.item(store, code))
        store.close()
        self.clock.now += 120
        store = self.open()
        self.assertEqual([item["id"] for item in store.list()], [pinned])
        self.assertEqual(self.secrets(store), ["card"], "a pinned one stays hidden")
        self.assertIsNone(store.list()[0]["ends_at"])

    def test_a_clock_that_was_changed(self):
        for jump, stays in ((-3600, True), (-400 * DAY, True), (400 * DAY, False), (8 * DAY, False), (DAY, False)):
            for closed in (False, True):
                with self.subTest(jump=jump, closed=closed):
                    self.path += "x"
                    store = self.open()
                    store.add_text("khác")
                    code = store.add_text(CODE)
                    self.clock.now += 120
                    store.list()
                    if closed:
                        store.close()
                    self.clock.now += jump
                    store = self.open() if closed else store
                    self.assertEqual(self.item(store, code) is not None, stays)
                    self.assertIn("khác", self.texts(store))
                    if stays:
                        self.assertLessEqual(self.item(store, code)["ends_at"] - self.clock.now, SECRET_AGE_SEC)
                        self.clock.now += SECRET_AGE_SEC
                        self.assertIsNone(self.item(store, code), "a clock set back does not keep it longer")
                    self.assertIn("khác", self.texts(store))

    def test_among_the_newest_in_a_full_history(self):
        store = self.open()
        for number in range(MAX_ITEMS):
            store.add_text(f"mục {number}")
        code = store.add_text(CODE)
        store.add_text("sau đó")
        items = store.list()
        self.assertEqual((len(items), items[1]["id"]), (MAX_ITEMS, code))
        self.assertEqual(items[-1]["text"], "mục 2")

    def test_unpinning_starts_ten_minutes_and_not_thirty_days(self):
        store = self.open()
        code = store.add_text(CODE)
        store.set_pinned(code, True)
        self.clock.now += 3 * DAY
        self.assertIsNotNone(self.item(store, code))
        store.set_pinned(code, False)
        self.assertLessEqual(self.item(store, code)["ends_at"] - self.clock.now, SECRET_AGE_SEC)
        self.clock.now += SECRET_AGE_SEC
        self.assertIsNone(self.item(store, code))

    def test_marked_by_mistake(self):
        store = self.open()
        code = store.add_text(CODE, marks=(HERE,))
        self.assertTrue(store.not_sensitive(code))
        self.assertEqual((store.list()[0]["text"], store.list()[0]["here"]), (CODE, True))
        self.assertTrue(store.is_ordinary(CODE))
        self.assertFalse(store.is_ordinary(OTHER_CODE))
        self.assertEqual(len(store.list("482913")), 1)
        self.pass_days(20, store)
        self.assertEqual(store.add_text(CODE, "remote"), code)
        store.close()
        store = self.open()
        self.pass_days(20, store)
        self.assertEqual(self.texts(store), [CODE])
        self.pass_days(11, store)
        self.assertEqual(store.list(), [])
        self.assertFalse(store.not_sensitive(code), "it is gone")

    def test_like_other_content(self):
        store = self.open()
        code, card = store.add_text(CODE), store.add_text(CARD)
        store.set_pinned(card, True)
        self.clock.now += 300
        store.use_judge(None)
        self.assertEqual(self.texts(store), [CARD, CODE], "what was hidden is shown now")
        self.assertEqual(len(store.list("482913")), 1)
        store.add_text(OTHER_CODE)
        self.pass_days(20, store)
        self.assertEqual(len(store.list()), 3)
        store.use_judge(sensitive.kind_of)
        self.assertEqual(self.secrets(store), [None] * 3, "the choice is for the next copies")
        self.assertEqual(store.add_text(CODE), code)
        self.assertEqual(self.item(store, code)["secret"], "otp")

    def test_items_from_before_this_version(self):
        store = self.open()
        old = self.write_as_before(store, CODE)
        self.assertEqual(self.item(store, old)["text"], CODE, "nothing of the person's disappears with the update")
        self.assertEqual(store.add_text(CODE), old)
        self.assertEqual(self.item(store, old)["secret"], "otp")

    def test_back_from_the_version_before(self):
        """It knows no mark, leaves it as it is, and gives an item that is copied again 30 days."""
        store = self.open()
        code = store.add_text(CODE)
        columns = [row[1] for row in store._db.execute("PRAGMA table_info(items)")]
        self.assertEqual(columns, ["id", "kind", "source", "digest", "content", "preview", "search", "thumbnail",
                                   "used_at", "keep_from", "pinned"], "the same file as before")
        self.assertEqual(store._db.execute("PRAGMA user_version").fetchone()[0], 1)
        # What that version removes as too old is already what this one removes after 10 minutes.
        keep_from, = store._db.execute("SELECT keep_from FROM items").fetchone()
        self.assertAlmostEqual(keep_from + store_module.MAX_AGE_SEC, self.clock.now + SECRET_AGE_SEC, delta=5)
        store._db.execute("UPDATE items SET keep_from = ?, used_at = ?", (self.clock.now, self.clock.now))
        store.close()
        self.clock.now += 60
        store = self.open()
        self.assertLessEqual(self.item(store, code)["ends_at"] - self.clock.now, SECRET_AGE_SEC)
        self.clock.now += SECRET_AGE_SEC
        self.assertIsNone(self.item(store, code))

    def test_text_on_an_image(self):
        store = self.open()
        image = store.add_image(test_v1_history.picture())
        self.assertTrue(store.keep_found_text(image, f"Số thẻ {CARD}"))
        self.assertIsNone(store.found_text(image))
        self.assertEqual(store.list("4242"), [])
        self.assertNotIn("found", store.list()[0])
        self.assertTrue(store.keep_found_text(image, "Hóa đơn tiền điện"))
        self.assertEqual(len(store.list("hoa don")), 1)
        self.clock.now += DAY
        self.assertEqual(len(store.list()), 1, "the picture itself stays")

    def test_a_long_text_on_an_image(self):
        store = self.open()
        picture = store.add_image(test_v1_history.picture())
        for before in (3970, 5000, 9000):
            self.assertTrue(store.keep_found_text(picture, "chữ " * (before // 4) + CODE + " chữ" * 500))
            self.assertIsNone(store.found_text(picture), before)
        self.assertTrue(store.keep_found_text(picture, "chữ " * 3000))
        self.assertEqual(len(store.found_text(picture)), 12000)

    def test_nothing_on_the_disk_or_in_the_log_says_more(self):
        with self.assertLogs(level="DEBUG") as logs:
            logging.info("so that there is one")
            store = self.open()
            store.add_text(CODE)
            store.delete_later(store.add_text(CARD))
        self.assertNotRegex("".join(logs.output), "482913|4242")
        for word in (b"otp", b"card", b"secret", b"482913", b"ordinary"):
            self.assertNotIn(word, self.disk())

    def test_links(self):
        store = self.open()
        long = "https://example.com/" + "a/" * 400
        for text, link in (("https://example.com/a?b=1", True), ("  https://example.com/\n", True), (long, True),
                           (long + " nhé", False), ("xem https://example.com", False), ("example.com", False)):
            row = store.add_text(text)
            self.assertEqual(self.item(store, row)["link"], link, text[:40])


class TestUndo(StoreCase):
    def test_back_as_it_was(self):
        store = self.open()
        rows = [store.add_text("một"), store.add_text("hai", "remote", (HERE,)), store.add_text("ba")]
        store.set_pinned(rows[0], True)
        before = store.list()
        self.assertTrue(store.delete_later(rows[1]))
        self.assertFalse(store.delete_later(rows[1]))
        self.assertFalse(store.delete_later(12345))
        self.seconds += 3
        store.delete_later(rows[0])
        self.assertEqual(self.texts(store), ["ba"])
        self.assertEqual(store.last_deleted(), {"id": rows[0], "left": UNDO_SEC})
        self.assertEqual(store.undo(), rows[0])
        self.assertEqual(store.last_deleted(), {"id": rows[1], "left": UNDO_SEC - 3})
        self.assertEqual(store.undo(), rows[1])
        self.assertIsNone(store.undo())
        self.assertEqual(store.list(), before)
        self.assertNotIn("leaving", [name for name, in store._db.execute("SELECT name FROM meta")])

    def test_each_has_its_own_eight_seconds(self):
        store = self.open()
        first, second = store.add_text("một"), store.add_text("hai")
        store.delete_later(first)
        self.seconds += 5
        store.delete_later(second)
        self.seconds += 4
        self.assertTrue(store.tidy())
        self.assertIsNone(store.get(first))
        self.assertIsNotNone(store.get(second))
        self.assertAlmostEqual(store.next_end(), UNDO_SEC - 4)
        self.seconds += 4.5
        self.assertIsNone(store.undo(), "too late, even if nobody has tidied up yet")
        self.assertTrue(store.tidy())
        self.assertEqual(store.count(), 0)
        self.assertFalse(store.tidy())

    def test_closing_the_app_makes_it_final(self):
        store = self.open()
        store.delete_later(store.add_text("một"))
        store.add_text("hai")
        store.close()
        self.assertEqual(self.texts(self.open()), ["hai"])

    def test_a_crash_does_not_bring_it_back(self):
        store = self.open()
        gone, used = store.add_text("một"), store.add_text("dùng lại")
        store.delete_later(gone)
        store.delete_later(used)
        store._db.close()  # No chance to tidy up.
        again = sqlite3.connect(self.path)
        again.execute("UPDATE items SET used_at = used_at + 5 WHERE id = ?", (used,))  # By an older version, say.
        again.commit()
        again.close()
        self.stores.remove(store)
        store = self.open()
        self.assertEqual(self.texts(store), ["dùng lại"])
        self.assertEqual(store.count(), 1)

    def test_copied_again_meanwhile(self):
        """That is a new copy: it stays when the deletion becomes final, and is not pinned as the old one was."""
        store = self.open()
        row = store.add_text("một")
        store.set_pinned(row, True)
        store.delete_later(row)
        again = store.add_text("một")
        self.assertNotEqual(again, row)
        self.assertIsNone(store.undo())
        self.seconds += UNDO_SEC + 1
        store.tidy()
        self.assertEqual([(item["id"], item["pinned"]) for item in store.list()], [(again, False)])

    def test_clearing_takes_them_along(self):
        store = self.open()
        store.delete_later(store.add_text("một"))
        store.clear()
        self.assertIsNone(store.undo())
        self.assertEqual(store.count(), 0)

    def test_a_disk_that_is_full(self):
        store = self.open()
        row = store.add_text("một")
        store.delete_later(row)
        self.seconds += UNDO_SEC
        with mock.patch.object(store, "_delete_row", side_effect=sqlite3.OperationalError("database or disk is full")):
            with self.assertRaises(sqlite3.Error):
                store.tidy()
        self.assertEqual(store.list(), [], "it stays out of the list")
        self.seconds += 31
        self.assertTrue(store.tidy())
        self.assertIsNone(store.get(row))


class TestUndoAndPins(StoreCase):
    def begin(self):
        store = self.open()
        store.begin_pins("lan")
        return store

    def pinned(self, store):
        return {(entry["n"], entry["p"]) for entry in store.pins().values()}

    def test_others_hear_of_it_only_when_it_is_final(self):
        store = self.begin()
        row = store.add_text("một")
        store.set_pinned(row, True)
        before = store.pins()
        store.delete_later(row)
        self.assertEqual(store.pins(), before)
        self.assertEqual(rules.as_state(store.pins())[0][1:3], [1, 3], "others can still have its content")
        store.undo()
        self.assertEqual(store.pins(), before)
        store.delete_later(row)
        self.seconds += UNDO_SEC
        store.tidy()
        self.assertEqual(self.pinned(store), {(2, 0)})

    def test_final_while_the_app_closes_or_after_a_crash(self):
        for crash in (False, True):
            with self.subTest(crash=crash):
                self.path += "x"
                store = self.begin()
                row = store.add_text("một")
                store.set_pinned(row, True)
                store.delete_later(row)
                if crash:
                    store._db.close()
                    self.stores.remove(store)
                else:
                    store.close()
                self.assertEqual(self.pinned(self.begin()), {(2, 0)}, "the others are told with the next connection")

    def test_an_item_on_its_way_out_is_not_shared_anew(self):
        store = self.open()
        row = store.add_text("một")
        store.set_pinned(row, True)  # Before anybody signed in.
        store.delete_later(row)
        store.begin_pins("lan")
        self.assertEqual(store.pins(), {})
        store.undo()
        self.assertEqual(self.pinned(store), {(1, 1)})

    def test_what_others_do_meanwhile(self):
        store = self.begin()
        row = store.add_text("một")
        name = rules.name_of("text", "một".encode())
        store.delete_later(row)
        # Pinned elsewhere at this moment, so it is wanted here, and its deletion does not take it away.
        store.take_pins([[name, 1, 3, 5]])
        self.assertTrue(store.pin_arrived(name, "một".encode(), 0))
        self.seconds += UNDO_SEC
        store.tidy()
        self.assertEqual([item["pinned"] for item in store.list()], [True])

    def test_a_code_that_others_pin_and_unpin(self):
        store = self.begin()
        name = rules.name_of("text", CODE.encode())
        store.take_pins([[name, 1, 3, len(CODE.encode())]])
        store.pin_arrived(name, CODE.encode(), 0)
        self.assertEqual(self.secrets(store), ["otp"])
        self.clock.now += DAY
        self.assertEqual(self.secrets(store), ["otp"])
        store.take_pins([[name, 2, 0, len(CODE.encode())]])
        self.assertLessEqual(store.list()[0]["ends_at"] - self.clock.now, SECRET_AGE_SEC)


class TestService(test_v1_history.ServiceCase):
    def test_a_pin_of_what_is_not_to_be_sent_stays_here(self):
        service = self.service()
        service.record("text", CODE)
        service.flush()
        store, row = service.store(), service.list()[0]["id"]
        store.begin_pins("lan")
        service.set_sensitive_choice(sensitive.SKIP)
        self.assertIsNone(service.set_pinned(row, True), "nothing to explain: the person has chosen it")
        self.assertEqual(store.pins(), {})
        service.set_sensitive_choice(sensitive.HIDE)
        self.assertEqual(len(store.pins()), 1, "now it goes, as before")

    def test_it_removes_what_is_due_by_itself(self):
        now = [1_800_000_000.0]
        self.clock = lambda: now[0]
        service, changes = self.service(), []
        service.record("text", CODE)
        service.record("text", "khác")
        service.flush()
        service.add_listener(lambda: changes.append(1))
        row = next(item["id"] for item in service.list() if not item.get("secret"))
        service.store().delete_later(row, seconds=0.2)
        service._wake()
        self.until(lambda: service.store().count() == 1)
        self.assertTrue(changes)
        now[0] += SECRET_AGE_SEC - 0.3  # The worker looks again as soon as anything happens.
        service.set_pinned(service.list()[0]["id"], False)
        now[0] += SECRET_AGE_SEC + 1
        service._wake()
        self.until(lambda: service.store().count() == 0)

    def until(self, condition):
        deadline = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.01)

    def test_the_end_comes_without_a_nudge(self):
        began = time.monotonic()
        self.clock = lambda: 1_800_000_000.0 + (time.monotonic() - began) * 600  # A minute is a tenth of a second.
        service = self.service()
        service.record("text", CODE)
        service.flush()
        self.assertEqual(service.store().count(), 1)
        with mock.patch("history.service._LONGEST_WAIT_SEC", 0.1):
            service._wake()
            self.until(lambda: service.store().count() == 0)
        self.assertGreater(time.monotonic() - began, 0.9)

    def test_neither_sent_nor_kept(self):
        service = self.service(sensitive_content=sensitive.SKIP)
        self.assertFalse(service.record("text", CODE))
        self.assertFalse(service.record("text", CARD, "remote"))
        self.assertTrue(service.record("text", "bình thường"))
        service.flush()
        self.assertEqual(self.texts(service), ["bình thường"])

    def test_a_choice_that_cannot_be_saved(self):
        service = self.service()
        service.record("text", CODE)
        service.flush()
        self.config.saves = False
        self.assertFalse(service.set_sensitive_choice(sensitive.NORMAL))
        self.assertEqual(service.list()[0]["secret"], "otp")

    def test_closing_while_something_can_be_undone(self):
        service = self.service()
        service.record("text", "một")
        service.flush()
        service.delete_later(service.list()[0]["id"])
        service.close()
        service.finish_deleting()  # The window may say so later than the app.
        self.assertIsNone(service.undo())
        self.assertEqual(self.open().count(), 0)


class TestOnTheNetwork(test_v1_pause.AppCase):
    def start(self, **settings):
        app = super().start(**settings)
        for clipboard in app._clipboards():
            clipboard.notification_manager.notify = lambda title, message, **_: self.notices.append((title, message))
        return app

    def shown(self):
        return [item.get("secret") or item["text"] for item in self.app.history_service.list()]

    def told(self):
        """Notices come from threads of their own."""
        time.sleep(0.1)
        return [title for title, _ in self.notices if title == i18n.t("notify_withheld")]

    def test_sent_as_always_and_hidden_here(self):
        self.connect()
        self.goes_out(CODE)
        self.settle()
        self.assertEqual(self.shown(), ["otp"])
        self.assertEqual(self.told(), [])

    def test_not_sent_said_once_and_sent_by_hand(self):
        self.app.config.data["sensitive_content"] = sensitive.SKIP
        self.connect()
        self.monitor.copy(CODE, times=2)
        self.settle()
        self.assertFalse(self.left("482913"))
        self.assertEqual((self.shown(), self.told()), ([], [i18n.t("notify_withheld")]))
        self.assertNotIn("482913", repr(self.notices))
        self.assertEqual(self.app.withheld.kind, "otp")
        self.app.send_withheld()
        self.wait(lambda: self.left("482913"), "sent by hand")
        self.wait(lambda: self.app.withheld.kind is None, "the entry goes")
        self.settle()
        self.assertEqual(self.shown(), [])

    def test_another_copy_takes_its_place(self):
        self.app.config.data["sensitive_content"] = sensitive.SKIP
        self.connect()
        self.monitor.copy(CODE)
        self.goes_out("bình thường")
        self.assertIsNone(self.app.withheld.kind)
        self.monitor.copy(CODE)
        self.monitor.content = ("text", "đã đổi")  # Nobody has noticed yet.
        self.app.send_withheld()
        self.wait(lambda: any(title == i18n.t("withheld_gone_title") for title, _ in self.notices), "said")
        self.assertFalse(self.left("482913"))
        self.assertFalse(self.left("đã đổi"))

    def test_what_arrives_always_reaches_the_clipboard(self):
        for choice, shown in ((sensitive.HIDE, ["otp"]), (sensitive.SKIP, ["otp"]), (sensitive.NORMAL, [OTHER_CODE, CODE])):
            self.app.history_service.set_sensitive_choice(choice)
            clipboard = self.connect().clipboard_manager
            text = CODE if choice == sensitive.HIDE else OTHER_CODE
            clipboard.content_to_clipboard(text, "text")
            self.assertEqual(self.monitor.content, ("text", text))
            self.settle()
            self.assertEqual(self.shown(), shown, choice)
        self.assertEqual(self.told(), [])

    def test_what_arrives_in_a_pause_is_counted_when_it_is_not_kept(self):
        self.app.config.data["sensitive_content"] = sensitive.SKIP
        clipboard = self.connect().clipboard_manager
        self.app.pause.begin()
        clipboard.content_to_clipboard(CODE, "text")
        snapshot = self.app.pause.snapshot()
        self.assertEqual((snapshot["arrived"], snapshot["lost"]), (1, 1))

    def test_called_not_sensitive_it_goes_out(self):
        self.connect()
        self.goes_out(CODE)
        self.settle()
        service = self.app.history_service
        service.not_sensitive(service.list()[0]["id"])
        service.set_sensitive_choice(sensitive.SKIP)
        self.goes_out("khác")
        self.network.clear()
        self.goes_out(CODE)
        self.settle()
        self.assertEqual(self.shown()[0], CODE)
        self.assertEqual(self.told(), [])

    def test_from_the_history_while_paused(self):
        self.connect()
        self.goes_out(CARD)
        self.settle()
        self.app.history_service.set_sensitive_choice(sensitive.SKIP)
        self.app.pause.begin()
        self.network.clear()
        self.app._copy("text", CARD)
        self.settle()
        self.assertFalse(self.left("4242"))
        self.assertEqual(len(self.told()), 1)
        self.assertEqual(self.app.withheld.kind, "card")

    def test_what_is_kept_here_for_another_reason(self):
        self.connect()
        self.app.hold.arm()
        self.monitor.copy(CODE)
        self.settle()
        item = self.app.history_service.list()[0]
        self.assertEqual((item["secret"], item["here"]), ("otp", True))
        self.assertFalse(self.left("482913"))

    def test_the_notice_about_what_arrived_shows_no_content(self):
        config = v1_support.MemoryConfig(clipboard_notifications=True)
        manager, said = NotificationManager(config), []
        manager.notify = lambda title, message, **_: said.append(message)
        manager.notify_clipboard_received(CODE)
        config.data["sensitive_content"] = sensitive.NORMAL
        manager.notify_clipboard_received(CODE)
        time.sleep(0.2)
        self.assertEqual(sorted(said), sorted([i18n.t("sensitive_name.otp"), CODE]))


class TestPinsOfTwoDevices(test_v1_pins.PinsCase):
    def test_deleting_and_undoing(self):
        pc, phone = self.two()
        row = pc.add("một")
        test_v1_pins.wait(lambda: phone.pinned == {"một"}, "pinned there too")
        pc.history.delete_later(row)
        self.settle()
        self.assertEqual((pc.all, phone.pinned), (set(), {"một"}))
        pc.history.undo()
        self.settle()
        self.assertEqual((pc.pinned, phone.pinned), ({"một"}, {"một"}))
        pc.history.delete_later(row)
        pc.history.finish_deleting()
        test_v1_pins.wait(lambda: phone.pinned == set(), "unpinned there too")
        self.assertEqual(phone.all, {"một"})


class TestTray(test_v1_tray.TestTrayMenu):
    def test_the_last_copy_can_be_sent_all_the_same(self):
        withheld = self.panel.withheld = Withheld()
        self.panel.on_send_withheld = mock.Mock()
        self.assertNotIn("Vẫn gửi nội dung vừa chép", self.texts())
        withheld.note("otp", CODE)
        self.assertEqual(self.texts()[1], "Vẫn gửi nội dung vừa chép")
        self.rows()[1](self.panel.icon)
        self.panel.on_send_withheld.assert_called_once_with()
        withheld.clear()
        self.assertNotIn("Vẫn gửi nội dung vừa chép", self.texts())

    def test_choosing_what_happens(self):
        self.with_pause()
        self.history.service.set_sensitive_choice = lambda choice: self.config.save_preferences({"sensitive_content": choice})

        def choices():
            menu = next(row for row in self.rows() if row.text == "Nội dung tôi chép").submenu
            return list(next(row for row in menu if row.text == "Nội dung có thể nhạy cảm").submenu)

        self.assertEqual([(row.text, row.checked) for row in choices()], [
            ("Gửi, và xóa khỏi lịch sử sau 10 phút", True), ("Không gửi, không lưu", False), ("Như nội dung khác", False)])
        choices()[1](self.panel.icon)
        deadline = time.monotonic() + 5
        while not choices()[1].checked:
            self.assertLess(time.monotonic(), deadline)


# The tests of the class that this one builds on run in their own file.
for _name in dir(TestTray):
    if _name.startswith("test_") and _name not in vars(TestTray):
        setattr(TestTray, _name, None)


if __name__ == "__main__":
    unittest.main()
