import math
import os
import threading
import time
import tkinter as tk
from tkinter import filedialog
import webbrowser
from pystray import Icon, MenuItem, Menu
from PIL import Image, ImageDraw

import i18n
from i18n import t, tn
from utils.main_thread import on_main_thread
from utils.log_safe import kind_of
from utils.notification_manager import NotificationManager
from utils.open_location import open_location
from core.config import Config
from files import present
from history.present import pause_status
from gui.info import CustomDialog
from gui.tk_owner import get_gui_root
from clipboard.file_utils import save_download_file
from utils import sensitive
from utils.pause import MINUTES
from core.constants import *

if PLATFORM == MACOS:
    from PyObjCTools import AppHelper
    from gui.macos_tray import MacOSTrayIcon as TrayIcon
    from clipboard import clipboard_monitor_mac
elif PLATFORM == WINDOWS:
    from gui.windows_tray import WindowsTrayIcon as TrayIcon
elif PLATFORM.startswith(LINUX) and Icon.__module__ in ("pystray._gtk", "pystray._appindicator"):
    from gui.linux_tray import LinuxTrayIcon as TrayIcon
else:
    TrayIcon = Icon

MACOS_SHUTDOWN_TIMEOUT = 15


def item(key, text, action, **kwargs):
    entry = MenuItem(text, action, **kwargs)
    # Labels change with the state and the language, so rows need an identity
    # independent of their displayed text.
    entry._clipcascade_key = key
    return entry


class TaskbarPanel:
    _offers_move = False  # Whether the menu has the entry that moves the account to a key of its own.
    pins = withheld = hotkeys_panel = report_panel = licences_panel = None

    def __init__(
        self,
        on_connect_callback: callable = None,
        on_disconnect_callback: callable = None,
        on_logoff_callback: callable = None,
        github_url: str = GITHUB_URL,
        donation_url: str = None,
        ws_interface=None,  # type= interfaces.ws_interface.WSInterface
        config: Config = None,
        on_shutdown_callback: callable = None,
        history_panel=None,  # type= history.panel.HistoryPanel
        files_panel=None,  # type= files.panel.FilesPanel
        link_panel=None,  # type= link.panel.LinkPanel
        share_panel=None,  # type= utils.share_page.SharePanel
        update_panel=None,  # type= utils.update_panel.UpdatePanel
        signed_in_panel=None,  # type= utils.signed_in.SignedInPanel
        account_panel=None,  # type= account.panel.AccountPanel
        on_sign_in_again_callback: callable = None,
        pause=None,  # type= utils.pause.Pause
        hold=None,  # type= utils.hold_next.HoldNext
        programs_panel=None,  # type= utils.programs_panel.ProgramsPanel
        on_plain_text: callable = None,
        on_clean_link: callable = None,
        pins=None,  # type= pins.service.PinSync
        withheld=None,  # type= utils.withheld.Withheld
        on_send_withheld: callable = None,
        hotkeys_panel=None,  # type= utils.hotkeys_panel.HotkeysPanel
        report_panel=None,  # type= utils.report_panel.ReportPanel
        licences_panel=None,  # type= utils.licences_panel.LicencesPanel
    ):
        self.on_connect_callback = on_connect_callback
        self.on_disconnect_callback = on_disconnect_callback
        self.on_logoff_callback = on_logoff_callback
        self.github_url = github_url
        self.donation_url = donation_url
        self.ws_interface = ws_interface
        self.config = config
        self.on_shutdown_callback = on_shutdown_callback
        self.history_panel = history_panel
        self.files_panel = files_panel
        self.link_panel = link_panel
        self.share_panel = share_panel
        self.update_panel = update_panel
        self.signed_in_panel = signed_in_panel
        self.account_panel = account_panel
        self.on_sign_in_again_callback = on_sign_in_again_callback
        self.pause, self.hold = pause, hold
        self.programs_panel = programs_panel
        self.hotkeys_panel, self.report_panel = hotkeys_panel, report_panel
        self.licences_panel = licences_panel
        self.on_plain_text, self.on_clean_link = on_plain_text, on_clean_link
        self.pins = pins
        self.withheld, self.on_send_withheld = withheld, on_send_withheld
        self.version_is_latest = False
        self.new_version = ""  # What the menu offers to look at.
        self.files_status = ""  # What is being sent or received now.
        self.history_hotkey = ""  # Shown next to the menu entry once registered.
        self.plain_text_hotkey = ""
        self._shutdown_done = threading.Event()
        self._shutdown_watchdog = None

        self.is_disconnecting = False
        self.disconnecting_items = None
        self.is_file_download_enabled = False
        self._download_in_progress = False
        self._download_lock = threading.Lock()
        self._save_thread = None
        self.download_status = ""
        self.file_download_items = None
        self._stopped = threading.Event()
        self._icon_lock = threading.Lock()  # Guards the two below.
        self._icon_wanted = None
        self._icon_changing = False
        self.previous_connection_status = None
        self.previous_stats: str = ""
        self.previous_stats_items = None

        self.root = get_gui_root()
        self.root.withdraw()  # Hide the root window

        # Hide dock icon on macOS after creating tkinter window
        if PLATFORM == MACOS:
            try:
                from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
                NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
            except ImportError:
                pass

        # Initial state: Connected
        self.is_connected = True

        # Create the tray icon
        self.icon = TrayIcon(
            "ClipCascade", self._current_icon(), menu=self.create_menu()
        )

        self.icon.title = self._shown_title = self._title()
        self._icon_paused = self._paused
        if self.pause is not None:
            self.pause.add_listener(self._pause_changed)
        if self.withheld is not None:
            self.withheld.on_change = self.update_menu

        self.update_stats()  # Start the stats update thread

    def run(self):
        if PLATFORM == WINDOWS:
            try:
                self.icon.run_with_shutdown(lambda: self._on_quit(None, None))
            finally:
                self._stopped.set()
                self.root.destroy()
            return
        if PLATFORM != MACOS:
            try:
                self.icon.run()
            finally:
                self._stopped.set()
            return

        # PyObjC callbacks re-entering Tk's macOS mainloop can corrupt its
        # saved Python thread state. Let AppKit own the tray's event loop.
        try:
            self.icon.run_with_shutdown(lambda: self._on_quit(None, None))
        finally:
            self._stopped.set()
            self.icon.stop()

    def _begin_macos_shutdown(self, logoff=False, sign_in_again=False):
        with self._download_lock:
            if self._stopped.is_set():
                return
            self._stopped.set()
        logging.info("macOS shutdown requested (logoff=%s)", logoff)
        # Leave the watchdog armed after the UI closes, including while Python
        # waits for remaining threads. Normal process exit kills this daemon.
        self._shutdown_watchdog = threading.Timer(
            MACOS_SHUTDOWN_TIMEOUT, self._macos_shutdown_timeout,
        )
        self._shutdown_watchdog.daemon = True
        self._shutdown_watchdog.start()

        self._close_history()
        # Release native pasteboard objects on the main thread before workers
        # start closing connections. Their later stop() calls are idempotent.
        clipboard_monitor_mac.stop()

        def cleanup():
            try:
                self._wait_for_file_save()
                if self.on_shutdown_callback:
                    self.on_shutdown_callback(logoff, sign_in_again)
            except Exception:
                logging.exception("macOS shutdown cleanup failed")
            finally:
                self._shutdown_done.set()

        threading.Thread(target=cleanup, name="MacOSShutdown", daemon=True).start()
        self._poll_macos_shutdown()

    def _macos_shutdown_timeout(self):
        # A large download may legitimately take longer than the network
        # cleanup timeout. Never force-exit in the middle of writing it.
        if self._save_thread is not None and self._save_thread.is_alive():
            self._shutdown_watchdog = threading.Timer(
                MACOS_SHUTDOWN_TIMEOUT, self._macos_shutdown_timeout,
            )
            self._shutdown_watchdog.daemon = True
            self._shutdown_watchdog.start()
        else:
            os._exit(1)

    def _poll_macos_shutdown(self):
        # Network cleanup may dispatch pasteboard work back to the main thread.
        # Keep servicing AppKit until it finishes; never join it here.
        if self._shutdown_done.is_set():
            logging.info("macOS shutdown cleanup finished")
            self.icon.stop()
        else:
            AppHelper.callLater(0.05, self._poll_macos_shutdown)

    def _create_clipboard_base_image(self):
        """Shared clipboard artwork for normal tray icon and file-download badge variant."""
        width, height = 64, 64
        image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)

        fill_color = (220, 220, 220)
        outline_color = (255, 255, 255)

        board_coords = (12, 12, 52, 57)
        try:
            draw.rounded_rectangle(
                board_coords, radius=5, fill=None, outline=outline_color, width=3
            )
        except (AttributeError, TypeError):
            draw.rectangle(board_coords, fill=None, outline=outline_color)

        clip_coords = (22, 7, 42, 17)
        try:
            draw.rounded_rectangle(
                clip_coords, radius=3, fill=fill_color, outline=outline_color, width=3
            )
        except (AttributeError, TypeError):
            draw.rectangle(clip_coords, fill=fill_color, outline=outline_color)

        return image

    @property
    def _paused(self):
        return self.pause is not None and self.pause.active

    def _current_icon(self):
        image = self.create_clipboard_icon_with_dot() if self.is_file_download_enabled else self.create_clipboard_icon()
        return self._with_pause_bars(image) if self._paused else image

    @staticmethod
    def _with_pause_bars(image):
        """The clipboard, fainter, with two bars over it: told apart by its shape and not by a colour."""
        image = image.copy()
        image.putalpha(image.getchannel("A").point(lambda alpha: alpha * 3 // 5))
        draw = ImageDraw.Draw(image)
        draw.ellipse((22, 24, 62, 64), fill=(240, 180, 41, 255))
        for left in (34, 45):
            draw.rectangle((left, 35, left + 5, 53), fill=(38, 32, 10, 255))
        return image

    def _title(self):
        return "ClipCascade" + (f" · {pause_status(self.pause.snapshot())}" if self._paused else "")

    @on_main_thread
    def _pause_changed(self):
        """It began or ended, or something arrived meanwhile."""
        if self._stopped.is_set():
            return
        if self._icon_paused != self._paused:
            self._icon_paused = self._paused
            self._show_icon(self._current_icon())
        self.update_menu()

    def _show_title(self):
        # The plain X11 icon could keep this request to itself, see _show_icon. Its title is hardly shown anyway.
        title = self._title()
        if title != self._shown_title and not PLATFORM.startswith(LINUX):
            self._shown_title = title
            self._set_title(title)

    @on_main_thread
    def _set_title(self, title):
        self.icon.title = title

    def create_clipboard_icon(self):
        return self._create_clipboard_base_image()

    def create_clipboard_icon_with_dot(self):
        """Same clipboard as normal state, plus a blue notification dot for pending file download."""
        image = self._create_clipboard_base_image().copy()
        draw = ImageDraw.Draw(image)
        width, height = 64, 64

        dot_radius = 8
        dot_center_x = width - dot_radius - 5
        dot_center_y = dot_radius + 5
        dot_bbox = [
            dot_center_x - dot_radius,
            dot_center_y - dot_radius,
            dot_center_x + dot_radius,
            dot_center_y + dot_radius,
        ]
        draw.ellipse(dot_bbox, fill=(0, 128, 255, 255))

        highlight_radius = dot_radius // 2
        highlight_center_x = dot_center_x - highlight_radius // 2
        highlight_center_y = dot_center_y - highlight_radius // 2
        highlight_bbox = [
            highlight_center_x - highlight_radius,
            highlight_center_y - highlight_radius,
            highlight_center_x + highlight_radius,
            highlight_center_y + highlight_radius,
        ]
        draw.ellipse(highlight_bbox, fill=(255, 255, 255, 180))

        return image

    def create_menu(self, item_: tuple = None):
        """Create the menu for the tray icon.

        Args:
            item_ (tuple, optional): The item that triggered the menu. Defaults to None.
            item_ = (text, location, callback)
        Returns:
            Menu: The menu for the tray icon.
        """
        # Menu items
        menu_items = [
            Menu.SEPARATOR,
            # Another phone needs a sign-in here that still counts.
            *([item("link", t("tray_link"), self._open_link)]
              if self.link_panel is not None and not getattr(self.ws_interface, "sign_in_needed", False) else []),
            *([item("share", t("tray_share"), self._open_share)]
              if self.share_panel is not None and not getattr(self.ws_interface, "sign_in_needed", False) else []),
            *([item("links", t("tray_links"), self._open_links)]
              if self.files_panel is not None and not getattr(self.ws_interface, "sign_in_needed", False) else []),
            *([item("devices", t("tray_devices"), self._open_devices)]
              if self.signed_in_panel is not None and not getattr(self.ws_interface, "sign_in_needed", False) else []),
            *([item("move_key", t("tray_move_key"), self._open_account)] if self._can_move() else []),
            *([item("sync_pins", t("tray_sync_pins"), self._toggle_pins, checked=lambda entry: self.pins.enabled)]
              if self.pins is not None and self.pins.possible else []),
            *([item("hotkeys", t("tray_hotkeys"), lambda icon, entry: self.hotkeys_panel.open())]
              if self.hotkeys_panel is not None else []),
            item("language", t("tray_language"), self._create_language_menu()),
            item("help_menu", t("tray_help_menu"), Menu(
                item("help", t("tray_help"), self._open_help),
                item("homepage", t("tray_homepage"), self._open_homepage),
                *([item("check_update", t("tray_check_update"), self._check_update)] if self.update_panel is not None else []),
                *([item("report", t("tray_report"), lambda icon, entry: self.report_panel.open())]
                  if self.report_panel is not None else []),
                item("logs", t("tray_logs"), self._open_logs),
                item("folder", t("tray_folder"), self._open_program_location),
                Menu.SEPARATOR,
                *([item("licences", t("tray_licences"), lambda icon, entry: self.licences_panel.open())]
                  if self.licences_panel is not None else []),
                item("github", t("tray_github"), self._open_github),
                item("donate", t("tray_donate"), self._open_donate),
                item(
                    "version", t("tray_version_latest" if self.version_is_latest else "tray_version", version=APP_VERSION),
                    None, enabled=False,
                ),
            )),
            Menu.SEPARATOR,
            item("logout", t("tray_logout"), self._on_logoff),
            item("quit", t("tray_quit"), self._on_quit),
        ]

        # Add connect/disconnect option (top of the menu - 0 index)
        if not self.is_connected:
            menu_items.insert(0, item("start_sync", t("tray_start_sync"), self._on_connect))
        else:
            if self.is_disconnecting and self.disconnecting_items is not None:
                menu_items.insert(
                    self.disconnecting_items[1],
                    item(
                        "stop_sync", self.disconnecting_items[0], self.disconnecting_items[2],
                        enabled=False,
                    ),
                )
            else:
                menu_items.insert(0, item("stop_sync", t("tray_stop_sync"), self._on_disconnect))

        # Add update option (before the last 3 items)
        if self.new_version:
            menu_items.insert(
                len(menu_items) - 3, item("update", t("tray_update", latest=self.new_version), self._on_update))

        if self.pause is not None:
            menu_items.insert(0, self._pause_entry())
        if self.on_plain_text is not None:
            menu_items.insert(0, self._just_copied_entry())

        # A waiting file is what a double-click should handle first.
        file_waiting = self.is_file_download_enabled and self.file_download_items is not None

        # Add files options (top of the menu - 0 index)
        if self.files_panel is not None:
            menu_items.insert(0, item("files", t("tray_files"), self._open_files))
        # Add history option (top of the menu - 0 index)
        if self.history_panel is not None:
            label = t("tray_history")
            if self.history_hotkey:
                label += f"\t{self.history_hotkey}"  # Windows aligns text after a tab as a shortcut.
            menu_items.insert(0, item("history", label, self._open_history, default=not file_waiting))
        # Add files download option (top of the menu - 0 index)
        if file_waiting:
            menu_items.insert(
                self.file_download_items[1],
                item(
                    "download",
                    self.file_download_items[0],
                    self.file_download_items[2],
                    default=True,
                    enabled=not self._download_in_progress,
                ),
            )

        if self.download_status:
            menu_items.insert(0, item("download_status", self.download_status, None, enabled=False))

        if self.files_status:
            menu_items.insert(0, item("files_status", self.files_status, self._open_files))

        arrived = self.pause.snapshot()["arrived"] if self._paused else 0
        if arrived and self.history_panel is not None:
            menu_items.insert(0, item("arrived", t("tray_arrived", count=arrived), self._open_history))

        if self.withheld is not None and self.withheld.kind is not None:
            menu_items.insert(0, item(
                "send_withheld", t("tray_send_withheld"), lambda icon, entry: self.on_send_withheld()))

        # Add stats option (top of the menu - 0 index)
        status = self._connection_status()
        plain = [t(f"status_{name}") for name in ("connected", "reconnecting", "disconnected")]
        if self.previous_stats_items is not None and self.previous_stats_items[0] not in plain:
            menu_items.insert(
                self.previous_stats_items[1],
                item(
                    "stats",
                    self.previous_stats_items[0],
                    self.previous_stats_items[2],
                    enabled=self.previous_stats_items[2] is not None,
                ),
            )

        if not self.config.data.get("cipher_enabled", True) and not self.config.data.get("accountKey"):
            menu_items.insert(0, item("not_encrypted", t("tray_not_encrypted"), None, enabled=False))
        if self.on_sign_in_again_callback is not None and getattr(self.ws_interface, "sign_in_needed", False):
            menu_items.insert(0, item("sign_in_again", t("tray_sign_in_again"), self._on_sign_in_again))
        menu_items.insert(0, item("connection_status", t("tray_status", status=status), None, enabled=False))
        return Menu(*menu_items)

    def _pause_entry(self):
        if self._paused:
            return item("resume", t("tray_resume"), lambda icon, entry: self.pause.end())

        def choice(minutes):
            text = t("pause_open_end") if minutes is None else t("pause_minutes", count=minutes)
            return item(f"pause_{minutes or 'open_end'}", text, lambda icon, entry: self._begin_pause(minutes))

        return item("pause", t("tray_pause"), Menu(*map(choice, (*MINUTES, None))))

    def _toggle_pins(self, icon, entry):
        if not self.pins.set_enabled(not self.pins.enabled):
            self._show_tray_message(t("preferences_not_saved"))
        self.update_menu()

    def _begin_pause(self, minutes):
        if not self.pause.begin(minutes):
            self._show_tray_message(t("pause_not_saved"))

    def _just_copied_entry(self):
        """One entry for all that has to do with single copies, so that the menu itself stays short."""
        armed = self.hold.armed
        plain = t("tray_plain_text")
        if self.plain_text_hotkey:
            plain += f"\t{self.plain_text_hotkey}"
        return item("just_copied", t("tray_just_copied_armed" if armed else "tray_just_copied"), Menu(
            item("hold_next", t("tray_hold_next"), self._hold_next, checked=lambda entry: armed),
            item("plain_text", plain, lambda icon, entry: self.on_plain_text()),
            item("clean_link", t("tray_clean_link"), lambda icon, entry: self.on_clean_link()),
            Menu.SEPARATOR,
            item("sensitive", t("sensitive_setting"), self._create_sensitive_menu()),
            *([item("programs", t("tray_programs"), lambda icon, entry: self.programs_panel.open())]
              if self.programs_panel is not None else []),
        ))

    def _hold_next(self, icon=None, item=None):
        self.hold.disarm() if self.hold.armed else self.hold.arm()
        self.update_menu()

    def _create_sensitive_menu(self):
        def choice(name):
            return item(
                f"sensitive_{name}", t(f"sensitive_choice.{name}"), lambda icon, entry: self._set_sensitive(name),
                radio=True, checked=lambda entry: sensitive.choice(self.config) == name)

        return Menu(*map(choice, sensitive.CHOICES))

    def _set_sensitive(self, name):
        # In a thread: what is marked already changes with it, and the history may be busy.
        def work():
            if not self.history_panel.service.set_sensitive_choice(name):
                self._show_tray_message(t("preferences_not_saved"))
            self.update_menu()

        threading.Thread(target=work, name="Sensitive", daemon=True).start()

    def _create_language_menu(self):
        choices = {i18n.AUTO: t("language_auto"), **i18n.LANGUAGES}

        def choice(code, label):
            return item(
                f"language_{code}", label, lambda icon, entry: self._set_language(code), radio=True,
                checked=lambda entry: self.config.data.get("language", i18n.AUTO) == code,
            )

        return Menu(*(choice(code, label) for code, label in choices.items()))

    def _set_language(self, language):
        if not self.config.save_preferences({"language": language}):
            self._show_tray_message(t("preferences_not_saved"))
            return
        i18n.set_language(language)
        # A waiting file keeps its label otherwise, until the next copy.
        if self.file_download_items is not None:
            self.file_download_items = (
                tn("tray_download", self._waiting_files), *self.file_download_items[1:])
        self.update_menu()

    def _open_history(self, icon=None, item=None):
        self.history_panel.open()

    def _open_files(self, icon=None, item=None):
        self.files_panel.open()

    def _open_links(self, icon=None, item=None):
        self.files_panel.open(view="links")

    def _open_link(self, icon=None, item=None):
        self.link_panel.open()

    def _open_devices(self, icon=None, item=None):
        self.signed_in_panel.open()

    def _can_move(self):
        """Always there for an account without a key of its own, when the server can give it one."""
        return (self.account_panel is not None and getattr(self.ws_interface, "can_move", False) is True
                and not self.ws_interface.sign_in_needed)

    def _open_account(self, icon=None, item=None):
        self.account_panel.open()

    def _open_share(self, icon=None, item=None):
        page = self.share_panel.page
        if page.state != "on":
            self.share_panel.open()
            return
        # Starting a browser can take a while, and the menu has to go on working.
        threading.Thread(target=self.open_webbrowser, args=(page.address,), daemon=True).start()

    def _connection_status(self):
        status = self._status_of_connection()
        if not self._paused:
            return status
        paused = pause_status(self.pause.snapshot())
        # While all is well, the pause is what there is to say.
        return paused if status == t("status_connected") else t("status_and_pause", status=status, pause=paused)

    def _status_of_connection(self):
        if self.is_disconnecting:
            return t("status_stopping")
        if not self.is_connected:
            return t("status_stopped")
        if self.ws_interface is not None and self.ws_interface.is_connected:
            return t("status_connected")
        if self.ws_interface is not None and self.ws_interface.disconnected:
            return t("status_disconnected")
        if getattr(self.ws_interface, "stopped_for", None) == "server_older":
            return t("status_server_older")
        if getattr(self.ws_interface, "sign_in_needed", False):
            return t("status_sign_in_needed")
        return t("status_reconnecting")

    @on_main_thread
    def update_menu(self, item_: tuple = None):
        if not self._stopped.is_set():
            self.icon.menu = self.create_menu(item_=item_)

    def update_stats(self):
        threading.Thread(target=self._update_stats_thread, daemon=True).start()

    def _update_stats_thread(self):
        was_connected = was_armed = False
        while not self._stopped.is_set():
            if self.update_panel is not None:
                self._look_at_updates(self.update_panel.checker)
            current_stats = self.ws_interface.get_stats()
            connection_status = self._connection_status()
            stats_changed = current_stats is not None and self.previous_stats != current_stats
            if stats_changed:
                self.previous_stats = current_stats
                self.previous_stats_items = (current_stats, 0, None)
            files_status = ""
            if self.files_panel is not None:
                files = self.files_panel.service
                files_status = present.tray_text(files.transfers(), len(files.requests()))
            if self.share_panel is not None:
                # The server can be another one after each connection, or set up in another way.
                connected = bool(self.ws_interface.is_connected)
                if connected and not was_connected:
                    self.share_panel.page.ask()
                was_connected = connected
            armed = self.hold is not None and self.hold.armed
            self._show_title()
            if (stats_changed or armed != was_armed or connection_status != self.previous_connection_status
                    or files_status != self.files_status or self._can_move() != self._offers_move):
                self._offers_move = self._can_move()
                was_armed = armed
                self.previous_connection_status = connection_status
                self.files_status = files_status
                self.update_menu()
            self._stopped.wait(1)

    def _look_at_updates(self, checker):
        status, offer = checker.status, checker.offer
        latest = bool(status) and status[1] == APP_VERSION
        new_version = offer[1] if offer else ""
        if (latest, new_version) != (self.version_is_latest, self.new_version):
            self.version_is_latest, self.new_version = latest, new_version
            self.update_menu()
        told = checker.claim_alert()
        if told:
            # In a thread: a notification can take seconds, and this one also shows the connection.
            threading.Thread(
                target=NotificationManager(self.config).notify,
                args=(t("update_notice_title"), t("update_notice", latest=told[1])),
                kwargs={"preference": "update_notifications"}, daemon=True,
            ).start()

    def _show_tray_message(self, message, msg_type="error", timeout=None):
        if PLATFORM in (WINDOWS, MACOS) or PLATFORM.startswith(LINUX):
            NotificationManager(self.config).notify(
                t("error" if msg_type == "error" else "info"),
                message, preference=None,
            )
            return
        dialog = CustomDialog(message, msg_type=msg_type, timeout=timeout)
        # Wait only for this dialog, not for every Tk window (including the
        # hidden tray owner) to be destroyed.
        dialog.wait_window()

    def open_webbrowser(self, url):
        try:
            if not webbrowser.open(url):
                self._show_tray_message(t("browser_failed", url=url))
        except Exception as e:
            logging.error("Failed to open the browser: %s", kind_of(e))
            self._show_tray_message(t("browser_failed", url=url))

    def _on_update(self, icon, item):
        self.update_panel.open()

    def _check_update(self, icon, item):
        self.update_panel.check()

    def _on_connect(self, icon, item):
        if self.on_connect_callback:
            try:
                self.on_connect_callback()
            except Exception as e:
                pass
            self.is_connected = True
            self.update_menu()

    def _on_disconnect(self, icon, item):
        if self.on_disconnect_callback:
            self.on_disconnect_callback()
            if self.ws_interface is not None and self.ws_interface.is_auto_reconnecting:
                threading.Thread(
                    target=self._wait_to_disconnect, args=(icon, item), daemon=True
                ).start()
            else:
                self.is_connected = False
                self.update_menu()

    def _wait_to_disconnect(self, icon, item):
        """
        Wait for the auto-reconnect timer to expire before disconnecting.
        """
        if self.ws_interface is None:
            return

        timeout = math.ceil(self.ws_interface.get_total_timeout() / 1000)
        while timeout > 0:
            self.is_disconnecting = True
            self.disconnecting_items = (
                t("tray_stopping", seconds=timeout),
                0,
                None,
            )  # text, location, callback
            self.update_menu()
            time.sleep(1)  # seconds
            timeout -= 1
        self.is_disconnecting = False
        self.disconnecting_items = None
        self.ws_interface.is_auto_reconnecting = False
        self.is_connected = False
        self.update_menu()

    def _open_homepage(self, icon, item):
        self.open_webbrowser(self.config.data["server_url"])

    def _open_github(self, icon, item):
        self.open_webbrowser(self.github_url)

    def _open_help(self, icon, item):
        self.open_webbrowser(HELP_URL)

    def _open_donate(self, icon, item):
        if self.donation_url is not None:
            self.open_webbrowser(self.donation_url)

    def open_location(self, path):
        open_location(path)

    def _open_logs(self, icon, item):
        log_file_path = os.path.join(get_program_files_directory(), LOG_FILE_NAME)
        if os.path.exists(log_file_path):
            try:
                self.open_location(log_file_path)
            except Exception as e:
                logging.error("Failed to open the log file: %s", kind_of(e))
                self._show_tray_message(t("log_open_failed", path=log_file_path))
        else:
            self._show_tray_message(t("log_missing", path=log_file_path))

    def _open_program_location(self, icon, item):
        try:
            program_location = get_program_files_directory()
            self.open_location(program_location)
        except Exception as e:
            logging.error("Failed to open the program location: %s", kind_of(e))
            self._show_tray_message(t("folder_open_failed", path=program_location))

    @on_main_thread
    def enable_files_download(self, files):
        if self._stopped.is_set():
            return
        if not self._download_in_progress:
            self.download_status = ""
        self.is_file_download_enabled = True
        self._show_icon(self._current_icon())
        self._waiting_files = len(files)
        self.file_download_items = (
            tn("tray_download", len(files)),
            0,
            lambda icon, item: self._on_download(icon, item, files),
        )
        self.update_menu()

    @on_main_thread
    def disable_files_download(self):
        """Runs before every copy goes out and after every one that arrives, usually with nothing to do."""
        if self._stopped.is_set():
            return
        waiting = self.is_file_download_enabled or self.file_download_items is not None
        if not waiting and (self._download_in_progress or not self.download_status):
            return
        if not self._download_in_progress:
            self.download_status = ""
        self.is_file_download_enabled = False
        self.file_download_items = None
        if waiting:
            self._show_icon(self._current_icon())
        self.update_menu()

    def _show_icon(self, image):
        """Never waits for the plain X11 icon.

        python-xlib can keep a request to itself while another thread reads events. The change then
        waits for the next event, whenever that comes, and the copy that caused it would wait too.
        """
        if type(self.icon).__module__ != "pystray._xorg":
            self.icon.icon = image
            return
        with self._icon_lock:
            self._icon_wanted = image
            if self._icon_changing:
                return
            self._icon_changing = True
        threading.Thread(target=self._change_x11_icon, name="X11Icon", daemon=True).start()

    def _change_x11_icon(self):
        while True:
            with self._icon_lock:
                image, self._icon_wanted = self._icon_wanted, None
                if image is None or self._stopped.is_set():
                    self._icon_changing = False
                    return
            change = threading.Thread(target=setattr, args=(self.icon, "icon", image), daemon=True)
            change.start()
            change.join(1)
            while change.is_alive() and not self._stopped.is_set():
                self._sync_x11_icon()  # A round trip gets it going again.
                change.join(1)

    @on_main_thread
    def _set_download_status(self, message):
        if self._stopped.is_set():
            return
        self.download_status = message
        self.update_menu()

    def _choose_download_directory(self, files):
        if (PLATFORM == MACOS or PLATFORM.startswith(LINUX)) and threading.current_thread() is not threading.main_thread():
            # A GTK callback can be serviced by the clipboard's GTK loop.
            # Let the existing download fallback handle this without touching Tk.
            raise RuntimeError("Download picker must run on the main thread")
        if PLATFORM == MACOS:
            # AppKit owns the tray loop. A Tk picker would re-enter Tcl from
            # an AppKit callback, which can corrupt Tk's saved thread state.
            from AppKit import NSOpenPanel, NSModalResponseOK
            from Foundation import NSURL

            panel = NSOpenPanel.openPanel()
            panel.setTitle_(tn("choose_save_folder", len(files)))
            panel.setCanChooseDirectories_(True)
            panel.setCanChooseFiles_(False)
            panel.setAllowsMultipleSelection_(False)
            panel.setCanCreateDirectories_(True)
            panel.setDirectoryURL_(NSURL.fileURLWithPath_(get_downloads_folder()))
            if panel.runModal() == NSModalResponseOK:
                return str(panel.URL().path())
            return ""
        title = tn("choose_save_folder", len(files))
        if PLATFORM == WINDOWS:
            # Downloads run on a worker. A temporary Tk root can outlive that
            # worker through Python cycles and crash Tcl when another thread
            # collects it. Use the native shell picker without creating Tcl.
            from pythoncom import CoInitializeEx, CoUninitialize, COINIT_APARTMENTTHREADED
            from win32com.shell import shell, shellcon
            import win32gui

            def initialize_picker(hwnd, message, unused, initial_directory):
                if message == shellcon.BFFM_INITIALIZED:
                    win32gui.SendMessage(
                        hwnd, shellcon.BFFM_SETSELECTIONW, 1, initial_directory
                    )

            CoInitializeEx(COINIT_APARTMENTTHREADED)
            try:
                pidl, _, _ = shell.SHBrowseForFolder(
                    0, None, title,
                    # BIF_NEWDIALOGSTYLE (0x40) is absent from pywin32's shellcon.
                    shellcon.BIF_RETURNONLYFSDIRS | shellcon.BIF_EDITBOX | 0x40,
                    initialize_picker, get_downloads_folder(),
                )
                return shell.SHGetPathFromIDListW(pidl) if pidl is not None else ""
            finally:
                CoUninitialize()
        return filedialog.askdirectory(
            parent=self.root, title=title, initialdir=get_downloads_folder()
        )

    def _on_download(self, icon, item, files):
        if self._stopped.is_set() or self._download_in_progress:
            return
        self._download_in_progress = True
        if PLATFORM == WINDOWS:
            # A shell dialog must not run inside pystray's window procedure.
            # Keep the tray message loop free to process refreshes and clicks.
            try:
                threading.Thread(
                    target=self._start_download, args=(files,),
                    name="WindowsFileDownload", daemon=True,
                ).start()
            except Exception:
                self._download_in_progress = False
                raise
            return
        self._start_download(files)

    def _start_download(self, files):
        try:
            try:
                if self.config.data["default_file_download_location"] != "":
                    target_directory = self.config.data[
                        "default_file_download_location"
                    ]
                else:
                    target_directory = self._choose_download_directory(files)
                if not target_directory:
                    logging.debug("No directory selected. Exiting.")
                    self._download_in_progress = False
                    self.update_menu()
                    return
            except (RuntimeError, tk.TclError) as error:
                target_directory = os.path.join(
                    get_program_files_directory(), "downloads"
                )
                if not os.path.exists(target_directory):
                    os.makedirs(target_directory)
                logging.error(
                    "Failed to open the download directory picker (%s). Saving in the program's own folder", kind_of(error))
                message = t("saving_to_app_folder", folder=target_directory)
                if PLATFORM == WINDOWS:
                    NotificationManager(self.config).notify(
                        t("notify_download_folder"), message, preference=None,
                    )
                else:
                    self._show_tray_message(message, msg_type="info", timeout=5000)

            pending_files = list(files.items())
            total = len(pending_files)
            self._set_download_status(tn("saving_progress", total, saved=0))

            def save_files():
                saved = 0
                notifier = NotificationManager(self.config)
                failed = False
                try:
                    for filename, file_obj in pending_files:
                        save_download_file(
                            target_directory, filename, file_obj.getvalue(), files.keys()
                        )
                        saved += 1
                        self._set_download_status(tn("saving_progress", total, saved=saved))
                    message = tn("saved_to", saved, folder=target_directory)
                    title = t("notify_download_done")
                except Exception as error:
                    failed = True
                    logging.error("Failed to download files: %s", kind_of(error))
                    message = t("save_failed_partial", saved=saved, count=total, error=error)
                    title = t("notify_download_failed")
                finally:
                    self._download_in_progress = False
                self._set_download_status(message)
                notifier.notify(
                    title, message,
                    preference=None if failed else "download_notifications",
                )

            # Serialize starting a save against shutdown on every platform:
            # shutdown either waits for this save or prevents it from starting.
            with self._download_lock:
                if self._stopped.is_set():
                    self._download_in_progress = False
                    return
                self._save_thread = threading.Thread(
                    target=save_files, name="FileSave", daemon=False,
                )
                self._save_thread.start()
        except Exception as e:
            self._download_in_progress = False
            logging.error("Failed to start file download: %s", kind_of(e))
            message = t("save_failed", error=e)
            self._set_download_status(message)
            if PLATFORM == WINDOWS:
                NotificationManager(self.config).notify(
                    t("notify_download_failed"), message, preference=None,
                )
            else:
                self._show_tray_message(message)

    def _close_history(self):
        # First of all, so that stopping sync below also stops the monitor.
        if self.history_panel is not None:
            self.history_panel.service.begin_shutdown()

    def _wait_for_file_save(self):
        save_thread = self._save_thread
        if save_thread is not None and save_thread.is_alive():
            logging.info("Waiting for file saving to finish before quitting")
            save_thread.join()

    def _begin_threaded_shutdown(self, callback=None):
        with self._download_lock:
            if self._stopped.is_set():
                return
            self._stopped.set()
        self._close_history()

        def finish_shutdown():
            try:
                self._wait_for_file_save()
                if callback is not None:
                    callback()
            except Exception as error:
                logging.exception("Tray shutdown cleanup failed")
                self._show_tray_message(t("tray_logout_failed", error=error))
            finally:
                # Each backend schedules stop on its UI loop. On Windows, run()
                # then destroys Tk on the thread that created it.
                self.icon.stop()
                if type(self.icon).__module__ == "pystray._xorg":
                    # python-xlib can keep the request to close the icon's
                    # window to itself while another thread reads events, and
                    # the loop would never end. A round trip sends it.
                    threading.Thread(target=self._sync_x11_icon, daemon=True).start()

        threading.Thread(
            target=finish_shutdown, name="TrayShutdown", daemon=False,
        ).start()

    def _sync_x11_icon(self):
        try:
            self.icon._display.sync()
        except Exception as error:  # The loop has ended and closed the display.
            logging.debug("X11 icon was already gone: %s", error)

    def _on_logoff(self, icon, item):
        if PLATFORM == MACOS:
            self._begin_macos_shutdown(logoff=True)
            return
        self._begin_threaded_shutdown(self.on_logoff_callback)

    def _on_sign_in_again(self, icon, item):
        if PLATFORM == MACOS:
            self._begin_macos_shutdown(sign_in_again=True)
            return
        self._begin_threaded_shutdown(self.on_sign_in_again_callback)

    @on_main_thread
    def sign_in_again(self):
        """What the entry in the menu does. From any thread."""
        self._on_sign_in_again(None, None)

    def _on_quit(self, icon, item):
        if PLATFORM == MACOS:
            self._begin_macos_shutdown()
            return
        self._begin_threaded_shutdown()
