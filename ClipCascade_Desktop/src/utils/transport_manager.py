"""Keep tray callbacks and reconnect workers stable across transport changes."""
import logging

from account import protection
from account.client import AccountClient
from finding.home_server import HomeServer
from i18n import t
from utils import login_errors
from utils.log_safe import kind_of
from utils.notification_manager import NotificationManager
from utils.reconnect import ReconnectMixin
from utils.server_discovery import SignInNeeded, discover_server


SIGNED_OUT, CHANGED, SERVER_OLDER = "signed_out", "changed", "server_older"
CLOSE_SEC = 10


class TransportManager(ReconnectMixin):
    def __init__(self, config, request_manager, stomp, p2p):
        self.config = config
        self.request_manager = request_manager
        self.managers = {"P2S": stomp, "P2P": p2p}
        self.active = None
        self.disconnected = False
        self.is_login_phase = True
        self.is_auto_reconnecting = False
        self.sign_in_needed = False  # The session has ended, so reconnecting cannot succeed.
        self.stopped_for = None  # Then why: SIGNED_OUT, CHANGED or SERVER_OLDER.
        self.can_move = False  # Whether the account could get a key of its own (docs/v1/KEYS.md, section 8).
        self.on_stopped = lambda: None  # Whatever else runs with this login has to end too.
        self._last_error = None
        self._login_over = None
        self.home_server = HomeServer(config, self._tell_about_server)
        self._init_reconnect()
        for manager in self.managers.values():
            manager.reconnect_handler = self._start_reconnect

    @property
    def is_connected(self):
        return self.active is not None and self.active.is_connected

    @property
    def retrying_can_help(self):
        """After a failed connection: whether the network or the server may simply not be up yet.

        False if the server refused the saved sign-in, or a setting of this
        computer is unusable. Both need the sign-in window.
        """
        error = self._last_error
        if isinstance(self._last_error, protection.ServerTooOld):
            return True  # Nobody can sign in there, but an update of the server makes all well again.
        if self.was_signed_out:
            return False
        if getattr(getattr(error, "response", None), "status_code", None) in (401, 403):
            return False
        return error is None or login_errors.classify_exception(error, self.config.data["server_url"]) not in (
            login_errors.INVALID_ADDRESS, login_errors.CA_FILE)

    @property
    def was_signed_out(self):
        """After a failed connection: whether the server no longer knows the saved sign-in."""
        return isinstance(self._last_error, SignInNeeded)

    @property
    def ended(self):
        """Why a failed connection ended the saved login, or ""."""
        return self.why(self._last_error) if self.was_signed_out else ""

    def keep_trying(self):
        """Go on in the background as after a lost connection, without the sign-in window."""
        self.is_login_phase = False
        self._start_reconnect()

    def _connect_once(self):
        if self.config.data.get("cookie"):
            self._login_over = None  # Somebody has signed in since.
        self._last_error = self._login_over
        if self._login_over is not None:
            return False, str(self._login_over)  # There is nothing left to ask the server with.
        try:
            self.home_server.before_connecting()
            discover_server(self.config, self.request_manager)
            self.can_move = protection.check(self.config)
            self.sign_in_needed, self.stopped_for = False, None
            if self.disconnected:
                return False, "Websocket disconnected"
            selected = self.managers[self.config.data["server_mode"]]
            if self.active is not None and self.active is not selected:
                old = self.active
                old.disconnect()
                # P2P cleanup is asynchronous; finish it before the new manager
                # installs clipboard listeners.
                pending = getattr(old, "_disconnect_future", None)
                if pending is not None:
                    pending.result(timeout=90)
            self.active = selected
            selected.disconnected = False
            if self.disconnected:
                selected.disconnect()
                return False, "Websocket disconnected"
            result = selected.connect()
            if self.disconnected:
                selected.disconnect()
                return False, "Websocket disconnected"
            if result[0]:
                selected.is_login_phase = False
                self.is_auto_reconnecting = False
                self._reconnect_attempts = 0
                self.home_server.connected(save=not self.is_login_phase)
            return result
        except SignInNeeded as error:
            self._last_error = error
            self.can_move = False
            self._ask_to_sign_in(self.why(error))
            return False, str(error)
        except Exception as error:
            self._last_error = error
            logging.warning("Server discovery/connection failed: %s", kind_of(error))
            return False, kind_of(error)

    def _tell_about_server(self, what):
        NotificationManager(self.config).notify(
            title=t(f"notify_server_{what}"),
            message=t(f"notify_server_{what}_message", server=self.config.data["server_url"], menu=t("tray_logout")),
            preference=None,
        )

    @staticmethod
    def why(error):
        return {protection.AccountChanged: CHANGED, protection.ServerTooOld: SERVER_OLDER}.get(type(error), SIGNED_OUT)

    def _ask_to_sign_in(self, reason):
        if self.sign_in_needed and self.stopped_for in (reason, SIGNED_OUT, CHANGED):
            return  # Said already. After "older server" the login itself can still have ended.
        self._close_direct()
        if reason != SERVER_OLDER:
            self._forget_key(reason)
        # At startup the sign-in window opens by itself.
        if self.is_login_phase:
            return
        logging.warning("Nothing is synced until the user signs in again (%s)", reason)
        self.sign_in_needed, self.stopped_for = True, reason
        self.on_stopped()
        menu = t("tray_sign_in_again")
        title, message = {
            SIGNED_OUT: lambda: (t("notify_sign_in_needed"), t("notify_sign_in_needed_message", menu=menu)),
            CHANGED: lambda: (t("notify_account_changed"), t("notify_account_changed_message", menu=menu)),
            SERVER_OLDER: lambda: (t("notify_server_older"), t("notify_server_older_message")),
        }[reason]()
        NotificationManager(self.config).notify(title=title, message=message, preference=None)

    def _close_direct(self):
        """First of all when a login ends: the other devices do not have to have heard of it."""
        closing = self.managers["P2P"].leave_peers()
        if self.config.data.get("accountKey") and closing is not None:
            try:
                closing.result(timeout=CLOSE_SEC)
            except Exception as error:
                logging.warning("Direct connections took long to close (%s)", type(error).__name__)

    def _forget_key(self, reason):
        """The login of an account with a key of its own ends with its session, here and in what is saved."""
        data = self.config.data
        if not data.get("accountKey"):
            return
        if reason == CHANGED:
            AccountClient(self.config).sign_out()  # That session may still count, but nobody will use it again.
        self._login_over = self._last_error
        data.update(accountKey=None, accountKeyId=None, cookie=None, csrf_token="", login_ended=reason)
        self.config.save()

    def renew(self, change):
        """End everything that runs with the present login, let `change` put another one in its place, and connect anew."""
        with self._connect_lock:
            self._close_direct()
            if self.active is not None:
                self.active.disconnect()
                self.wait_until_closed()
            change()
            self._login_over = None
            self.can_move = False
        if not self.disconnected:
            with self._retry_lock:
                self._reconnect_attempts = 0
            self._start_reconnect(immediate=True)

    def wait_until_closed(self):
        """After disconnect(): direct connections take a moment."""
        pending = getattr(self.active, "_disconnect_future", None)
        if pending is not None:
            pending.result(timeout=90)

    def disconnect(self):
        self._stop_reconnect()
        if self.active is not None:
            self.active.disconnect()

    def set_tray_ref(self, tray):
        for manager in self.managers.values():
            manager.set_tray_ref(tray)

    def get_stats(self):
        if self.active is not None:
            return self.active.get_stats()
        return t("status_disconnected")

    def get_total_timeout(self):
        return max(manager.get_total_timeout() for manager in self.managers.values()) + 20000
