"""F1 and F2: rules, encryption and recording of the clipboard history."""
import hashlib
import importlib
import io
import os
import sqlite3
import stat
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

import v1_support
from v1_support import FakeCredentialStore, MemoryConfig

HAS_REAL_CRYPTO = v1_support.ensure_crypto()

from PIL import Image  # noqa: E402

import i18n  # noqa: E402
from history import key as history_key  # noqa: E402
from history import store as store_module  # noqa: E402
from history.panel import HistoryPanel  # noqa: E402
from history.present import fit_lines, item_details, relative_time  # noqa: E402
from history.service import HistoryService  # noqa: E402
from history.store import HistoryStore, WrongKey, normalize_search  # noqa: E402
from utils.global_hotkey import MODIFIERS, GlobalHotkey, parse_hotkey  # noqa: E402

KEY = bytes(range(32))
DAY = 24 * 60 * 60


def picture(color=(200, 30, 30), size=(64, 48), mode="RGB"):
    return Image.new(mode, size, color)


def lying_photo():
    """60 by 20 as it is seen, but saved as a phone held upright does: on its side, with a note about that."""
    image = Image.new("RGB", (60, 20), "blue")
    image.paste("white", (0, 0, 15, 20))
    note = Image.Exif()
    note[0x0112] = 6
    with io.BytesIO() as output:
        image.transpose(Image.Transpose.ROTATE_90).save(output, format="JPEG", exif=note)
        return output.getvalue()


def encoded(image, format_="PNG"):
    with io.BytesIO() as output:
        image.save(output, format=format_)
        return output.getvalue()


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        self.now += 1
        return self.now


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.path = os.path.join(folder.name, "history")
        self.stores = []
        self.addCleanup(lambda: [store.close() for store in self.stores])

    def open(self, key=KEY, path=True):
        store = HistoryStore(self.path if path is True else path, key, self.clock)
        self.stores.append(store)
        return store

    def pass_days(self, days, store):
        """The computer is used every day; a longer jump would look like a wrong clock."""
        for _ in range(days):
            self.clock.now += DAY
            store.list()

    def texts(self, store, query=""):
        return [item.get("text", "image") for item in store.list(query)]

    def disk(self):
        """Every byte SQLite has on disk: the file and any journal next to it."""
        parts = []
        for name in sorted(os.listdir(self.folder)):
            with open(os.path.join(self.folder, name), "rb") as source:
                parts.append(source.read())
        return b"".join(parts)


class TestRules(StoreCase):
    def test_newest_first_and_a_repeated_copy_moves_up_without_a_duplicate(self):
        store = self.open()
        first = store.add_text("một")
        store.add_text("hai", "remote")
        store.add_text("ba")
        self.assertEqual(self.texts(store), ["ba", "hai", "một"])
        self.assertEqual(store.add_text("một"), first)
        self.assertEqual(self.texts(store), ["một", "ba", "hai"])
        # The OS may report our own write of a received item as a local copy.
        store.add_text("hai", "local")
        self.assertEqual([item["source"] for item in store.list()], ["remote", "local", "local"])

    def test_items_survive_a_restart(self):
        store = self.open()
        text_id = store.add_text("còn đây\r\n  thụt dòng")
        image_id = store.add_image(picture())
        store.close()
        store = self.open()
        self.assertEqual(store.get(text_id), ("text", "còn đây\r\n  thụt dòng"))
        kind, png = store.get(image_id)
        self.assertEqual(kind, "image")
        self.assertEqual(Image.open(io.BytesIO(png)).getpixel((1, 1)), (200, 30, 30))

    def test_pinned_items_stay_on_top_and_are_never_removed_automatically(self):
        store = self.open()
        kept = store.add_text("ghim lại")
        store.set_pinned(kept, True)
        old = store.add_text("cũ")
        self.clock.now += 31 * DAY
        for number in range(store_module.MAX_ITEMS + 5):
            store.add_text(f"mục {number}")
        items = store.list()
        self.assertEqual(items[0]["id"], kept)
        self.assertEqual(len(items), store_module.MAX_ITEMS + 1)
        self.assertNotIn(old, [item["id"] for item in items])
        self.assertEqual(items[1]["text"], f"mục {store_module.MAX_ITEMS + 4}")
        self.assertEqual(items[-1]["text"], "mục 5")

    def test_unpinning_an_old_item_does_not_remove_it_at_once(self):
        store = self.open()
        kept = store.add_text("ghim lại")
        store.set_pinned(kept, True)
        self.clock.now += 40 * DAY
        store.set_pinned(kept, False)
        self.assertEqual(self.texts(store), ["ghim lại"])
        self.pass_days(31, store)
        self.assertEqual(self.texts(store), [])

    def test_items_expire_after_thirty_days(self):
        store = self.open()
        store.add_text("cũ")
        self.pass_days(29, store)
        store.add_text("mới")
        self.assertEqual(self.texts(store), ["mới", "cũ"])
        self.clock.now += 2 * DAY
        store.close()
        self.assertEqual(self.texts(self.open()), ["mới"])

    def test_size_limits(self):
        store = self.open()
        with mock.patch.object(store_module, "MAX_TEXT_BYTES", 10):
            self.assertIsNone(store.add_text("đđđđđđ"))  # 12 bytes in UTF-8
            self.assertIsNotNone(store.add_text("đđđđđ"))
        noise = Image.frombytes("RGB", (64, 64), os.urandom(64 * 64 * 3))
        with mock.patch.object(store_module, "MAX_IMAGE_BYTES", 1000):
            self.assertIsNone(store.add_image(noise))
        with mock.patch.object(store_module, "MAX_IMAGE_PIXELS", 64 * 64 - 1):
            self.assertIsNone(store.add_image(noise))
        self.assertEqual(store.count(), 1)

    def test_oldest_unpinned_images_make_room_for_new_ones(self):
        store = self.open()
        text = store.add_text("chữ không bị ảnh hưởng")
        ids = [store.add_image(Image.frombytes("RGB", (64, 64), os.urandom(64 * 64 * 3))) for _ in range(3)]
        store.set_pinned(ids[0], True)
        size = store._db.execute("SELECT max(length(content) + length(thumbnail)) FROM items").fetchone()[0]
        with mock.patch.object(store_module, "MAX_TOTAL_IMAGE_BYTES", size + 100):
            left = {item["id"] for item in store.list()}
        self.assertEqual(left, {text, ids[0], ids[2]})

    def test_search_ignores_case_and_vietnamese_marks(self):
        store = self.open()
        store.add_text("Hợp đồng thuê nhà Đống Đa")
        store.add_text("Danh sách ĐIỆN THOẠI")
        store.add_image(picture())
        self.assertEqual(self.texts(store, "hop dong"), ["Hợp đồng thuê nhà Đống Đa"])
        self.assertEqual(self.texts(store, "ĐỐNG đa"), ["Hợp đồng thuê nhà Đống Đa"])
        self.assertEqual(self.texts(store, "dien THOAI"), ["Danh sách ĐIỆN THOẠI"])
        self.assertEqual(self.texts(store, "nha hop"), ["Hợp đồng thuê nhà Đống Đa"])
        self.assertEqual(self.texts(store, "xe"), [])
        self.assertEqual(len(store.list("   ")), 3)
        # Composed and decomposed typing give the same text.
        self.assertEqual(normalize_search("ti\u1ebfng Vi\u1ec7t"), normalize_search("tie\u0302\u0301ng vie\u0323\u0302t"))

    def test_the_same_picture_in_another_format_is_one_item(self):
        store = self.open()
        first = store.add_image(encoded(picture()))
        self.assertEqual(store.add_image(encoded(picture(), "BMP")), first)
        self.assertEqual(store.add_image(picture()), first)
        self.assertNotEqual(store.add_image(picture((0, 0, 1))), first)
        item = store.list()[-1]
        self.assertEqual((item["width"], item["height"], item["has_thumbnail"]), (64, 48, True))

    def test_thumbnails_are_small(self):
        store = self.open()
        row = store.add_image(picture(size=(1600, 1200)))
        thumbnail = Image.open(io.BytesIO(store.thumbnail(row)))
        self.assertLessEqual(thumbnail.width, store_module.THUMBNAIL_SIZE[0])
        self.assertLessEqual(thumbnail.height, store_module.THUMBNAIL_SIZE[1])

    def test_blank_text_is_not_kept(self):
        store = self.open()
        self.assertIsNone(store.add_text(" \r\n\t"))
        self.assertEqual(store.count(), 0)

    def test_many_threads_can_use_one_store(self):
        store, errors = self.open(), []

        def work(name):
            try:
                for number in range(15):
                    row = store.add_text(f"{name}-{number}")
                    store.list("1")
                    store.set_pinned(row, number % 2 == 0)
            except Exception as error:
                errors.append(error)

        threads = [threading.Thread(target=work, args=(name,)) for name in "abcd"]
        [thread.start() for thread in threads]
        [thread.join() for thread in threads]
        self.assertEqual(errors, [])
        self.assertEqual(store.count(), 60)


class TestWrongClock(StoreCase):
    """The date of a computer can be wrong for a while: an empty battery, a wrong setting."""

    def test_a_clock_far_ahead_removes_nothing_and_leaves_no_trace(self):
        store = self.open()
        store.add_text("cũ")
        self.pass_days(20, store)
        store.add_text("mới")
        store.close()
        self.clock.now += 40 * DAY
        store = self.open()
        self.assertEqual(self.texts(store), ["mới", "cũ"])
        store.add_text("chép khi sai ngày")
        self.clock.now -= 40 * DAY
        store.add_text("chép khi đúng lại")
        self.assertEqual(self.texts(store), ["chép khi đúng lại", "chép khi sai ngày", "mới", "cũ"])
        self.assertLessEqual(max(item["used_at"] for item in store.list()), self.clock.now)
        # Ages go on from where they were.
        self.pass_days(12, store)
        self.assertEqual(self.texts(store), ["chép khi đúng lại", "chép khi sai ngày", "mới"])

    def test_a_clock_far_behind_and_then_right_removes_nothing(self):
        store = self.open()
        store.add_text("trước")
        self.clock.now -= 4000 * DAY
        store.add_text("chép ở năm cũ")
        self.assertEqual(self.texts(store), ["chép ở năm cũ", "trước"])
        store.close()
        self.clock.now += 4000 * DAY
        store = self.open()
        store.add_text("sau")
        self.assertEqual(self.texts(store), ["sau", "chép ở năm cũ", "trước"])

    def test_new_copies_are_kept_in_a_full_history_with_dates_in_the_future(self):
        """As left behind by a version that did not look at the clock."""
        with mock.patch.object(store_module, "MAX_ITEMS", 5):
            store = self.open()
            for number in range(5):
                store.add_text(f"mục {number}")
            store._db.execute("UPDATE items SET used_at = used_at + ?, keep_from = keep_from + ?", (40 * DAY,) * 2)
            store._db.execute("DELETE FROM meta WHERE name = 'last_used'")
            store.close()
            store = self.open()
            store.add_text("mới")
            self.assertEqual(self.texts(store), ["mới", "mục 4", "mục 3", "mục 2", "mục 1"])

    def test_a_long_absence_does_not_stop_items_from_ageing(self):
        store = self.open()
        store.add_text("trước kỳ nghỉ")
        self.clock.now += 60 * DAY
        self.assertEqual(self.texts(store), ["trước kỳ nghỉ"])
        self.pass_days(30, store)
        self.assertEqual(self.texts(store), [])


class TestEncryption(StoreCase):
    SECRET = "Mật khẩu wifi nhà: CLIPCASCADE_SECRET_12345"

    def test_opening_the_file_does_not_shorten_it(self):
        path = os.path.join(self.folder, "ends-like-a-text-file")
        with open(path, "wb") as target:
            target.write(b"sealed\x1a")  # The mark for the end of a text file. One file in 256 ends with it.
        HistoryStore._create_private_file(path)
        with open(path, "rb") as source:
            self.assertEqual(source.read(), b"sealed\x1a")

    def test_ci_uses_the_real_cipher(self):
        self.assertEqual(HAS_REAL_CRYPTO or not v1_support.REAL_DEPS, True)

    def test_nothing_that_was_copied_can_be_read_from_disk(self):
        store = self.open()
        text_id = store.add_text(self.SECRET)
        png = encoded(picture())
        store.add_image(png)
        thumbnail = store.thumbnail(store.list()[0]["id"])
        for state in ("open", "deleted", "closed"):
            disk = self.disk()
            self.assertGreater(len(disk), 1000)
            for plain in (
                self.SECRET.encode("utf-8"), self.SECRET.encode("utf-16-le"), b"CLIPCASCADE_SECRET_12345",
                normalize_search(self.SECRET).encode(), b"clipcascade_secret", b"mat khau wifi",
                png, thumbnail, b"IHDR", b"IDAT", KEY,
                hashlib.sha256(self.SECRET.encode("utf-8")).digest(),
            ):
                self.assertNotIn(plain, disk, msg=state)
            store.delete(text_id) if state == "open" else store.close()

    def test_deleted_rows_do_not_linger_even_encrypted(self):
        store = self.open()
        row = store.add_text(self.SECRET * 20)
        other = store.add_text("còn lại")
        sealed = store._db.execute("SELECT content FROM items WHERE id = ?", (row,)).fetchone()[0]
        self.assertIn(sealed[:64], self.disk())
        store.delete(row)
        self.assertNotIn(sealed[:64], self.disk())
        self.assertEqual(store.get(other), ("text", "còn lại"))
        store.set_pinned(other, True)
        store.clear()
        self.assertEqual(store.count(), 0)

    def test_sealed_values_only_open_in_their_own_place(self):
        store = self.open()
        first, second = store.add_text("thứ nhất"), store.add_text("thứ hai")
        swapped = store._db.execute("SELECT content FROM items WHERE id = ?", (first,)).fetchone()[0]
        store._db.execute("UPDATE items SET content = ? WHERE id = ?", (swapped, second))
        with self.assertLogs(level="WARNING"):
            self.assertIsNone(store.get(second))
        store._db.execute("UPDATE items SET preview = search WHERE id = ?", (first,))
        with self.assertLogs(level="WARNING"):
            self.assertEqual(self.texts(store), ["thứ hai"])

    def test_wrong_key_is_noticed(self):
        self.open().close()
        with self.assertRaises(WrongKey):
            self.open(key=bytes(32))

    @unittest.skipUnless(os.name == "posix", "POSIX file modes")
    def test_file_is_private(self):
        old = os.umask(0)
        try:
            self.open().add_text("x")
        finally:
            os.umask(old)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_no_content_in_the_log(self):
        with self.assertLogs(level="DEBUG") as logs, \
                mock.patch.object(store_module, "MAX_TEXT_BYTES", 5):
            self.open().add_text(self.SECRET)
        self.assertNotIn("SECRET", "".join(logs.output))


class KeyCase(StoreCase):
    def setUp(self):
        super().setUp()
        self.credentials = FakeCredentialStore()
        self.available = True

        def backend():
            if not self.available:
                raise RuntimeError("Platform credential store is unavailable")
            return self.credentials

        patcher = mock.patch.object(history_key.secret_storage, "backend", backend)
        patcher.start()
        self.addCleanup(patcher.stop)

    def open(self):
        store, persistent = history_key.open_history(self.path, clock=self.clock)
        self.stores.append(store)
        return store, persistent

    def names(self):
        return sorted(os.listdir(self.folder))


class TestKey(KeyCase):
    def test_key_is_created_once_and_kept_outside_the_file(self):
        store, persistent = self.open()
        self.assertTrue(persistent)
        store.add_text("giữ lại")
        store.close()
        entries = dict(self.credentials.entries)
        self.assertEqual(len(entries), 1)
        self.assertNotIn(next(iter(entries.values())).encode(), self.disk())
        store, persistent = self.open()
        self.assertEqual((persistent, self.texts(store)), (True, ["giữ lại"]))
        self.assertEqual(self.credentials.entries, entries)

    def test_without_a_credential_store_nothing_reaches_the_disk(self):
        self.available = False
        with self.assertLogs(level="WARNING"):
            store, persistent = self.open()
        self.assertFalse(persistent)
        store.add_text("chỉ trong bộ nhớ")
        self.assertEqual(self.texts(store), ["chỉ trong bộ nhớ"])
        self.assertEqual(self.names(), [])

    def test_a_locked_credential_store_leaves_the_saved_file_alone(self):
        store, _ = self.open()
        store.add_text("đã lưu")
        store.close()
        before = self.disk()
        self.credentials.error = RuntimeError("locked")
        with self.assertLogs(level="WARNING"):
            store, persistent = self.open()
        store.add_text("tạm")
        store.close()
        self.assertFalse(persistent)
        self.assertEqual((self.names(), self.disk()), (["history"], before))
        self.credentials.error = None
        store, persistent = self.open()
        self.assertEqual((persistent, self.texts(store)), (True, ["đã lưu"]))

    def test_a_missing_key_sets_the_old_file_aside(self):
        store, _ = self.open()
        store.add_text("không đọc lại được")
        store.close()
        before = self.disk()
        self.credentials.entries.clear()
        with self.assertLogs(level="WARNING"):
            store, persistent = self.open()
        self.assertEqual((persistent, self.texts(store)), (True, []))
        aside = [name for name in self.names() if name.startswith("history.unreadable-")]
        self.assertEqual(len(aside), 1)
        with open(os.path.join(self.folder, aside[0]), "rb") as source:
            self.assertEqual(source.read(), before)

    def test_a_key_that_cannot_be_saved_does_not_move_the_old_file(self):
        store, _ = self.open()
        store.close()
        self.credentials.entries.clear()
        with mock.patch.object(self.credentials, "set_password", side_effect=RuntimeError("denied")), \
                self.assertLogs(level="WARNING"):
            _, persistent = self.open()
        self.assertFalse(persistent)
        self.assertEqual(self.names(), ["history"])

    def test_a_damaged_file_is_set_aside(self):
        with open(self.path, "wb") as target:
            target.write(b"not a database " * 100)
        with self.assertLogs(level="WARNING"):
            store, persistent = self.open()
        self.assertTrue(persistent)
        self.assertEqual(len(self.names()), 2)

    def test_a_file_from_a_newer_version_is_left_alone(self):
        self.open()[0].close()
        db = sqlite3.connect(self.path)
        db.execute("PRAGMA user_version = 99")
        db.close()
        before = self.disk()
        with self.assertLogs(level="WARNING"):
            _, persistent = self.open()
        self.assertFalse(persistent)
        self.assertEqual((self.names(), self.disk()), (["history"], before))


class TestClearing(KeyCase):
    """"Clear all" means everything on the disk, also what cannot be opened right now."""

    def start(self, **options):
        service = HistoryService(MemoryConfig(), self.path, **options)
        self.addCleanup(service.close)
        return service

    def test_while_the_credential_store_is_locked(self):
        store, _ = self.open()
        store.add_text("bí mật cũ")
        store.close()
        open(self.path + "-journal", "wb").close()
        self.credentials.error = RuntimeError("locked")
        service = self.start()
        with self.assertLogs(level="WARNING"):
            self.assertEqual(service.list(), [])
        self.assertTrue(service.has_saved_files, "the window must offer Clear all although the list is empty")
        self.assertTrue(service.clear())
        self.assertEqual(self.names(), [])
        service.close()
        self.credentials.error = None
        self.assertEqual(self.texts(self.open()[0]), [])

    def test_files_that_were_set_aside(self):
        for ending in (".unreadable-20260101-120000", ".unreadable-20260101-120000-journal", ".unreadable-x-1"):
            open(self.path + ending, "wb").close()
        other = os.path.join(self.folder, "history-of-another-program")
        open(other, "wb").close()
        service = self.start()
        service.store().add_text("đang mở")
        self.assertTrue(service.has_saved_files)
        self.assertTrue(service.clear())
        self.assertEqual(self.names(), ["history", os.path.basename(other)])
        self.assertFalse(service.has_saved_files)
        self.assertEqual(self.texts(service), [])
        service.store().add_text("vẫn lưu được")
        self.assertEqual(self.texts(service), ["vẫn lưu được"])

    def test_a_file_that_cannot_be_deleted_is_reported(self):
        open(self.path + ".unreadable-1", "wb").close()
        service = self.start()
        service.store()
        with mock.patch.object(history_key.os, "remove", side_effect=PermissionError()), self.assertLogs(level="ERROR"):
            self.assertFalse(service.clear())


class TestFolderOfEarlierVersions(KeyCase):
    """The file used to be in the program folder, which several accounts of a computer can share."""

    def setUp(self):
        super().setUp()
        self.shared = tempfile.TemporaryDirectory()
        self.addCleanup(self.shared.cleanup)
        self.old_path = os.path.join(self.shared.name, "history")

    def save_in_old_folder(self, *texts, credentials=None):
        with mock.patch.object(self, "credentials", credentials or self.credentials):
            store, persistent = history_key.open_history(self.old_path, clock=self.clock)
        self.assertTrue(persistent)
        for text in texts:
            store.add_text(text)
        store.close()

    def open_new(self):
        store, persistent = history_key.open_history(self.path, clock=self.clock, old_path=self.old_path)
        self.stores.append(store)
        return store, persistent

    def test_the_file_moves_over_once(self):
        self.save_in_old_folder("từ bản trước")
        store, persistent = self.open_new()
        self.assertEqual((persistent, self.texts(store)), (True, ["từ bản trước"]))
        self.assertEqual((self.names(), os.listdir(self.shared.name)), (["history"], []))
        store.close()
        self.assertEqual(self.texts(self.open_new()[0]), ["từ bản trước"])
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_the_file_of_another_account_stays_where_it_is(self):
        someone = FakeCredentialStore()
        self.save_in_old_folder("của người khác", credentials=someone)
        with open(self.old_path, "rb") as source:
            before = source.read()
        for _ in range(2):  # Without a key of our own, then with one.
            store, persistent = self.open_new()
            self.assertEqual((persistent, self.texts(store)), (True, []))
            store.close()
            os.remove(self.path)
        with open(self.old_path, "rb") as source:
            self.assertEqual(source.read(), before)
        with mock.patch.object(history_key, "is_own_file", return_value=False):
            self.assertEqual(history_key.saved_files(self.path, self.old_path), [])
        self.assertEqual(os.listdir(self.shared.name), ["history"])

    def test_a_file_set_aside_for_another_account_comes_back(self):
        """Earlier versions did that each time the other account opened the app."""
        self.save_in_old_folder("của tôi")
        with self.assertLogs(level="WARNING"):
            self.save_in_old_folder("của người khác", credentials=FakeCredentialStore())
        store, _ = self.open_new()
        self.assertEqual(self.texts(store), ["của tôi"])
        self.assertEqual(os.listdir(self.shared.name), ["history"])

    def test_clearing_reaches_the_old_folder(self):
        self.save_in_old_folder("cũ")
        open(self.old_path + ".unreadable-1", "wb").close()
        self.credentials.error = RuntimeError("locked")
        service = HistoryService(MemoryConfig(), self.path, old_path=self.old_path)
        self.addCleanup(service.close)
        with self.assertLogs(level="WARNING"):
            self.assertTrue(service.clear())
        self.assertEqual(os.listdir(self.shared.name), [])

    def test_a_copy_that_fails_keeps_the_old_file(self):
        self.save_in_old_folder("cũ")
        with mock.patch.object(history_key.shutil, "copyfile", side_effect=OSError("disk full")), \
                self.assertLogs(level="WARNING"):
            self.assertFalse(self.open_new()[1])
        self.assertEqual(self.texts(self.open_new()[0]), ["cũ"])

    def test_two_accounts_have_two_folders(self):
        from core import constants

        variable = {constants.WINDOWS: "LOCALAPPDATA"}.get(constants.PLATFORM, "XDG_DATA_HOME")
        folders = set()
        for account in ("lan", "minh"):
            with mock.patch.dict(os.environ, {variable: os.path.join(self.folder, account)}):
                folders.add(constants.get_user_data_directory())
        if constants.PLATFORM == constants.MACOS:
            self.assertEqual(folders, {constants.get_program_files_directory()})
        else:
            self.assertEqual(folders, {os.path.join(self.folder, name, "ClipCascade") for name in ("lan", "minh")})
            self.assertTrue(all(map(os.path.isdir, folders)))

    def test_ownership(self):
        from utils.private_file import is_own_file

        self.save_in_old_folder("của tôi")
        self.assertTrue(is_own_file(self.old_path))
        if os.name == "posix":
            with mock.patch("os.getuid", return_value=os.getuid() + 1):
                self.assertFalse(is_own_file(self.old_path))
        else:
            self.assertFalse(is_own_file(os.path.join(os.environ["WINDIR"], "win.ini")))


class ServiceCase(StoreCase):
    def service(self, **config):
        self.config = MemoryConfig(**config)
        service = HistoryService(
            self.config, self.path, open_store=lambda path: (HistoryStore(path, KEY, self.clock), True))
        service.start()
        self.addCleanup(service.close)
        return service


class TestService(ServiceCase):
    def test_recording_never_waits_for_the_store(self):
        release = threading.Event()

        def slow_open(path):
            release.wait(10)
            return HistoryStore(path, KEY, self.clock), True

        service = HistoryService(MemoryConfig(), self.path, open_store=slow_open)
        service.start()
        started = time.monotonic()
        service.record("text", "nhanh")
        self.assertLess(time.monotonic() - started, 0.5)
        release.set()
        service.flush()
        self.assertEqual(self.texts(service), ["nhanh"])
        service.close()

    def test_kinds(self):
        service = self.service()
        service.record("text", "chữ")
        service.record("image", picture(), "remote")
        service.record("files", ["/tmp/a.txt"])
        service.record("text", "")
        service.record("image", None)
        with self.assertLogs(level="ERROR"):
            service.record("image", b"SECRET not an image")
            service.flush()
        self.assertEqual([item["kind"] for item in service.list()], ["image", "text"])

    def test_turning_history_off_stops_recording_and_keeps_old_items(self):
        service = self.service()
        service.record("text", "trước")
        service.flush()
        self.assertTrue(service.set_enabled(False))
        service.record("text", "sau")
        service.flush()
        self.assertEqual(self.texts(service), ["trước"])
        service.clear()
        self.assertEqual(self.texts(service), [])
        service.set_enabled(True)
        service.record("text", "lại bật")
        service.flush()
        self.assertEqual(self.texts(service), ["lại bật"])

    def test_history_that_is_off_creates_no_file_and_asks_for_no_key(self):
        service = self.service(history_enabled=False)
        service.record("text", "không lưu")
        service.flush()
        self.assertEqual(service.list(), [])
        self.assertEqual(os.listdir(self.folder), [])

    def test_the_last_copy_before_quitting_is_saved(self):
        service = self.service()
        service.record("text", "chép rồi thoát")
        service.close()
        service.record("text", "sau khi đóng")
        self.assertEqual(self.texts(self.open()), ["chép rồi thoát"])

    def test_listeners_hear_about_changes(self):
        service, calls = self.service(), []
        service.add_listener(lambda: calls.append(1))
        service.record("text", "a")
        service.flush()
        service.set_pinned(service.list()[0]["id"], True)
        service.clear()
        self.assertEqual(len(calls), 3)


class FakeMonitor(types.SimpleNamespace):
    """The platform module's interface, with the clipboard as a variable."""

    def __init__(self):
        super().__init__(callback=None, running=False, blocked=False)

    def on_update(self, callback, enable_image_monitoring=False, enable_file_monitoring=False, ask_rule=None):
        self.callback, self.running = callback, True

    def stop(self):
        self.callback, self.running = None, False

    def enable_block_image_once(self):
        self.blocked = True

    def disable_block_image_once(self):
        self.blocked = False

    def is_x_clipboard_owner(self):
        return True

    def copied(self, kind, content):
        if kind == "image" and self.blocked:
            self.blocked = False
        elif self.callback:
            self.callback(kind, content)


class TestClipboardManager(ServiceCase):
    def setUp(self):
        super().setUp()
        with v1_support.stub_modules(
            xxhash={"xxh64": lambda: hashlib.blake2b(digest_size=8)},
            utils__notification_manager={"NotificationManager": mock.MagicMock},
            gui__tray={"TaskbarPanel": mock.MagicMock},
        ):
            sys.modules.pop("clipboard.clipboard_manager", None)
            from clipboard import clipboard_manager
        self.module = clipboard_manager
        self.monitor = FakeMonitor()
        self.written = []
        for target, value in (
            ("clipboard_monitor", self.monitor), ("_monitor_owner", None),
        ):
            patcher = mock.patch.object(clipboard_manager, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.history = self.service(
            enable_image_sharing=True, enable_file_sharing=True, maxsize=None,
            max_clipboard_size_local_limit_bytes=None, send_clipboard=True, receive_clipboard=True)
        self.sent = []
        self.manager = self.make_manager()
        self.history.on_switched = self.manager.update_history_monitor

    def make_manager(self):
        manager = self.module.ClipboardManager(self.config)
        manager.history = self.history
        manager.notification_manager = mock.Mock()

        # What reaches the OS clipboard is reported back, as every OS does.
        def write_text(text):
            self.written.append(("text", text))
            self.monitor.copied("text", text)

        def write_image(image, received):
            self.written.append(("image", image.size))
            if received:
                self.monitor.enable_block_image_once()
            self.monitor.copied("image", encoded(image))

        manager._write_text, manager._write_image = write_text, write_image
        return manager

    def connect(self, manager=None):
        (manager or self.manager).on_copy(
            lambda payload, kind, is_current, content_size_bytes: self.sent.append((kind, payload)))

    def settle(self, sent):
        deadline = time.monotonic() + 5
        while len(self.sent) < sent and time.monotonic() < deadline:
            time.sleep(0.01)
        time.sleep(0.05)
        self.history.flush()

    def test_local_copies_are_recorded_and_sent(self):
        self.connect()
        self.monitor.copied("text", "chép")
        self.settle(1)
        self.assertEqual((self.texts(self.history), self.sent), (["chép"], [("text", "chép")]))

    def test_local_copies_are_recorded_when_sending_is_off(self):
        self.config.data["send_clipboard"] = False
        self.connect()
        self.monitor.copied("text", "chỉ giữ ở đây")
        self.settle(0)
        self.assertEqual((self.texts(self.history), self.sent), (["chỉ giữ ở đây"], []))

    def test_a_received_image_replaced_at_once_does_not_swallow_the_next_own_image(self):
        """The monitor only sees what came after it, so the mark for the received image stays behind."""
        self.connect()
        for kind, content in (("text", "chép ngay sau đó"), ("text", None)):
            self.sent.clear()
            self.monitor.enable_block_image_once()  # Received, and gone before the monitor looked.
            if content is None:
                self.manager.content_to_clipboard("lại nhận chữ", "text")
            else:
                self.monitor.copied(kind, content)
                self.settle(1)
            own = encoded(picture((1, 2, 3 if content else 4)))
            self.monitor.copied("image", own)
            self.settle(2 if content else 1)
            self.assertEqual(self.sent[-1:], [("image", own)])

    def test_received_items_are_recorded_once_and_not_sent_back(self):
        self.connect()
        self.manager.content_to_clipboard("từ điện thoại", "text")
        self.manager.content_to_clipboard(encoded(picture()), "image")
        self.settle(0)
        items = self.history.list()
        self.assertEqual([(item["kind"], item["source"]) for item in items],
                         [("image", "remote"), ("text", "remote")])
        self.assertEqual(self.sent, [])

    def test_a_photo_from_a_phone_stands_upright(self):
        self.connect()
        self.manager.content_to_clipboard(lying_photo(), "image")
        self.settle(0)
        item = self.history.list()[0]
        self.assertEqual((self.written, item["width"], item["height"]), ([("image", (60, 20))], 60, 20))
        with Image.open(io.BytesIO(self.history.thumbnail(item["id"]))) as thumbnail:
            self.assertEqual(thumbnail.size, (60, 20))
        # The file itself, as Windows hands over a copied photo, and a pinned one that is still that file.
        self.manager.copy_from_history("image", lying_photo())
        self.assertEqual(self.written[1:], [("image", (60, 20))])
        path = os.path.join(self.folder, "photo.jpg")
        with open(path, "wb") as output:
            output.write(lying_photo())
        sent = []
        self.manager.prepare_clipboard(lambda content, *_, **__: sent.append(content), [path], "image")
        with Image.open(io.BytesIO(sent[0])) as image:
            self.assertEqual((image.format, image.size), ("JPEG", (60, 20)))
        self.settle(1)
        self.assertEqual(len([item for item in self.history.list() if item["width"] == 20]), 0)

    def test_a_received_text_that_is_noticed_late_is_not_sent_back(self):
        """Several arrive quickly; the monitor reports one just after the next was written."""
        self.connect()
        report, reports = self.monitor.copied, []
        self.monitor.copied = lambda *event: reports.append(event)
        for number in range(4):
            self.manager.content_to_clipboard(f"nhanh {number}", "text")
        for number in (1, 3):  # It did not see the others at all.
            report(*reports[number])
        self.settle(0)
        self.assertEqual(self.sent, [])
        # From here on, the same texts are the user's own again.
        for count, number in enumerate((3, 1), 1):
            report("text", f"nhanh {number}")
            self.settle(count)
        self.assertEqual([payload for _, payload in self.sent], ["nhanh 3", "nhanh 1"])

    def test_received_items_that_were_refused_are_not_recorded(self):
        self.connect()
        self.config.data["receive_clipboard"] = False
        self.manager.content_to_clipboard("không nhận", "text")
        self.config.data.update(receive_clipboard=True, max_clipboard_size_local_limit_bytes=3)
        with self.assertLogs(level="WARNING"):
            self.manager.content_to_clipboard("quá dài", "text")
        self.settle(0)
        self.assertEqual(self.history.list(), [])

    def test_copying_from_the_history_is_like_a_fresh_copy(self):
        self.connect()
        self.manager.content_to_clipboard("đã nhận", "text")
        self.manager.content_to_clipboard(encoded(picture()), "image")
        # Marks left over from receiving must not swallow the user's own action.
        self.manager._received_texts.append("đã nhận")
        self.monitor.blocked = True
        self.settle(0)
        for count, item in enumerate(self.history.list(), 1):
            self.manager.copy_from_history(*self.history.get(item["id"]))
            self.settle(count)
        self.assertEqual([kind for kind, _ in self.sent], ["image", "text"])
        self.assertEqual(self.sent[1], ("text", "đã nhận"))
        self.assertEqual([item["kind"] for item in self.history.list()], ["text", "image"])

    def test_history_goes_on_while_sync_is_stopped(self):
        self.connect()
        self.manager.stop()
        self.assertTrue(self.monitor.running)
        self.monitor.copied("text", "khi đã dừng")
        self.settle(0)
        self.assertEqual((self.texts(self.history), self.sent), (["khi đã dừng"], []))
        self.connect()
        self.monitor.copied("text", "đã nối lại")
        self.settle(1)
        self.assertEqual(self.sent, [("text", "đã nối lại")])

    def test_monitor_stops_when_neither_sync_nor_history_needs_it(self):
        self.connect()
        self.history.set_enabled(False)
        self.assertTrue(self.monitor.running, "sync still needs the monitor")
        self.manager.stop()
        self.assertFalse(self.monitor.running)
        self.history.set_enabled(True)
        self.assertTrue(self.monitor.running)
        self.history.set_enabled(False)
        self.assertFalse(self.monitor.running)

    def test_monitor_really_stops_at_shutdown(self):
        self.connect()
        self.history.begin_shutdown()
        self.manager.stop()
        self.assertFalse(self.monitor.running)
        self.manager.stop()
        self.assertFalse(self.monitor.running)

    def test_monitor_stops_at_shutdown_after_sync_was_stopped(self):
        self.connect()
        self.manager.stop()
        self.history.begin_shutdown()
        self.manager.stop()
        self.assertFalse(self.monitor.running)

    def test_the_other_transport_keeps_the_monitor_it_took_over(self):
        self.connect()
        self.manager.stop()
        other = self.make_manager()
        self.connect(other)
        self.manager.stop()
        self.manager.update_history_monitor()
        self.monitor.copied("text", "qua đường mới")
        self.settle(1)
        self.assertEqual(self.sent, [("text", "qua đường mới")])

    def test_without_history_stopping_works_as_before(self):
        self.manager.history = None
        self.connect()
        self.manager.stop()
        self.assertFalse(self.monitor.running)


class TestSensitiveContent(unittest.TestCase):
    """What a password manager marks reaches neither sync nor the history."""

    def test_macos_cells_are_text_and_pictures_stay_pictures(self):
        board = types.SimpleNamespace(count=1, text=None, picture=None, types=lambda: ())
        board.changeCount = lambda: board.count
        monitor, calls = self.load_mac_monitor(board)
        received = []
        monitor.on_update(lambda kind, content: received.append((kind, content)), enable_image_monitoring=True)
        self.addCleanup(monitor.stop)
        for text, picture, expected in (
            ("Tên\tSố", b"cells", ("text", "Tên\tSố")), (None, b"photo", ("image", b"photo")),
            (" \n", b"photo 2", ("image", b"photo 2")), ("  ", None, ("text", "  ")),
        ):
            board.count, board.text, board.picture = board.count + 1, text, picture
            function, args = calls.pop()
            function(*args)
            time.sleep(0.05)
            self.assertEqual(received[-1:], [expected])

    def load_mac_monitor(self, board):
        calls = []
        modules = {
            "pasteboard": types.SimpleNamespace(
                Pasteboard=lambda: types.SimpleNamespace(
                    get_file_urls=lambda: None,
                    get_contents=lambda type: board.text if type == "string" else (
                        getattr(board, "picture", None) if type == "png" else None),
                    set_contents=lambda data, type: None),
                String="string", PNG="png", TIFF="tiff"),
            "AppKit": types.SimpleNamespace(
                NSPasteboard=types.SimpleNamespace(generalPasteboard=lambda: board)),
            "PyObjCTools": types.SimpleNamespace(
                AppHelper=types.SimpleNamespace(callLater=lambda delay, function, *args: calls.append((function, args)))),
        }
        with mock.patch.dict(sys.modules, modules):
            sys.modules.pop("clipboard.clipboard_monitor_mac", None)
            # Not "from clipboard import": that would return the module of an earlier test.
            return importlib.import_module("clipboard.clipboard_monitor_mac"), calls

    def test_macos_markers(self):
        class Board:
            count, text, marks = 1, "", ()

            def changeCount(self):
                return self.count

            def types(self):
                return ("public.utf8-plain-text", *self.marks)

            def copy(self, text, *marks):
                self.count, self.text, self.marks = self.count + 1, text, marks

        board, received = Board(), []
        monitor, calls = self.load_mac_monitor(board)
        monitor.on_update(lambda kind, content: received.append((kind, content)))
        self.addCleanup(monitor.stop)

        def poll():
            function, args = calls.pop()
            function(*args)
            time.sleep(0.05)

        for mark in ("Concealed", "Transient", "AutoGenerated"):
            board.copy("SECRET", f"org.nspasteboard.{mark}Type")
            poll()
            poll()
        self.assertEqual(received, [])
        board.copy("bình thường")
        poll()
        self.assertEqual(received, [("text", "bình thường")])

    def test_linux_password_manager_hint(self):
        from clipboard import clipboard_monitor_linux as monitor

        self.assertEqual(monitor.convert_mime_to_generic_type(["UTF8_STRING", "text/plain"]), "text")
        self.assertEqual(
            monitor.convert_mime_to_generic_type(["UTF8_STRING", "text/plain", "x-kde-passwordManagerHint"]),
            "unknown")

    def test_linux_gtk_password_manager_hint(self):
        from clipboard import clipboard_monitor_linux as monitor

        gdk = types.SimpleNamespace(atom_intern=lambda name, only_if_exists: name)
        repository = types.ModuleType("gi.repository")
        repository.Gdk = gdk
        received = []
        clipboard = mock.Mock()
        clipboard.wait_for_uris.return_value = None
        clipboard.wait_for_text.return_value = "nội dung"
        with mock.patch.dict(sys.modules, {"gi": types.ModuleType("gi"), "gi.repository": repository}), \
                mock.patch.object(monitor, "_callback_update", lambda *args: received.append(args)):
            clipboard.wait_is_target_available.side_effect = lambda atom: atom == "x-kde-passwordManagerHint"
            monitor._on_clipboard_changed(clipboard)
            self.assertEqual(received, [])
            clipboard.wait_is_target_available.side_effect = lambda atom: False
            monitor._on_clipboard_changed(clipboard)
            self.assertEqual(received, [("text", "nội dung")])

            # A picture copied with blank text is a picture; blank text alone is still text.
            received.clear()
            clipboard.wait_for_text.return_value = " "
            clipboard.wait_for_image.return_value.save_to_bufferv.return_value = (True, b"png")
            for has_picture, expected in ((True, ("image", b"png")), (False, ("text", " "))):
                clipboard.wait_is_image_available.return_value = has_picture
                monitor._on_clipboard_changed(clipboard, enable_image_monitoring=True)
                self.assertEqual(received[-1:], [expected])


class TestWindowProcess(ServiceCase):
    """The real second process and pipe, with a stand-in for the window itself."""

    def wait(self, condition):
        deadline = time.monotonic() + 20
        while not condition():
            self.assertLess(time.monotonic(), deadline, "timed out")
            time.sleep(0.02)

    def setUp(self):
        super().setUp()
        import v1_window_stub

        self.history = self.service()
        self.history.record("text", "một mục")
        self.history.flush()
        self.copied = []
        self.panel = HistoryPanel(
            self.history, lambda kind, content: self.copied.append((kind, content)), target=v1_window_stub.run)
        self.addCleanup(self.panel.close)

    def test_answers_focuses_and_closes(self):
        self.panel.open()
        self.wait(lambda: self.copied)
        self.assertEqual(self.copied, [("text", "một mục")])
        process = self.panel._process
        self.panel.open()  # The stand-in pins the item when it is asked to come to the front.
        self.wait(lambda: self.history.list()[0]["pinned"])
        self.assertIs(self.panel._process, process)
        self.panel.close()
        self.wait(lambda: not self.panel.is_open)

    def test_the_app_carries_on_when_the_window_dies(self):
        self.panel.open()
        self.wait(lambda: self.copied)
        self.panel._process.kill()
        self.wait(lambda: self.panel._process is None)
        self.history.record("text", "vẫn chạy")
        self.history.flush()
        self.assertEqual(len(self.history.list()), 2)
        self.panel.open()
        self.wait(lambda: len(self.copied) == 2)

    def test_a_process_started_ahead_is_the_next_window(self):
        self.panel.stay_prepared()
        spare = self.panel._spare[0]
        self.assertFalse(self.panel.is_open)
        self.panel.open()
        self.wait(lambda: self.copied)
        self.assertIs(self.panel._process, spare)
        self.assertIsNone(self.panel._spare)
        self.panel._send({"event": "close"})
        self.wait(lambda: self.panel._spare is not None)  # Ready for the time after that.
        second = self.panel._spare[0]
        second.kill()
        second.join()
        self.panel.open()  # Dead for some reason: then as if there had been none.
        self.wait(lambda: len(self.copied) == 2)
        self.panel._send({"event": "close"})
        self.wait(lambda: self.panel._spare is not None)
        third = self.panel._spare[0]
        self.history.begin_shutdown()
        self.panel.close()
        self.assertFalse(third.is_alive())
        self.panel.prepare()
        self.assertIsNone(self.panel._spare)

    def test_no_window_opens_while_quitting(self):
        self.history.begin_shutdown()
        self.panel.open()
        self.assertFalse(self.panel.is_open)


class TestPresentation(unittest.TestCase):
    def setUp(self):
        i18n.set_language("vi")
        self.addCleanup(i18n.set_language, "en")

    def test_text_is_cut_to_two_lines(self):
        self.assertEqual(fit_lines("một hai ba", 10, len), "một hai ba")
        self.assertEqual(fit_lines("một hai ba bốn", 10, len), "một hai ba\nbốn")
        self.assertEqual(fit_lines("một hai ba bốn năm sáu bảy", 10, len), "một hai ba\nbốn năm s…")
        self.assertEqual(fit_lines("a" * 25, 10, len), "a" * 10 + "\n" + "a" * 9 + "…")
        self.assertEqual(fit_lines("", 10, len), "")
        for width in range(1, 40):
            lines = fit_lines("Hợp đồng thuê nhà số 12 https://example.com/rất-dài", width, len).split("\n")
            self.assertLessEqual(len(lines), 2)
            self.assertTrue(all(len(line) <= width for line in lines), (width, lines))

    def test_relative_times(self):
        now = time.mktime((2026, 12, 28, 15, 0, 0, 0, 0, -1))
        for seconds, expected in (
            (5, "vừa xong"), (-50, "vừa xong"), (120, "2 phút trước"), (3 * 3600, "3 giờ trước"),
            (30 * 3600, "hôm qua"), (3 * DAY, "3 ngày trước"),
        ):
            self.assertEqual(relative_time(now - seconds, now), expected)

    def test_details(self):
        item = {"pinned": True, "source": "remote", "used_at": 100}
        self.assertEqual(item_details(item, 110), "Đã ghim · Từ thiết bị khác · vừa xong")


class TestHotkey(unittest.TestCase):
    def test_parsing(self):
        self.assertEqual(parse_hotkey("Ctrl+Alt+H"), (MODIFIERS["ctrl"] | MODIFIERS["alt"], ord("H")))
        self.assertEqual(parse_hotkey(" win + f12 "), (MODIFIERS["win"], 0x7B))
        for bad in ("H", "Shift+H", "Ctrl+", "Ctrl+Home", "Hyper+H", "Ctrl+Đ", "Ctrl+F25", ""):
            with self.assertRaises(ValueError, msg=bad):
                parse_hotkey(bad)

    def test_off_means_off(self):
        self.assertFalse(GlobalHotkey("", lambda: None).start())


if __name__ == "__main__":
    unittest.main()
