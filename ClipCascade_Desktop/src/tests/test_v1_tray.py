"""The tray menu: order, default action, languages. Also the application's shutdown order."""
import threading
import time
import types
import unittest
from unittest import mock

import v1_support

import i18n
from utils.hold_next import HoldNext
from utils.pause import Pause
from v1_support import MemoryConfig


class _MenuItem:
    def __init__(self, text, action, checked=None, radio=False, default=False, enabled=True):
        self.text, self._action, self._checked = text, action, checked
        self.radio, self.default, self.enabled = radio, default, enabled
        self.submenu = action if isinstance(action, _Menu) else None
        self.checked = None if checked is None else checked(self)

    def __call__(self, icon):
        self._action(icon, self)


class _Menu(tuple):
    SEPARATOR = types.SimpleNamespace(text="- - - -", default=False)

    def __new__(cls, *items):
        return super().__new__(cls, items)


def load_tray():
    tkinter = types.ModuleType("tkinter")
    tkinter.TclError = RuntimeError
    tkinter.filedialog = types.ModuleType("tkinter.filedialog")
    with v1_support.stub_modules(
        tkinter=tkinter.__dict__,
        pystray={"Icon": type("Icon", (), {}), "Menu": _Menu, "MenuItem": _MenuItem},
        gui__info={"CustomDialog": mock.MagicMock},
        gui__tk_owner={"get_gui_root": mock.MagicMock},
        utils__notification_manager={"NotificationManager": mock.MagicMock()},
    ):
        from gui import tray
    return tray


tray = load_tray()


class TestTrayMenu(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, "en")
        i18n.set_language("vi")
        self.config = MemoryConfig(server_url="http://localhost:8080")
        self.connection = types.SimpleNamespace(is_connected=True, disconnected=False)
        panel = self.panel = tray.TaskbarPanel.__new__(tray.TaskbarPanel)
        self.history, self.files, self.link = mock.Mock(), mock.Mock(), mock.Mock()
        self.files.service.requests.return_value = []
        self.devices, self.sign_in_again = mock.Mock(), mock.Mock()
        panel.__dict__.update(
            config=self.config, update_panel=None, account_panel=None, version_is_latest=False, new_version="", is_connected=True, is_disconnecting=False,
            disconnecting_items=None, is_file_download_enabled=False, _download_in_progress=False,
            file_download_items=None, download_status="", previous_stats_items=None,
            ws_interface=self.connection, history_panel=self.history, history_hotkey="",
            pause=None, hold=None, programs_panel=None, on_plain_text=None, on_clean_link=None, plain_text_hotkey="",
            _shown_title="ClipCascade", _icon_paused=False,
            files_panel=self.files, files_status="", link_panel=self.link, share_panel=None,
            signed_in_panel=self.devices, on_sign_in_again_callback=self.sign_in_again,
            _stopped=mock.Mock(is_set=lambda: False), icon=types.SimpleNamespace(menu=None, icon=None),
        )

    def rows(self):
        return [entry for entry in self.panel.create_menu() if entry is not tray.Menu.SEPARATOR]

    def texts(self):
        return [entry.text for entry in self.rows()]

    def default(self):
        return [entry.text for entry in self.rows() if entry.default]

    def test_order_and_default(self):
        self.assertEqual(self.texts(), [
            "Đồng bộ: Đã kết nối", "Lịch sử sao chép…", "Gửi tệp…", "Dừng đồng bộ", "Thêm điện thoại…",
            "Link của tôi…", "Thiết bị đang đăng nhập…", "Ngôn ngữ", "Trợ giúp", "Đăng xuất và thoát", "Thoát"])
        self.assertEqual(self.default(), ["Lịch sử sao chép…"])
        self.panel.is_connected = False
        self.assertEqual(self.texts()[:4], ["Đồng bộ: Đã dừng", "Lịch sử sao chép…", "Gửi tệp…", "Bật đồng bộ"])
        self.assertEqual(self.default(), ["Lịch sử sao chép…"])

    def test_the_account_and_its_key(self):
        """The way to a key of its own is always there for an account without one, and what is wrong stays in sight."""
        moving = self.panel.account_panel = mock.Mock()
        self.assertNotIn("Chuyển sang khóa mới…", self.texts())  # The server has not said yet that it can.
        self.connection.can_move, self.connection.sign_in_needed = True, False
        next(entry for entry in self.rows() if entry.text == "Chuyển sang khóa mới…")(self.panel.icon)
        moving.open.assert_called_once_with()
        self.connection.can_move = False
        self.assertNotIn("Chuyển sang khóa mới…", self.texts())

        self.config.data["cipher_enabled"] = False
        self.assertEqual(self.texts()[1], "Không mã hóa: máy chủ đọc được nội dung bạn chép.")
        self.assertFalse(self.rows()[1].enabled)
        self.config.data["accountKey"] = "x"  # What was chosen before has no effect any more.
        self.assertNotIn("Không mã hóa: máy chủ đọc được nội dung bạn chép.", self.texts())

        self.connection.__dict__.update(is_connected=False, sign_in_needed=True, stopped_for="changed")
        self.assertEqual(self.texts()[:2], ["Đồng bộ: Cần đăng nhập lại", "Đăng nhập lại…"])
        self.connection.stopped_for = "server_older"
        self.assertEqual(self.texts()[:2], ["Đồng bộ: Máy chủ cần cập nhật", "Đăng nhập lại…"])

    def test_a_waiting_file_becomes_the_default(self):
        with mock.patch.object(self.panel, "create_clipboard_icon_with_dot"):
            self.panel.enable_files_download({"a.txt": b""})
        self.assertEqual(self.texts()[1:3], ["Lưu tệp nhận được…", "Lịch sử sao chép…"])
        self.assertEqual(self.default(), ["Lưu tệp nhận được…"])

    def test_history_opens_and_names_its_shortcut(self):
        self.panel.history_hotkey = "Ctrl+Alt+H"
        entry = self.rows()[1]
        self.assertEqual(entry.text, "Lịch sử sao chép…\tCtrl+Alt+H")
        entry(self.panel.icon)
        self.history.open.assert_called_once_with()

    def test_sending_files(self):
        next(entry for entry in self.rows() if entry.text == "Gửi tệp…")(self.panel.icon)
        self.files.open.assert_called_once_with()
        self.panel.files_status = "Đang nhận tệp từ Máy Lan"
        self.assertEqual(self.texts()[:3], ["Đồng bộ: Đã kết nối", "Đang nhận tệp từ Máy Lan", "Lịch sử sao chép…"])
        self.rows()[1](self.panel.icon)
        self.assertEqual(self.files.open.call_count, 2)

    def test_the_links(self):
        next(entry for entry in self.rows() if entry.text == "Link của tôi…")(self.panel.icon)
        self.files.open.assert_called_once_with(view="links")
        self.files.service.transfers.return_value, self.files.service.requests.return_value = [], [{}, {}]
        self.connection.get_stats = lambda: None
        self.panel.previous_connection_status, self.panel.previous_stats = self.panel._connection_status(), ""
        self.panel._stopped, self.panel.update_menu = mock.Mock(is_set=mock.Mock(side_effect=[False, True])), mock.Mock()
        self.panel._update_stats_thread()
        self.assertEqual(self.panel.files_status, "Có 2 lần gửi tệp chờ bạn nhận")

    def test_a_new_version(self):
        def help_menu():
            entry = next(entry for entry in self.rows() if entry.text == "Trợ giúp")
            return [row for row in entry.submenu if row is not tray.Menu.SEPARATOR]

        self.assertNotIn("Kiểm tra bản mới…", [row.text for row in help_menu()])
        updates = self.panel.update_panel = mock.Mock()
        checker = updates.checker
        checker.claim_alert.return_value = None
        checker.status = checker.offer = None
        next(row for row in help_menu() if row.text == "Kiểm tra bản mới…")(self.panel.icon)
        updates.check.assert_called_once_with()

        checker.status = checker.offer = [True, "99.0.0", tray.APP_VERSION, tray.RELEASE_URL]
        checker.claim_alert.return_value = checker.status
        with mock.patch.object(tray, "NotificationManager") as notices:
            self.panel._look_at_updates(checker)
            notify = notices.return_value.notify
            deadline = time.monotonic() + 5
            while not notify.called and time.monotonic() < deadline:
                time.sleep(0.01)
        notify.assert_called_once_with(
            "Đã có bản mới", "ClipCascade 99.0.0 đã ra. Mở menu ở khay để xem.", preference="update_notifications")
        checker.claim_alert.return_value = None
        self.assertEqual(self.texts()[-3:], ["Có bản mới 99.0.0…", "Đăng xuất và thoát", "Thoát"])
        self.rows()[-3](self.panel.icon)
        updates.open.assert_called_once_with()

        checker.offer = None  # Skipped, or no longer wanted.
        self.panel._look_at_updates(checker)
        self.assertNotIn("Có bản mới 99.0.0…", self.texts())
        checker.status = [False, tray.APP_VERSION, tray.APP_VERSION, tray.RELEASE_URL]
        self.panel._look_at_updates(checker)
        self.assertEqual(help_menu()[-1].text, f"Phiên bản {tray.APP_VERSION} (mới nhất)")

    def test_adding_a_phone(self):
        next(entry for entry in self.rows() if entry.text == "Thêm điện thoại…")(self.panel.icon)
        self.link.open.assert_called_once_with()
        self.connection.is_connected, self.connection.sign_in_needed = False, True
        self.assertNotIn("Thêm điện thoại…", self.texts(), "this sign-in counts no more, so it cannot let anyone in")
        self.assertIn("Gửi tệp…", self.texts())

    def test_the_devices_that_are_signed_in(self):
        next(entry for entry in self.rows() if entry.text == "Thiết bị đang đăng nhập…")(self.panel.icon)
        self.devices.open.assert_called_once_with()

    def test_signed_out_on_another_device(self):
        self.assertNotIn("Đăng nhập lại…", self.texts())
        self.connection.is_connected, self.connection.sign_in_needed = False, True
        self.assertEqual(self.texts()[:3], ["Đồng bộ: Cần đăng nhập lại", "Đăng nhập lại…", "Lịch sử sao chép…"])
        self.assertNotIn("Thiết bị đang đăng nhập…", self.texts())
        with mock.patch.object(tray, "PLATFORM", "linux"), \
                mock.patch.object(self.panel, "_begin_threaded_shutdown") as shutdown:
            self.rows()[1](self.panel.icon)
        shutdown.assert_called_once_with(self.sign_in_again)

    def test_sharing_with_someone_else(self):
        """The entry is there whatever the server says, and the menu does not change while that is not known yet."""
        self.connection.get_stats, self.files.service.transfers.return_value = lambda: None, []
        self.panel.previous_connection_status, self.panel.previous_stats = self.panel._connection_status(), ""
        page = mock.Mock(state="unknown")
        self.panel.share_panel = mock.Mock(page=page)
        self.assertIn("Chia sẻ với người khác…", self.texts())
        seconds = iter([(True, "unknown"), (True, "off"), (True, "on"), (True, "older"), (False, "older"), (True, "on")])
        seen = []

        def next_second():
            found = next(seconds, None)
            if found is not None:
                self.connection.is_connected, page.state = found
            return found is None

        self.panel.update_menu = lambda: seen.append((self.connection.is_connected, "Chia sẻ với người khác…" in self.texts()))
        self.panel._stopped = mock.Mock(is_set=next_second)
        self.panel._update_stats_thread()
        self.assertEqual(seen, [(False, True), (True, True)], "only for the connection")
        self.assertEqual(page.ask.call_count, 2, "asked anew after each connection")

    def test_the_share_page_opens_in_the_browser(self):
        page = mock.Mock(state="on", address="https://clip.example/share")
        panel = self.panel.share_panel = mock.Mock(page=page)
        opened, go_on = threading.Event(), threading.Event()
        self.addCleanup(go_on.set)
        with mock.patch.object(tray.webbrowser, "open", side_effect=lambda url: (opened.set(), go_on.wait(5))[1]) as browser:
            entry = next(entry for entry in self.rows() if entry.text == "Chia sẻ với người khác…")
            entry(self.panel.icon)  # Comes back although the browser has not.
            self.assertTrue(opened.wait(5))
            browser.assert_called_once_with("https://clip.example/share")
            go_on.set()
        panel.open.assert_not_called()
        self.connection.is_connected, self.connection.sign_in_needed = False, True
        self.assertNotIn("Chia sẻ với người khác…", self.texts())

    def test_a_server_without_share_is_explained(self):
        """Trial 3.12.0: Share was off on the server, the entry was missing, and it looked as if the app had no Share."""
        for state in ("off", "older", "newer", "unknown"):
            panel = self.panel.share_panel = mock.Mock(page=mock.Mock(state=state))
            with mock.patch.object(tray.webbrowser, "open") as browser:
                next(entry for entry in self.rows() if entry.text == "Chia sẻ với người khác…")(self.panel.icon)
            panel.open.assert_called_once_with()
            browser.assert_not_called()

    def test_a_transfer_changes_the_menu_only_when_it_starts_and_ends(self):
        """On Windows a new menu closes the open one."""
        moving = {"direction": "receive", "device": "Máy Lan", "phase": "moving", "reason": None, "total": 100}
        seconds = [[], *([{**moving, "done": done}] for done in range(0, 100, 10)),
                   [{**moving, "done": 100, "phase": "ended", "reason": "done"}], []]
        self.files.service.transfers.side_effect = seconds
        self.connection.get_stats = lambda: None
        self.panel.previous_connection_status, self.panel.previous_stats = self.panel._connection_status(), ""
        menus = []
        self.panel.update_menu = lambda: menus.append(self.texts()[1])
        self.panel._stopped = mock.Mock(is_set=mock.Mock(side_effect=[False] * len(seconds) + [True]))
        self.panel._update_stats_thread()
        self.assertEqual(menus, ["Đang nhận tệp từ Máy Lan", "Lịch sử sao chép…"])
        self.files.service.snapshot.assert_not_called()  # It waits for the disk with the folder.

    def test_choosing_a_language(self):
        menu = next(entry for entry in self.rows() if entry.text == "Ngôn ngữ").submenu
        choices = [entry for entry in menu]
        self.assertEqual([entry.text for entry in choices], ["Theo máy này", "English", "Tiếng Việt"])
        self.assertEqual([bool(entry.checked) for entry in choices], [True, False, False])
        choices[1](self.panel.icon)
        self.assertEqual(self.config.data["language"], "en")
        self.assertEqual(self.texts()[:4], ["Sync: Connected", "Clipboard history…", "Send files…", "Stop sync"])

    def with_pause(self):
        self.panel.pause = Pause(self.config)
        self.panel.hold, self.panel.programs_panel = HoldNext(), mock.Mock()
        self.panel.on_plain_text, self.panel.on_clean_link = mock.Mock(), mock.Mock()
        self.panel._show_icon = self.icons = mock.Mock()
        self.panel.pause.add_listener(self.panel._pause_changed)
        self.addCleanup(self.panel.pause.end)

    def click(self, *path):
        rows = self.rows()
        for text in path:
            entry = next(row for row in rows if row.text.split("\t")[0] == text)
            rows = entry.submenu or ()
        entry(self.panel.icon)

    def test_the_menu_stays_short(self):
        self.with_pause()
        self.assertEqual(self.texts(), [
            "Đồng bộ: Đã kết nối", "Lịch sử sao chép…", "Gửi tệp…", "Nội dung tôi chép", "Tạm dừng", "Dừng đồng bộ",
            "Thêm điện thoại…", "Link của tôi…", "Thiết bị đang đăng nhập…", "Ngôn ngữ", "Trợ giúp", "Đăng xuất và thoát", "Thoát"])
        self.assertEqual(self.default(), ["Lịch sử sao chép…"])
        for name in ("Nội dung tôi chép", "Tạm dừng"):
            self.assertLessEqual(len(list(next(row for row in self.rows() if row.text == name).submenu)), 6)

    def test_the_shortcuts_and_the_file_about_a_problem(self):
        self.assertNotIn("Phím tắt…", self.texts())  # No shortcuts on this system.
        self.panel.hotkeys_panel, self.panel.report_panel = mock.Mock(), mock.Mock()
        self.panel.licences_panel = mock.Mock()
        self.assertEqual(self.texts()[-5:], ["Phím tắt…", "Ngôn ngữ", "Trợ giúp", "Đăng xuất và thoát", "Thoát"])
        next(row for row in self.rows() if row.text == "Phím tắt…")._action(None, None)
        self.assertEqual(self.panel.hotkeys_panel.open.call_count, 1)
        helping = next(row for row in self.rows() if row.text == "Trợ giúp").submenu
        next(row for row in helping if getattr(row, "text", "") == "Tạo tệp báo lỗi…")._action(None, None)
        self.assertEqual(self.panel.report_panel.open.call_count, 1)
        next(row for row in helping if getattr(row, "text", "") == "Giấy phép…")._action(None, None)
        self.assertEqual(self.panel.licences_panel.open.call_count, 1)

    def test_pausing(self):
        self.with_pause()
        self.click("Tạm dừng", "15 phút")
        self.assertEqual(self.panel.pause.snapshot()["active"], True)
        ends = time.strftime("%H:%M", time.localtime(self.panel.pause.snapshot()["until"]))
        self.assertEqual(self.texts()[0], f"Đồng bộ: Tạm dừng đến {ends}")
        self.assertEqual(self.icons.call_count, 1, "the icon has to look different")
        self.panel.pause.arrived()
        self.assertEqual((self.texts()[1], self.icons.call_count), ("Nhận khi tạm dừng: 1 mục…", 1))
        self.rows()[1](self.panel.icon)
        self.history.open.assert_called_once_with()
        self.assertNotIn("Tạm dừng", self.texts())
        self.connection.is_connected = False
        self.assertEqual(self.texts()[0], f"Đồng bộ: Đang kết nối lại… · Tạm dừng đến {ends}")
        self.connection.is_connected = True
        self.panel.is_connected = False  # Stopped as well: two entries side by side, and each says what it does.
        self.assertEqual(self.texts()[5:7], ["Tiếp tục đồng bộ", "Bật đồng bộ"])
        self.panel.is_connected = True
        self.click("Tiếp tục đồng bộ")
        self.assertEqual((self.texts()[:2], self.icons.call_count), (["Đồng bộ: Đã kết nối", "Lịch sử sao chép…"], 2))

    def test_the_menu_is_left_alone_as_a_pause_goes_by(self):
        """A menu that is made anew each minute can close under the user's hand."""
        self.with_pause()
        now = [time.mktime((2026, 12, 30, 14, 20, 30, 0, 0, -1))]
        self.panel.pause = pause = Pause(self.config, clock=lambda: now[0], steady=lambda: now[0])
        self.addCleanup(pause.end)
        with mock.patch.object(pause, "_watch"):
            pause.begin(15)
        said = set()
        for _ in range(14):
            said.add((self.texts()[0], self.panel._title()))
            now[0] += 60.004  # The two clocks never agree to the last digit.
        self.assertEqual(said, {("Đồng bộ: Tạm dừng đến 14:35", "ClipCascade · Tạm dừng đến 14:35")})

    def test_the_icon_tells_by_its_shape(self):
        self.with_pause()
        looks = set()
        for paused in (False, True):
            for waiting in (False, True):
                self.panel.is_file_download_enabled = waiting
                looks.add(self.panel._current_icon().convert("L").tobytes())
            self.panel.pause.begin()
        self.assertEqual(len(looks), 4)

    def test_a_pause_that_was_not_saved_is_said(self):
        self.with_pause()
        self.config.saves = False
        self.panel._show_tray_message = said = mock.Mock()
        self.click("Tạm dừng", "Đến khi tôi bật lại")
        self.assertTrue(self.panel.pause.active)
        said.assert_called_once_with(i18n.t("pause_not_saved"))

    def test_what_was_just_copied(self):
        self.with_pause()
        self.panel.plain_text_hotkey = "Ctrl+Alt+P"
        self.click("Nội dung tôi chép", "Bỏ định dạng nội dung vừa chép")
        self.panel.on_plain_text.assert_called_once_with()
        self.click("Nội dung tôi chép", "Làm sạch link vừa chép…")
        self.panel.on_clean_link.assert_called_once_with()
        self.click("Nội dung tôi chép", "Chương trình không đồng bộ…")
        self.panel.programs_panel.open.assert_called_once_with()
        self.click("Nội dung tôi chép", "Không gửi lần chép tới")
        self.assertTrue(self.panel.hold.armed)
        armed = next(row for row in self.rows() if row.text == "Nội dung tôi chép (lần tới không gửi)")
        self.assertTrue(next(iter(armed.submenu)).checked)
        self.click("Nội dung tôi chép (lần tới không gửi)", "Không gửi lần chép tới")
        self.assertFalse(self.panel.hold.armed)
        self.panel.programs_panel = None  # Where the system does not name the program.
        self.assertEqual(len(list(next(row for row in self.rows() if row.text == "Nội dung tôi chép").submenu)), 5)

    def test_status_is_not_said_twice(self):
        self.panel.previous_stats_items = ("Đã kết nối", 0, None)
        self.assertEqual(self.texts()[1], "Lịch sử sao chép…")
        self.panel.previous_stats_items = ("2 thiết bị đang kết nối", 0, None)
        self.assertEqual(self.texts()[1], "2 thiết bị đang kết nối")

    def test_rows_keep_their_identity_in_every_language_and_state(self):
        self.with_pause()
        keys = [entry._clipcascade_key for entry in self.rows()]
        self.assertEqual(len(set(keys)), len(keys))
        i18n.set_language("en")
        self.assertEqual([entry._clipcascade_key for entry in self.rows()], keys)

    def test_quitting_lets_go_of_the_clipboard_first(self):
        self.panel._close_history()
        self.history.service.begin_shutdown.assert_called_once_with()

    def test_a_plain_x11_icon_that_does_not_answer_holds_up_no_copy(self):
        """python-xlib sometimes keeps the change to itself until something else happens on the screen."""
        answered, shown = threading.Event(), []

        class Icon:
            _display = types.SimpleNamespace(sync=answered.set)
            menu = None

            @property
            def icon(self):
                return shown[-1]

            @icon.setter
            def icon(self, image):
                assert answered.wait(20)
                shown.append(image)

        Icon.__module__ = "pystray._xorg"
        self.panel.__dict__.update(
            icon=Icon(), _stopped=threading.Event(), _icon_lock=threading.Lock(), _icon_wanted=None, _icon_changing=False)
        with mock.patch.object(self.panel, "create_clipboard_icon_with_dot", lambda: "dot"), \
                mock.patch.object(self.panel, "create_clipboard_icon", lambda: "plain"):
            started = time.monotonic()
            self.panel.enable_files_download({"a.txt": b""})
            self.panel.disable_files_download()
            self.assertLess(time.monotonic() - started, 0.5)
            deadline = time.monotonic() + 10
            while shown[-1:] != ["plain"] and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertEqual(shown[-1], "plain")

    def test_ordinary_copies_leave_the_icon_alone(self):
        changes = []
        self.panel.update_menu = lambda: changes.append("menu")
        self.panel._show_icon = changes.append
        with mock.patch.object(self.panel, "create_clipboard_icon_with_dot", lambda: "dot"), \
                mock.patch.object(self.panel, "create_clipboard_icon", lambda: "plain"):
            self.panel.disable_files_download()
            self.assertEqual(changes, [])
            self.panel.enable_files_download({"a.txt": b""})
            self.panel.disable_files_download()
            self.panel.disable_files_download()
            self.assertEqual(changes, ["dot", "menu", "plain", "menu"])
            self.panel.download_status = "Đã lưu 1 tệp"
            self.panel.disable_files_download()
            self.assertEqual((changes[4:], self.panel.download_status), (["menu"], ""))
            self.panel._download_in_progress, self.panel.download_status = True, "Đang lưu"
            self.panel.disable_files_download()
            self.assertEqual((changes[5:], self.panel.download_status), ([], "Đang lưu"))

    def test_quitting_reaches_the_plain_x11_icon(self):
        """Its window was sometimes never destroyed, and the app went on running without an icon."""
        done = threading.Event()
        icon = type("Icon", (), {"__module__": "pystray._xorg"})()
        icon.stop, icon._display = mock.Mock(), mock.Mock(sync=done.set)
        self.panel.__dict__.update(icon=icon, _stopped=threading.Event(), _download_lock=threading.Lock(), _save_thread=None)
        self.panel._on_quit(None, None)
        self.assertTrue(done.wait(5))
        icon.stop.assert_called_once()


if __name__ == "__main__":
    unittest.main()
