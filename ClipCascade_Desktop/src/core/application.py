import atexit
import errno
import logging
import signal
import subprocess
import sys
import threading


from core.constants import *

import i18n
from i18n import t
from core.config import Config
from clipboard import clipboard_manager
from files import present
from files.panel import FilesPanel
from files.service import FileService
from finding import home_server, identity
from history.panel import HistoryPanel
from history.present import pause_arrived
from history.service import HistoryService
from link.panel import LinkPanel
from link.service import LinkService
from snippets.service import SnippetService
from utils.global_hotkey import GlobalHotkey
from utils.hold_next import HoldNext
from utils.link_cleaner import clean, is_web_address
from utils.login_errors import (
    LoginFailure, OTHER_SERVER, SERVER_ERROR, SYNC_FAILED, UNKNOWN, UNREACHABLE, classify_exception,
)
from utils.notification_manager import NotificationManager
from utils.open_location import open_location
from utils.pause import Pause
from utils.programs import ProgramRules, supported as programs_supported
from utils.programs_panel import ProgramsPanel
from utils.request_manager import RequestManager
from utils.share_page import SharePage
from utils.signed_in import SignedInPanel
from utils.transport_manager import TransportManager
from utils.cipher_manager import CipherManager
from utils.update_checker import UpdateChecker
from utils.update_panel import UpdatePanel
from stomp_ws.stomp_manager import STOMPManager
from p2p.p2p_manager import P2PManager

if PLATFORM == WINDOWS:
    import ctypes
elif PLATFORM == MACOS or PLATFORM.startswith(LINUX):
    import fcntl


if PLATFORM.startswith(LINUX) and LINUX_USE_CLI_UI:
    import pyfiglet
    from cli.login import LoginForm
    from cli.info import CustomDialog
    from cli.tray import TaskbarPanel
    from cli.echo import Echo
else:
    from gui.login import LoginForm
    from gui.info import CustomDialog
    from gui.tray import TaskbarPanel

USE_CLI = PLATFORM.startswith(LINUX) and LINUX_USE_CLI_UI


class Application:
    def __init__(
        self,
        log_file_path=LOG_FILE_NAME,
        data_file_path=DATA_FILE_NAME,
        mutex_identifier=MUTEX_NAME,
    ):
        self._macos_shutdown_complete = False
        self.history_service = None
        self.history_panel = None
        self.history_hotkey = self.plain_text_hotkey = None
        self.snippets = None
        self.programs_panel = None
        self.file_service = None
        self.files_panel = None
        self.link_service = None
        self.link_panel = None
        self.update_checker = None
        self.update_panel = None
        self.signed_in_panel = None
        self._starts_again = False
        self._mutex = None
        try:
            self.log_file_path = os.path.join(
                get_program_files_directory(), log_file_path
            )
            self.data_file_path = os.path.join(
                get_program_files_directory(), data_file_path
            )
            self.mutex_identifier = mutex_identifier

            if PLATFORM == MACOS or PLATFORM.startswith(LINUX):
                self.lock_file = None  # File(lock) object
                self.mutex_identifier = os.path.join(
                    get_program_files_directory(), self.mutex_identifier
                )

            self.config = Config(
                file_name=self.data_file_path
            )  # Maintain a single configuration instance for the entire application lifecycle.
            self.apply_language()
            self.update_checker = UpdateChecker(self.config, self.version_key())
            if not USE_CLI:
                self.update_panel = UpdatePanel(self.update_checker)

            self.request_manager = RequestManager(self.config)
            self.stomp_manager = STOMPManager(self.config)
            self.p2p_manager = P2PManager(self.config)
            self.transport_manager = TransportManager(
                self.config, self.request_manager, self.stomp_manager, self.p2p_manager
            )
            self.cipher_manager = CipherManager(self.config)
            self.pause = Pause(self.config)
            self.hold = HoldNext(clipboard_manager.clipboard_monitor.position)
            self.program_rules = ProgramRules(self.config)
        except Exception as e:
            CustomDialog(t("init_failed", error=e), msg_type="error").mainloop()

    def apply_language(self):
        # The terminal interface has no translation yet.
        i18n.set_language("en" if USE_CLI else self.config.data["language"])
        if USE_CLI:
            i18n.use_terminal_words()

    def _clipboards(self):
        """One for each transport. They share the one monitor of the clipboard."""
        return [manager.clipboard_manager for manager in (self.stomp_manager, self.p2p_manager)]

    def prepare_pause(self):
        """What keeps copies on this device, before anything looks at the clipboard."""
        for clipboard in self._clipboards():
            clipboard.pause, clipboard.hold = self.pause, self.hold
            if programs_supported():
                clipboard.program_rules = self.program_rules
        changes = [self.pause.count]

        def follow():
            if self.pause.count == changes[0]:
                return  # Something arrived, no more.
            changes[0] = self.pause.count
            if self.pause.active:
                for clipboard in self._clipboards():
                    clipboard.cancel_preparation()  # Nothing more goes out by itself, however large.
            self._look_anew()

        self.pause.on_end = self._tell_pause_is_over
        self.pause.load()
        changes[0] = self.pause.count
        self.pause.add_listener(follow)
        self.program_rules.on_change = self._look_anew
        if not USE_CLI and programs_supported():
            self.programs_panel = ProgramsPanel(self.program_rules)

    def _look_anew(self):
        # In a thread: stopping can wait for a program that does not hand over what was copied.
        def work():
            for clipboard in self._clipboards():
                clipboard.start_anew()

        threading.Thread(target=work, name="ClipboardAnew", daemon=True).start()

    def _tell_pause_is_over(self, arrived, lost, by_itself):
        text = " ".join(filter(None, (
            t("pause_over_text") if by_itself else "", pause_arrived({"arrived": arrived, "lost": lost}))))
        if text:
            threading.Thread(target=NotificationManager(self.config).notify, args=(t("pause_over_title"), text),
                             kwargs={"preference": None}, daemon=True).start()

    # What the tray offers for what was just copied ----------------------------------

    def _clipboard(self):
        return clipboard_manager.monitor_owner() or self._clipboards()[0]

    def remove_formatting(self, by_menu=True):
        """Runs on a thread of its own: another program may be slow to hand over what was copied."""
        def work():
            try:
                found = self._clipboard().remove_formatting()
            except Exception as error:
                logging.error("Could not remove the formatting (%s)", type(error).__name__)
                found = "busy"
            if found != "text":
                self._tell("plain_not_title", f"plain_not.{found or 'empty'}")
            elif by_menu:  # With the shortcut, pasting shows it.
                self._tell("plain_title", "plain_text")

        threading.Thread(target=work, name="PlainText", daemon=True).start()

    def clean_last_link(self):
        def work():
            try:
                kind, text = self._clipboard().read_now()
            except Exception as error:
                logging.error("Could not read the clipboard (%s)", type(error).__name__)
                kind, text = "busy", None
            if kind in ("private", "busy"):
                self._tell("plain_not_title", f"plain_not.{kind}")
            elif kind != "text" or not is_web_address(text):
                self._tell("link_nothing_title", "link_none")
            elif (link := clean(text)) is None:
                self._tell("link_nothing_title", "link_nothing")
            else:
                self.history_panel.open(link=link)

        threading.Thread(target=work, name="CleanLink", daemon=True).start()

    def _tell(self, title, text):
        NotificationManager(self.config).notify(t(title), t(text), preference=None)

    def prepare_history(self):
        """Connect the history to the clipboard. The terminal interface has no history window."""
        if USE_CLI:
            return
        self.history_service = HistoryService(
            self.config, os.path.join(get_user_data_directory(), HISTORY_FILE_NAME),
            old_path=os.path.join(get_program_files_directory(), HISTORY_FILE_NAME))
        self.snippets = SnippetService(os.path.join(get_user_data_directory(), SNIPPETS_FILE_NAME))
        clipboards = self._clipboards()
        for clipboard in clipboards:
            clipboard.history = self.history_service

        def copy(kind, content, here=False):
            # Only the transport in use knows about texts it just received.
            for clipboard in clipboards:
                clipboard.forget_received()
            self._clipboard().copy_from_history(kind, content, here)

        def send(kind, content):
            return self.transport_manager.is_connected and self._clipboard().send_by_hand(kind, content)

        def switched():
            for clipboard in clipboards:
                clipboard.update_history_monitor()

        self.history_panel = HistoryPanel(
            self.history_service, copy, snippets=self.snippets, send=send, pause=self.pause)
        self.history_service.on_switched = switched

    def stop_history(self):
        for hotkey in (self.history_hotkey, self.plain_text_hotkey):
            if hotkey is not None:
                hotkey.stop()
        if self.programs_panel is not None:
            self.programs_panel.close()
        if self.history_panel is not None:
            self.history_service.begin_shutdown()
            self.history_panel.close()

    def start_files(self):
        """Offer sending files straight to the user's other devices. The terminal interface has no window for it."""
        if USE_CLI:
            return
        self.file_service = FileService(self.config, on_end=self._tell_file_transfer_ended)
        self.files_panel = FilesPanel(self.file_service, open_location)
        self.file_service.start()

    def _tell_file_transfer_ended(self, transfer):
        receiving = transfer["direction"] == "receive"
        if not receiving and self.files_panel.is_open:
            return  # The window that sent it says so.
        notice = present.notification(transfer)
        if notice is not None:
            NotificationManager(self.config).notify(
                *notice, preference="download_notifications" if receiving and transfer["reason"] == "done" else None)

    def stop_files(self):
        if self.file_service is not None:
            self.file_service.stop()
            self.files_panel.close()

    def prepare_link(self):
        """Let phones sign in with a QR code. The terminal interface has no window for it."""
        if USE_CLI:
            return
        self.link_service = LinkService(self.config)
        self.link_panel = LinkPanel(self.link_service)
        self.signed_in_panel = SignedInPanel(self.config)

    def stop_link(self):
        if self.link_service is not None:
            self.link_service.stop()
            self.link_panel.close()
            self.signed_in_panel.close()

    def setup_logging(self):
        LOG_FORMAT = "%(asctime)s - %(levelname)s - %(message)s"
        logging.basicConfig(
            level=LOG_LEVEL,
            format=LOG_FORMAT,
            filename=self.log_file_path,
            filemode="w",
        )

    def ensure_single_instance(self):
        if PLATFORM == WINDOWS:
            create_mutex = ctypes.windll.kernel32.CreateMutexW
            create_mutex.restype = ctypes.c_void_p
            self._mutex = create_mutex(None, False, self.mutex_identifier)
            if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
                CustomDialog(t("already_running"), msg_type="warning").mainloop()
                sys.exit(0)
        elif PLATFORM == MACOS or PLATFORM.startswith(LINUX):
            if PLATFORM == MACOS:
                app_dir = get_program_files_directory()
                if not os.path.exists(app_dir):
                    try:
                        os.makedirs(app_dir)
                    except Exception as e:
                        CustomDialog(
                            t("folder_not_created", path=app_dir, error=e), msg_type="error",
                        ).mainloop()
                        sys.exit(1)

            # The kernel lock determines ownership, not the file's existence or PID.
            # Keep the same file in place so all launches lock the same inode.
            try:
                self.create_lock_file()
            except OSError as error:
                if error.errno not in (errno.EAGAIN, errno.EWOULDBLOCK):
                    raise
                CustomDialog(t("already_running"), msg_type="warning").mainloop()
                sys.exit(0)

            # Backup cleanup paths for crashes / signals — finally in run() only
            # runs on normal completion or handled exceptions.
            atexit.register(self._cleanup_lock_file)
            self._install_signal_handlers()

    def create_lock_file(self, path=None):
        if path is None:
            path = self.mutex_identifier

        if PLATFORM == MACOS or PLATFORM.startswith(LINUX):
            lock_file = open(path, "a+")
            try:
                fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                lock_file.seek(0)
                lock_file.truncate()
                lock_file.write(str(os.getpid()))
                lock_file.flush()
            except BaseException:
                lock_file.close()
                raise
            self.lock_file = lock_file

    def _install_signal_handlers(self):
        def _handler(signum, _frame):
            self._cleanup_lock_file()
            # Re-raise default behavior so the process actually exits.
            signal.signal(signum, signal.SIG_DFL)
            os.kill(os.getpid(), signum)

        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP) if hasattr(signal, "SIGHUP") else (signal.SIGTERM, signal.SIGINT):
            try:
                signal.signal(sig, _handler)
            except (ValueError, OSError):
                # Some platforms / non-main-thread inits disallow this; skip silently.
                pass

    def _cleanup_lock_file(self):
        if PLATFORM != MACOS and not PLATFORM.startswith(LINUX):
            return
        if self.lock_file is None:
            return
        # Closing releases the kernel lock, including after a crash. Never unlink
        # the file: another process may already have it open or acquire it next.
        try:
            self.lock_file.close()
        except Exception:
            pass
        self.lock_file = None

    def authenticate_and_connect(self):
        was_signed_out = False
        # Attempt to connect with existing cookie
        if self.config.data.get("cookie") and (
            not self.config.data["cipher_enabled"]
            or self.config.data.get("hashed_password") is not None
        ):
            ws_conn_successful, msg = self._get_ws_manager().connect()
            if ws_conn_successful:
                self._get_ws_manager().is_login_phase = False
                return False  # Reused saved login; keep its current storage.
            if self._get_ws_manager().retrying_can_help:
                # The computer often starts before its network does. That says
                # nothing about the saved login, so go on without a window.
                logging.warning("Not connected yet: %s", msg)
                self.stomp_manager.clipboard_manager.watch_before_connecting()
                self._get_ws_manager().keep_trying()
                return False
            was_signed_out = self._get_ws_manager().was_signed_out

        # enable login form
        used_saved_credentials = False
        display_login_success_dialog = False
        if USE_CLI:
            Echo("═" * 14 + "\n║ LOGIN FORM ║\n" + "═" * 14)
        while True:
            if (
                self.config.data.get("cookie") is not None
                and self.config.data["save_password"]
                and self.config.data["cipher_enabled"] == False
                and not used_saved_credentials
                # Signed out on another device, usually. A saved password must not undo that by itself.
                and not was_signed_out
            ):
                # Attempt to connect with password when using saved credentials
                used_saved_credentials = True
                error = self._sign_in()
            else:
                display_login_success_dialog = True
                self.config.data["password"] = ""  # Clear the password
                if USE_CLI:
                    LoginForm(self.config).mainloop()
                    error = self._sign_in_with_form_data()
                else:
                    # The form stays open while signing in and shows its errors itself.
                    login_form = LoginForm(self.config, on_submit=self._sign_in_with_form_data)
                    login_form.watch_updates(self.update_checker, self.update_panel)
                    login_form.watch_servers(home_server.servers_nearby)
                    if was_signed_out:
                        login_form.explain("login_signed_out")
                        was_signed_out = False
                    login_form.offer_programs(self.programs_panel)
                    login_form.mainloop()  # wait until login form is closed
                    if login_form.cancelled:
                        # Exit outside Tk's callback: SystemExit inside a callback
                        # can be intercepted by Tcl while wait_window is running.
                        sys.exit(0)
                    error = None

            if error is None:
                if display_login_success_dialog and not self.config.data.get("hide_login_success_dialog", False):
                    dialog_options = {}
                    if not USE_CLI:
                        dialog_options["on_dont_show_again"] = lambda: self.config.save_preferences(
                            {"hide_login_success_dialog": True}
                        )
                    CustomDialog(
                        t("sign_in_success"), msg_type="success", timeout=5000, **dialog_options,
                    ).mainloop()
                break

            CustomDialog(error, msg_type="error").mainloop()
            if USE_CLI:
                Echo("-" * 53)

        return display_login_success_dialog  # A form login commits the storage choice.

    def _sign_in_with_form_data(self):
        """Sign in with what the form left in the configuration. Runs on the form's worker thread."""
        # A person chose this server now, also when it was set up anew and has another key.
        home_server.forget(self.config)
        url = self.config.data["server_url"]
        try:
            if home_server.is_stranger(self.config, url):
                # Pressing the button once more is the yes.
                self.config.data["server_known_at"] = ""
                return LoginFailure(OTHER_SERVER)
        except ConnectionError as error:
            kind = classify_exception(error.__cause__, url) if error.__cause__ else SERVER_ERROR
            return LoginFailure(UNREACHABLE if kind == UNKNOWN else kind, status=503)
        raw_password = self.config.data["password"]
        self.config.data["password"] = (
            CipherManager.string_to_sha3_512_lowercase_hex(raw_password)
        )  # Hash the password
        return self._sign_in(raw_password)

    def _sign_in(self, raw_password=None):
        """Sign in and connect. Returns None, or the message to show."""
        try:
            identity.require(self.config)
        except ConnectionError:
            return LoginFailure(UNREACHABLE)  # The saved password stays here.
        login_successful, msg_login, self.config.data["cookie"] = (
            self.request_manager.login()
        )
        if not login_successful:
            return msg_login
        self.config.data["csrf_token"] = self.request_manager.get_csrf_token()
        # Connecting installs clipboard listeners immediately. Prepare the
        # key before either transport can send or receive clipboard data.
        if self.config.data["cipher_enabled"]:
            self.config.data["hashed_password"] = (
                self.cipher_manager.hash_password(raw_password)
            )
        ws_conn_successful, msg = self._get_ws_manager().connect()
        if not ws_conn_successful:
            logging.error("Signed in, but could not connect: %s", msg)
            return LoginFailure(SYNC_FAILED)
        self._get_ws_manager().is_login_phase = False
        if self.config.data["cipher_enabled"] or not self.config.data["save_password"]:
            self.config.data["password"] = ""
        return None

    def _get_ws_manager(self):
        return self.transport_manager

    @staticmethod
    def version_key():
        """The name of this app in version.json."""
        if PLATFORM == WINDOWS:
            return "windows"
        if PLATFORM == MACOS:
            return "macos"
        return "linux_non_gui" if USE_CLI else "linux_gui"

    def get_donation_url(self) -> str:
        try:
            metadata = self.request_manager.get_metadata()
            if metadata is not None:
                return metadata.get("funding", None)
        except Exception as e:
            logging.error(f"Error fetching metadata: {e}")
        return None

    def logoff_and_exit(self):
        try:
            # While the session is still valid.
            self.stop_link()
            self.stop_files()
            self._get_ws_manager().disconnect()
            self.request_manager.logout()
            home_server.forget(self.config)
            self.config.data["hashed_password"] = None
            self.config.data["cookie"] = None
            self.config.data["maxsize"] = None
            self.config.data["password"] = ""
            self.config.data["csrf_token"] = ""
            self.config.save()
        except Exception as e:
            raise Exception(f"Error during logging off: {e}")

    def sign_in_again(self):
        """After this device was signed out: forget that sign-in, quit, and open the sign-in window.

        A fresh start, because everything that is running belongs to the ended sign-in. The history
        and the settings stay.
        """
        self.logoff_and_exit()
        self._starts_again = True

    def _start_again(self):
        """The very last thing before the app ends. The lock must be free for the new one."""
        environment = dict(os.environ)
        command = [sys.executable]
        if getattr(sys, "frozen", False):
            environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"  # Or it would use files that go away with this one.
        else:
            command.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py"))
        self._cleanup_lock_file()
        if self._mutex:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self._mutex))
            self._mutex = None
        try:
            subprocess.Popen(command, env=environment, cwd=os.getcwd(), close_fds=True)
        except OSError:
            logging.exception("Could not start again after signing out")

    def banner(self):
        if USE_CLI:
            Echo(pyfiglet.figlet_format(APP_NAME))
            Echo("*" * 53)
            Echo("Real-Time Clipboard Syncing".center(53))
            Echo(GITHUB_URL.center(53))
            Echo("*" * 53)

    def _shutdown_macos(self, logoff=False, sign_in_again=False):
        """Run on a worker while AppKit continues servicing native UI callbacks."""
        try:
            self.stop_link()
            self.stop_files()
            if sign_in_again:
                self.sign_in_again()
            elif logoff:
                self.logoff_and_exit()
            else:
                self._get_ws_manager().disconnect()
        finally:
            try:
                # Both managers are constructed at startup, even in relay mode.
                # Wait for P2P cleanup before stopping its asyncio worker.
                self.p2p_manager.shutdown()
            finally:
                self._cleanup_lock_file()
                self._macos_shutdown_complete = True

    def load_saved_config(self):
        while not self._load_config():
            if self.config.credential_load_error is None:
                return  # First run: there is no saved login to recover.
            dialog = CustomDialog(
                "\n\n".join((
                    t("saved_login_unavailable"),
                    t("saved_login_retry_keyring" if self.config.credentials_use_keyring
                      else "saved_login_retry_file"),
                    t("saved_login_detail", detail=self.config.credential_load_error),
                )),
                msg_type="warning",
                actions=[(t("retry"), "retry"), (t("sign_in"), "sign_in"), (t("exit"), "exit")],
            )
            dialog.mainloop()
            if dialog.result == "sign_in":
                return
            if dialog.result != "retry":
                sys.exit(0)

    def save_login(self, manual_login):
        """Save the login and settings after connecting. Asking here never delays the sync."""
        config = self.config
        moving = config.login_should_move
        message = None
        if manual_login:
            saved = config.save(commit_storage=True)
            if saved and moving:
                message = "login_moved"
            elif not saved and config.data["use_keyring"]:
                self._ask_where_to_keep_login()
                return
        else:
            outcome = config.move_login_to_store()
            if outcome == "unavailable" and not config.data["login_in_file_explained"]:
                config.data["login_in_file_explained"] = True
                message = "login_stays_unavailable"
            elif outcome in ("moved", "refused"):
                message = {"moved": "login_moved", "refused": "login_stays_refused"}[outcome]
            saved = config.save()
        if not saved:
            uses_keyring = config.credentials_use_keyring
            if uses_keyring:
                self._log_keyring_hint()
            CustomDialog(
                t("login_not_saved") + "\n\n"
                + t("login_not_saved_keyring" if uses_keyring else "login_not_saved_file"),
                msg_type="warning",
            ).mainloop()
        elif message:
            CustomDialog(t(message), msg_type="info" if message == "login_moved" else "warning").mainloop()

    def _ask_where_to_keep_login(self):
        """The credential store did not take the login. Use a file only if the user says so."""
        self._log_keyring_hint()
        while True:
            dialog = CustomDialog(
                t("login_storage_question"), msg_type="warning",
                actions=[(t("retry"), "retry"), (t("do_not_save"), "skip"), (t("save_in_file"), "file")],
            )
            dialog.mainloop()
            if dialog.result == "retry":
                if self.config.save(commit_storage=True):
                    return
                continue
            if dialog.result == "file":
                self.config.data["use_keyring"] = False
                if not self.config.save(commit_storage=True):
                    CustomDialog(
                        t("login_not_saved") + "\n\n" + t("login_not_saved_file"), msg_type="warning",
                    ).mainloop()
            return  # Closing the window saves nothing.

    @staticmethod
    def _log_keyring_hint():
        logging.error(
            "The login was not saved. When running from source, check that the Python 'keyring' "
            "package is installed in the environment used to run ClipCascade."
        )

    def _load_config(self):
        loaded = self.config.load()
        self.apply_language()  # Saved preferences are read even if the login is not.
        return loaded

    def run(self):
        try:
            self.banner()
            self.setup_logging()
            self.ensure_single_instance()
            self.load_saved_config()
            self.update_checker.start()
            self.prepare_pause()
            self.prepare_history()  # Connecting starts the clipboard monitor.
            manual_login = self.authenticate_and_connect()
            if self.history_service is not None:
                # Copies made meanwhile are waiting. Only now may the computer
                # ask to unlock its credential store.
                self.history_service.start()
            self.start_files()
            self.prepare_link()
            self.save_login(manual_login)
            donation_url = self.get_donation_url()

            sys_tray = TaskbarPanel(
                on_connect_callback=self._get_ws_manager().manual_reconnect,
                on_disconnect_callback=self._get_ws_manager().disconnect,
                on_logoff_callback=self.logoff_and_exit,
                github_url=GITHUB_URL,
                donation_url=donation_url,
                ws_interface=self._get_ws_manager(),
                config=self.config,
                pause=self.pause,
                **({"on_shutdown_callback": self._shutdown_macos} if PLATFORM == MACOS else {}),
                **({"update_checker": self.update_checker} if USE_CLI else {
                    "history_panel": self.history_panel, "files_panel": self.files_panel,
                    "link_panel": self.link_panel, "share_page": SharePage(self.config),
                    "update_panel": self.update_panel, "signed_in_panel": self.signed_in_panel,
                    "on_sign_in_again_callback": self.sign_in_again,
                    "hold": self.hold, "programs_panel": self.programs_panel,
                    "on_plain_text": self.remove_formatting, "on_clean_link": self.clean_last_link,
                }),
            )
            if PLATFORM == WINDOWS:
                self.history_hotkey = GlobalHotkey(
                    self.config.data["history_hotkey"], self.history_panel.open)
                if self.history_hotkey.start():
                    sys_tray.history_hotkey = self.history_hotkey.text
                    sys_tray.update_menu()
                self.plain_text_hotkey = GlobalHotkey(
                    self.config.data["plain_text_hotkey"], lambda: self.remove_formatting(by_menu=False),
                    what="plain-text")
                if self.plain_text_hotkey.start():
                    sys_tray.plain_text_hotkey = self.plain_text_hotkey.text
                    sys_tray.update_menu()
            if self.history_panel is not None:
                # When the computer has just started, others need it more.
                prepare = threading.Timer(5, self.history_panel.stay_prepared)
                prepare.daemon = True
                prepare.start()
            self._get_ws_manager().set_tray_ref(sys_tray)
            sys_tray.run()
        except Exception as e:
            logging.exception("An unexpected error has occurred")
            CustomDialog(t("unexpected_error", error=e), msg_type="error").mainloop()
        finally:
            if self.update_checker is not None:
                self.update_checker.stop()
            if self.update_panel is not None:
                self.update_panel.close()
            self.stop_link()
            self.stop_files()
            self.stop_history()
            if not (PLATFORM == MACOS and self._macos_shutdown_complete):
                try:
                    self._get_ws_manager().disconnect()
                except Exception:
                    pass
                if PLATFORM == MACOS or PLATFORM.startswith(LINUX):
                    self._cleanup_lock_file()
            if self.history_service is not None:
                self.history_service.close()
                self.snippets.close()
            if self._starts_again:
                self._start_again()
