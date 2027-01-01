import json
import logging


from account import content as sealed
from account.packets import SESSION_HEADER, VERSION, Dropped, new_line
from interfaces.ws_interface import WSInterface
from utils import binary_protocol as binary
from utils.log_safe import kind_of
from utils.relay_recipients import RelayRecipients
from utils.reconnect import ReconnectMixin
from stomp_ws.client import Client
from core.config import Config
from finding import identity
from utils.cipher_manager import CipherManager
from clipboard.clipboard_manager import ClipboardManager
from utils.clipboard_echoes import ClipboardEchoes
from utils.transfer_limits import (LIMIT_HEADER, SIZE_FIELD, receive_limit_header, valid_size,
                                  metadata_size, allows_content, receive_limit, content_size)
from utils.notification_manager import NotificationManager
from utils.request_manager import RequestManager
from utils.ssl_helper import websocket_sslopt_for_config
from utils.unreadable_notice import EncryptionDiffers, UnreadableNotice, open_envelope
from core.constants import *
from i18n import t, tn

if PLATFORM.startswith(LINUX) and LINUX_USE_CLI_UI:
    from cli.tray import TaskbarPanel
else:
    from gui.tray import TaskbarPanel


class STOMPManager(ReconnectMixin, WSInterface):
    _line = None  # For an account with a key of its own: what this device is on the present connection.

    def __init__(self, config: Config, is_login_phase=True):
        self.config = config
        self._relay_recipients = RelayRecipients()
        self._transfer_generation = 0
        self._sent_echoes = ClipboardEchoes()
        self.clipboard_manager = ClipboardManager(self.config)
        self.cipher_manager = CipherManager(self.config)
        self.notification_manager = NotificationManager(self.config)
        self._unreadable = UnreadableNotice(self.notification_manager)
        self.sys_tray: TaskbarPanel = None
        self.first_conn_lost = True
        self.is_login_phase = is_login_phase
        self.client = None
        self.is_connected = False
        self.disconnected = False
        self.is_auto_reconnecting = False
        self._init_reconnect()

    def set_tray_ref(self, sys_tray: TaskbarPanel):
        """
        Sets the system tray reference.
        """
        self.sys_tray = sys_tray
        self.clipboard_manager.set_tray_ref(sys_tray)

    def get_total_timeout(self):
        """
        Returns the total timeout value in milliseconds."""
        return (RECONNECT_WS_TIMER * 1000) + WEBSOCKET_TIMEOUT

    def get_stats(self):
        if not self.is_connected:
            return t("status_disconnected" if self.disconnected else "status_reconnecting")
        loading = self.clipboard_manager.get_loading_status()
        if loading:
            return f"{t('status_connected')} | {loading}"
        return t("status_connected")

    def _connect_once(self) -> tuple[bool, str]:
        try:
            if self.is_connected:
                return True, ""
            if self.client is not None:
                self.client.disconnect()
            cache = self._relay_recipients = RelayRecipients()
            line = self._line = new_line(self.config)
            self._unreadable.reset()
            identity.require(self.config)  # The connection brings the cookie.
            client = Client(
                self.config.data["websocket_url"],
                headers={
                    "Cookie": RequestManager.format_cookie(
                        self.config.data["cookie"]
                    )
                },
                on_close_callback=lambda: self._on_close(client),
                sslopt=websocket_sslopt_for_config(self.config),
            )
            self.client = client
            client.connect(
                headers={"x-clipcascade-recipient-updates": "1", "x-clipcascade-binary": "ccb1", "x-clipcascade-no-self-echo": "true", LIMIT_HEADER: receive_limit_header(self.config),
                         **({} if line is None else {SESSION_HEADER: line.session})},
                timeout=WEBSOCKET_TIMEOUT,
                connectCallback=lambda _: client.subscribe(  # receive event
                    destination=SUBSCRIPTION_DESTINATION,
                    callback=lambda frame: self._receive(frame, cache, line) if self.client is client and not self.disconnected else None,
                ),
            )
            if self.disconnected:
                self.disconnect()
                return False, "Websocket disconnected"

            # logging.info("Websocket connected")
            self.is_connected = True
            if not client.connected:
                raise ConnectionError("STOMP connection closed during handshake")
            self.is_auto_reconnecting = False
            self._reconnect_attempts = 0
            if not self.first_conn_lost:
                self.first_conn_lost = True
                self.notification_manager.notify(
                    title=t("notify_connection_restored"),
                    message=t("notify_connection_restored_message"),
                )

            # send event
            self.clipboard_manager.on_copy(self.send, self._on_local_change)
            return True, "Websocket connected"
        except Exception as e:
            self.is_connected = False
            if self.client is not None:
                try:
                    self.client.disconnect()
                except Exception:
                    logging.exception("Failed to close unsuccessful STOMP connection")
            msg = f"Failed to connect websocket: {kind_of(e)}"
            logging.error(msg)
            return False, msg

    def _on_close(self, client=None):
        if client is not None and client is not self.client:
            return
        self._relay_recipients.reset()
        self._transfer_generation += 1
        self.is_connected = False
        # Auto Reconnect
        if not self.is_login_phase and not self.disconnected:
            self.is_auto_reconnecting = True
            # Signed out elsewhere: the network is fine, and what to do is said as soon as the server confirms it.
            if self.first_conn_lost and getattr(client, "close_reason", None) != SESSION_ENDED:
                self.notification_manager.notify(
                    title=t("notify_connection_lost"),
                    message=t("notify_connection_lost_message"),
                )
                self.first_conn_lost = False
            self._start_reconnect()

    def _on_local_change(self):
        self._transfer_generation += 1

    def send(self, payload: str, payload_type: str = "text", is_current=lambda: True, content_size_bytes=None):
        generation = self._transfer_generation
        client, line = self.client, self._line
        if not is_current() or not self.config.data.get("send_clipboard", True):
            return
        try:
            if self.is_connected:
                send_skipped_notified = False
                def on_send_skipped(count):
                    nonlocal send_skipped_notified
                    if not send_skipped_notified:
                        send_skipped_notified = True
                        self._notify_skipped_files(count, "sending")
                if payload_type == "files":
                    payload = binary.original_content(
                        payload, payload_type, for_send=True, on_skipped=on_send_skipped
                    )
                payload_hash = self.clipboard_manager.hash_clipboard(payload, payload_type)
                if payload_hash != self.clipboard_manager.previous_clipboard_hash:
                    if not valid_size(content_size_bytes):
                        content_size_bytes = content_size(payload, payload_type)
                    if line is not None:
                        def may_go():
                            return (is_current() and generation == self._transfer_generation and self.is_connected
                                    and client is self.client and self.config.data.get("send_clipboard", True))

                        if self._send_sealed(client, line, payload, payload_type, content_size_bytes, may_go,
                                             on_send_skipped) and may_go():
                            self.clipboard_manager.previous_clipboard_hash = payload_hash
                        return
                    plan = self._relay_recipients.get()
                    if plan is None:
                        plan = RequestManager(self.config).binary_recipients()
                    encrypted = bool(self.config.data["cipher_enabled"])
                    # Construct only the representations required by this snapshot.
                    messages = []
                    if plan is not None and plan[True]:
                        try:
                            raw = binary.encode_content(
                                payload, payload_type, self.cipher_manager if encrypted else None,
                                on_skipped=on_send_skipped,
                            )
                        except ValueError as error:
                            if str(error) != "Binary header too large":
                                raise
                            plan[False].extend(plan[True])
                            plan[True] = []
                        else:
                            body = binary.encode_frame(raw, payload_type, {SIZE_FIELD: content_size_bytes}, encrypted)
                            messages.append(("/app/clipbinary", body, {"content-type": binary.CONTENT_TYPE,
                                "x-clipcascade-recipients": ",".join(plan[True])}, None))
                    if plan is None or plan[False]:
                        echo_key = None
                        safe_payload = binary.original_content(
                            payload, payload_type, for_send=True, on_skipped=on_send_skipped,
                        )
                        prepared = binary.legacy_content(safe_payload, payload_type)
                        if encrypted:
                            envelope = self.cipher_manager.encrypt(prepared)
                            echo_key = (payload_type, "encrypted", envelope["nonce"], envelope["tag"])
                            prepared = CipherManager.encode_to_json_string(**envelope)
                        body = json.dumps({"payload": prepared, "type": payload_type,
                                           "metadata": {SIZE_FIELD: content_size_bytes}})
                        headers = {} if plan is None else {"x-clipcascade-recipients": ",".join(plan[False])}
                        messages.append((SEND_DESTINATION, body, headers, echo_key))
                    for destination, body, headers, echo_key in messages:
                        if (not is_current() or generation != self._transfer_generation or not self.is_connected
                                or client is not self.client or not self.config.data.get("send_clipboard", True)):
                            return
                        if echo_key is not None:
                            self._sent_echoes.remember(echo_key)
                        try:
                            client.send(destination=destination, body=body, headers=headers)
                        except Exception:
                            if echo_key is not None:
                                self._sent_echoes.consume(echo_key)
                            raise
                    if generation == self._transfer_generation and client is self.client:
                        self.clipboard_manager.previous_clipboard_hash = payload_hash
        except Exception as e:
            logging.error("Failed to send data: %s", kind_of(e))

    def _send_sealed(self, client, line, payload, kind, size, may_go, on_skipped):
        """Returns False only when something newer came between."""
        peers = self._relay_recipients.named()
        if peers is None:
            peers = RequestManager(self.config).named_recipients() or {}
        names = line.others(peers)
        if not names:
            logging.info("No other device is connected that could open this")
            return True
        return line.send(kind, names, sealed.pack(payload, kind, on_skipped), lambda packet: client.send(
            destination="/app/clipbinary",
            body=binary.encode_frame(packet, kind, {SIZE_FIELD: size}, True, sealed=VERSION),
            headers={"content-type": binary.CONTENT_TYPE,
                     "x-clipcascade-recipients": ",".join(peers[name] for name in names)}), may_go)

    def _notify_skipped_files(self, count: int, action: str) -> None:
        if count <= 0:
            return
        msg = f"Skipped {count} unsafe {'file' if count == 1 else 'files'} while {action}."
        logging.warning(msg)
        try:
            notifier = getattr(self, "notification_manager", None) or NotificationManager(self.config)
            notifier.notify(
                t("notify_skipped_title"), tn(f"notify_skipped_{action}", count), preference=None)
        except Exception as err:
            logging.error("Failed to display skipped-files notification: %s", kind_of(err))

    def _receive(self, frame: any, recipient_cache=None, line=None) -> str:
        # Controls must be accepted before clipboard permissions or connection-ready checks.
        parsed_body = None
        if not isinstance(frame.body, bytes):
            try:
                parsed_body = json.loads(frame.body)
                if (recipient_cache or self._relay_recipients).accept(parsed_body):
                    return
            except (ValueError, TypeError):
                pass
        generation = self._transfer_generation
        if not self.config.data.get("receive_clipboard", True):
            return
        try:
            if self.is_connected:
                is_binary = isinstance(frame.body, bytes)
                body = self._decode_frame(frame, parsed_body, line)
                if not allows_content(receive_limit(self.config), metadata_size(body.get("metadata"))):
                    logging.info("Incoming clipboard content exceeds the local size limit")
                    return
                payload = body["payload"]
                payload_type = body.get("type", "text")
                if line is not None:
                    payload = sealed.unpack(line, payload, payload_type, receive_limit(self.config),
                                            lambda n: self._notify_skipped_files(n, "receiving"))
                elif is_binary:
                    if body["encrypted"] != bool(self.config.data["cipher_enabled"]):
                        raise EncryptionDiffers("Encryption settings differ between devices")
                    payload = binary.decode_content(payload, payload_type,
                        self.cipher_manager if body["encrypted"] else None, receive_limit(self.config),
                        on_skipped=lambda n: self._notify_skipped_files(n, "receiving"))
                elif envelope := open_envelope(payload, bool(self.config.data["cipher_enabled"])):
                    if self._sent_echoes.consume((payload_type, "encrypted", envelope["nonce"], envelope["tag"])):
                        return
                    payload = self.cipher_manager.decrypt(**envelope)
                    del envelope

                payload = binary.original_content(
                    payload, payload_type,
                    on_skipped=lambda n: self._notify_skipped_files(n, "receiving"),
                )
                if generation != self._transfer_generation:
                    return
                if self.clipboard_manager.has_clipboard_changed(payload, payload_type):
                    self._on_local_change()
                    generation = self._transfer_generation
                    self.clipboard_manager.cancel_preparation()
                    self.clipboard_manager.content_to_clipboard(
                        content=payload, type_=payload_type,
                        is_current=lambda: generation == self._transfer_generation
                    )
                if line is not None and line.is_full:
                    logging.info("Connecting anew, to begin another table of senders")
                    self.client.ws.close()
        except Dropped as error:
            line.count_dropped(error)
            self._unreadable.tell(error)
        except Exception as e:
            if not self._unreadable.tell(e):
                logging.error("Failed to receive data: %s", kind_of(e))

    @staticmethod
    def _decode_frame(frame, parsed_body, line):
        if line is None:
            return binary.decode_frame(frame.body) if isinstance(frame.body, bytes) else parsed_body
        try:
            body = binary.decode_frame(frame.body)
        except (ValueError, RecursionError):
            raise Dropped("form") from None
        sealed.require_sealed(body)
        return body

    def disconnect(self):
        self._relay_recipients.reset()
        self._on_local_change()
        self._stop_reconnect()
        self.is_connected = False
        try:
            self.clipboard_manager.previous_clipboard_hash = 0
            self.disconnected = True
            self.first_conn_lost = True
            try:
                self.client.disconnect()
                self.is_connected = False
                logging.info("Websocket disconnected")
            except Exception as e:
                pass  # silent catch
            self.clipboard_manager.stop()
        except Exception as e:
            logging.error("Failed to disconnect websocket: %s", kind_of(e))
