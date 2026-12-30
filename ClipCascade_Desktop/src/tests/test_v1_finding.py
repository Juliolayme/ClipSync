"""Finding the server at home, and never giving the sign-in to another one. See docs/v1/GROUP3.md."""
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import v1_support

v1_support.ensure_crypto()

try:
    import websocket  # noqa: F401
    from cryptography.hazmat.primitives.asymmetric import ec  # noqa: F401
except ImportError:
    if v1_support.REAL_DEPS:
        raise
    raise unittest.SkipTest("needs websocket-client and cryptography")

from core.config import Config  # noqa: E402
from fake_home import Device, HomeServer, Key, Relay, home_network  # noqa: E402
from files.signaling import SignalConnection  # noqa: E402
from finding import home_server, identity, search  # noqa: E402
from link.client import LinkClient, LinkError  # noqa: E402
from utils import transport_manager  # noqa: E402
from utils.request_manager import RequestManager  # noqa: E402

VECTORS = json.loads((Path(__file__).resolve().parents[3] / "docs" / "v1" / "find_vectors.json").read_text(encoding="utf-8"))


class TestSharedVectors(unittest.TestCase):
    def test_proofs(self):
        for case in VECTORS["proofs"]:
            proven = identity.proven_id(case["answer"], VECTORS["nonce"], VECTORS["address"])
            self.assertEqual(proven == VECTORS["id"], case["proves"], case["what"])

    def test_answers(self):
        for case in VECTORS["answers"]:
            found = search.read_answer(case["text"].encode(), VECTORS["nonce"])
            means = case["means"]
            self.assertEqual(found, means and (means["name"], means["id"], means["port"], means["https"]), case["what"])

    def test_which_servers_can_move(self):
        for url, can in VECTORS["homeServers"]:
            self.assertEqual(identity.is_home_server(url), can, url)

    def test_a_question_says_nothing_about_who_asks(self):
        nonce = search.new_nonce()
        asked = search.question(nonce)
        self.assertEqual(len(asked), 256)
        self.assertEqual(set(json.loads(asked)), {"q", "v", "n", "pad"})
        self.assertNotEqual(nonce, search.new_nonce())


class HomeCase(unittest.TestCase):
    prefix = 8

    def setUp(self):
        network = home_network(self.prefix)
        self.network = network.__enter__()
        self.addCleanup(network.__exit__, None, None, None)

    def add(self, device):
        self.addCleanup(device.stop)
        self.network.devices.append(device)
        return device

    def remove(self, device):
        self.network.devices.remove(device)
        device.stop()
        device.stop = lambda: None


class TestLookingAround(HomeCase):
    prefix = 29  # 127.0.0.1 to 127.0.0.6

    def test_only_servers_that_prove_themselves_are_offered(self):
        real = self.add(HomeServer("127.0.0.2", Key()))
        other = self.add(HomeServer("127.0.0.3", Key(), name="Máy \u202elạ\n"))
        relay = self.add(Relay("127.0.0.4", real))
        self.add(Device("127.0.0.5").announce("Máy của Lan", real.key.id))
        self.add(HomeServer("127.0.0.9", Key(), name="From another network"))
        found = {server["url"]: server for server in home_server.servers_nearby(real.key.id)}
        self.assertEqual(set(found), {real.url, other.url})
        self.assertEqual(found[real.url], {"name": "Máy của Lan", "url": real.url, "id": real.key.id, "known": True})
        self.assertEqual((found[other.url]["name"], found[other.url]["known"]), ("Máy lạ", False))
        self.assertTrue(relay.passed_on, "the attack was not tried")
        for device in self.network.devices:
            self.assertEqual(device.secrets, [])

    def test_https_is_offered_but_is_never_the_known_one_without_proof(self):
        key = Key()
        liar = self.add(Device("127.0.0.2").announce("Máy của Lan", key.id, https=True))
        found = list(home_server.servers_nearby(key.id))
        self.assertEqual([(server["url"], server["known"]) for server in found], [(f"https://127.0.0.2:{liar.port}", False)])

    def test_this_computer_is_called_localhost(self):
        server = self.add(HomeServer("127.0.0.1", Key()))
        self.assertEqual([found["url"] for found in home_server.servers_nearby("")], [f"http://localhost:{server.port}"])

    def test_a_flood_of_answers_ends(self):
        flood = self.add(Device("127.0.0.2"))
        flood.answers = lambda nonce: [b"x" * 2000, b"{", b"[" * 1000, *(
            {"a": "clipcascade", "v": 1, "n": nonce, "name": "x", "id": "i" * 43, "port": port, "https": False}
            for port in range(1, 200))]
        with mock.patch.object(identity, "ask_who", side_effect=identity.Unreachable) as ask:
            self.assertEqual(list(home_server.servers_nearby("")), [])
            self.assertEqual(ask.call_count, search.MAX_ANSWERS)
            self.assertIsNone(home_server.find_again("i" * 43, "", "http://192.168.1.2:8080"))

    def test_old_answers_and_no_network(self):
        old = self.add(Device("127.0.0.2"))
        old.answers = lambda nonce: [{"a": "clipcascade", "v": 1, "n": search.new_nonce(), "name": "x", "id": "i" * 43,
                                      "port": 80, "https": False}]
        self.assertEqual(list(search.look_around()), [])
        self.network.networks.clear()
        self.assertEqual(list(search.look_around()), [])
        self.assertGreater(len(self.network.questions), 0)

    def test_the_real_list_of_networks(self):
        # Whatever this computer has, no loopback, no public address and nothing without a broadcast address.
        with mock.patch.object(search, "_HOME", search._HOME[:3]):
            for own in v1_real_home_networks():
                self.assertTrue(search.is_home_address(str(own.ip)), own)
                self.assertLessEqual(own.network.prefixlen, 30)


v1_real_home_networks = search.home_networks  # Before home_network() takes its place.


class TestAsking(HomeCase):
    def test_what_is_no_proof(self):
        class Odd(Device):
            def answer(self, path, headers):
                return self.says

        odd = self.add(Odd("127.0.0.2"))
        for says in ((200, b"", {}), (200, b"[" * 4000, {}), (200, b"x" * 100_000, {}), (404, b"", {}), (401, b"{}", {}),
                     (200, b"\xff\xfe", {}), (302, b"", {"Location": "http://127.0.0.3/"}), (200, b"null", {}),
                     (200, b"abc", {"Content-Encoding": "gzip"})):
            odd.says = says
            with self.assertRaises(identity.NotProven, msg=str(says)[:60]):
                identity.ask_who(odd.url)
        for status in (500, 503, 429):
            odd.says = (status, b"", {})
            with self.assertRaises(identity.Unreachable):
                identity.ask_who(odd.url)

    def test_somebody_who_never_finishes_does_not_hold_the_app(self):
        """A byte now and then keeps every ordinary time limit from running out, also in the first line and the headers."""
        import socket
        for begins, more, pause in (
                (b"HTTP/1.1 200 OK\r\n\r\n", b"x", 0.05), (b"HTTP/1.1 200 OK\r\nX: ", b"x", 0.05), (b"", b"x", 0.05),
                (b"HTTP/1.1 200 OK\r\n", b"X: y\r\n" * 500, 0), (b"HTTP/1.1 200 OK\r\n\r\n", b"x" * 4096, 0)):
            sent = []
            with self.subTest(begins=begins, pause=pause), socket.create_server(("127.0.0.2", 0)) as listener:
                def drip():
                    connection, _ = listener.accept()
                    with connection:
                        try:
                            connection.sendall(begins)
                            while sum(sent) < 100_000_000:
                                connection.sendall(more)
                                sent.append(len(more))
                                time.sleep(pause)
                        except OSError:
                            pass

                stranger = threading.Thread(target=drip, daemon=True)
                stranger.start()
                started = time.monotonic()
                with mock.patch.object(identity, "TIMEOUT_SEC", 0.5), self.assertRaises(ConnectionError):
                    identity.ask_who(f"http://127.0.0.2:{listener.getsockname()[1]}")
                self.assertLess(time.monotonic() - started, 2)
                stranger.join(5)
                self.assertLess(sum(sent), 20_000_000)


class TestMoving(HomeCase):
    """The app's own code for connecting, with everything else that brings the cookie to the server."""

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.file = os.path.join(folder.name, "DATA")
        self.config = Config(file_name=self.file)
        notifier = mock.patch.object(transport_manager, "NotificationManager")
        self.notify = notifier.start().return_value.notify
        self.addCleanup(notifier.stop)
        self.clock = 1000.0
        # Only what decides when to look. The rest needs the real time.
        self.home_time = mock.patch.object(home_server, "time", mock.Mock(monotonic=lambda: self.clock))
        self.home_time.start()
        self.addCleanup(self.home_time.stop)
        self.stomp = mock.Mock(is_connected=True, connect=lambda: (True, ""))

    def signed_in(self, url, **values):
        self.config.data.update(server_url=url, username="lan", cookie={"JSESSIONID": "good"}, use_keyring=False,
                                cipher_enabled=False, **values)
        self.assertTrue(self.config.save(commit_storage=True))
        self.manager = transport_manager.TransportManager(self.config, RequestManager(self.config), self.stomp, mock.Mock())
        result = self.manager.connect()
        self.manager.is_login_phase = False
        self.assertTrue(result[0], result)
        self.assertTrue(self.config.save())

    def saved(self):
        config = Config(file_name=self.file)
        config.load()
        return config.data

    def told(self):
        return [call.kwargs["title"] for call in self.notify.call_args_list]

    def pass_time(self, seconds):
        self.clock += seconds

    def test_finds_it_again_and_gives_nothing_to_the_stranger_at_the_old_address(self):
        key = Key()
        old = self.add(HomeServer("127.0.0.2", key))
        self.signed_in(old.url)
        self.assertEqual(self.config.data["server_id"], key.id)
        self.assertEqual(self.saved()["server_id"], key.id)

        self.remove(old)
        stranger = self.add(Device("127.0.0.2", old.port))
        relay_target = self.add(HomeServer("127.0.0.3", key))
        relay = self.add(Relay("127.0.0.4", relay_target))

        self.assertFalse(self.manager.connect()[0])
        self.assertTrue(self.manager.retrying_can_help)
        self.pass_time(19)
        self.assertFalse(self.manager.connect()[0])
        self.assertEqual(self.network.questions, [], "too early")
        self.others_try_too()

        self.pass_time(2)
        self.assertTrue(self.manager.connect()[0])
        self.assertEqual(self.config.data["server_url"], relay_target.url)
        self.assertEqual(self.config.data["websocket_url"], relay_target.url.replace("http", "ws") + "/clipsocket")
        saved = self.saved()
        self.assertEqual((saved["server_url"], saved["server_url_before"], saved["cookie"]),
                         (relay_target.url, old.url, {"JSESSIONID": "good"}))
        self.assertTrue(relay_target.secrets, "the real one gets the cookie")
        for stranger_ in (stranger, relay):
            self.assertEqual(stranger_.secrets, [])
            self.assertLessEqual(set(stranger_.requests), {"/server-identity"})
        self.assertEqual(self.told(), ["Your server was found again"])

        # Back at the old address, for example after the router has restarted once more. No question is needed.
        asked = len(self.network.questions)
        self.remove(relay_target)
        self.remove(stranger)
        back = self.add(HomeServer("127.0.0.2", key, old.port))
        self.pass_time(1)
        self.assertFalse(self.manager.connect()[0])
        self.pass_time(21)
        self.assertTrue(self.manager.connect()[0])
        self.assertEqual((self.config.data["server_url"], len(self.network.questions)), (back.url, asked))

    def test_an_address_next_to_the_last_one_comes_first(self):
        """On the server's own computer the network of Hyper-V answers as well, and often sooner."""
        answers = [search.Answer("Nhà", "me", url) for url in (
            "http://172.25.128.1:8080", "http://192.168.1.7:8080", "https://192.168.1.7:8080")]
        with mock.patch.object(home_server, "look_around", lambda: iter(answers)), \
                mock.patch.object(identity, "ask_who", lambda url: "me"):
            for last, expected in (("http://192.168.1.5:8080", answers[1].url), ("http://10.0.0.5:8080", None)):
                found = home_server.find_again("me", "", last)
                self.assertIn(found, [expected] if expected else [answer.url for answer in answers[:2]])

    def test_a_stranger_who_takes_over_at_once_gets_nothing_either(self):
        """The proof of a moment ago says nothing about who is there now."""
        old = self.add(HomeServer("127.0.0.2", Key()))
        self.signed_in(old.url)
        self.assertTrue(self.manager.connect()[0])
        self.remove(old)
        stranger = self.add(Device("127.0.0.2", old.port))
        self.others_try_too()
        self.assertFalse(self.manager.connect()[0])
        self.assertEqual((stranger.secrets, set(stranger.requests)), ([], {"/server-identity"}))

    def test_a_server_that_goes_in_the_middle_of_connecting(self):
        """Each request asks for itself, also the later ones of one attempt."""
        old = self.add(HomeServer("127.0.0.2", Key()))
        self.signed_in(old.url)

        def take_over(answered):
            real = old.answer

            def answer(path, headers):
                if path == answered:
                    old.key = None  # Whoever is there from now on cannot prove it.
                return real(path, headers)
            return answer

        old.answer = take_over("/server-mode")
        old.secrets.clear()
        self.assertFalse(self.manager.connect()[0])
        self.assertEqual([path for path, _, _ in old.secrets], ["/server-mode"])

    def test_both_ways_of_syncing_ask_right_before_the_connection(self):
        """Cleaning up before it can take a minute and more."""
        from p2p.p2p_manager import P2PManager
        from stomp_ws.stomp_manager import STOMPManager
        old = self.add(HomeServer("127.0.0.2", Key()))
        self.signed_in(old.url)
        old.key = None  # As if another device were there now.
        old.secrets.clear()
        old.requests.clear()
        self.config.data["websocket_url"] = old.url.replace("http", "ws") + "/clipsocket"
        for kind in P2PManager, STOMPManager:
            with self.subTest(kind.__name__):
                manager = mock.Mock(is_connected=False, disconnected=False, client=None, ws_client=None,
                                    config=self.config, _disconnect_future=None)
                self.assertFalse(kind._connect_once(manager)[0])
        self.assertEqual((old.secrets, set(old.requests)), ([], {"/server-identity"}))

    def others_try_too(self):
        """Files, signing out, adding a phone and the list of receivers."""
        signals = SignalConnection(self.config, lambda: ("a", "linux"), None, None, lambda: None)
        with self.assertRaises(ConnectionError):
            signals._ask_server()
        with self.assertRaises(ConnectionError):
            signals._stay_connected()
        manager = RequestManager(self.config)
        manager.logout()
        self.assertIsNone(manager.binary_recipients())
        with self.assertRaises(LinkError) as refused:
            LinkClient(self.config).check()
        self.assertEqual(refused.exception.reason, "connection")

    def test_only_a_relay_is_there(self):
        """The real one is gone from its old address and does not hear the question. The relay can still ask it."""
        key = Key()
        old = self.add(HomeServer("127.0.0.2", key))
        self.signed_in(old.url)
        self.remove(old)
        real = self.add(HomeServer("127.0.0.3", key))
        real.answers = None
        relay = self.add(Relay("127.0.0.4", real))
        self.pass_time(0)
        for _ in range(5):
            self.assertFalse(self.manager.connect()[0])
            self.pass_time(400)
        self.assertGreaterEqual(relay.passed_on, 2)
        self.assertEqual((relay.secrets, self.config.data["server_url"]), ([], old.url))

    def test_when_it_looks(self):
        old = self.add(HomeServer("127.0.0.2", Key()))
        self.signed_in(old.url)
        self.remove(old)
        self.pass_time(0)
        start, looked = self.clock, []
        # Windows takes two seconds to say that nobody listens, and this asks some hundred times.
        with mock.patch.object(home_server, "find_again", side_effect=lambda *_: looked.append(self.clock - start)), \
                mock.patch.object(identity, "ask_who", side_effect=identity.Unreachable("refused")):
            def run(seconds):
                for _ in range(seconds // 10):
                    self.assertFalse(self.manager.connect()[0])
                    self.pass_time(10)

            run(3000)
            self.assertEqual(looked, [20, 60, 120, 300, 1200, 2100])
            looked.clear()
            self.network.networks[:] = [search.ipaddress.ip_interface("127.0.0.7/8")]
            run(100)
            self.assertEqual(looked, [3000], "another network")
            looked.clear()
            self.network.networks.clear()
            run(2000)
            self.assertEqual(looked, [], "no network at home")
        self.assertEqual(self.told(), [], "nobody else answers there")

    def test_a_change_of_networks_is_not_missed(self):
        old = self.add(HomeServer("127.0.0.2", Key()))
        self.signed_in(old.url)
        self.remove(old)
        self.pass_time(0)
        looked = []
        with mock.patch.object(home_server, "find_again", side_effect=lambda *_: looked.append(self.clock)):
            self.manager.connect()
            for ip in ("127.0.0.7/8", "127.0.0.8/8", "127.0.0.8/8", "127.0.0.8/8"):  # Twice within seconds.
                self.network.networks[:] = [search.ipaddress.ip_interface(ip)]
                self.pass_time(4)
                self.manager.connect()
        self.assertEqual(looked, [1004, 1016])

    def test_a_server_set_up_anew_needs_a_new_sign_in(self):
        old = self.add(HomeServer("127.0.0.2", Key()))
        self.signed_in(old.url)
        self.remove(old)
        new = self.add(HomeServer("127.0.0.2", Key(), old.port))
        self.pass_time(0)
        for _ in range(4):
            self.assertFalse(self.manager.connect()[0])
            self.pass_time(30)
        self.assertEqual(new.secrets, [])
        self.assertEqual(self.told(), ["Your server is not at its address"])

        home_server.forget(self.config)  # What signing in does first.
        self.assertTrue(self.manager.connect()[0])
        self.assertEqual(self.config.data["server_id"], new.key.id)

    def test_the_password_needs_a_second_yes_for_another_server_at_the_same_address(self):
        """Or a stranger at the old address only has to wait until somebody signs in again."""
        from core.application import Application

        old = self.add(HomeServer("127.0.0.2", Key()))
        self.signed_in(old.url)
        self.remove(old)
        app = mock.Mock(config=self.config, spec=["config", "_sign_in"])
        app._sign_in.return_value = None

        def sign_in(url=old.url):
            self.config.data.update(server_url=url, password="x")
            return Application._sign_in_with_form_data(app)

        self.assertEqual(sign_in().kind, "refused")
        with mock.patch.object(identity, "ask_who", side_effect=identity.Unreachable("HTTP 503")):
            self.assertEqual(sign_in().kind, "server_error", "it could show its sign-in page a moment later")
        app._sign_in.assert_not_called()
        for make in (lambda: HomeServer("127.0.0.2", Key(), old.port), lambda: Device("127.0.0.2", old.port)):
            stranger = self.add(make())
            self.config.data.update(server_id=old.key.id, server_known_at=old.url)
            app._sign_in.reset_mock()
            self.assertEqual(sign_in().kind, "other_server")
            app._sign_in.assert_not_called()
            self.assertEqual((stranger.secrets, self.config.data["password"]), ([], "x"))
            self.assertIsNone(sign_in())
            app._sign_in.assert_called_once_with("x")
            self.remove(stranger)
        self.add(HomeServer("127.0.0.2", old.key, old.port))
        self.config.data.update(server_id="", server_known_at=old.url)
        self.assertIsNone(sign_in(), "the same one again")
        self.assertEqual(self.config.data["server_id"], old.key.id, "what follows while signing in asks again each time")

    def test_choosing_another_server_is_no_false_alarm(self):
        """The form writes the new address down before anything else happens. That is not where the known server was."""
        from core.application import Application

        old = self.add(HomeServer("127.0.0.2", Key()))
        self.signed_in(old.url)
        another = self.add(HomeServer("127.0.0.3", Key()))
        app = mock.Mock(config=self.config, spec=["config", "_sign_in"])
        app._sign_in.return_value = None
        self.config.data.update(server_url=another.url, password="x")
        self.assertIsNone(Application._sign_in_with_form_data(app))
        app._sign_in.assert_called_once_with("x")
        self.assertEqual((self.config.data["server_id"], self.config.data["server_known_at"]), ("", old.url))

    def test_a_server_that_goes_while_signing_in_gets_no_password(self):
        from core.application import Application

        server = self.add(HomeServer("127.0.0.2", Key()))
        self.signed_in(server.url)
        self.config.data["password"] = "x"
        real = server.answer

        def answer(path, headers):
            if path == "/login":
                server.key = None  # Whoever is there from now on cannot prove it.
                return 200, b'<form><input name="_csrf" value="abc"></form>', {}
            return real(path, headers)

        server.answer = answer
        server.secrets.clear()
        app = mock.Mock(config=self.config, request_manager=RequestManager(self.config), spec=["config", "request_manager", "_sign_in"])
        app._sign_in = lambda raw: Application._sign_in(app, raw)
        self.assertIsNotNone(Application._sign_in_with_form_data(app))
        self.assertIn("/login", server.requests)
        self.assertEqual(server.secrets, [])

    def test_older_servers_and_other_addresses_stay_as_they_were(self):
        server = self.add(HomeServer("127.0.0.2", None))
        self.signed_in(server.url)
        self.assertEqual(self.config.data["server_id"], "")
        self.remove(server)
        for _ in range(4):
            self.pass_time(400)
            self.assertFalse(self.manager.connect()[0])
        self.assertEqual(self.network.questions, [])
        for url in ("https://192.168.1.20:8443", "http://may-lan:8080", "https://clip.example.com"):
            self.config.data.update(server_url=url, server_id=Key().id)
            self.assertEqual(identity.require(self.config), url)

    def test_a_sign_in_that_is_not_saved_stays_so(self):
        key = Key()
        old = self.add(HomeServer("127.0.0.2", key))
        self.signed_in(old.url)
        self.config.data["cookie"] = {"JSESSIONID": "good", "other": "1"}  # A newer one, which the person did not keep.
        self.remove(old)
        new = self.add(HomeServer("127.0.0.3", key))
        self.pass_time(0)
        self.manager.connect()
        self.pass_time(30)
        self.assertTrue(self.manager.connect()[0])
        self.assertEqual(self.config.data["server_url"], new.url)
        self.assertEqual((self.saved()["server_url"], self.saved()["cookie"]), (old.url, {"JSESSIONID": "good"}))

    def test_signing_out_while_it_looks(self):
        key = Key()
        old = self.add(HomeServer("127.0.0.2", key))
        self.signed_in(old.url)
        self.remove(old)
        self.pass_time(0)
        self.manager.connect()
        self.pass_time(30)

        def find(*_):
            home_server.forget(self.config)
            return "http://127.0.0.3:1"

        with mock.patch.object(home_server, "find_again", side_effect=find):
            self.assertFalse(self.manager.connect()[0])
        self.assertEqual((self.config.data["server_url"], self.config.data["server_known"]), (old.url, key.id))


if __name__ == "__main__":
    unittest.main()
