"""The account's own key in the desktop app: section 3 and 5 of docs/v1/KEYS.md, against the vectors and the reference."""
import base64
import json
import os
import pathlib
import sys
import threading
import unicodedata
import unittest

import v1_support  # noqa: F401  Puts the app's folder on the path.

try:
    import Crypto.PublicKey.ECC  # noqa: F401
except ImportError as error:
    if v1_support.REAL_DEPS:
        raise
    raise unittest.SkipTest(f"needs pycryptodome: {error}")

import keys_reference as ref  # noqa: E402
from account import common_passwords, keys, packets  # noqa: E402
from account.packets import Dropped, Line, OtherKey  # noqa: E402
from v1_support import MemoryConfig  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[3]
VECTORS = json.loads((ROOT / "docs" / "v1" / "keys_vectors.json").read_text(encoding="utf-8"))


def data(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


KEY, KID = data(VECTORS["accountKey"]), VECTORS["keyId"]


class TestKeys(unittest.TestCase):
    def test_passwords_and_boxes(self):
        self.assertEqual(keys.key_id(KEY), KID)
        for one in VECTORS["passwords"]:
            stretched = keys.stretch(one["password"], keys.check_settings(one["salt"], one["rounds"]), one["rounds"])
            self.assertEqual((keys.b64u(stretched), keys.proof(stretched)), (one["stretched"], one["proof"]), one["name"])
            self.assertEqual(keys.unwrap(stretched, KID, one["wrapped"]), KEY)
            self.assertEqual(keys.wrap(stretched, KEY, data(one["nonce"])), one["wrapped"])

    def test_boxes_that_do_not_open(self):
        first = data(VECTORS["passwords"][0]["stretched"])
        for one in VECTORS["badBoxes"]:
            with self.assertRaises(ValueError, msg=one["name"]):
                keys.unwrap(first, one["keyId"], one["wrapped"])
        for wrapped in (None, 5, "", VECTORS["passwords"][0]["wrapped"] + "=", VECTORS["passwords"][0]["wrapped"][:-1]):
            with self.assertRaises(ValueError):
                keys.unwrap(first, KID, wrapped)

    def test_a_box_of_ours_opens_with_the_reference(self):
        stretched = os.urandom(32)
        key = keys.new_key()
        self.assertEqual(ref.unwrap(stretched, data(keys.key_id(key)), data(keys.wrap(stretched, key))), key)
        self.assertNotEqual(keys.wrap(stretched, key), keys.wrap(stretched, key), "the same nonce twice")

    def test_settings_that_are_refused(self):
        for one in VECTORS["refusedSettings"]:
            with self.assertRaises(ValueError, msg=one["name"]):
                keys.check_settings(one["salt"], one["rounds"])

    def test_new_passwords(self):
        for one in VECTORS["newPasswords"]:
            self.assertEqual(keys.refuse_new_password(one["password"]), one["refused"], ascii(one))
            self.assertEqual(keys.is_easy_to_mistype(one["password"]), one["warned"], ascii(one))
        for one in VECTORS["generated"]["cases"]:
            random = iter(data(one["random"]))
            self.assertEqual(keys.generate_password(lambda count: bytes([next(random)])), one["password"])
        for _ in range(50):
            made = keys.generate_password()
            self.assertIsNone(keys.refuse_new_password(made))
            self.assertFalse(keys.is_easy_to_mistype(made))

    def test_the_same_password_written_in_another_way(self):
        word = "mật khẩu mới"
        self.assertTrue(keys.same_password(unicodedata.normalize("NFD", word), unicodedata.normalize("NFC", word)))
        self.assertFalse(keys.same_password(word, word + " "))

    def test_the_list_is_the_one_of_the_document(self):
        lines = (ROOT / "docs" / "v1" / "common_passwords.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(common_passwords.COMMON, set(lines))

    def test_no_window_waits_for_the_slow_part(self):
        """It lets other threads run meanwhile, or every window would stand still."""
        ticks, done = [], threading.Event()

        def tick():
            while not done.wait(0.005):
                ticks.append(1)

        thread = threading.Thread(target=tick)
        thread.start()
        keys.stretch("k7mvq2xw9thc4npz", bytes(16), keys.ROUNDS)
        done.set()
        thread.join()
        self.assertGreater(len(ticks), 10)


class TestPackets(unittest.TestCase):
    def line(self, name=None):
        line = Line(KEY)
        if name is not None:
            line.name = name
        return line

    def test_good_ones(self):
        for one in VECTORS["good"]:
            line = self.line(data(VECTORS["receiver"]))
            self.assertEqual(line.open(data(one["sealed"]), one["kind"]), data(one["plain"]), one["name"])
            self.assertEqual(line._last, {data(one["sender"]): one["number"]})
            with self.assertRaises(Dropped) as caught:
                line.open(data(one["sealed"]), one["kind"])
            self.assertEqual(caught.exception.why, "old")

    def test_bad_ones(self):
        for one in VECTORS["bad"]:
            line, packet = self.line(data(VECTORS["receiver"])), data(one["sealed"])
            line._last = before = {packet[10:26]: one["last"]}
            with self.assertRaises(Dropped, msg=one["name"]) as caught:
                line.open(packet, one["as"])
            self.assertEqual(caught.exception.why, one["why"], one["name"])
            self.assertEqual(isinstance(caught.exception, OtherKey), one["why"] == "otherKey")
            self.assertEqual(line._last, before, "a number counts only once its packet was opened")

    def test_ours_open_with_the_reference(self):
        sender, one, two = self.line(), self.line(), self.line()
        sent = []
        for number, (kind, plain) in enumerate((("text", b"a"), ("files", b""), ("signal", os.urandom(100_000))), 1):
            self.assertTrue(sender.send(kind, [one.name, two.name], plain, sent.append))
            for receiver in (one, two):
                self.assertEqual(ref.open_packet(KEY, sent[-1], kind, receiver.name, {}), (plain, sender.name, number))
                self.assertEqual(receiver.open(sent[-1], kind), plain)
        with self.assertRaises(Dropped):
            self.line().open(sent[0], "text")  # The same device after it connected anew.

    def test_who_receives(self):
        line = self.line()
        others = [bytes([number]) * 16 for number in range(1, 4)]
        self.assertEqual(line.others([others[0], None, line.name, others[1], others[0]]), others[:2])
        many = [number.to_bytes(16, "big") for number in range(300)]
        self.assertEqual(len(line.others(many)), 256)
        self.assertEqual(packets.read_name(line.session), line.name)
        for text in (None, 5, "", "A" * 21, "A" * 21 + "B", line.session + "="):
            self.assertIsNone(packets.read_name(text))

    def test_numbers_leave_in_order_from_many_threads(self):
        sender, receiver, sent = self.line(), self.line(), []
        threads = [threading.Thread(target=lambda: [
            sender.send("text", [receiver.name], os.urandom(50), sent.append) for _ in range(50)]) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual([int.from_bytes(packet[26:34], "big") for packet in sent], list(range(1, 401)))
        for packet in sent:
            receiver.open(packet, "text")

    def test_what_may_not_go_takes_no_number_and_what_fails_leaves_a_gap(self):
        sender, receiver, sent = self.line(), self.line(), []

        def broken(packet):
            raise ConnectionError

        self.assertFalse(sender.send("text", [receiver.name], b"x", sent.append, may_go=lambda: False))
        with self.assertRaises(ConnectionError):
            sender.send("text", [receiver.name], b"x", broken)
        sender.send("text", [receiver.name], b"y", sent.append)
        self.assertEqual(int.from_bytes(sent[0][26:34], "big"), 2)
        self.assertEqual(receiver.open(sent[0], "text"), b"y")

    def test_opened_at_once_by_two_threads_it_counts_once(self):
        for _ in range(20):
            sender, receiver, sent, results = self.line(), self.line(), [], []
            sender.send("text", [receiver.name], os.urandom(2_000_000), sent.append)
            start = threading.Barrier(4)

            def work():
                start.wait()
                try:
                    results.append(len(receiver.open(sent[0], "text")))
                except Dropped as error:
                    results.append(error.why)

            threads = [threading.Thread(target=work) for _ in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(sorted(results, key=str), [2_000_000, "old", "old", "old"])

    def test_the_first_piece_already_tells(self):
        sender, receiver, sent = self.line(), self.line(), []
        for _ in range(2):
            sender.send("image", [receiver.name], bytes(50_000), sent.append)
        self.assertEqual(receiver.look(sent[1][:15360], "image", complete=False)[:2], (sender.name, 2))
        receiver.open(sent[1], "image")
        for packet, kind, why in ((sent[0], "image", "old"), (sent[0], "text", "kind"), (b"", "text", "form")):
            with self.assertRaises(Dropped) as caught:
                receiver.look(packet[:15360], kind, complete=False)
            self.assertEqual(caught.exception.why, why)

    def test_a_table_that_is_full(self):
        line = self.line()
        line._last = {number.to_bytes(16, "big"): 1 for number in range(packets.MOST_SENDERS - 1)}
        self.assertFalse(line.is_full)
        sender, sent = self.line(), []
        sender.send("text", [line.name], b"x", sent.append)
        line.open(sent[0], "text")
        self.assertTrue(line.is_full)

    def test_the_log_counts_without_filling_up(self):
        line = self.line()
        with self.assertLogs(level="WARNING") as log:
            for _ in range(1000):
                line.count_dropped(Dropped("changed"))
        self.assertEqual(len(log.records), 10)

    def test_only_an_account_with_a_key_has_a_line(self):
        self.assertIsNone(packets.new_line(MemoryConfig()))
        self.assertIsNone(packets.new_line(MemoryConfig(accountKey=None)))
        line = packets.new_line(MemoryConfig(accountKey=keys.b64u(KEY)))
        self.assertEqual(line._key_id, data(KID))


if __name__ == "__main__":
    unittest.main()
