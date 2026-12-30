"""Keep tray callbacks and reconnect workers stable across transport changes."""
import logging

from finding.home_server import HomeServer
from i18n import t
from utils import login_errors
from utils.notification_manager import NotificationManager
from utils.reconnect import ReconnectMixin
from utils.server_discovery import SignInNeeded, discover_server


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
        self._last_error = None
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

    def keep_trying(self):
        """Go on in the background as after a lost connection, without the sign-in window."""
        self.is_login_phase = False
        self._start_reconnect()

    def _connect_once(self):
        self._last_error = None
        try:
            self.home_server.before_connecting()
            discover_server(self.config, self.request_manager)
            self.sign_in_needed = False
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
            self._ask_to_sign_in()
            return False, str(error)
        except Exception as error:
            self._last_error = error
            logging.warning("Server discovery/connection failed: %s", error)
            return False, str(error)

    def _tell_about_server(self, what):
        NotificationManager(self.config).notify(
            title=t(f"notify_server_{what}"),
            message=t(f"notify_server_{what}_message", server=self.config.data["server_url"], menu=t("tray_logout")),
            preference=None,
        )

    def _ask_to_sign_in(self):
        # At startup the sign-in window opens by itself.
        if self.sign_in_needed or self.is_login_phase:
            return
        logging.warning("The server ended this session; the user has to sign in again")
        self.sign_in_needed = True
        self.managers["P2P"].leave_peers()
        NotificationManager(self.config).notify(
            title=t("notify_sign_in_needed"),
            message=t("notify_sign_in_needed_message", menu=t("tray_sign_in_again")),
            preference=None,
        )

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
