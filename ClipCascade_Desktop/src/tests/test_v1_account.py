"""Signing in to accounts with and without a key of their own: sections 4, 6 and 7 of docs/v1/KEYS.md."""
import copy
import http.server
import json
import os
import tempfile
import threading
import unittest
from unittest import mock

import requests
import v1_support

try:
    import Crypto.PublicKey.ECC  # noqa: F401
except ImportError as error:
    if v1_support.REAL_DEPS:
        raise
    raise unittest.SkipTest(f"needs pycryptodome: {error}")

import i18n  # noqa: E402
import keys_reference as ref  # noqa: E402
from account import keys, notes, sign_in  # noqa: E402
from account.client import OLDER_SERVER, AccountClient, LoginEnded, NoAnswer, Refused  # noqa: E402
from account.sign_in import CANCELLED, OLDER_WAY, Question, SignIn  # noqa: E402
from core.config import Config  # noqa: E402
from fake_key_server import FakeKeyServer  # noqa: E402
from utils import secret_storage  # noqa: E402
from utils.login_errors import LoginFailure  # noqa: E402
from utils.request_manager import RequestManager  # noqa: E402

PASSWORD, NEW = "đường về nhà xa", "k7mvq2xw9thc4npz"


class AccountCase(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, "en")
        self.server = FakeKeyServer().start()
        self.addCleanup(self.server.stop)
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        store = v1_support.FakeCredentialStore()
        patch = mock.patch.object(secret_storage, "backend", lambda: store)
        patch.start()
        self.addCleanup(patch.stop)

    def device(self, name="one", username="lan", **settings):
        config = Config(file_name=os.path.join(self.folder.name, name))
        config.load()
        config.data.update({"server_url": self.server.url, "username": username, **settings})
        return config

    def flow(self, config, password=PASSWORD, **options):
        return SignIn(config, RequestManager(config), password, **options)

    def sign_in(self, config, password=PASSWORD):
        result = self.flow(config, password).start()
        self.assertIsNone(result, result)
        return config

    def key(self, config):
        return keys.unb64u(config.data["accountKey"], 32)

    def assert_no_login(self, config):
        for name in ("cookie", "accountKey", "accountKeyId", "hashed_password"):
            self.assertIsNone(config.data[name], name)
        self.assertEqual(config.data["password"], "")


class TestSigningIn(AccountCase):
    def test_the_first_device_makes_the_key_and_the_next_one_opens_it(self):
        self.server.add("lan", PASSWORD, v=2)
        one, two = self.sign_in(self.device("one")), self.sign_in(self.device("two"))
        self.assertEqual(self.key(one), self.key(two))
        self.assertEqual(one.data["accountKeyId"], self.server.accounts["lan"]["keyId"])
        self.assertEqual(AccountClient(one).protection(), (2, one.data["accountKeyId"]))
        self.assertTrue(all(form.startswith("v2.") for form in self.server.passwords_seen), "the fast form was sent")
        self.assertEqual((one.data["password"], one.data["hashed_password"]), ("", None))
        self.assertEqual(notes.of(one, "lan")["v"], 2)

    def test_accents_typed_on_another_keyboard(self):
        self.server.add("lan", PASSWORD, v=2)
        self.sign_in(self.device(), __import__("unicodedata").normalize("NFD", PASSWORD))

    def test_two_first_devices_at_once(self):
        self.server.add("lan", PASSWORD, v=2)
        devices = [self.device(name) for name in "abcd"]
        together, results = threading.Barrier(4), []
        make = SignIn._make

        def at_once(flow, *args):
            together.wait(10)
            return make(flow, *args)

        with mock.patch.object(SignIn, "_make", at_once):
            threads = [threading.Thread(target=lambda one=one: results.append(self.flow(one).start())) for one in devices]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(30)
        self.assertEqual(results, [None] * 4)
        self.assertEqual(len({self.key(one) for one in devices}), 1)

    def test_an_account_that_has_not_moved_goes_the_older_way(self):
        self.server.add("lan", PASSWORD)
        config = self.device()
        self.assertEqual(self.flow(config).start(), OLDER_WAY)
        self.assertEqual(self.server.passwords_seen, [])
        self.assertEqual(self.server.requests, [("GET", "/sign-in-parameters")])

    def test_an_older_server_too(self):
        self.server.add("lan", PASSWORD)
        self.server.older = "redirect"
        self.assertEqual(self.flow(self.device()).start(), OLDER_WAY)

    def test_a_wrong_password(self):
        self.server.add("lan", PASSWORD, v=2)
        config = self.device()
        failure = self.flow(config, "sai mat khau 1").start()
        self.assertEqual(failure.kind, "bad_credentials")
        self.assert_no_login(config)
        self.assertIsNone(notes.of(config, "lan"))

    def test_whatever_is_not_clear_sends_nothing(self):
        self.server.add("lan", PASSWORD)
        config = self.device()
        answers = [
            (404, "not_clipcascade"), (502, "server_error"), (200, "not_clipcascade"), (429, "asked_too_often")]
        for status, kind in answers:
            self.server.broken["/sign-in-parameters"] = status
            failure = self.flow(config).start()
            self.assertEqual(failure.kind, kind, status)
            for language in i18n.LANGUAGES:
                i18n.set_language(language)
                self.assertTrue(str(self.flow(config).start()))
            i18n.set_language("en")
        self.server.broken.clear()
        for settings in ({"v": 3}, {"v": True}, {"v": "1"}, {"v": 2}, {"v": 2, "salt": "A" * 22, "rounds": 1000}, [1]):
            with mock.patch.object(self.server, "_parameters", return_value=settings):
                self.assertIsInstance(self.flow(config).start(), LoginFailure, settings)
        config.data["server_url"] = "http://127.0.0.1:9"
        self.assertEqual(self.flow(config).start().kind, "refused")
        self.assertEqual(self.server.passwords_seen, [])

    def test_the_wait_for_wrong_proofs(self):
        self.server.add("lan", PASSWORD, v=2)
        config = self.device()
        with mock.patch.object(AccountClient, "open", side_effect=Refused("wait", 7)):
            failure = self.flow(config).start()
        self.assertEqual((failure.kind, str(failure)), ("wait", "Too many wrong tries. Try again in 7 min."))
        self.assert_no_login(config)
        self.assertEqual([one["user"] for one in self.server.sessions.values()].count("lan"), 0, "still signed in")

    def test_the_slow_part_runs_once_and_is_announced(self):
        self.server.add("lan", PASSWORD, v=2)
        calls = []
        real = keys.stretch

        def slow(*args):
            calls.append(args)
            self.assertFalse(flow.is_making_key)
            with mock.patch.object(sign_in.time, "monotonic", return_value=flow._making_since + 1.5):
                self.assertTrue(flow.is_making_key)
            return real(*args)

        flow = self.flow(self.device())
        with mock.patch.object(keys, "stretch", slow), \
                mock.patch.object(AccountClient, "open", side_effect=[Refused("wrongPassword"), None]):
            self.assertIsNone(flow.start())
        self.assertEqual(len(calls), 1, "it began again, but the settings were the same")
        self.assertIsNone(flow._password)
        self.assertIsNone(flow._stretched)


class TestAnotherAddress(AccountCase):
    """What stands in front of the server, or in its place."""

    def answering(self, answer):
        requests = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                status, headers, body = answer(self.path)
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_POST = do_GET

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        return f"http://127.0.0.1:{server.server_address[1]}", requests

    def ask(self, answer, url=lambda url: url):
        address, requests = self.answering(answer)
        config = self.device(server_url=url(address))
        try:
            return AccountClient(config).parameters(), config, requests
        except NoAnswer as error:
            return error.failure.kind, config, requests

    def test_a_hotel_page_is_no_older_server(self):
        page = b"<html><form><input name='room'></form></html>"
        for location in ("/login", "/login?next=x", "/welcome", "http://portal.example/login"):
            result, config, requests = self.ask(
                lambda path: (200, {}, page) if path.startswith("/login") else (302, {"Location": location}, b""))
            self.assertIsInstance(result, str, location)
            self.assertLessEqual(len(requests), 2)

    def test_an_older_server_under_a_path(self):
        form = b'<input type="hidden" name="_csrf" value="x"/>'
        url, config, requests = self.ask(
            lambda path: (200, {}, form) if path == "/clip/login" else (302, {"Location": "/clip/login;jsessionid=5"}, b""),
            lambda address: address + "/clip")
        self.assertIsNone(url)
        self.assertEqual(requests, ["/clip/sign-in-parameters?username=lan", "/clip/login"])

    def test_a_server_that_moved_is_offered_and_nothing_is_sent(self):
        result, config, _ = self.ask(
            lambda path: (302, {"Location": "https://new.example/clip/sign-in-parameters?username=lan"}, b""))
        self.assertEqual((result, config.data["server_url"]), ("moved", "https://new.example/clip"))

    def test_a_server_that_wants_https_gets_it(self):
        asked = []

        def request(method, url, **options):
            asked.append(url)
            answer = mock.Mock(status_code=200, headers={}, text="")
            if url.startswith("http://"):
                answer.status_code, answer.headers = 301, {"Location": url.replace("http:", "https:")}
            answer.json.return_value = {"v": 1}
            return answer

        config = self.device(server_url="http://clip.example.com", username="lan nguyễn&x")
        with mock.patch("account.client.requests.request", request):
            self.assertIsNone(AccountClient(config).parameters())
        self.assertEqual(config.data["server_url"], "https://clip.example.com")
        self.assertEqual(asked[1], "https://clip.example.com/sign-in-parameters?username=lan+nguy%E1%BB%85n%26x")

    def test_an_older_server_that_does_not_know_of_its_proxy(self):
        def request(method, url, **options):
            self.assertTrue(url.startswith("https://clip.example.com/"), url)
            if url.endswith("/login"):
                return mock.Mock(status_code=200, headers={}, text='<input name="_csrf" value="x">')
            return mock.Mock(status_code=302, headers={"Location": "http://clip.example.com/login"}, text="")

        with mock.patch("account.client.requests.request", request):
            self.assertIsNone(AccountClient(self.device(server_url="https://clip.example.com")).parameters())


class TestQuestions(AccountCase):
    def test_an_account_that_was_newer_before(self):
        """A server that says v 1 for an account this device knows as v 2: every time, and only with a clear yes."""
        self.server.add("lan", PASSWORD, v=2)
        config = self.sign_in(self.device())
        self.server.add("lan", PASSWORD)
        for answer, expected in ((None, CANCELLED), (False, CANCELLED), ("yes", CANCELLED), (True, OLDER_WAY), (None, CANCELLED)):
            flow = self.flow(config)
            self.assertEqual(flow.start(), Question("older_way"))
            self.assertEqual(flow.answer(answer), expected)
        self.assertTrue(all(form.startswith("v2.") for form in self.server.passwords_seen))

    def test_the_first_time_on_an_open_line(self):
        self.server.add("lan", PASSWORD)
        config = self.device()
        with mock.patch.object(sign_in, "is_open_line", return_value=True):
            flow = self.flow(config)
            self.assertEqual(flow.start(), Question("first_on_http"))
            self.assertEqual(self.server.passwords_seen, [])
            self.assertEqual(flow.answer(True), OLDER_WAY)
            notes.signed_in(config, 1)
            self.assertEqual(self.flow(config).start(), OLDER_WAY, "asked once more")

    def test_which_addresses_are_open_lines(self):
        for url in ("http://192.168.1.5:8080", "http://clip.example.com", "HTTP://10.0.0.1", "http://localhost.example.com"):
            self.assertTrue(sign_in.is_open_line(url), url)
        for url in ("https://clip.example.com", "http://localhost:8080", "http://127.0.0.1", "http://127.9.9.9:1", "http://[::1]:8080"):
            self.assertFalse(sign_in.is_open_line(url), url)

    def test_a_box_that_does_not_open(self):
        self.server.add("lan", PASSWORD, v=2)
        one = self.sign_in(self.device("one"))
        old = self.key(one)
        self.server.accounts["lan"]["wrapped"] = keys.wrap(bytes(32), keys.new_key())
        config = self.device("two")
        flow = self.flow(config)
        self.assertEqual(flow.start(), Question("new_key"))
        self.assertEqual(flow.answer(None), CANCELLED)
        self.assert_no_login(config)
        self.assertEqual([one["user"] for one in self.server.sessions.values() if one["user"]], ["lan"], "signed out again")
        flow = self.flow(config)
        flow.start()
        self.assertIsNone(flow.answer(True))
        self.assertNotEqual(self.key(config), old)
        with self.assertRaises(LoginEnded):
            AccountClient(one).protection()
        self.sign_in(one)
        self.assertEqual(self.key(one), self.key(config))
        self.assertEqual(notes.of(one, "lan")["replaced"], [ref.b64u(ref.key_id(old))])

    def restored(self):
        """A device that has seen the password changed, and a server put back to before that."""
        self.server.add("lan", PASSWORD, v=2)
        config = self.sign_in(self.device())
        backup = copy.deepcopy(self.server.accounts)
        self.server.add("lan", NEW, v=2)
        self.sign_in(config, NEW)
        self.server.put_back(backup)
        return config, backup["lan"]["keyId"]

    def test_a_key_that_a_backup_brought_back(self):
        config, old = self.restored()
        self.assertEqual(notes.of(config, "lan")["replaced"], [old])
        flow = self.flow(config)
        self.assertEqual(flow.start(), Question("new_password"))
        for password, word in (("ngắn", "short"), ("matkhau123456", "common"), (PASSWORD, "same"), ("\ud83d" * 12, "characters")):
            self.assertEqual(flow.answer(password), Question("new_password", error=word))
        self.assertIsNone(flow.answer("một mật khẩu khác"))
        self.assertNotIn(config.data["accountKeyId"], (old, None))
        self.assertEqual(AccountClient(config).protection(), (2, config.data["accountKeyId"]))
        self.sign_in(self.device("two"), "một mật khẩu khác")

    def test_not_wanting_a_new_password_signs_out(self):
        config, _ = self.restored()
        flow = self.flow(config)
        flow.start()
        self.assertEqual(flow.answer(None), CANCELLED)
        self.assert_no_login(config)
        flow = self.flow(config)
        flow.start()
        flow.cancel()  # The window was closed.
        self.assert_no_login(config)
        self.assertEqual([one["user"] for one in self.server.sessions.values() if one["user"]], [])

    def test_a_new_password_whose_answer_is_lost(self):
        config, _ = self.restored()
        self.server.loses.add("/update-password")
        flow = self.flow(config)
        flow.start()
        self.assertIsNone(flow.answer("một mật khẩu khác"), "the salt says that it was taken")
        self.assertEqual(self.server.requests.count(("PUT", "/update-password")), 1)

    def test_a_new_password_when_the_server_is_away(self):
        config, _ = self.restored()
        flow = self.flow(config)
        flow.start()
        self.server.broken.update({"/update-password": 502, "/sign-in-parameters": 502})
        question = flow.answer("một mật khẩu khác")
        self.assertEqual((question.kind, question.failure.kind), ("new_password", "server_error"))
        self.server.broken.clear()
        self.assertIsNone(flow.answer("một mật khẩu khác nữa"))
        self.sign_in(self.device("two"), "một mật khẩu khác nữa")

    def test_another_new_password_after_one_that_was_taken(self):
        config, _ = self.restored()
        flow = self.flow(config)
        flow.start()
        self.server.loses.add("/update-password")
        self.server.broken["/sign-in-parameters"] = 502
        self.assertEqual(flow.answer("một mật khẩu khác").kind, "new_password")
        self.server.broken.clear()
        self.assertEqual(flow.answer("một mật khẩu khác nữa").kind, "earlier_password")
        self.assert_no_login(config)
        self.sign_in(config, "một mật khẩu khác")

    def test_the_administrator_does_not_get_the_password_everybody_knows(self):
        self.server.add("admin", PASSWORD, v=2)
        config = self.sign_in(self.device(username="admin"))
        config.data["accountNotes"]["admin"]["replaced"] = [config.data["accountKeyId"]]
        with mock.patch.object(keys, "refuse_new_password", return_value=None):
            flow = self.flow(config)
            flow.start()
            self.assertEqual(flow.answer("admin123"), Question("new_password", error="common"))

    def test_the_password_is_changed_while_signing_in(self):
        self.server.add("lan", PASSWORD, v=2)
        real = AccountClient.open

        def late(client, proof):
            self.server.add("lan", NEW, v=2)
            self.server.end_sessions("lan")
            return real(client, proof)

        config = self.device()
        with mock.patch.object(AccountClient, "open", late):
            self.assertEqual(self.flow(config).start().kind, "bad_credentials")
        self.assert_no_login(config)


class TestProtection(AccountCase):
    def test_what_the_server_says(self):
        self.server.add("lan", PASSWORD)
        self.server.add("minh", PASSWORD, v=2)
        lan = self.device(cookie={"JSESSIONID": self.server.sign_in("lan")})
        minh = self.device(cookie={"JSESSIONID": self.server.sign_in("minh")})
        self.assertEqual(AccountClient(lan).protection(), (1, None))
        self.assertEqual(AccountClient(minh).protection(), (2, None))
        self.server.older = "missing"
        self.assertEqual(AccountClient(lan).protection(), OLDER_SERVER)
        self.server.older = "redirect"
        self.assertEqual(AccountClient(lan).protection(), OLDER_SERVER)
        self.server.older = None
        for status in (200, 500, 502, 403):
            self.server.broken["/account-protection"] = status
            with self.assertRaises(NoAnswer):
                AccountClient(lan).protection()
        self.server.broken = {"/server-mode": 502}
        self.server.older = "redirect"
        with self.assertRaises(NoAnswer):
            AccountClient(lan).protection()
        self.server.broken, self.server.older = {}, None
        self.server.sessions.clear()
        with self.assertRaises(LoginEnded):
            AccountClient(lan).protection()

    def test_the_sign_in_page_of_a_hotel_ends_nothing(self):
        config = self.device(cookie={"JSESSIONID": "x"})
        for location, ended in (("http://hotel.example/login?from=x", False), ("/login", True), (f"{self.server.url}/login", True)):
            def request(method, url, **options):
                answer = requests.Response()
                answer.status_code, answer.url, answer.headers["Location"] = 302, url, location
                return answer

            with mock.patch("account.client.requests.request", request), \
                    self.assertRaises(LoginEnded if ended else NoAnswer, msg=location):
                AccountClient(config).protection()

    def test_a_token_that_is_too_old_is_no_wrong_password(self):
        self.server.add("lan", PASSWORD, v=2)
        cookie = self.server.sign_in("lan")
        client = AccountClient(self.device(cookie={"JSESSIONID": cookie}))
        proof = self.server.accounts["lan"]["password"]
        self.assertIsNone(client.open(proof))
        self.server.sessions[cookie]["csrf"] = "another"
        self.assertIsNone(client.open(proof))
        with self.assertRaises(Refused) as caught:
            client.open("v2." + "A" * 43)
        self.assertEqual(caught.exception.reason, "wrongPassword")
        self.server.sessions.clear()
        with self.assertRaises(LoginEnded):
            client.open(proof)


class TestNotes(AccountCase):
    def test_a_key_counts_as_replaced_only_at_the_same_address(self):
        config = self.device(server_url="http://192.168.1.5:8080")
        notes.signed_in(config, 2, "A" * 11)
        config.data["server_url"] = "http://192.168.1.9:8080"
        notes.signed_in(config, 2, "B" * 11)
        self.assertEqual(notes.of(config, "lan")["replaced"], [])
        notes.signed_in(config, 2, "C" * 11)
        self.assertEqual(notes.of(config, "lan")["replaced"], ["B" * 11])
        notes.signed_in(config, 2, "C" * 11)
        self.assertEqual(notes.of(config, "lan")["replaced"], ["B" * 11])
        config.change_server_address("http://192.168.1.77:8080")
        notes.signed_in(config, 2, "D" * 11)
        self.assertEqual(notes.of(config, "lan")["replaced"], ["B" * 11, "C" * 11], "the same server, found again")
        config.data["server_url"] = "https://192.168.1.77:8080"
        notes.signed_in(config, 1)
        self.assertEqual(notes.of(config, " lan ")["v"], 2, "the highest there ever was")

    def test_they_stay_and_do_not_grow_for_ever(self):
        config = self.device()
        for number in range(30):
            notes.signed_in(config, 2, f"{number:011}")
        self.assertEqual(len(notes.of(config, "lan")["replaced"]), 20)
        for number in range(120):
            config.data["username"] = f"người {number}"
            notes.signed_in(config, 1)
        self.assertEqual(len(config.data["accountNotes"]), 100)
        self.assertIsNotNone(notes.of(config, "lan"), "one that has moved goes last")
        again = Config(file_name=config.file_name)
        again.load()
        self.assertEqual(again.data["accountNotes"], config.data["accountNotes"])
        self.assertIsNone(notes.of(config, "nobody"))

    def test_nonsense_in_the_file(self):
        for value in (None, [], {"lan": 5}, {"lan": {"v": 9}}, {"lan": {"v": 2, "replaced": "x"}}):
            config = self.device(accountNotes=value)
            self.assertEqual((notes.of(config, "lan") or {"replaced": []})["replaced"], [])
            notes.signed_in(config, 2, "A" * 11)
            self.assertEqual(notes.of(config, "lan")["v"], 2)


class TestSaving(AccountCase):
    LOGIN = {"accountKey": keys.b64u(bytes(32)), "accountKeyId": keys.key_id(bytes(32)), "cookie": {"JSESSIONID": "SECRET"},
             "csrf_token": "csrf"}

    def saved(self, config):
        with open(config.file_name) as source:
            return json.load(source)

    def reopened(self, config):
        again = Config(file_name=config.file_name)
        again.load()
        return again

    def test_in_the_store_and_in_the_file(self):
        for use_keyring in (True, False):
            config = self.device(f"keyring {use_keyring}", use_keyring=use_keyring, **self.LOGIN)
            config.data.update(hashed_password=b"old", password="old")
            self.assertTrue(config.save(commit_storage=True))
            again = self.reopened(config)
            for name, value in self.LOGIN.items():
                self.assertEqual(again.data[name], value)
            self.assertEqual((again.data["hashed_password"], again.data["password"]), (None, ""))
            self.assertTrue(again.save())
            self.assertEqual(self.reopened(again).data["cookie"], {"JSESSIONID": "SECRET"})
            text = json.dumps(self.saved(config))
            self.assertEqual("SECRET" in text, not use_keyring)
            self.assertEqual(self.LOGIN["accountKey"] in text, not use_keyring)
            again.data.update(Config.NO_LOGIN)
            self.assertTrue(again.save())
            self.assertIsNone(self.reopened(again).data["accountKey"])

    def test_an_older_version_finds_no_login(self):
        config = self.device(use_keyring=False, **self.LOGIN)
        config.save(commit_storage=True)
        saved = self.saved(config)
        self.assertEqual([saved[name] for name in ("cookie", "hashed_password", "password")], [None, None, ""])

    def test_an_older_version_that_signed_in_meanwhile_is_right(self):
        config = self.device(use_keyring=False, **self.LOGIN)
        config.save(commit_storage=True)
        changed = {**self.saved(config), "cookie": {"JSESSIONID": "newer"}, "hashed_password": "S0VZ"}
        with open(config.file_name, "w") as target:
            json.dump(changed, target)
        again = self.reopened(config)
        self.assertEqual((again.data["cookie"], again.data["hashed_password"]), ({"JSESSIONID": "newer"}, b"KEY"))
        self.assertIsNone(again.data["accountKey"])

    def test_a_login_without_such_a_key_is_saved_as_ever(self):
        config = self.device(use_keyring=False, cookie={"JSESSIONID": "x"}, hashed_password=b"KEY")
        config.save(commit_storage=True)
        self.assertFalse({"accountKey", "accountKeyId", "accountCookie"} & self.saved(config).keys())


if __name__ == "__main__":
    unittest.main()
