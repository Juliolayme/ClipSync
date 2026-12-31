"""Moving an account to a key of its own: the requests, what a lost answer means, and what runs meanwhile (docs/v1/KEYS.md, section 8)."""
import io
import logging
import threading
import types
import unittest
from contextlib import redirect_stdout
from unittest import mock

from test_v1_account import NEW, PASSWORD, AccountCase

from account import keys, moving, notes  # noqa: E402
from account.client import AccountClient, LoginEnded, NoAnswer  # noqa: E402
from account.moving import Mover, check_fields  # noqa: E402
from account.panel import AccountPanel  # noqa: E402
from utils import transport_manager  # noqa: E402
from utils.request_manager import RequestManager  # noqa: E402
from utils.transport_manager import CHANGED, SERVER_OLDER, SIGNED_OUT, TransportManager  # noqa: E402


class MovingCase(AccountCase):
    def signed_in(self, name="one", username="lan"):
        """A device of an account without a key of its own."""
        config = self.device(name, username, cookie={"JSESSIONID": self.server.sign_in(username)}, hashed_password=b"old")
        self.taken = []

        def take_over(account_key, kid, cookie):
            self.taken.append((account_key, kid))
            config.data.update(accountKey=keys.b64u(account_key), accountKeyId=kid, cookie=cookie, hashed_password=None)

        config.mover = Mover(config, RequestManager(config), take_over)
        return config

    def works(self, config):
        self.assertEqual(AccountClient(config).protection(), (2, config.data["accountKeyId"]))
        other = self.sign_in(self.device("another device"), NEW)
        self.assertEqual(self.key(other), self.key(config))


class TestMoving(MovingCase):
    def setUp(self):
        super().setUp()
        self.server.add("lan", PASSWORD)

    def test_it_moves(self):
        config, other = self.signed_in(), self.signed_in("two")
        self.assertEqual(config.mover.move(PASSWORD, NEW), {"state": "done"})
        self.works(config)
        with self.assertRaises(LoginEnded):
            AccountClient(other).protection()
        self.assertIsNone(config.mover._attempt)

    def test_the_fields(self):
        for current, new, again, expected in (
                ("", NEW, NEW, ("current", "missing")), (PASSWORD, "ngắn", "ngắn", ("new", "short")),
                (PASSWORD, PASSWORD, PASSWORD, ("new", "same")), (PASSWORD, NEW, NEW + " ", ("again", "different")),
                (PASSWORD, "Matkhau123456", "Matkhau123456", ("new", "common")), (PASSWORD, NEW, NEW, None)):
            self.assertEqual(check_fields(current, new, again), expected)
        config = self.signed_in()
        self.assertEqual(config.mover.move(PASSWORD, PASSWORD), {"state": "field", "field": "new", "error": "same"})
        self.assertEqual(self.server.requests, [])

    def test_the_wrong_present_password_and_then_the_right_one(self):
        config = self.signed_in()
        with mock.patch.object(keys, "stretch", side_effect=keys.stretch) as stretch:
            self.assertEqual(config.mover.move("sai mật khẩu", NEW), {"state": "field", "field": "current", "error": "wrong"})
            self.assertEqual(config.mover.move(PASSWORD, NEW), {"state": "done"})
        self.assertEqual(stretch.call_count, 1, "nothing slow is done twice for the same new password")

    def test_too_many_wrong_ones(self):
        config = self.signed_in()
        for _ in range(5):
            result = config.mover.move("sai mật khẩu", NEW)
        self.assertEqual(result, {"state": "failed", "text": "Too many wrong tries. Try again in 15 min."})
        self.assertFalse(self.server.has_moved("lan"))

    def test_a_lost_answer(self):
        config = self.signed_in()
        before = config.data["cookie"]
        self.server.loses.add("/account-key/move")
        self.assertEqual(config.mover.move(PASSWORD, NEW), {"state": "done"})
        self.assertEqual(self.server.requests.count(("POST", "/account-key/move")), 1)
        self.assertNotEqual(config.data["cookie"], before)
        self.assertNotIn(before["JSESSIONID"], self.server.sessions, "the session of before is left behind")
        self.works(config)

    def test_a_lost_answer_and_then_no_network(self):
        config = self.signed_in()
        self.server.loses.add("/account-key/move")
        self.server.broken["/sign-in-parameters"] = 502
        self.assertEqual(config.mover.move(PASSWORD, NEW), {"state": "unknown"})
        self.assertEqual(self.taken, [])
        self.assertEqual(config.mover.ask_again(), {"state": "unknown"})
        config.mover.forget()  # The window was closed. What is needed to find out stays.
        self.server.broken.clear()
        self.assertEqual(config.mover.ask_again(), {"state": "done"})
        self.works(config)

    def test_another_password_after_an_unknown_end_does_not_get_in_the_way(self):
        config = self.signed_in()
        self.server.loses.add("/account-key/move")
        self.server.broken["/sign-in-parameters"] = 502
        config.mover.move(PASSWORD, NEW)
        self.server.broken.clear()
        # The person has to hear which of the two passwords is the right one now.
        self.assertEqual(config.mover.move(PASSWORD, "một mật khẩu khác"), {"state": "done", "earlier": True})
        self.assertIsNone(config.mover._attempt)
        self.works(config)  # With the first one, which the server had taken.

    def test_it_never_got_there(self):
        config = self.signed_in()
        self.server.broken["/account-key/move"] = 502
        result = config.mover.move(PASSWORD, NEW)
        self.assertEqual(result["state"], "failed")
        self.assertIn("502", result["text"])
        attempt = config.mover._attempt
        self.server.broken.clear()
        self.assertEqual(config.mover.move(PASSWORD, NEW), {"state": "done"})
        self.assertEqual(self.server.accounts["lan"]["salt"], attempt.salt, "the same salt, key and M as before")
        self.assertEqual(self.taken[0][0], attempt.account_key)

    def test_two_at_once(self):
        one, two = self.signed_in("one"), self.signed_in("two")
        start, results = threading.Barrier(2), {}
        real = AccountClient.move

        def together(client, *args):
            start.wait(10)
            return real(client, *args)

        with mock.patch.object(AccountClient, "move", together):
            threads = [threading.Thread(target=lambda name=name, config=config, new=new: results.update(
                {name: config.mover.move(PASSWORD, new)["state"]}))
                for name, config, new in (("one", one, NEW), ("two", two, "một mật khẩu khác"))]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(30)
        self.assertEqual(sorted(results.values()), ["done", "elsewhere"])

    def test_the_session_ended_meanwhile(self):
        config = self.signed_in()
        self.server.sessions.clear()
        result = config.mover.move(PASSWORD, NEW)
        self.assertEqual(result["state"], "failed")
        self.assertIn("signed out", result["text"])

    def test_moved_already(self):
        config = self.signed_in()
        self.server.add("lan", NEW, v=2)
        self.assertEqual(config.mover.move(PASSWORD, "một mật khẩu khác"), {"state": "elsewhere"})

    def test_nothing_secret_in_the_log(self):
        config = self.signed_in()
        self.server.loses.add("/account-key/move")
        output = io.StringIO()
        handler = logging.StreamHandler(output)
        logging.getLogger().addHandler(handler)
        self.addCleanup(logging.getLogger().removeHandler, handler)
        level = logging.getLogger().level
        logging.getLogger().setLevel(logging.DEBUG)
        self.addCleanup(logging.getLogger().setLevel, level)
        config.mover.move("sai mật khẩu", NEW)
        config.mover.move(PASSWORD, NEW)
        self.sign_in(self.device("two"), NEW)
        text = output.getvalue()
        self.assertTrue(text)
        for secret in (PASSWORD, NEW, "sai mật", config.data["accountKey"], self.server.accounts["lan"]["password"],
                       self.server.accounts["lan"]["password"][3:], self.server.accounts["lan"]["wrapped"],
                       self.server.accounts["lan"]["salt"]):
            self.assertNotIn(secret, text)


class TestPanel(unittest.TestCase):
    def test_what_the_window_may_ask(self):
        mover, told, again = mock.Mock(), [], []
        panel = AccountPanel(mover, lambda: told.append(True))
        panel.on_sign_in_again = lambda: again.append(True)
        mover.move.return_value = {"state": "field", "field": "new", "error": "short"}
        self.assertEqual(panel._answer({"op": "move", "current": "a", "new": "b"})["state"], "field")
        mover.move.assert_called_once_with("a", "b")
        self.assertEqual(told, [])
        mover.ask_again.return_value = {"state": "done"}
        panel._answer({"op": "ask_again"})
        self.assertEqual(told, [True], "the window is gone, so a notification says it")
        panel._answer({"op": "sign_in"})
        self.assertEqual(again, [True])
        with self.assertRaises(ValueError):
            panel._answer({"op": "log out"})
        panel._window_closed()
        mover.forget.assert_called_once_with()


class TestEveryConnection(MovingCase):
    """The table "At every connection" of section 6."""

    def setUp(self):
        super().setUp()
        self.stomp = mock.Mock(is_connected=False, connect=mock.Mock(side_effect=self.connected))
        self.p2p = mock.Mock()
        self.p2p.leave_peers.return_value = None
        notifier = mock.patch.object(transport_manager, "NotificationManager")
        self.notify = notifier.start().return_value.notify
        self.addCleanup(notifier.stop)

    def connected(self):
        self.stomp.is_connected = True
        return True, ""

    def transport(self, config, login_phase=False):
        manager = TransportManager(config, RequestManager(config), self.stomp, self.p2p)
        manager.is_login_phase = login_phase
        manager.stops = []
        manager.on_stopped = lambda: manager.stops.append(self.p2p.leave_peers.call_count)
        return manager

    def moved(self):
        self.server.add("lan", PASSWORD, v=2)
        return self.sign_in(self.device())

    def stopped(self, manager, reason):
        self.assertFalse(manager.connect()[0])
        self.assertEqual((manager.stopped_for, manager.sign_in_needed), (reason, True))
        self.stomp.connect.assert_not_called()
        self.assertEqual(manager.stops, [1], "direct connections are closed before anything else")
        self.assertFalse(manager.connect()[0])
        self.notify.assert_called_once()
        self.assertFalse(manager.can_move)

    def test_an_account_that_could_move(self):
        self.server.add("lan", PASSWORD)
        manager = self.transport(self.signed_in())
        self.assertTrue(manager.connect()[0])
        self.assertTrue(manager.can_move)
        self.server.older = "missing"
        self.stomp.is_connected = False
        self.assertTrue(manager.connect()[0], "an older server")
        self.assertFalse(manager.can_move)

    def test_moved_on_another_device(self):
        self.server.add("lan", PASSWORD)
        config = self.signed_in()
        self.server.add("lan", NEW, v=2)
        self.stopped(self.transport(config), CHANGED)

    def test_the_right_key(self):
        manager = self.transport(self.moved())
        self.assertTrue(manager.connect()[0])
        self.assertFalse(manager.can_move)
        self.notify.assert_not_called()

    def test_another_key_or_none_or_an_older_account(self):
        for change in (lambda account: account.update(keyId="A" * 10 + "A"), lambda account: account.update(keyId=None),
                       lambda account: account.pop("salt")):
            config = self.moved()
            config.save(commit_storage=True)
            change(self.server.accounts["lan"])
            self.stopped(self.transport(config), CHANGED)
            for name in ("accountKey", "accountKeyId", "cookie"):
                self.assertIsNone(config.data[name], "the login has ended, so its key goes")
            again = type(config)(file_name=config.file_name)
            again.load()
            self.assertEqual((again.data["accountKey"], again.data["cookie"], again.data["login_ended"]), (None, None, CHANGED))
            self.assertEqual([one for one in self.server.sessions.values() if one["user"]], [])
            self.assertEqual(notes.of(again, "lan")["v"], 2, "the notes stay")
            for one in (self.notify, self.p2p.leave_peers):
                one.reset_mock()
            self.p2p.leave_peers.return_value = None

    def test_signed_out(self):
        config = self.moved()
        self.server.sessions.clear()
        self.stopped(self.transport(config), SIGNED_OUT)
        self.assertIsNone(config.data["accountKey"])

    def test_signing_in_when_the_login_has_ended_before_the_start(self):
        config = self.moved()
        self.server.sessions.clear()
        manager = self.transport(config, login_phase=True)
        self.assertFalse(manager.connect()[0])
        self.assertFalse(manager.connect()[0])
        self.sign_in(config)
        self.assertTrue(manager.connect()[0])

    def test_an_older_server_was_put_back_and_updated_again(self):
        config = self.moved()
        manager = self.transport(config)
        self.server.older = "missing"
        self.stopped(manager, SERVER_OLDER)
        self.assertIsNotNone(config.data["accountKey"], "it is good again after the update")
        self.assertTrue(manager.retrying_can_help)
        self.server.older = None
        self.assertTrue(manager.connect()[0])
        self.assertFalse(manager.sign_in_needed)

    def test_the_login_ended_while_an_older_server_was_there(self):
        for change, reason in ((self.server.sessions.clear, SIGNED_OUT),
                               (lambda: self.server.accounts["lan"].update(keyId=None), CHANGED)):
            with self.subTest(reason):
                config = self.moved()
                manager = self.transport(config)
                self.server.older = "missing"
                self.notify.reset_mock()
                self.p2p.leave_peers.reset_mock()
                self.stopped(manager, SERVER_OLDER)
                manager.stops.clear()
                self.notify.reset_mock()
                self.p2p.leave_peers.reset_mock()
                self.server.older = None
                change()
                self.stopped(manager, reason)
                self.assertIsNone(config.data["accountKey"])

    def test_what_is_not_known_sends_nothing_and_ends_nothing(self):
        config = self.moved()
        manager = self.transport(config)
        for path, status in (("/account-protection", 502), ("/account-protection", 200), ("/server-mode", 502)):
            self.server.broken = {path: status}
            self.assertFalse(manager.connect()[0])
            self.assertFalse(manager.sign_in_needed)
            self.assertTrue(manager.retrying_can_help)
        self.stomp.connect.assert_not_called()
        self.notify.assert_not_called()
        self.server.broken = {}
        self.assertTrue(manager.connect()[0])

    def test_when_the_app_starts(self):
        config = self.moved()
        self.server.accounts["lan"]["keyId"] = None
        manager = self.transport(config, login_phase=True)
        self.assertFalse(manager.connect()[0])
        self.assertFalse(manager.retrying_can_help)
        self.assertEqual(manager.ended, CHANGED)
        self.notify.assert_not_called()

    def test_a_new_login_takes_the_place_of_the_old_one(self):
        self.server.add("lan", PASSWORD)
        config = self.signed_in()
        manager = self.transport(config)
        self.assertTrue(manager.connect()[0])
        order = []
        self.p2p.leave_peers.side_effect = lambda: order.append("direct")
        self.stomp.disconnect.side_effect = lambda: (order.append("server"), setattr(self.stomp, "is_connected", False))
        self.stomp._disconnect_future = None
        self.stomp.connect.reset_mock()
        manager.renew(lambda: order.append("change"))
        deadline = threading.Event()
        for _ in range(200):
            if self.stomp.connect.called:
                break
            deadline.wait(0.05)
        self.assertEqual(order[:3], ["direct", "server", "change"])
        self.stomp.connect.assert_called()

    def test_stopped_by_the_person_it_stays_stopped(self):
        self.server.add("lan", PASSWORD)
        manager = self.transport(self.signed_in())
        manager.disconnected = True
        manager.renew(lambda: None)
        self.assertIsNone(manager._retry_thread)


class TestTerminal(MovingCase):
    """What somebody without windows types and reads."""

    def run_it(self, typed, action):
        from cli import account as terminal
        typed, output = iter(typed), io.StringIO()
        with mock.patch("builtins.input", lambda prompt="": next(typed)), \
                mock.patch.object(terminal.getpass, "getpass", lambda prompt="": next(typed)), redirect_stdout(output):
            result = action(terminal)
        self.assertEqual(list(typed), [], "not everything was asked")
        return result, output.getvalue()

    def test_moving(self):
        self.server.add("lan", PASSWORD)
        config = self.signed_in()
        _, said = self.run_it(
            ["y", "sai mật khẩu", NEW, NEW, PASSWORD, "ngắn", "ngắn", NEW, "x", NEW, NEW],
            lambda terminal: terminal.move(config.mover))
        for words in ("Change to the new key?", "The current password is wrong", "Use at least 10", "are different", "uses the new key"):
            self.assertIn(words, said)
        self.assertNotIn(NEW, said)
        self.works(config)

    def test_a_made_password(self):
        self.server.add("lan", PASSWORD)
        config = self.signed_in()
        with mock.patch.object(keys, "generate_password", return_value=NEW):
            _, said = self.run_it(["y", PASSWORD, ""], lambda terminal: terminal.move(config.mover))
        self.assertIn(NEW, said)
        self.assertIn("Write this password down", said)
        self.works(config)

    def test_changing_ones_mind(self):
        self.server.add("lan", PASSWORD)
        config = self.signed_in()
        for typed in (["n"], [""], ["y", ""], ["y", PASSWORD, "cancel"]):
            self.run_it(typed, lambda terminal: terminal.move(config.mover))
        self.assertEqual(self.server.requests, [])

    def test_no_answer(self):
        self.server.add("lan", PASSWORD)
        config = self.signed_in()
        self.server.loses.add("/account-key/move")
        with mock.patch.object(moving.AccountClient, "parameters", side_effect=[
                NoAnswer(types.SimpleNamespace(kind="offline")), None]):
            _, said = self.run_it(["y", PASSWORD, NEW, NEW, "y"], lambda terminal: terminal.move(config.mover))
        self.assertIn("has not answered", said)

    def test_the_questions_of_a_sign_in(self):
        self.server.add("lan", PASSWORD, v=2)
        config = self.sign_in(self.device())
        config.data["accountNotes"]["lan"]["replaced"] = [config.data["accountKeyId"]]
        flow = self.flow(config)
        result, said = self.run_it(
            [PASSWORD, PASSWORD, NEW, NEW], lambda terminal: terminal.answer_questions(flow.start(), flow.answer))
        self.assertIsNone(result)
        self.assertIn("using an old key again", said)
        self.assertIn("differs from the current one", said)
        self.works(config)
        self.server.add("lan", PASSWORD)
        flow = self.flow(config)
        result, said = self.run_it(["n"], lambda terminal: terminal.answer_questions(flow.start(), flow.answer))
        self.assertEqual(result, "cancelled")
        self.assertIn("Go on only if this is another server", said)


if __name__ == "__main__":
    unittest.main()
