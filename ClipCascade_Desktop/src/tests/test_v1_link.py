"""Adding a phone with a QR code: the drawing, the cryptography, and every way it can end (docs/v1/LINK.md)."""
import base64
import hashlib
import json
import logging
import os
import threading
import time
import unittest
from unittest import mock

import v1_support

REAL_CRYPTO = v1_support.ensure_crypto()

from Crypto.Cipher import AES  # noqa: E402

import i18n  # noqa: E402
from fake_link_server import FakeLinkServer, unb64u  # noqa: E402
from files.crypto import derive_key  # noqa: E402
if REAL_CRYPTO:
    import keys_reference as ref  # noqa: E402
from link import client, crypto, qr, service as service_module  # noqa: E402
from link.panel import LinkPanel  # noqa: E402
from link.service import LinkService, is_home_address, reachable_server  # noqa: E402
from v1_support import MemoryConfig  # noqa: E402

TESTS = os.path.dirname(os.path.abspath(__file__))
VECTORS = os.path.join(TESTS, "..", "..", "..", "docs", "v1", "link_vectors.json")
KEY = bytes(range(100, 132))

def wait(condition, what, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"Waited too long for {what}")
        time.sleep(0.01)


class TestQrCode(unittest.TestCase):
    """The expected drawings come from another encoder, see the note in the file."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(TESTS, "qr_fixtures.json"), encoding="utf-8") as source:
            cls.fixtures = json.load(source)

    @staticmethod
    def texts(rows):
        return ["".join("01"[dark] for dark in row) for row in rows]

    def test_whole_drawings(self):
        versions, masks = set(), set()
        for fixture in self.fixtures["matrices"]:
            side = fixture["version"] * 4 + 17
            expected = [f"{int(row, 16):0{side}b}" for row in fixture["rows"].split()]
            drawn = self.texts(qr.encode(fixture["text"].encode(), fixture["mask"]))
            self.assertEqual(drawn, expected, msg=(fixture["version"], fixture["mask"]))
            versions.add(fixture["version"])
            masks.add(fixture["mask"])
        self.assertEqual((versions, masks), (set(range(1, 13)), set(range(8))))

    def test_large_drawings(self):
        for fixture in self.fixtures["sha256"]:
            text = (fixture["repeat"] * 200)[:fixture["length"]]
            rows = self.texts(qr.encode(text.encode(), fixture["mask"]))
            self.assertEqual(len(rows), fixture["version"] * 4 + 17)
            self.assertEqual(hashlib.sha256("\n".join(rows).encode()).hexdigest(), fixture["of_rows"])

    def test_the_easiest_mask_to_scan_is_taken(self):
        for text in ("clip", "http://192.168.1.5:8080/link#1," + "A" * 66, "a" * 150):
            every = [qr.encode(text.encode(), mask) for mask in range(8)]
            self.assertEqual(qr.encode(text.encode()), min(every, key=qr._penalty))

    def test_the_smallest_version_that_fits(self):
        for length, version in ((0, 1), (14, 1), (15, 2), (106, 6), (107, 7), (180, 9), (181, 10), (213, 10), (214, 11)):
            self.assertEqual(len(qr.encode(b"a" * length)), version * 4 + 17, msg=length)
        with self.assertRaises(ValueError):
            qr.encode(b"a" * 2332)

    def test_the_penalty(self):
        """By hand: a blank square has only rows, blocks and one colour. The rule for finder patterns is on its own."""
        blank = [[False] * 21 for _ in range(21)]
        self.assertEqual(qr._penalty(blank), 42 * 19 + 400 * 3 + 100)
        chess = [[(x + y) % 2 == 0 for x in range(21)] for y in range(21)]
        self.assertEqual(qr._penalty(chess), 0)
        with_finder = [row[:] for row in chess]
        with_finder[10][:7] = [True, False, True, True, True, False, True]
        self.assertGreaterEqual(qr._penalty(with_finder), 40, "the light side lies in the quiet zone")


class TestVectors(unittest.TestCase):
    def setUp(self):
        with open(VECTORS, encoding="utf-8") as source:
            self.vectors = json.load(source)
        self.secret = unb64u(self.vectors["secret"])

    def test_verifier(self):
        self.assertEqual(crypto.b64u(crypto.verifier(self.secret)), self.vectors["verifier"])

    @unittest.skipUnless(REAL_CRYPTO, "needs the real AES")
    def test_box(self):
        settings = {
            "username": "lan.nguyễn", "cipher_enabled": True, "hashed_password": KEY, "salt": "muối", "hash_rounds": 664937}
        self.assertEqual(crypto.box_content(settings), self.vectors["plain"])
        self.assertEqual(
            crypto.seal_box(self.secret, self.vectors["plain"], unb64u(self.vectors["nonce"])), self.vectors["box"])

    def test_box_without_encryption(self):
        settings = {"username": "lan", "cipher_enabled": False, "hashed_password": KEY, "salt": "x", "hash_rounds": 5}
        self.assertEqual(json.loads(crypto.box_content(settings)), {
            "v": 1, "username": "lan", "encryption": False, "key": "", "salt": "x", "hashRounds": 5})

    def test_code(self):
        self.assertEqual(crypto.code_text(
            "http://192.168.1.5:8080", self.vectors["id"], self.secret, ["100.101.102.103"]), self.vectors["code"])


class TestAddress(unittest.TestCase):
    def reachable(self, url, *own):
        with mock.patch.object(service_module, "own_addresses", return_value=list(own)):
            return reachable_server(url)

    def test_an_address_others_can_use_stays_as_it_is(self):
        for url in ("https://clip.example.com", "http://192.168.1.50:8080", "https://example.com/clip",
                    "http://localhost.example.com", "http://127.example.com", "http://[fd00::1]:8080"):
            self.assertEqual(self.reachable(url, "10.0.0.1"), (url, []))
        self.assertEqual(self.reachable("https://example.com/clip/"), ("https://example.com/clip", []))

    def test_the_code_names_the_server_the_way_phones_read_it(self):
        # LinkCode.js of the Android app takes nothing else; it says that a part of the code is missing.
        for url, expected in (
                ("Http://192.168.1.50:8080", "http://192.168.1.50:8080"),
                ("HTTPS://Clip.Example.com", "https://clip.example.com"),
                ("https://m\u00e1y-ch\u1ee7.example/clip", "https://xn--my-ch-xqa0294c.example/clip"),
                # A picture of the screen must not show a password.
                ("https://lan:mat-khau@clip.example.com:8443", "https://clip.example.com:8443")):
            self.assertEqual(self.reachable(url), (expected, []))

    def test_this_computer_goes_by_its_own_addresses(self):
        own = ("192.168.1.5", "fd00::7", "10.0.0.2", "10.0.0.3", "10.0.0.4", "10.0.0.5", "169.254.7.7")
        for host in ("localhost", "LOCALHOST", "127.0.0.1", "127.1.2.3", "[::1]"):
            self.assertEqual(self.reachable(f"http://{host}:8080", *own), (
                "http://192.168.1.5:8080", ["10.0.0.2", "10.0.0.3", "10.0.0.4"]), msg=host)
        self.assertEqual(self.reachable("https://localhost/clip/", "192.168.1.5"), ("https://192.168.1.5/clip", []))

    def test_no_network(self):
        for own in ((), ("fd00::7",), ("169.254.7.7",)):
            with self.assertRaises(client.LinkError) as caught:
                self.reachable("http://localhost:8080", *own)
            self.assertEqual(caught.exception.reason, "no_network")

    def test_who_has_to_be_on_the_same_wifi(self):
        for address in ("http://192.168.1.5:8080", "https://10.0.0.1", "http://172.20.0.1"):
            self.assertTrue(is_home_address(address), msg=address)
        for address in ("https://clip.example.com", "http://100.101.102.103:8080", "http://8.8.8.8"):
            self.assertFalse(is_home_address(address), msg=address)


class LinkCase(unittest.TestCase):
    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def setUp(self):
        self.server = FakeLinkServer().start()
        self.addCleanup(self.server.stop)
        self.patch(service_module, "POLL_SEC", 0.02)
        self.patch(service_module, "own_addresses", lambda: ["192.168.1.5", "10.0.0.2"])
        self.codes = []
        real = crypto.code_text
        self.patch(crypto, "code_text", lambda *args: (self.codes.append(real(*args)), self.codes[-1])[1])
        self.config = MemoryConfig(
            server_url=self.server.url, cookie={"JSESSIONID": "good"}, username="lan", cipher_enabled=True,
            hashed_password=KEY, salt="", hash_rounds=664937)
        self.service = LinkService(self.config)
        self.addCleanup(self.service.stop)
        self.changes = []
        self.service.set_listener(lambda: self.changes.append(self.phase))

    @property
    def phase(self):
        return self.service.snapshot()["phase"]

    def reach(self, phase):
        wait(lambda: self.phase == phase, phase)
        return self.service.snapshot()

    def ends_with(self, reason):
        self.assertEqual(self.reach("failed")["reason"], reason)

    def claimed(self, **phone):
        self.service.start()
        self.reach("waiting")
        link = self.server.claim(self.codes[-1], **phone)
        return link, self.reach("claimed")


class TestLink(LinkCase):
    def test_a_phone_is_let_in(self):
        self.service.start()
        view = self.reach("waiting")
        self.assertEqual(view["rows"], TestQrCode.texts(qr.encode(self.codes[0].encode())))
        self.assertTrue(110 < view["left"] <= 120)
        # The server runs on this computer, so the phone gets addresses that lead here.
        self.assertRegex(self.codes[0], rf"^http://192\.168\.1\.5:{self.server.port}/link#1,[\w-]{{22}},[\w-]{{43}},10\.0\.0\.2$")
        self.assertTrue(view["home"])

        link = self.server.claim(self.codes[0], name="Máy \u202e của\n Lan")
        view = self.reach("claimed")
        self.assertEqual((view["name"], view["kind"], view["number"]), ("Máy  của Lan", "android", "0421"))
        self.assertNotIn("rows", view)
        self.assertEqual(link["state"], "claimed", "nobody has agreed yet")
        self.assertTrue(self.service.approve("0421"))
        self.assertEqual(self.reach("done")["name"], "Máy  của Lan")
        self.assertEqual(link["state"], "done")
        self.assertEqual([method for method, _ in self.server.requests if method == "DELETE"], [])

    def test_what_the_phone_finds_in_the_box(self):
        self.service.start()
        self.reach("waiting")
        link, = self.server.links.values()
        secret = unb64u(self.codes[0].split(",")[2])
        box = unb64u(link["box"])
        cipher = AES.new(derive_key(secret, b"", b"clipcascade link box v1"), AES.MODE_GCM, nonce=box[:12])
        cipher.update(b"clipcascade link v1")
        content = json.loads(cipher.decrypt_and_verify(box[12:-16], box[-16:]))
        self.assertEqual(content, {
            "v": 1, "username": "lan", "encryption": True, "key": base64.b64encode(KEY).decode(), "salt": "",
            "hashRounds": 664937})
        # Neither the secret nor the key is anywhere in what the server got.
        sent = json.dumps(link)
        for private in (self.codes[0].split(",")[2], base64.b64encode(KEY).decode(), crypto.b64u(KEY), "lan\""):
            self.assertNotIn(private, sent)

    def test_nobody_gets_in_without_the_right_number(self):
        link, _ = self.claimed()
        self.assertFalse(self.service.approve("0422"))
        self.assertFalse(self.service.approve(None))
        time.sleep(0.2)
        self.assertEqual((self.phase, link["state"]), ("claimed", "claimed"))

    def test_saying_no(self):
        link, _ = self.claimed()
        self.assertTrue(self.service.refuse())
        self.assertEqual(self.service.snapshot()["reason"], "refused", "at once, whatever the server does")
        self.assertFalse(self.service.approve("0421"))
        wait(lambda: link.get("ended"), "the end on the server")
        self.assertEqual(self.service.snapshot()["reason"], "refused")

    def test_only_an_open_question_can_be_answered(self):
        self.assertFalse(self.service.approve("0421") or self.service.refuse())
        self.service.start()
        self.reach("waiting")
        self.assertFalse(self.service.approve("0421") or self.service.refuse())
        self.assertEqual(self.phase, "waiting")

    def test_closing_the_window_ends_the_link(self):
        for phase in ("waiting", "claimed"):
            self.service.start()
            self.reach("waiting")
            if phase == "claimed":
                self.server.claim(self.codes[-1])
                self.reach("claimed")
            self.service.end()
            wait(lambda: not self.server.open_links, f"the end after {phase}")
            self.assertFalse(self.service.approve("0421"))

    def test_quitting_waits_for_the_server_to_know(self):
        self.claimed()
        self.service.stop()
        self.assertEqual(self.server.open_links, [])
        self.service.start()
        self.assertEqual(len(self.server.links), 1, "no new code while quitting")

    def test_quitting_does_not_wait_for_a_server_that_is_gone(self):
        self.claimed()
        self.patch(client, "TIMEOUT", (20, 20))
        block = threading.Event()
        self.addCleanup(block.set)
        self.patch(client.LinkClient, "_call", lambda *args: block.wait(20))
        started = time.monotonic()
        self.service.stop(timeout=0.3)
        self.service.stop(timeout=0.3)
        self.assertLess(time.monotonic() - started, 2)

    def test_a_code_that_ran_out_is_replaced_five_times(self):
        self.service.start()
        for number in range(1, 7):
            wait(lambda: len(self.server.open_links) == 1 and len(self.server.links) == number, f"code {number}")
            self.reach("waiting")
            self.server.open_links[0]["state"] = "gone"
        self.ends_with("expired")
        self.assertEqual(len(set(self.codes)), 6)
        self.assertEqual(len({code.split(",")[2] for code in self.codes}), 6, "every code has a secret of its own")
        self.service.start()
        self.reach("waiting")
        self.assertEqual(len(self.server.open_links), 1)

    def test_a_new_start_ends_the_old_code_first(self):
        self.claimed()
        self.service.start()
        self.reach("waiting")
        self.assertEqual(len(self.server.open_links), 1)
        methods = [method for method, path in self.server.requests if path.startswith("/device-links") and method != "GET"]
        self.assertEqual(methods, ["POST", "DELETE", "POST"])

    def test_a_code_that_is_still_being_made_does_not_take_the_place_of_the_next(self):
        made, go_on, real = threading.Event(), threading.Event(), self.server.answer

        def slow_the_first_time(method, path, *rest):
            if (method, path) == ("POST", "/device-links") and not made.is_set():
                made.set()
                go_on.wait(5)
            return real(method, path, *rest)

        self.server.answer = slow_the_first_time
        self.service.start()
        self.assertTrue(made.wait(5))
        self.service.start()  # The window was closed and opened again.
        time.sleep(0.2)
        go_on.set()
        self.reach("waiting")
        time.sleep(0.3)
        self.assertEqual((self.phase, len(self.server.links), len(self.server.open_links)), ("waiting", 2, 1))
        self.assertIn(self.server.open_links[0]["id"], self.codes[-1])


class Phone:
    """What a phone does with content v 2, worked out with the reference and not with the app's own code."""

    def __init__(self):
        from Crypto.PublicKey import ECC
        self.key = ECC.generate(curve="P-256")
        self.public_key = ref.b64u(ref.public_bytes(self.key))

    def open(self, code, link):
        computer = ref.unb64u(link["publicKey_of_computer"], 65)
        key = ref.link_box_key(ref.agree(self.key, computer), unb64u(code.split(",")[2]))
        return json.loads(ref.unseal(key, ref.link_box_aad(unb64u(self.public_key), computer), unb64u(link["box"])))


@unittest.skipUnless(REAL_CRYPTO, "needs the real curve")
class TestAccountWithItsOwnKey(LinkCase):
    def setUp(self):
        super().setUp()
        self.config.data.update(accountKey=ref.b64u(KEY), accountKeyId=ref.b64u(ref.key_id(KEY)), hashed_password=None)

    def test_vectors(self):
        from Crypto.PublicKey import ECC
        with open(os.path.join(os.path.dirname(VECTORS), "keys_vectors.json"), encoding="utf-8") as source:
            vectors = json.load(source)["link"]
        for one in vectors["good"]:
            own = ECC.construct(curve="P-256", d=int.from_bytes(unb64u(one["computer"]["d"]), "big"))
            self.assertEqual(crypto.seal_box_v2(
                unb64u(vectors["secret"]), vectors["phone"]["publicKey"], one["plain"], own, unb64u(one["nonce"])),
                (one["computer"]["publicKey"], one["box"]))
        for one in vectors["bad"]:
            if "curve" in one["name"] or "short form" in one["name"]:
                with self.assertRaises(ValueError, msg=one["name"]):
                    crypto.read_public_key(one["publicKey"])

    def test_the_box_is_made_at_the_yes_and_for_this_phone_alone(self):
        phone = Phone()
        link, view = self.claimed(public_key=phone.public_key)
        self.assertEqual({key: link.get(key) for key in ("v", "box", "publicKey_of_computer")},
                         {"v": 2, "box": None, "publicKey_of_computer": None})
        self.assertNotIn("public_key", view)
        self.service.approve("0421")
        self.reach("done")
        self.assertEqual(phone.open(self.codes[0], link), {
            "v": 2, "username": "lan", "key": ref.b64u(KEY), "keyId": ref.b64u(ref.key_id(KEY))})
        with self.assertRaises(ValueError):
            Phone().open(self.codes[0], link)
        self.assertNotIn(ref.b64u(KEY), json.dumps(link))

    def test_each_yes_has_a_key_of_its_own(self):
        found = set()
        for _ in range(2):
            link, _ = self.claimed(public_key=Phone().public_key)
            self.service.approve("0421")
            self.reach("done")
            found.add(link["publicKey_of_computer"])
        self.assertEqual(len(found), 2)

    def test_after_a_lost_answer_the_same_box_goes_again(self):
        sent, real = [], self.server.answer

        def lose_the_first(method, path, headers, body):
            if path.endswith("/approve"):
                sent.append(json.loads(body))
                if len(sent) == 1:
                    return 503, None, {}
            return real(method, path, headers, body)

        self.server.answer = lose_the_first
        phone = Phone()
        link, _ = self.claimed(public_key=phone.public_key)
        self.service.approve("0421")
        self.reach("done")
        self.assertEqual(sent[0], sent[1])
        self.assertEqual(phone.open(self.codes[0], link)["v"], 2)

    def test_a_phone_that_says_no_key_or_a_wrong_one(self):
        for wrong in ("", "BA" + "A" * 85, None):
            self.service.start()
            self.reach("waiting")
            link = self.server.claim(self.codes[-1], public_key="x")
            link["publicKey"] = wrong
            self.ends_with("server")
        self.assertFalse(self.service.approve("0421"))

    def test_a_key_that_changes_after_the_question(self):
        link, _ = self.claimed(public_key=Phone().public_key)
        link["publicKey"] = Phone().public_key
        self.ends_with("left")
        self.assertNotIn("box", link)

    def test_a_server_that_does_not_know_this_content(self):
        for info in ({"version": 1}, {"version": 1, "contents": [1]}, {"version": 1, "contents": "12"}):
            self.server.info = info
            self.service.start()
            self.ends_with("needs_update")
        self.assertEqual(self.server.links, {})


class TestEnds(LinkCase):
    def test_the_phone_leaves(self):
        link, _ = self.claimed()
        link["state"] = "gone"
        self.ends_with("left")

    def test_the_phone_cancels(self):
        self.server.finish_by_itself = False
        for let_in in (False, True):
            link, _ = self.claimed()
            if let_in:
                self.service.approve("0421")
                wait(lambda: link["state"] == "approved", "the approval")
            before = len(self.changes)
            self.server.leave(link)
            view = self.reach("waiting")
            self.assertTrue(view["cancelled"])
            self.assertNotIn("failed", self.changes[before:])
            self.assertEqual(len(self.server.open_links), 1)
            self.assertIn(self.server.open_links[0]["id"], self.codes[-1])
            self.assertFalse(self.service.approve("0421"))
            # The yes was for the phone before, not for whoever scans next.
            link = self.server.claim(self.codes[-1], name="Another")
            self.assertEqual(self.reach("claimed")["name"], "Another")
            time.sleep(0.2)
            self.assertEqual((self.phase, link["state"]), ("claimed", "claimed"))
            self.assertTrue(self.service.approve("0421"))
            wait(lambda: link["state"] == "approved", "the approval of the next one")

    def test_a_phone_that_cancels_at_once(self):
        """Between two questions to the server, so that this computer never saw it."""
        self.service.start()
        self.reach("waiting")
        self.server.leave(self.server.open_links[0])
        wait(lambda: self.phase == "waiting" and self.service.snapshot()["cancelled"], "a new code")
        self.assertEqual(len(self.codes), 2)
        # A code that nobody uses after that is replaced as always, and then it is no news any more.
        self.server.open_links[0]["state"] = "gone"
        wait(lambda: self.phase == "waiting" and not self.service.snapshot()["cancelled"], "the next code")
        self.assertEqual(len(self.codes), 3)

    def test_the_phone_does_not_finish(self):
        self.server.finish_by_itself = False
        link, _ = self.claimed()
        self.service.approve("0421")
        wait(lambda: link["state"] == "approved", "the approval")
        self.assertEqual(self.phase, "approved")
        link["state"] = "gone"
        self.ends_with("not_finished")

    def test_another_claim_than_the_one_shown(self):
        link, _ = self.claimed()
        self.server.refuse_approval = True
        self.service.approve("0421")
        self.ends_with("left")
        wait(lambda: link.get("ended"), "the end on the server")

    def test_a_number_that_changes(self):
        link, _ = self.claimed()
        link["number"] = "0422"
        self.ends_with("left")
        wait(lambda: link.get("ended"), "the end on the server")
        self.assertFalse(self.service.approve("0422"))

    def test_older_servers(self):
        for old in ("missing", "login"):
            self.server.old = old
            self.service.start()
            wait(lambda: self.phase == "failed", old)
            self.ends_with("needs_update")
        self.server.old, self.server.info = None, {"version": 2}
        self.service.start()
        self.reach("failed")
        self.ends_with("needs_update")
        self.assertEqual(self.server.links, {})

    def test_a_session_that_has_ended(self):
        self.server.signed_in = False
        self.service.start()
        self.ends_with("sign_in")
        self.server.signed_in = True
        self.claimed()
        self.server.signed_in = False
        self.ends_with("sign_in")

    def test_no_key_to_hand_over(self):
        self.config.data["hashed_password"] = None
        self.service.start()
        self.ends_with("sign_in")
        self.assertEqual(self.server.links, {})

    def test_a_server_that_is_off(self):
        self.server.stop()
        self.server.stop = lambda: None
        self.service.start()
        self.ends_with("connection")

    def test_a_server_that_stops_meanwhile(self):
        self.patch(service_module, "PATIENCE_SEC", 0.3)
        for status, reason in ((502, "connection"), (500, "server")):
            self.server.broken = None
            link, _ = self.claimed()
            self.server.broken = status
            self.service.approve("0421")
            self.ends_with(reason)
            self.assertEqual(link["state"], "claimed", "nobody was let in")

    def test_a_short_break_does_no_harm(self):
        self.claimed()
        self.server.broken = 502
        self.service.approve("0421")
        time.sleep(0.2)
        self.assertEqual(self.phase, "approved")
        self.server.broken = None
        self.reach("done")

    def test_an_approval_whose_answer_was_lost(self):
        self.server.finish_by_itself = False
        link, _ = self.claimed()
        real, lost = client.LinkClient.approve, []

        def approve(self_, link_id, number):
            result = real(self_, link_id, number)
            if not lost:
                lost.append(result)
                raise client.LinkError("connection")
            return result

        self.patch(client.LinkClient, "approve", approve)
        self.service.approve("0421")
        wait(lambda: lost and link["state"] == "approved", "the approval")
        time.sleep(0.2)
        link["state"] = "done"
        self.reach("done")

    def test_too_many_codes(self):
        self.server.broken = 429
        self.service.start()
        self.ends_with("busy")

    def test_no_network(self):
        self.patch(service_module, "own_addresses", lambda: ["fd00::1"])
        self.service.start()
        self.ends_with("no_network")

    def test_answers_that_make_no_sense(self):
        for path, value in (
            ("create", {"id": "../../logout", "expiresInSeconds": 120}), ("create", {"id": "A" * 22}),
            ("create", ["x"]), ("state", {"state": "maybe"}),
            ("state", {"state": "claimed", "name": "x", "kind": "android", "number": "<b>1"}),
        ):
            self.patch(service_module, "PATIENCE_SEC", 0.1)
            real = self.server.answer
            method = "POST" if path == "create" else "GET"

            def answer(command, where, headers, body):
                asked = where == "/device-links" if path == "create" else where.startswith("/device-links/")
                return (201 if path == "create" else 200, value, {}) if command == method and asked else real(
                    command, where, headers, body)

            with mock.patch.object(self.server, "answer", answer):
                self.service.start()
                self.ends_with("server")
            self.service.end()

    def test_the_server_cannot_send_this_computer_elsewhere(self):
        other = FakeLinkServer().start()
        self.addCleanup(other.stop)
        self.server.answer = lambda *args: (302, None, {"Location": f"{other.url}/device-links"})
        self.service.start()
        self.ends_with("server")
        self.assertEqual(other.requests, [])

    def test_nothing_secret_in_the_log(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.info("so that there is something")
            self.server.finish_by_itself = False
            link, _ = self.claimed()
            self.patch(service_module, "PATIENCE_SEC", 0.1)
            self.server.broken = 500
            self.ends_with("server")
            self.server.broken = None
            with mock.patch.object(qr, "encode", side_effect=ValueError(f"cannot draw {self.codes[0]}")):
                self.service.start()
                wait(lambda: len(self.codes) == 2, "the second code")
                self.ends_with("server")
            self.service.stop()
        written = "\n".join(logs.output)
        for code in self.codes:
            self.assertNotIn(code.split(",")[2], written)
        for private in (link["box"], link["verifier"], base64.b64encode(KEY).decode(), "0421", "RMX3301", "JSESSIONID"):
            self.assertNotIn(private, written)
        ours = "\n".join(line for line in logs.output if ":root:" in line)
        self.assertNotIn(link["id"], ours)


class TestPanel(unittest.TestCase):
    def test_what_the_window_may_ask(self):
        service = mock.Mock(stopping=False)
        panel = LinkPanel(service)
        self.assertIs(panel._answer({"op": "state"}), service.snapshot.return_value)
        panel._answer({"op": "new"})
        panel._answer({"op": "approve", "number": "0421"})
        panel._answer({"op": "refuse"})
        service.start.assert_called_once_with()
        service.approve.assert_called_once_with("0421")
        service.refuse.assert_called_once_with()
        with self.assertRaises(ValueError):
            panel._answer({"op": "other"})
        service.set_listener.assert_called_once_with(panel.notify_changed)

    def test_the_link_ends_with_its_window(self):
        """Also when the window crashes. The next window keeps its own link."""
        import v1_window_stub

        service = mock.Mock(stopping=False)
        service.start.return_value = None
        ended = threading.Event()
        service.end.side_effect = ended.set
        panel = LinkPanel(service, target=v1_window_stub.wait_to_be_closed)
        panel.open()
        wait(lambda: service.start.called, "the window", 60)
        service.end.assert_not_called()
        panel._process.kill()
        self.assertTrue(ended.wait(10))
        panel.open()
        wait(lambda: service.start.call_count == 2, "the next window", 60)
        panel.close()
        wait(lambda: service.end.call_count == 2, "the end")


class TestTexts(unittest.TestCase):
    def test_every_end_has_its_own_sentence(self):
        reasons = {
            value for module in (client, service_module) for name, value in vars(module).items()
            if name in ("CONNECTION", "SERVER", "BUSY", "NEEDS_UPDATE", "NO_NETWORK", "EXPIRED", "REFUSED", "LEFT",
                        "NOT_FINISHED")}
        self.assertEqual(len(reasons), 9)
        for language, strings in i18n.STRINGS.items():
            for part in ("title", "text"):
                prefix = f"link_end_{part}."
                known = {key.removeprefix(prefix): text for key, text in strings.items() if key.startswith(prefix)}
                self.assertEqual(known.keys(), reasons, msg=language)
                self.assertEqual(len(set(known.values())), len(known), msg=language)

    def test_buttons_are_called_the_same_in_the_steps(self):
        for language, strings in i18n.STRINGS.items():
            self.assertIn(f"“{strings['link_let_in']}”", strings["link_step.3"], msg=language)
        self.assertIn("“Mở ClipCascade”", i18n.STRINGS["vi"]["link_step.2"])


if __name__ == "__main__":
    unittest.main()
