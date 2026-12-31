"""Snippets: their file, their key, and what is filled in."""
import logging
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import v1_support

REAL_CRYPTO = v1_support.ensure_crypto()

from history import key as history_key  # noqa: E402
from history.store import HistoryStore  # noqa: E402
from snippets import service as service_module  # noqa: E402
from snippets.fill import fill, has_placeholders, questions  # noqa: E402
from snippets.service import SnippetService  # noqa: E402
from snippets.store import MAX_SNIPPETS, MAX_TEXT_CHARS, Refused, SnippetStore  # noqa: E402

KEY = bytes(range(32))

# A program of its own that uses the same file and the same saved key: argv has the folder and what to do.
OTHER_PROCESS = """
import os, sys, time
sys.path[:0] = [{src!r}, {tests!r}]
import v1_support
v1_support.ensure_crypto()
from history import key
from snippets.service import SnippetService
folder, task = sys.argv[1:]

class Store:
    def get_password(self, service, name):
        try:
            return open(os.path.join(folder, "key-" + name)).read()
        except FileNotFoundError:
            return None
    def set_password(self, service, name, value):
        time.sleep(0.3)  # Long enough for the other one to be at the same place.
        with open(os.path.join(folder, "key-" + name), "w") as target:
            target.write(value)

key.secret_storage.backend = Store
service = SnippetService(os.path.join(folder, "snippets"))
print("ready", flush=True)
sys.stdin.readline()
if task == "write for ever":
    number = 0
    while True:
        assert service.save("", f"số {{number}} " + "x" * 9000) == ""
        number += 1
        if number == 3:
            print("writing", flush=True)
for number in range(20):
    problem = service.save(task, f"{{task}} {{number}}")
    assert problem == "", problem
print("done", flush=True)
""".format(src=v1_support.SRC_DIR, tests=os.path.dirname(os.path.abspath(__file__)))


class SnippetCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.path = os.path.join(self.folder, "snippets")
        self.current = None
        self.keys = v1_support.FakeCredentialStore()
        for target, name, value in (
                (history_key.secret_storage, "backend", lambda: self.keys), (history_key.time, "sleep", lambda _: None)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def service(self):
        """As after a restart: Windows moves no file that is still open somewhere."""
        if self.current is not None:
            self.current.close()
        self.current = SnippetService(self.path)
        self.addCleanup(self.current.close)
        return self.current

    def texts(self, service, query=""):
        return [item["text"] for item in service.snapshot(query)["items"]]

    def files(self):
        return sorted(os.listdir(self.folder))


class TestSnippets(SnippetCase):
    def test_what_was_written_is_there_after_a_restart(self):
        service = self.service()
        text = "dòng một\r\n\tdòng hai  \n\n e\u0302\u0301 👍🏽"
        for title, content in (("  Thư \n cảm ơn ", text), ("", "ngắn")):
            self.assertEqual(service.save(title, content), "")
        service.close()
        items = self.service().snapshot()["items"]
        self.assertEqual([item["title"] for item in items], ["", "Thư cảm ơn"])
        self.assertEqual(self.service().get(items[1]["id"]), {"title": "Thư cảm ơn", "text": text})

    def test_search_ignores_marks_and_looks_at_all_of_it(self):
        service = self.service()
        service.save("Địa chỉ", "x " * 4000 + "phường Ô Chợ Dừa")
        service.save("Khác", "không có gì")
        for query, found in (("dia chi", 1), ("O CHO DUA", 1), ("dia dua", 1), ("dia khac", 0), ("", 2)):
            self.assertEqual(len(service.snapshot(query)["items"]), found, query)
        self.assertEqual(service.snapshot("dia khac")["total"], 2)

    def test_order(self):
        service = self.service()
        for name in "cba":
            service.save("", name)
        ids = {item["text"]: item["id"] for item in service.snapshot()["items"]}
        for name, step, order in (("a", 1, "bac"), ("c", -1, "bca"), ("b", -1, "bca"), ("a", 1, "bca"), ("b", 1, "cba")):
            service.move(ids[name], step)
            self.assertEqual("".join(self.texts(service)), order)
        service.delete(ids["b"])
        service.save("", "d")
        service.move(ids["a"], -1)
        service.close()
        self.assertEqual("".join(self.texts(self.service())), "dac")

    def test_limits(self):
        service = self.service()
        self.assertEqual(service.save("t" * 80, "x" * MAX_TEXT_CHARS), "")
        self.assertEqual([service.save("t" * 81, "x"), service.save("", "x" * (MAX_TEXT_CHARS + 1)),
                          service.save("tên", " \n ")], ["long", "long", "empty"])
        with service._store._transaction():
            for number in range(MAX_SNIPPETS - 1):
                service._store._db.execute("INSERT INTO snippets VALUES (?, ?, x'', x'')", (number + 1, number))
        self.assertEqual(service.save("", "một nữa"), "full")

    def test_a_change_to_one_that_was_deleted_meanwhile_is_not_lost(self):
        service = self.service()
        service.save("", "a")
        found = service.snapshot()["items"][0]["id"]
        service.delete(found)
        self.assertEqual(service.save("", "viết lâu", found), "")
        self.assertEqual(self.texts(service), ["viết lâu"])

    def test_the_history_and_the_snippets_leave_each_other_alone(self):
        service = self.service()
        service.save("", "mẫu câu")
        self.assertEqual(len(self.keys.entries), 1)
        history = os.path.join(self.folder, "history")
        store, _ = history_key.open_history(history)
        store.add_text("x")
        store.clear()
        store.close()
        history_key.delete_files(history_key.saved_files(history))
        self.assertEqual(self.texts(service), ["mẫu câu"])
        self.assertEqual(len(self.keys.entries), 2, "each has a key of its own")

    def test_five_hundred_long_ones_are_quick(self):
        service = self.service()
        service._open(create=True)
        service._store._db.execute("PRAGMA synchronous = OFF")
        for number in range(MAX_SNIPPETS):
            service._store.add(f"Mẫu {number}", f"Chào {{tên}}, đây là mẫu số {number}. " + "nội dung dài " * 700)
        started = time.perf_counter()
        self.assertEqual(len(service.snapshot("noi dung 499")["items"]), 1)
        searched = time.perf_counter()
        service.snapshot()
        listed = time.perf_counter()
        print(f"\n500 snippets of 9,000 characters: search {(searched - started) * 1000:.0f} ms, "
              f"list {(listed - searched) * 1000:.0f} ms")
        self.assertLess(listed - started, 1.5)


class TestFileAndKey(SnippetCase):
    def test_looking_creates_nothing(self):
        self.assertEqual(
            self.service().snapshot(), {"state": "ready", "items": [], "total": 0, "saved": False})
        self.assertEqual((self.files(), self.keys.entries), ([], {}))

    def test_nothing_can_be_read_from_disk(self):
        self.assertTrue(REAL_CRYPTO or not v1_support.REAL_DEPS)
        self.service().save("CLIPCASCADE_TITLE", "CLIPCASCADE_TEXT đường")
        with open(self.path, "rb") as saved:
            content = saved.read()
        for part in ("CLIPCASCADE", "clipcascade_", "đường", "duong"):
            self.assertNotIn(part.encode(), content)
        if os.name == "posix":
            self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_a_locked_store_is_said_and_nothing_is_written(self):
        self.keys.error = RuntimeError("locked")
        service = self.service()
        self.assertEqual(service.snapshot()["state"], "no_store")
        self.assertEqual(service.save("", "không được mất"), "no_store")
        self.assertEqual(self.files(), [])
        self.keys.error = None
        self.assertEqual(service.snapshot()["state"], "no_store", "asks the store again with every letter typed")
        self.assertEqual(service.snapshot(again=True)["state"], "ready")
        self.assertEqual(service.save("", "không được mất"), "")

    def test_a_locked_store_leaves_the_saved_ones_alone(self):
        self.service().save("", "còn nguyên")
        self.keys.error = RuntimeError("locked")
        service = self.service()
        self.assertEqual(service.snapshot()["state"], "no_store")
        self.assertFalse(service.start_again() and self.files() != ["snippets"])
        self.keys.error = None
        self.assertEqual(service.snapshot(again=True)["total"], 1)

    def test_a_lost_key_changes_nothing_until_the_user_says_so(self):
        self.service().save("", "cũ")
        entries, self.keys.entries = self.keys.entries, {}
        service = self.service()
        self.assertEqual(service.snapshot()["state"], "key_lost")
        self.assertEqual(service.save("", "mới"), "key_lost")
        self.assertEqual((self.files(), self.keys.entries), (["snippets"], {}))
        self.keys.entries = dict(entries)  # The password store was only another one for a while.
        self.assertEqual(self.texts(service) or [item["text"] for item in service.snapshot(again=True)["items"]], ["cũ"])

        self.keys.entries = {}
        service = self.service()
        self.assertEqual(service.snapshot()["state"], "key_lost")
        self.assertTrue(service.start_again())
        self.assertEqual(service.snapshot(), {"state": "ready", "items": [], "total": 0, "saved": True})
        self.assertEqual(service.save("", "mới"), "")
        aside = [name for name in self.files() if name != "snippets"]
        self.assertEqual(len(aside), 1, "the old file is gone")
        self.assertEqual(self.texts(self.service()), ["mới"])
        self.assertTrue(self.current.clear())
        self.assertEqual((self.files(), self.current.snapshot()["saved"]), (["snippets"], False), "the old one as well")

    def test_deleting_all_of_them(self):
        service = self.service()
        self.assertFalse(service.snapshot()["saved"])
        self.assertTrue(service.clear())
        self.assertEqual((self.files(), self.keys.entries), ([], {}), "nothing is made only to be emptied")
        for number in range(30):
            service.save("", f"mẫu {number} " + "dài " * 200)
        before = os.path.getsize(self.path)
        told = mock.Mock()
        service.add_listener(told)
        self.assertTrue(service.snapshot()["saved"])
        self.assertTrue(service.clear())
        told.assert_called_once_with()
        self.assertEqual(service.snapshot(), {"state": "ready", "items": [], "total": 0, "saved": False})
        self.assertLess(os.path.getsize(self.path), before)
        self.assertEqual(service.save("", "mới"), "")
        self.assertEqual(self.texts(self.service()), ["mới"])

    def test_deleting_all_of_them_while_they_cannot_be_opened(self):
        """Somebody who gives the computer away must not be stopped by a lost key."""
        for state in ("key_lost", "damaged", "no_store"):
            self.service().save("", "cũ")
            if state == "key_lost":
                self.keys.entries = {}
            elif state == "damaged":
                with open(self.path, "r+b") as file:
                    file.write(b"\0" * 100)
            else:
                self.keys.error = RuntimeError("locked")
            service = self.service()
            snapshot = service.snapshot()
            self.assertEqual((snapshot["state"], snapshot["saved"]), (state, True))
            self.assertTrue(service.clear())
            self.assertEqual(self.files(), [], state)
            self.keys.error = None
            self.assertEqual(service.snapshot(again=state == "no_store")["state"], "ready")
            self.assertEqual(service.save("", "mới"), "")

    def test_a_wrong_key_and_a_damaged_file(self):
        self.service().save("", "cũ")
        name = next(iter(self.keys.entries))
        right, self.keys.entries[name] = self.keys.entries[name], "A" * 43 + "="
        self.assertEqual(self.service().snapshot()["state"], "key_lost")
        self.keys.entries[name] = "nonsense"
        self.assertEqual(self.service().snapshot()["state"], "key_lost")
        self.keys.entries[name] = right
        with open(self.path, "r+b") as file:
            file.write(b"\0" * 100)
        service = self.service()
        self.assertEqual(service.snapshot()["state"], "damaged")
        self.assertEqual(self.files(), ["snippets"])
        self.assertTrue(service.start_again())
        self.assertEqual(service.save("", "mới"), "")

    def test_a_file_of_a_newer_version_is_left_alone(self):
        self.service().save("", "của bản mới")
        with sqlite3.connect(self.path) as file:
            file.execute("PRAGMA user_version = 9")
        with open(self.path, "rb") as file:
            before = file.read()
        service = self.service()
        self.assertEqual(service.snapshot()["state"], "newer")
        service.start_again()
        self.assertEqual(service.save("", "x"), "newer")
        with open(self.path, "rb") as file:
            self.assertEqual(file.read(), before)

    def test_a_history_file_does_not_open_as_snippets(self):
        store = HistoryStore(self.path, KEY)
        store.add_text("x")
        store.close()
        with self.assertRaises(Exception):
            SnippetStore(self.path, KEY)

    def test_one_that_cannot_be_read_hides_no_other(self):
        service = self.service()
        service.save("", "tốt")
        service.save("", "hỏng")
        service._store._db.execute("UPDATE snippets SET body = x'00' WHERE place < 0")
        with self.assertLogs(level="WARNING"):
            snapshot = service.snapshot()
        self.assertEqual(([item["text"] for item in snapshot["items"]], snapshot["total"]), (["tốt"], 2))

    def test_a_full_disk(self):
        service = self.service()
        service.save("", "a")
        real = service._store._db

        class Full:
            def execute(self, command, *values):
                if command.startswith("INSERT"):
                    raise sqlite3.OperationalError("database or disk is full")
                return real.execute(command, *values)

            close = real.close

        service._store._db = Full()
        self.assertEqual(service.save("", "b"), "busy")
        self.assertEqual(service.snapshot(again=True)["total"], 1)

    def test_no_content_in_the_log(self):
        with self.assertLogs(level="DEBUG") as logged:
            logging.info("start")
            service = self.service()
            service.save("TIÊU ĐỀ", "NỘI DUNG")
            service._store._db.execute("UPDATE snippets SET body = x'00'")
            service.snapshot("NỘI")
        self.assertNotRegex("".join(logged.output), "TIÊU|NỘI|DUNG")


class TestOtherProcesses(SnippetCase):
    def start(self, task):
        process = subprocess.Popen(
            [sys.executable, "-c", OTHER_PROCESS, self.folder, task], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.stderr.close)
        self.assertEqual(process.stdout.readline().strip(), "ready", "it did not start")
        return process

    def saved_key(self):
        name = service_module.KEY_NAME
        with open(os.path.join(self.folder, "key-" + name)) as source:
            self.keys.entries[service_module.SERVICE, name] = source.read()

    def test_two_that_begin_at_the_same_moment_share_one_key(self):
        processes = [self.start(task) for task in ("a", "b")]
        for process in processes:
            process.stdin.write("\n")
            process.stdin.flush()
        for process in processes:
            _, errors = process.communicate(timeout=60)
            self.assertEqual(process.returncode, 0, errors)
        self.saved_key()
        texts = self.texts(self.service())
        self.assertEqual(sorted(texts), sorted(f"{task} {number}" for task in "ab" for number in range(20)))

    def test_ended_in_the_middle_of_writing(self):
        """As when the power goes. What was saved before is there, and nothing half."""
        for attempt in range(3):
            self.service().close()
            for name in self.files():
                os.remove(os.path.join(self.folder, name))
            process = self.start("write for ever")
            process.stdin.write("\n")
            process.stdin.flush()
            self.assertEqual(process.stdout.readline().strip(), "writing")
            time.sleep(0.02 * attempt)
            process.kill() if sys.platform == "win32" else process.send_signal(signal.SIGKILL)
            process.communicate()
            self.saved_key()
            snapshot = self.service().snapshot()
            self.assertEqual(snapshot["state"], "ready")
            self.assertEqual(len(snapshot["items"]), snapshot["total"])
            self.assertGreaterEqual(snapshot["total"], 3)
            numbers = [int(item["text"].split()[1]) for item in snapshot["items"]]
            self.assertEqual(numbers, list(range(len(numbers)))[::-1])

    def test_opening_changes_no_byte(self):
        with open(self.path, "wb") as file:
            file.write(b"SQLite \x00\x1a")
        SnippetStore._create_private_file(self.path)
        with open(self.path, "rb") as file:
            self.assertEqual(file.read(), b"SQLite \x00\x1a", "Windows cuts off a last 0x1A when it takes the file for text")

    def test_a_copy_of_the_file_cut_off_half_way(self):
        service = self.service()
        for number in range(30):
            service.save("", f"{number} " + "x" * 5000)
        service.close()
        with open(self.path, "r+b") as file:
            file.truncate(os.path.getsize(self.path) // 2)
        shutil.copy(self.path, self.path + ".half")
        service = self.service()
        self.assertIn(service.snapshot()["state"], ("damaged", "busy"))
        with open(self.path, "rb") as now, open(self.path + ".half", "rb") as before:
            self.assertEqual(now.read(), before.read(), "a file that may be saved by someone was changed")


class TestFillingIn(unittest.TestCase):
    NOW = time.mktime((2026, 12, 30, 9, 5, 0, 0, 0, -1))

    def test_dates_and_times(self):
        self.assertEqual(fill("{ngày} {giờ} {date} {time} {Ngày}", now=self.NOW),
                         "30/12/2026 09:05 2026-12-30 09:05 30/12/2026")
        self.assertEqual(fill("{nga\u0300y}", now=self.NOW), "30/12/2026", "the other Unicode form")

    def test_questions(self):
        text = "Chào {tên}, {ngày} gặp {tên khách} ở {nơi_hẹn-2}. {Tên} nhớ nhé."
        self.assertEqual(questions(text), ["tên", "tên khách", "nơi_hẹn-2"])
        self.assertEqual(fill(text, {"tên": "Hoa", "nơi_hẹn-2": "{ngày}"}, self.NOW),
                         "Chào Hoa, 30/12/2026 gặp {tên khách} ở {ngày}. Hoa nhớ nhé.")

    def test_what_is_no_question(self):
        for text in (r"\d{3}", "{}", "{ a }", "f(){return 1;}", "{0}", "{a\nb}", "{" + "a" * 41 + "}", "{a:b}", "}{"):
            self.assertEqual((questions(text), has_placeholders(text), fill(text)), ([], False, text), text)

    def test_a_brace_of_its_own(self):
        self.assertEqual(fill("{{tên} {{{{ user }} }}"), "{tên} {{ user }} }}")
        self.assertEqual(questions("{{tên}"), [])

    def test_only_checked_text_goes_in(self):
        with tempfile.TemporaryDirectory() as folder:
            store = SnippetStore(os.path.join(folder, "s"), KEY)
            self.assertRaises(Refused, store.add, "", "")
            store.close()


if __name__ == "__main__":
    unittest.main()
