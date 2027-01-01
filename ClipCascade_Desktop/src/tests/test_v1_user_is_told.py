"""Problems found by the end-to-end check in which sync stopped and the app said nothing."""
import io
import json
import time
import types
import unittest
from unittest import mock

import v1_support

v1_support.ensure_crypto()

try:
    import aiortc  # noqa: F401
    import pystray  # noqa: F401
    import requests  # noqa: F401
    import xxhash  # noqa: F401
except Exception as error:  # Also a missing display.
    if v1_support.REAL_DEPS:
        raise
    raise unittest.SkipTest(f"needs the app's packages: {error}")

from PIL import Image  # noqa: E402

import i18n  # noqa: E402
from clipboard import clipboard_manager  # noqa: E402
from core.config import Config  # noqa: E402
from gui.tray import TaskbarPanel  # noqa: E402
from p2p import p2p_manager  # noqa: E402
from p2p.p2p_manager import P2PManager  # noqa: E402
from stomp_ws import stomp_manager  # noqa: E402
from stomp_ws.stomp_manager import STOMPManager  # noqa: E402
from utils import binary_protocol, notification_manager, transport_manager  # noqa: E402
from utils.cipher_manager import CipherManager  # noqa: E402
from utils.transfer_limits import SIZE_FIELD  # noqa: E402

LIMIT = 1024 * 1024


class FakeServer:
    """Answers like the real one: without a valid session every page leads to the sign-in page."""

    signed_in = True

    @staticmethod
    def format_cookie(cookie):
        return ""

    def _verify(self):
        return True

    def get(self, url, **options):
        if not self.signed_in:
            return requests_answer("http://server/login?expired", "<form>")
        return requests_answer(url, {"/server-mode": '{"mode": "P2S"}'}.get(url[len("http://server"):], '{"maxsize": 5}'))


def requests_answer(url, text):
    answer = requests.Response()
    answer.status_code, answer.url, answer._content = 200, url, text.encode()
    return answer


class TestEndedSession(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, "en")
        config = Config(file_name="unused")
        config.data.update(server_url="http://server", cookie={"JSESSIONID": "x"})
        self.server = FakeServer()
        self.stomp = mock.Mock(is_connected=True, connect=lambda: (True, ""))
        notifier = mock.patch.object(transport_manager, "NotificationManager")
        self.notify = notifier.start().return_value.notify
        self.addCleanup(notifier.stop)
        self.p2p = mock.Mock()
        # What the server says about the kind of the account has tests of its own.
        protected = mock.patch.object(transport_manager.protection, "check", return_value=False)
        protected.start()
        self.addCleanup(protected.stop)
        self.manager = transport_manager.TransportManager(config, self.server, self.stomp, self.p2p)

    def status(self):
        tray = types.SimpleNamespace(is_disconnecting=False, is_connected=True, ws_interface=self.manager)
        return TaskbarPanel._status_of_connection(tray)

    def test_the_user_is_told_once_to_sign_in_again(self):
        """After a changed password or a restarted server no retry can succeed."""
        self.assertTrue(self.manager.connect()[0])
        self.manager.is_login_phase = False
        self.stomp.is_connected = False
        self.server.signed_in = False
        for _ in range(3):
            self.assertFalse(self.manager.connect()[0])
        self.assertEqual(self.status(), i18n.t("status_sign_in_needed"))
        self.p2p.leave_peers.assert_called_once_with()  # What goes directly does not need the server.
        self.notify.assert_called_once()
        self.assertIn(i18n.t("tray_sign_in_again"), self.notify.call_args.kwargs["message"])

        self.server.signed_in = self.stomp.is_connected = True
        self.assertTrue(self.manager.connect()[0])
        self.assertEqual(self.status(), i18n.t("status_connected"))

    def test_signed_out_elsewhere_is_no_problem_with_the_network(self):
        """The server says why it closes the connection. Only the notice about signing in again follows then."""
        for reason, told in (("Session revoked", 0), ("", 1), (None, 1)):
            client = stomp_manager.Client("ws://server/clipsocket")
            for close in (
                lambda manager: (setattr(client, "on_close_callback", lambda: STOMPManager._on_close(manager, client)),
                                 client._on_close(client.ws, 1008, reason)),
                lambda manager: P2PManager._on_ws_close(manager, client, 1008, reason),
            ):
                manager = mock.Mock(client=client, ws_client=client, _transfer_generation=0, first_conn_lost=True,
                                    is_login_phase=False, disconnected=False)
                close(manager)
                self.assertEqual(manager.notification_manager.notify.call_count, told, msg=repr(reason))
                manager._start_reconnect.assert_called_once()

    def test_an_old_session_at_startup_leads_to_the_sign_in_window_without_a_notice(self):
        self.server.signed_in = False
        self.assertFalse(self.manager.connect()[0])
        self.notify.assert_not_called()

    def test_the_sign_in_page_of_a_hotel_network_is_not_a_refusal(self):
        self.manager.is_login_phase = False
        self.stomp.is_connected = False
        for host in ("wifi.hotel.example", "server"):
            with mock.patch.object(self.server, "get", return_value=requests_answer(f"http://{host}/login", "<form>")):
                self.assertFalse(self.manager.connect()[0])
            self.assertEqual(self.manager.sign_in_needed, host == "server")
            self.assertEqual(self.manager.retrying_can_help, host != "server")

    def test_what_a_failed_start_says_about_the_saved_sign_in(self):
        def answer(status):
            response = requests_answer("http://server/server-mode", "")
            response.status_code = status
            return requests.HTTPError(response=response)

        for problem, retry in (
            (requests.ConnectionError(), True), (requests.Timeout(), True), (answer(502), True), (answer(503), True),
            (requests.exceptions.SSLError(), True), (answer(401), False), (answer(403), False),
            (requests.exceptions.InvalidURL(), False), (FileNotFoundError(2, "certificate file"), False),
        ):
            with mock.patch.object(self.server, "get", side_effect=problem):
                self.assertFalse(self.manager.connect()[0])
            self.assertEqual(self.manager.retrying_can_help, retry, msg=repr(problem))

    def test_another_problem_is_not_blamed_on_the_session(self):
        self.manager.is_login_phase = False
        self.stomp.is_connected = False
        with mock.patch.object(self.server, "get", side_effect=requests.ConnectionError()):
            self.assertFalse(self.manager.connect()[0])
        self.assertEqual(self.status(), i18n.t("status_reconnecting"))
        self.notify.assert_not_called()


class TestNotification(unittest.TestCase):
    def shown(self, platform, message):
        manager = notification_manager.NotificationManager(Config(file_name="unused"))
        with mock.patch.object(notification_manager, "PLATFORM", platform), \
                mock.patch.object(notification_manager, "notification", create=True) as desktop:
            manager.notify("Có người gửi tệp cho bạn", message, preference=None)
        return desktop.notify.call_args.kwargs["message"]

    def test_a_name_stays_text(self):
        """Linux desktops show links and pictures in there, and strangers can send files with a name of their choice."""
        name = '<a href="http://x">Mẹ</a> & bạn'
        self.assertEqual(self.shown("Linux_X11", name), '&lt;a href="http://x"&gt;Mẹ&lt;/a&gt; &amp; bạn')
        self.assertEqual(self.shown("Windows", name), name)


class TestDifferentEncryption(unittest.TestCase):
    """Two devices of one account with other passwords or settings. Without a word, sync just looks broken."""

    KEYS = {"sent": b"a" * 32, "other": b"b" * 32}

    def setUp(self):
        self.addCleanup(i18n.set_language, "en")
        i18n.set_language("vi")

    def manager(self, kind, **config):
        settings = Config(file_name="unused")
        settings.data.update(config)
        manager = {"relay": STOMPManager, "p2p": P2PManager}[kind](settings)
        if kind == "p2p":
            self.addCleanup(manager.loop.call_soon_threadsafe, manager.loop.stop)
        manager.is_connected = True
        manager.clipboard_manager = mock.Mock()
        self.told = []
        manager.notification_manager.notify = lambda **notice: self.told.append(notice)
        return manager

    def message(self, text, binary, encrypted):
        cipher = CipherManager(Config(file_name="unused"))
        cipher.config.data["hashed_password"] = self.KEYS["sent"]
        if binary:
            raw = binary_protocol.encode_content(text, "text", cipher if encrypted else None)
            metadata = {"id": "1", "index": 0, "totalFragments": 1, "isFragmented": False,
                        SIZE_FIELD: len(text.encode())}
            return binary_protocol.encode_frame(raw, "text", metadata, encrypted)
        payload = CipherManager.encode_to_json_string(**cipher.encrypt(text)) if encrypted else text
        return json.dumps({"payload": payload, "type": "text"})

    def receive(self, manager, message):
        if isinstance(manager, P2PManager):
            manager._receive(message, "peer")
        else:
            manager._receive(types.SimpleNamespace(body=message))
        time.sleep(0.05)  # The notification has a thread of its own.

    def check(self, expected, sender_encrypts, **config):
        for kind in ("relay", "p2p"):
            for binary in (True, False):
                manager = self.manager(kind, **config)
                for text in ("một", "hai", '{"looks": "like JSON"}', "12"):
                    self.receive(manager, self.message(text, binary, sender_encrypts))
                manager.clipboard_manager.content_to_clipboard.assert_not_called()
                self.assertEqual(
                    [notice["message"] for notice in self.told], [i18n.t(expected)], msg=(kind, binary))
                self.assertIsNone(self.told[0]["preference"])
                # A new connection may say it once more.
                manager._unreadable.reset()
                self.receive(manager, self.message("ba", binary, sender_encrypts))
                self.assertEqual(len(self.told), 2)

    def test_only_this_device_encrypts(self):
        self.check("notify_encryption_differs", False, cipher_enabled=True, hashed_password=self.KEYS["sent"])

    def test_only_the_other_device_encrypts(self):
        self.check("notify_encryption_differs", True, cipher_enabled=False)

    def test_another_password(self):
        self.check("notify_key_differs", True, cipher_enabled=True, hashed_password=self.KEYS["other"])

    def test_nothing_is_said_when_they_agree(self):
        for kind in ("relay", "p2p"):
            for encrypted in (True, False):
                for binary in (True, False):
                    manager = self.manager(kind, cipher_enabled=encrypted, hashed_password=self.KEYS["sent"])
                    for text in ("một", '{"nonce": 1, "ciphertext": "x"}', "12"):
                        self.receive(manager, self.message(text, binary, encrypted))
                        self.assertEqual(
                            manager.clipboard_manager.content_to_clipboard.call_args.kwargs["content"], text)
                    self.assertEqual(self.told, [])

    def test_each_connection_starts_fresh(self):
        manager = self.manager("relay")
        manager._unreadable.reset = mock.Mock()
        manager.is_connected = False
        with mock.patch.object(stomp_manager, "Client", side_effect=OSError("no network")):
            manager._connect_once()
        manager._unreadable.reset.assert_called_once()
        manager = self.manager("p2p")
        manager._unreadable.reset = mock.Mock()
        manager.ws_client = mock.Mock()
        with mock.patch.object(p2p_manager, "WatchedSocket"):
            manager._on_ws_open(manager.ws_client)
        manager._unreadable.reset.assert_called_once()


class TestTooLarge(unittest.TestCase):
    def setUp(self):
        config = Config(file_name="unused")
        config.data["maxsize"] = LIMIT
        self.config = config
        self.manager = clipboard_manager.ClipboardManager(config)
        self.manager.notification_manager = mock.Mock()
        self.told = self.manager.notification_manager.notify
        self.sent = mock.Mock(spec=[])

    def test_a_copy_that_cannot_be_sent_says_so(self):
        self.manager.prepare_clipboard(self.sent, "x" * (LIMIT + 1))
        self.sent.assert_not_called()
        self.told.assert_called_once()
        self.assertIn("1 MB", self.told.call_args.kwargs["message"])

        with io.BytesIO() as output:
            Image.effect_noise((1200, 1200), 90).save(output, format="PNG")
            self.manager.prepare_clipboard(self.sent, output.getvalue(), "image")
        self.assertEqual(self.told.call_count, 2)

    def test_the_smaller_limit_is_named(self):
        self.config.data["max_clipboard_size_local_limit_bytes"] = 200 * 1024
        self.manager.prepare_clipboard(self.sent, "x" * (200 * 1024 + 1))
        self.assertIn("200 KB", self.told.call_args.kwargs["message"])

    def test_a_copy_that_fits_is_quiet(self):
        self.manager.prepare_clipboard(self.sent, "x" * LIMIT)
        self.sent.assert_called_once()
        self.told.assert_not_called()


class TestTransparency(unittest.TestCase):
    def logo(self):
        logo = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
        logo.putpixel((1, 1), (200, 30, 30, 255))
        return logo

    def test_linux_keeps_it(self):
        manager = clipboard_manager.ClipboardManager(Config(file_name="unused"))
        manager.is_x_clipboard_owner = True
        written = []
        with mock.patch.object(clipboard_manager, "PLATFORM", "Linux_X11"), \
                mock.patch.object(clipboard_manager, "XMODE", True, create=True), \
                mock.patch.object(clipboard_manager.ClipboardManager, "execute_command",
                                  side_effect=lambda *command, input_data: written.append(input_data)):
            manager._write_image(self.logo(), received=False)
        picture = Image.open(io.BytesIO(written[0])).convert("RGBA")
        self.assertEqual((picture.getpixel((0, 0))[3], picture.getpixel((1, 1))), (0, (200, 30, 30, 255)))

    def test_where_it_cannot_be_kept_it_becomes_white(self):
        """Windows bitmaps have no transparency; black would hide dark text."""
        picture = clipboard_manager.without_transparency(self.logo())
        self.assertEqual((picture.getpixel((0, 0)), picture.getpixel((1, 1))), ((255, 255, 255), (200, 30, 30)))
        plain = Image.new("RGB", (2, 2), (1, 2, 3))
        self.assertEqual(clipboard_manager.without_transparency(plain).getpixel((0, 0)), (1, 2, 3))


if __name__ == "__main__":
    unittest.main()
