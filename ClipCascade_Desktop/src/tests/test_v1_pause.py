"""Pausing sync and copies that stay on this device, watched from the network side of both transports.

The app is the real one. Only the monitor of the clipboard, what writes to it, and the two ends that
would touch the network are replaced; they write down everything that would have left the computer.
"""
import json
import tempfile
import threading
import time
import unittest
from unittest import mock

import v1_support

v1_support.ensure_crypto()

try:
    import aiortc  # noqa: F401
    import pystray  # noqa: F401
    import xxhash  # noqa: F401
except Exception as error:  # Also a missing display.
    if v1_support.REAL_DEPS:
        raise
    raise unittest.SkipTest(f"needs the app's packages: {error}")

import i18n  # noqa: E402
from clipboard import clipboard_manager  # noqa: E402
from core import application  # noqa: E402
from history.store import HistoryStore  # noqa: E402
from utils import programs  # noqa: E402
from utils.hold_next import LASTS_SEC, HoldNext  # noqa: E402
from utils.pause import Pause  # noqa: E402
from v1_support import MemoryConfig  # noqa: E402

KEY = bytes(range(32))


class Monitor:
    """The clipboard and the system's side of it: every program's copies, whether or not somebody looks."""

    def __init__(self):
        self.content = None
        self.callback = self.ask_rule = None
        self.starts = 0
        self.number = 0
        self.old = []  # What monitors stopped earlier would call, if one of them were still busy reading.

    def on_update(self, callback, enable_image_monitoring=False, enable_file_monitoring=False, ask_rule=None):
        self.starts += self.callback is None
        self.callback, self.ask_rule = callback, ask_rule

    def stop(self):
        if self.callback:
            self.old.append(self.callback)
        self.callback = None

    def position(self):
        return self.number

    def enable_block_image_once(self):
        pass

    disable_block_image_once = enable_block_image_once

    def is_x_clipboard_owner(self):
        return True

    def read_now(self, x_mode=None):
        return self.content or (None, None)

    def copy(self, content, kind="text", times=1):
        self.content, self.number = (kind, content), self.number + 1
        for _ in range(times):
            if self.callback:
                rule = self.ask_rule()
                if rule != programs.NOTHING:
                    self.callback(kind, content, copy={"rule": rule, "position": self.number})


class Channel:
    readyState, bufferedAmount, _cc_binary = "open", 0, True

    def __init__(self, network):
        self.network = network

    def send(self, body):
        self.network.append(bytes(body) if not isinstance(body, str) else body.encode())


class AppCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.monitor = Monitor()
        self.network = []  # Everything that left, through the server or directly.
        self.notices = []
        notifier = mock.Mock(notify=lambda title, message, **_: self.notices.append((title, message)))
        for target, name, value in (
            (application, "get_program_files_directory", lambda: self.folder),
            (application, "get_user_data_directory", lambda: self.folder),
            (application, "NotificationManager", lambda config: notifier),
            (clipboard_manager, "clipboard_monitor", self.monitor),
            (clipboard_manager, "_monitor_owner", None),
        ):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.app = None
        self.start()

    def start(self, **settings):
        """Start the app, as after the last time it ran."""
        if self.app is not None:
            self.app.history_service.close()
            self.app.pause._waker.set()  # What ends with the process.
            self.monitor.stop()
            clipboard_manager._monitor_owner = None
        app = self.app = application.Application()
        self.addCleanup(app.p2p_manager.shutdown)
        app.config.load()
        app.config.data.update(cipher_enabled=False, language="vi", use_keyring=False, **settings)
        app.config.save()
        app.apply_language()
        self.addCleanup(i18n.set_language, "en")
        app.prepare_pause()
        app.prepare_history()
        app.history_service._open_store = lambda path, **_: (HistoryStore(path, KEY), True)
        self.addCleanup(app.history_service.close)
        app.history_service.start()
        for clipboard in app._clipboards():
            def write(text, clipboard=clipboard):
                self.monitor.copy(text)

            clipboard._write_text = write
            clipboard._write_image = lambda image, received: self.monitor.copy("picture", "image")
        return app

    def connect(self, mode="P2S"):
        """What each transport does once the connection stands."""
        app, network = self.app, self.network
        if mode == "P2S":
            manager = app.stomp_manager
            manager.client = mock.Mock(send=lambda destination, body, headers: network.append(
                bytes(body) if not isinstance(body, str) else body.encode()))
            manager._relay_recipients = mock.Mock(get=lambda: {True: ["other"], False: ["older"]})
            manager.clipboard_manager.on_copy(manager.send, manager._on_local_change)
        else:
            manager = app.p2p_manager
            manager.data_channels = {"other": Channel(network)}
            manager.clipboard_manager.on_copy(manager.send, manager._on_local_change, manager.can_send_content)
        manager.is_connected, manager.disconnected = True, False
        app.transport_manager.active = manager
        return manager

    def left(self, text):
        return any(text.encode() in part or json.dumps(text).encode() in part for part in self.network)

    def wait(self, condition, what):
        deadline = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), deadline, what)
            time.sleep(0.01)

    def settle(self):
        """Until nothing is on its way any more."""
        time.sleep(0.25)
        self.app.history_service.flush()

    def goes_out(self, text):
        self.monitor.copy(text)
        self.wait(lambda: self.left(text), f"{text!r} was not sent")

    def items(self, **having):
        self.app.history_service.flush()
        return [item["text"] for item in self.app.history_service.list()
                if all(bool(item.get(name)) == value for name, value in having.items())]


class TestPauseOnTheNetwork(AppCase):
    def test_nothing_from_a_pause_ever_leaves(self):
        """Also not after a new connection, another way of connecting, a restart and the end of the pause."""
        for mode in ("P2S", "P2P"):
            with self.subTest(mode):
                self.connect(mode)
                self.goes_out(f"trước {mode}")
                secret = f"BÍ MẬT {mode}"
                self.app.pause.begin(15)
                self.wait(lambda: self.monitor.callback is None, "the clipboard is still being watched")
                self.monitor.copy(secret + " 1")
                for late in self.monitor.old:  # Read just before, reported only now.
                    late("text", secret + " 2", copy={"rule": None, "position": None})

                manager = self.connect(mode)  # The connection was lost and is back.
                self.monitor.copy(secret + " 3")
                manager.clipboard_manager.stop()  # Sync stopped and started again.
                self.monitor.copy(secret + " 4")
                self.connect(mode)
                other = "P2P" if mode == "P2S" else "P2S"
                manager.clipboard_manager.stop()
                self.connect(other)  # The server changed its mode.
                self.monitor.copy(secret + " 5")

                self.start()  # The app was closed and opened again.
                self.assertTrue(self.app.pause.active, "a restart ended the pause")
                self.app.stomp_manager.clipboard_manager.watch_before_connecting()
                self.monitor.copy(secret + " 6")
                self.connect(mode)
                self.monitor.copy(secret + " 7")
                self.settle()
                self.assertIsNone(self.monitor.callback)
                self.assertFalse(self.left(secret))
                self.assertEqual([text for text in self.items() if secret in text], [])

                self.app.pause.end()
                self.wait(lambda: self.monitor.callback, "nobody looks after the pause")
                for late in self.monitor.old:
                    late("text", secret + " 8", copy={"rule": None, "position": None})
                self.goes_out(f"sau {mode}")
                self.connect(other)
                self.goes_out(f"sau, đường kia {mode}")
                self.settle()
                self.assertFalse(self.left(secret), "something from the pause left later")
                self.assertEqual([text for text in self.items() if secret in text], [])

    def test_what_was_still_being_prepared_does_not_go_out(self):
        manager = self.connect()
        reached, go_on = threading.Event(), threading.Event()
        prepare = manager.clipboard_manager.is_clipboard_size_within_limit

        def slow(*arguments):
            reached.set()
            go_on.wait(10)
            return prepare(*arguments)

        with mock.patch.object(manager.clipboard_manager, "is_clipboard_size_within_limit", slow):
            self.monitor.copy("rất lớn")
            self.assertTrue(reached.wait(10))
            self.app.pause.begin(5)
            go_on.set()
            self.settle()
        self.assertFalse(self.left("rất lớn"))
        self.assertEqual(self.items(), ["rất lớn"])  # It was copied before, so it is in the history.

    def test_what_is_done_by_hand_works_as_always(self):
        for mode in ("P2S", "P2P"):
            self.connect(mode)
            self.goes_out(f"cũ {mode}")
            self.app.pause.begin()
            self.wait(lambda: self.monitor.callback is None, "still watched")
            self.network.clear()
            self.app.history_service.flush()
            item = next(item for item in self.app.history_service.list() if item["text"] == f"cũ {mode}")
            # As the window asks for it. The other device had this last, so it is not sent twice.
            self.app.history_panel._answer({"op": "copy", "id": item["id"]})
            self.app.history_panel._answer({"op": "copy_text", "text": f"mẫu câu {mode}"})
            self.wait(lambda: self.left(f"mẫu câu {mode}"), "copying a snippet by hand did not send it")
            self.assertEqual(self.monitor.content, ("text", f"mẫu câu {mode}"))
            self.assertIn(f"mẫu câu {mode}", self.items())
            self.app.pause.end()
            self.wait(lambda: self.monitor.callback, "nobody looks after the pause")

    def test_what_arrives_waits_in_the_history(self):
        manager = self.connect()
        self.monitor.copy("đang chép dở")
        self.app.pause.begin(30)
        clipboard = manager.clipboard_manager
        clipboard.content_to_clipboard("từ máy khác", "text")
        clipboard.content_to_clipboard("và nữa", "text")
        self.app.history_service.flush()
        self.assertEqual(self.monitor.content, ("text", "đang chép dở"), "the clipboard was changed")
        self.assertEqual(self.items(paused=True), ["và nữa", "từ máy khác"])
        clipboard.content_to_clipboard("  ", "text")  # The history keeps no blank text.
        self.app.config.data["history_enabled"] = False
        clipboard.content_to_clipboard("lịch sử đang tắt", "text")
        self.app.history_service.flush()
        state = self.app.pause.snapshot()
        self.assertEqual((state["arrived"], state["lost"]), (4, 2))

        self.start()
        self.assertEqual(self.app.pause.snapshot()["lost"], 2, "forgotten over a restart, so never said")
        self.app.pause.end()
        self.wait(lambda: self.notices, "nobody says what arrived")
        self.assertEqual(self.notices, [(
            "Đồng bộ đã bật lại",
            "2 mục đã đến, đang nằm trong lịch sử. 2 mục đã đến nhưng không giữ lại được.")])
        # Used once, it is an item like any other.
        self.app.config.data["history_enabled"] = True
        self.connect()
        item = next(item for item in self.app.history_service.list() if item["text"] == "từ máy khác")
        self.app.history_panel._answer({"op": "copy", "id": item["id"]})
        self.wait(lambda: self.items(paused=True) == ["và nữa"], "the mark stays")

    def test_sent_once_more_after_the_pause_it_reaches_the_clipboard(self):
        for mode in ("P2S", "P2P"):
            clipboard = self.connect(mode).clipboard_manager

            def arrives(text):
                if clipboard.has_clipboard_changed(text):
                    clipboard.content_to_clipboard(text, "text")

            arrives(f"trước {mode}")
            self.app.pause.begin()
            self.wait(lambda: self.monitor.callback is None, "still watched")
            arrives(f"trong lúc đó {mode}")
            self.monitor.copy("của riêng máy này")
            self.app.pause.end()
            self.wait(lambda: self.monitor.callback, "nobody looks after the pause")
            for text in (f"trong lúc đó {mode}", f"trước {mode}"):
                self.monitor.content = "text", "của riêng máy này"
                arrives(text)
                self.assertEqual(self.monitor.content, ("text", text), "it was taken for something that is there")

    def test_files_that_arrive_can_still_be_saved(self):
        """They never touch the clipboard, and the history has no place for them."""
        manager = self.connect()
        manager.clipboard_manager.sys_tray = tray = mock.Mock()
        self.app.pause.begin(5)
        manager.clipboard_manager.content_to_clipboard({"a.txt": b"x"}, "files")
        tray.enable_files_download.assert_called_once()


class TestKeptHere(AppCase):
    def test_the_next_copy_and_only_that(self):
        for mode in ("P2S", "P2P"):
            self.connect(mode)
            self.app.hold.arm()
            self.monitor.copy(f"riêng {mode}")
            self.goes_out(f"chung {mode}")
            self.settle()
            self.assertFalse(self.left(f"riêng {mode}"))
        self.assertEqual(self.items(here=True), ["riêng P2P", "riêng P2S"])

    def test_copying_it_again_keeps_it_here_and_sending_it_is_a_choice(self):
        self.connect()
        self.app.hold.arm()
        self.monitor.copy("riêng")
        item = self.app.history_service
        item.flush()
        item = next(item for item in self.app.history_service.list() if item["text"] == "riêng")
        original = self.monitor.copy
        # Windows can report one change twice.
        self.monitor.copy = lambda content, kind="text": original(content, kind, times=2)
        self.app.history_panel._answer({"op": "copy", "id": item["id"]})
        self.monitor.copy = original
        self.settle()
        self.assertFalse(self.left("riêng"))
        self.assertEqual(self.items(here=True), ["riêng"])
        self.assertTrue(self.app.history_panel._answer({"op": "send", "id": item["id"]}))
        self.wait(lambda: self.left("riêng"), "it was not sent although asked for")
        self.assertEqual(self.items(here=True), [])

    def test_sending_says_when_it_cannot(self):
        manager = self.connect()
        self.app.hold.arm()
        self.monitor.copy("riêng")
        self.app.history_service.flush()
        item = self.app.history_service.list()[0]
        manager.is_connected = False
        self.assertFalse(self.app.history_panel._answer({"op": "send", "id": item["id"]}))
        self.assertEqual(self.items(here=True), ["riêng"])

    def test_programs_on_the_list(self):
        with mock.patch.object(programs, "supported", lambda: True), \
                mock.patch.object(application, "programs_supported", lambda: True):
            self.start()
        self.connect()
        owner = []
        with mock.patch.object(programs, "clipboard_owner", lambda: owner[-1]):
            self.app.program_rules.set("KeePass.exe", keep=False)
            self.app.program_rules.set("bank.exe", keep=True)
            self.wait(lambda: self.monitor.callback, "nobody looks after the list was changed")
            time.sleep(0.2)
            for name, text in (("keepass.exe", "mật khẩu"), ("Bank.EXE", "số dư"), (None, "không rõ"),
                               ("notepad.exe", "bình thường")):
                owner.append(name)
                self.monitor.copy(text)
                self.settle()
            self.wait(lambda: self.left("bình thường") and self.left("không rõ"), "ordinary copies are held back")
            self.assertFalse(self.left("mật khẩu") or self.left("số dư"))
            self.assertEqual(self.items(), ["bình thường", "không rõ", "số dư"])
            self.assertEqual(self.items(here=True), ["số dư"])
            # Taking a program off the list does not send what it copied before.
            owner.append("keepass.exe")
            self.monitor.copy("mật khẩu 2")
            starts = self.monitor.starts
            self.app.program_rules.remove("keepass")
            self.wait(lambda: self.monitor.starts > starts, "the clipboard is not looked at anew")
            self.assertFalse(self.left("mật khẩu 2"))
            self.goes_out("mật khẩu 3")

    def test_removing_the_formatting(self):
        manager = self.connect()
        for text in ("Đường  đi\tcó\r\n  thụt đầu dòng \n", "e\u0302\u0301 và ế", "👍🏽"):
            self.goes_out(text) if "\r" not in text else self.monitor.copy(text)
            self.settle()
            count = len(self.network)
            self.assertEqual(manager.clipboard_manager.remove_formatting(), "text")
            self.assertEqual(self.monitor.content, ("text", text), "a character changed")
            self.settle()
            self.assertEqual(len(self.network), count, "the same text was sent once more")
        for kind in ("image", "files", "private", "busy", None):
            self.monitor.content = kind and (kind, None)
            self.assertEqual(manager.clipboard_manager.remove_formatting(), kind)
            self.assertEqual(self.monitor.content, kind and (kind, None))

    def test_removing_the_formatting_of_something_private(self):
        """It then belongs to this app and has lost every mark, but it still must not go out."""
        manager = self.connect()
        self.app.hold.arm()
        original = self.monitor.copy
        self.monitor.copy("riêng tư")
        self.monitor.copy = lambda content, kind="text": original(content, kind, times=2)
        manager.clipboard_manager.remove_formatting()
        self.settle()
        self.assertFalse(self.left("riêng tư"))
        self.assertEqual(self.items(here=True), ["riêng tư"])


class TestPause(unittest.TestCase):
    def setUp(self):
        self.config = MemoryConfig()
        self.now, self.steady = 1_800_000_000.0, 100.0
        self.ends = []

    def pause(self):
        pause = Pause(self.config, clock=lambda: self.now, steady=lambda: self.steady)
        pause.on_end = lambda *what: self.ends.append(what)
        self.addCleanup(lambda: pause._waker.set())
        pause.load()
        return pause

    def test_the_time_left_survives_a_restart(self):
        self.pause().begin(15)
        self.now += 600
        self.steady = 5.0  # The computer was restarted.
        again = self.pause()
        self.assertTrue(again.active)
        self.assertAlmostEqual(again.left(), 300)
        self.now += 301
        self.assertFalse(self.pause().active)
        self.assertEqual(self.ends, [(0, 0, True)])
        self.assertIsNone(self.config.data["pause"])

    def test_without_an_end(self):
        self.pause().begin()
        self.now += 90 * 24 * 3600
        again = self.pause()
        self.assertEqual((again.active, again.left()), (True, None))
        again.end()
        self.assertFalse(self.pause().active)

    def test_a_clock_that_was_set_back_does_not_make_it_longer(self):
        pause = self.pause()
        pause.begin(5)
        self.now -= 3 * 24 * 3600
        self.assertAlmostEqual(pause.left(), 300)
        self.steady += 301  # The time that really went by.
        self.assertEqual(pause.left(), 0)
        again = self.pause()
        self.assertAlmostEqual(again.left(), 300, msg="at most what was chosen, counted from now")
        self.now += 301
        self.assertFalse(self.pause().active)

    def test_it_ends_by_itself(self):
        done = threading.Event()
        pause = Pause(self.config, clock=lambda: self.now)
        pause.on_end = lambda *what: (self.ends.append(what), done.set())
        pause.begin(5)
        pause.arrived()
        self.now += 5 * 60 + 1
        self.assertTrue(done.wait(5), "nothing ended the pause")
        self.assertEqual((pause.active, self.ends), (False, [(1, 0, True)]))

    def test_another_choice_replaces_the_first(self):
        pause = Pause(self.config, clock=lambda: self.now)
        self.addCleanup(pause.end)
        pause.begin(5)
        pause.begin(30)
        self.now += 6 * 60
        time.sleep(1.2)  # The thread of the first choice has looked by now.
        self.assertTrue(pause.active)
        self.assertAlmostEqual(pause.left(), 24 * 60, delta=1)

    def test_nonsense_in_the_settings_is_no_pause(self):
        for value in ("x", {}, {"minutes": 7, "until": 1}, {"minutes": 5, "until": "soon"}, [1]):
            self.config.data["pause"] = value
            self.assertFalse(self.pause().active, value)
            self.config.data["pause"] = None


class TestHoldNext(unittest.TestCase):
    def test_once_and_not_for_ever(self):
        now, position = [0.0], [7]
        hold = HoldNext(lambda: position[0], steady=lambda: now[0])
        self.assertFalse(hold.take())
        hold.arm()
        self.assertFalse(hold.take(7), "this copy was made before, and only read now")
        self.assertTrue(hold.armed)
        self.assertTrue(hold.take(8))
        self.assertFalse(hold.armed or hold.take(9))
        hold.arm()
        now[0] = LASTS_SEC + 1
        self.assertFalse(hold.armed or hold.take(10))
        hold.arm()
        hold.disarm()
        self.assertFalse(hold.take(11))


if __name__ == "__main__":
    unittest.main()
