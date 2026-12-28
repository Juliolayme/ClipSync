"""Problems found by the end-to-end check in which sync stopped and the app said nothing."""
import io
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
from utils import transport_manager  # noqa: E402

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
        self.manager = transport_manager.TransportManager(config, self.server, self.stomp, mock.Mock())

    def status(self):
        tray = types.SimpleNamespace(is_disconnecting=False, is_connected=True, ws_interface=self.manager)
        return TaskbarPanel._connection_status(tray)

    def test_the_user_is_told_once_to_sign_in_again(self):
        """After a changed password or a restarted server no retry can succeed."""
        self.assertTrue(self.manager.connect()[0])
        self.manager.is_login_phase = False
        self.stomp.is_connected = False
        self.server.signed_in = False
        for _ in range(3):
            self.assertFalse(self.manager.connect()[0])
        self.assertEqual(self.status(), i18n.t("status_sign_in_needed"))
        self.notify.assert_called_once()
        self.assertIn(i18n.t("tray_logout"), self.notify.call_args.kwargs["message"])

        self.server.signed_in = self.stomp.is_connected = True
        self.assertTrue(self.manager.connect()[0])
        self.assertEqual(self.status(), i18n.t("status_connected"))

    def test_an_old_session_at_startup_leads_to_the_sign_in_window_without_a_notice(self):
        self.server.signed_in = False
        self.assertFalse(self.manager.connect()[0])
        self.notify.assert_not_called()

    def test_another_problem_is_not_blamed_on_the_session(self):
        self.manager.is_login_phase = False
        self.stomp.is_connected = False
        with mock.patch.object(self.server, "get", side_effect=requests.ConnectionError()):
            self.assertFalse(self.manager.connect()[0])
        self.assertEqual(self.status(), i18n.t("status_reconnecting"))
        self.notify.assert_not_called()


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
