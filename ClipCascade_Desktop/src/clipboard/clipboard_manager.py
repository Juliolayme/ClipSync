import base64
import collections
import io
import json
import logging
import os
import threading
import time
from contextlib import contextmanager
import xxhash


from PIL import Image
from clipboard.file_utils import encode_files, local_file_paths
from clipboard.update_worker import ClipboardUpdateWorker, ClipboardSuperseded
from core.constants import *
from core.config import Config
from history.store import HERE, PAUSED
from i18n import t
from utils import programs, sensitive
from utils.log_safe import kind_of
from utils.notification_manager import NotificationManager
from utils.transfer_limits import content_size
from utils.upright import upright
from utils import binary_protocol as binary

if PLATFORM.startswith(LINUX) and LINUX_USE_CLI_UI:
    from cli.tray import TaskbarPanel
else:
    from gui.tray import TaskbarPanel

if PLATFORM == WINDOWS or PLATFORM == MACOS:
    import pyperclip


if PLATFORM == WINDOWS:
    import win32clipboard
    from clipboard import clipboard_monitor_win as clipboard_monitor
elif PLATFORM == MACOS:
    import pasteboard
    from clipboard import clipboard_monitor_mac as clipboard_monitor
elif PLATFORM.startswith(LINUX):
    from clipboard import clipboard_monitor_linux as clipboard_monitor
    import subprocess


_STAYS_HERE_SEC = 3  # Longer than any monitor needs to report a change twice.
_NOTICED_SEC = 1.2  # As long as a monitor needs to notice a copy.

# Both transports share the one monitor of the platform module. The owner is
# the manager whose callback the monitor currently has.
_monitor_lock = threading.RLock()
_monitor_owner = None


def monitor_owner():
    """The manager that follows the clipboard now, or would if sync were not paused."""
    return _monitor_owner


def without_transparency(image):
    """An RGB copy for clipboards that cannot hold transparency, on white like a page."""
    if image.mode not in ("RGBA", "LA", "PA") and "transparency" not in image.info:
        return image.convert("RGB")
    image = image.convert("RGBA")
    page = Image.new("RGB", image.size, "white")
    page.paste(image, mask=image.getchannel("A"))
    return page


class ClipboardManager:
    def __init__(self, config: Config):
        self.config = config
        self.history = None  # type= history.service.HistoryService
        self._history_only = False
        self.notification_manager = NotificationManager(config)
        self.previous_clipboard_hash = 0
        self.sys_tray: TaskbarPanel = None
        self.is_files_download_enabled = False
        self._update_worker = None
        self._received_texts = collections.deque(maxlen=8)  # Written here, not yet seen by the monitor.
        self._received_lock = threading.Lock()  # The monitor and the connection have threads of their own.
        self._can_send_content = None
        self._attachment_loading = None
        self.pause = None  # type= utils.pause.Pause
        self.hold = None  # type= utils.hold_next.HoldNext
        self.program_rules = None  # type= utils.programs.ProgramRules
        self.withheld = None  # type= utils.withheld.Withheld
        self._stays_here = None  # (kind, text, until when): written here and not to be sent, however often reported.
        self._latest_text = None  # The last one the monitor reported.
        self._callback = None  # What the monitor calls, also while a pause keeps it from running.

        if PLATFORM.startswith(LINUX) and XMODE:
            self.is_x_clipboard_owner = clipboard_monitor.is_x_clipboard_owner()

    def set_tray_ref(self, sys_tray: TaskbarPanel):
        """
        Sets the system tray reference.
        """
        self.sys_tray = sys_tray

    def reset_files_download(self):
        """
        Clear pending files and any completed download status for the old clipboard item.
        """
        self.is_files_download_enabled = False
        if self.sys_tray:
            self.sys_tray.disable_files_download()

    @staticmethod
    def hash_clipboard(clipboard, kind="text") -> int:
        header, parts = binary.content_parts(clipboard, kind)
        digest = xxhash.xxh64()
        digest.update(json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        for part in parts:
            for offset in range(0, len(part), 1024 * 1024):
                digest.update(memoryview(part)[offset:offset + 1024 * 1024])
        return digest.intdigest()

    def is_clipboard_size_within_limit(
        self, clipboard_content: any, type_: str = "text"
    ) -> bool:
        if clipboard_content is None:
            raise ValueError("Clipboard content cannot be None")

        content_size_in_bytes = None
        if type_ == "text":
            content_size_in_bytes = len(clipboard_content.encode("utf-8"))
        elif type_ == "image":
            content_size_in_bytes = ClipboardManager.get_image_size(
                img=clipboard_content
            )
        elif type_ == "files":
            content_size_in_bytes = ClipboardManager.calculate_cumulative_file_size(
                files=clipboard_content
            )

        return self.is_content_size_within_limit(content_size_in_bytes)

    def is_content_size_within_limit(self, content_size_in_bytes):
        # Check if the content size exceeds the server limit
        max_allowed_size = self.config.data["maxsize"]
        if (
            max_allowed_size is not None
            and max_allowed_size >= 0
            and content_size_in_bytes > max_allowed_size
        ):
            logging.warning(
                "Clipboard content size exceeds the maximum allowed limit. "
                f"Allowed: {max_allowed_size} bytes, Found: {content_size_in_bytes} bytes."
            )
            return False

        # Check if the content size exceeds the local limit
        local_clipboard_size_limit = self.config.data[
            "max_clipboard_size_local_limit_bytes"
        ]
        if local_clipboard_size_limit is not None and local_clipboard_size_limit >= 0:
            if content_size_in_bytes > local_clipboard_size_limit:
                logging.warning(
                    "Clipboard content size exceeds the local allowed limit. "
                    f"Allowed: {local_clipboard_size_limit} bytes, Found: {content_size_in_bytes} bytes."
                )
                return False

        return True

    def _tell_too_large(self):
        limits = (self.config.data["maxsize"], self.config.data["max_clipboard_size_local_limit_bytes"])
        limit = min(limit for limit in limits if limit is not None and limit >= 0)
        size = f"{limit / 1048576:.3g} MB" if limit >= 1048576 else f"{limit / 1024:.3g} KB"
        self.notification_manager.notify(
            title=t("notify_too_large"), message=t("notify_too_large_message", limit=size))

    def has_clipboard_changed(self, payload, kind="text") -> bool:
        """
        Check if the clipboard content has changed by comparing the current hash
        with the previous clipboard hash.

        Parameters:
        - payload: The current clipboard content.

        Returns:
        - True if the clipboard content has changed, False otherwise.
        """
        current_clipboard_hash = ClipboardManager.hash_clipboard(payload, kind)
        if current_clipboard_hash != self.previous_clipboard_hash:
            self.previous_clipboard_hash = current_clipboard_hash
            return True
        return False

    def _is_own_text(self, kind, content):
        """An OS notification for our own received text write, reported once.

        While texts arrive quickly, the monitor can report one after the next
        was already written.
        """
        with self._received_lock:
            texts = self._received_texts
            own = kind == "text" and content in texts
            while texts and texts.popleft() != content:
                pass  # Replaced before the monitor looked.
            return own

    @staticmethod
    def _forget_replaced_image(kind):
        # Something else took the place of a received image before the monitor
        # looked. The next image is the user's own then and must be sent.
        if kind != "image":
            clipboard_monitor.disable_block_image_once()

    def _record_history(self, kind, content, source="local", marks=(), **options):
        if self.history is not None:
            return self.history.record(kind, content, source, marks, **options)
        return False

    @property
    def is_paused(self):
        return self.pause is not None and self.pause.active

    def _start_monitor(self, callback):
        """Follow the clipboard, now or as soon as sync is no longer paused. Call it with the lock."""
        global _monitor_owner
        _monitor_owner, self._callback = self, callback
        if self.is_paused:
            return
        began = self.pause.count if self.pause is not None else None

        def copied(kind, content, copy=None):
            if self.pause is not None and self.pause.count != began:
                return  # Read before a pause and reported during or after it.
            self._latest_text = content if kind == "text" else None
            callback(kind, content, copy or {})

        # A monitor that is already running only gets the new callback.
        clipboard_monitor.on_update(
            callback=copied,
            enable_image_monitoring=self.config.data["enable_image_sharing"],
            enable_file_monitoring=self.config.data["enable_file_sharing"],
            ask_rule=self._ask_rule,
        )

    def _ask_rule(self):
        rules = self.program_rules
        if rules is None or not self.config.data.get(rules.FIELD):
            return None
        return rules.rule_for(programs.clipboard_owner())

    def _stop_monitor(self):
        self._callback = None
        clipboard_monitor.stop()

    def start_anew(self):
        """After a pause began or ended, or the list of programs changed: nothing copied before is looked at again.

        A monitor that begins takes what is on the clipboard then for seen. While sync is paused there is
        none. Can take seconds.
        """
        with _monitor_lock:
            if _monitor_owner is not self or self._callback is None:
                return
            callback = self._callback
            self._stop_monitor()
            self.forget_received()
            # Nor does anybody know whether the clipboard still holds what came or went last.
            self.previous_clipboard_hash = 0
            self._start_monitor(callback)

    def _keep_or_send(self, kind, content, copy):
        """Put a copy in the history. Returns whether it may go to the other devices."""
        here = copy.get("rule") == programs.HERE or self._is_kept_here(kind, content)
        if self.hold is not None and self.hold.take(copy.get("position")):
            here = True
            if kind == "files":  # These have no place in the history where it could say so.
                threading.Thread(target=self.notification_manager.notify, args=(
                    t("hold_files_title"), t("hold_files_text")), kwargs={"preference": None}, daemon=True).start()
        if self._withhold(kind, content):
            return False
        if self.withheld is not None:
            self.withheld.clear()
        self._record_history(kind, content, marks=(HERE,) if here else ())
        return not here

    def _withhold(self, kind, content):
        """Neither send nor keep a text that may be sensitive, if that is what the user wants, and say so once."""
        if kind != "text" or sensitive.choice(self.config) != sensitive.SKIP:
            return False
        found = self.history.is_withheld(content) if self.history is not None else sensitive.kind_of(content)
        if found is None:
            return False
        if self.withheld is not None and not self.withheld.note(found, content):
            return True
        logging.info("A copy that may be sensitive was not sent (%s)", found)
        threading.Thread(target=self.notification_manager.notify, args=(
            t("notify_withheld"), t("notify_withheld_message", kind=t(f"sensitive_name.{found}"),
                                    entry=t("tray_send_withheld"))), kwargs={"preference": None}, daemon=True).start()
        return True

    def on_copy(self, copy_callback, on_change=None, can_send_content=None):
        self._can_send_content = can_send_content
        if self._update_worker is not None:
            self._update_worker.stop()
        worker = ClipboardUpdateWorker(
            self.prepare_clipboard,
            lambda payload, kind, current, size: copy_callback(
                payload, kind, is_current=current, content_size_bytes=size),
        )
        self._update_worker = worker

        def enqueue(kind, content, copy):
            self._forget_replaced_image(kind)
            if self._is_own_text(kind, content):
                return
            may_leave = self._keep_or_send(kind, content, copy)
            worker.invalidate()
            if on_change:
                on_change()
            self.reset_files_download()
            if may_leave and self.config.data.get("send_clipboard", True):
                worker.submit(kind, content)

        with _monitor_lock:
            self._history_only = False
            self._start_monitor(enqueue)

    def _watch_for_history(self):
        def record(kind, content, copy):
            self._forget_replaced_image(kind)
            if not self._is_own_text(kind, content):
                self._keep_or_send(kind, content, copy)

        self._history_only = True
        self._start_monitor(record)

    def watch_before_connecting(self):
        """Keep the history from the start when the server cannot be reached yet."""
        if self.history is None:
            return
        with _monitor_lock:
            if self.history.enabled:
                self._watch_for_history()
            else:
                self._claim_for_history()

    def _claim_for_history(self):
        """Without a monitor, but ready to start one when the user turns the history on."""
        global _monitor_owner
        self._history_only, _monitor_owner = True, self

    def update_history_monitor(self):
        """While sync is stopped, watch the clipboard only if history is on."""
        with _monitor_lock:
            if not self._history_only or _monitor_owner is not self:
                return
            if self.history.enabled:
                self._watch_for_history()
            else:
                self._stop_monitor()

    def get_loading_status(self):
        loading = self._attachment_loading
        if loading is not None:
            message, check_current = loading
            try:
                check_current()
                return message
            except ClipboardSuperseded:
                pass
        return None

    @contextmanager
    def _loading_attachment(self, message, check_current):
        check_current()
        loading = (message, check_current)
        self._attachment_loading = loading
        try:
            yield
        finally:
            if self._attachment_loading is loading:
                self._attachment_loading = None

    def prepare_clipboard(self, callback, content: any, type_: str = "text"):
        if not self.config.data.get("send_clipboard", True):
            return
        try:
            check_current = getattr(callback, "check_current", lambda: None)
            check_current()
            type_ = type_.lower()
            if type_ == "text":
                if self.is_clipboard_size_within_limit(content, type_):
                    callback(content, type_, content_size_bytes=content_size(content, type_))
                else:
                    self._tell_too_large()

            elif type_ == "image":
                if isinstance(content, list):
                    if content is None or len(content) == 0:
                        raise ValueError(
                            "Clipboard image content cannot be None or empty"
                        )

                    content = upright(Image.open(content[0]))
                with self._loading_attachment(t("loading_image"), check_current):
                    if isinstance(content, bytes):
                        raw = content
                    else:
                        with io.BytesIO() as output:
                            content.save(output, format=content.format or "PNG")
                            raw = output.getvalue()
                check_current()
                if self.is_content_size_within_limit(len(raw)):
                    callback(raw, type_, content_size_bytes=len(raw))
                else:
                    self._tell_too_large()

            elif type_ == "files":
                if PLATFORM.startswith(LINUX):
                    content = local_file_paths(content or [])

                if self.is_clipboard_size_within_limit(content, type_):
                    size = self.calculate_cumulative_file_size(content)
                    if self._can_send_content and not self._can_send_content(size):
                        logging.info("No connected peer accepts this file's content size")
                        return
                    with self._loading_attachment(t("loading_files"), check_current):
                        content_str, size = encode_files(content, check_current, with_size=True, raw=True)
                    check_current()
                    # Recheck actual bytes read in case a file grew during preparation.
                    if bool(content_str) and self.is_content_size_within_limit(size):
                        callback(content_str, type_, content_size_bytes=size)
                else:
                    self._tell_too_large()
        except ClipboardSuperseded:
            pass
        except Exception as e:
            logging.error("Failed to prepare clipboard data: %s", kind_of(e))

    def cancel_preparation(self):
        if self._update_worker is not None:
            self._update_worker.invalidate()

    def content_to_clipboard(self, content: str | bytes | dict, type_: str = "text", is_current=lambda: True):
        if not self.config.data.get("receive_clipboard", True):
            return
        try:
            if type_ == "text":
                txt = content
                if self.is_clipboard_size_within_limit(txt, type_):
                    if is_current() and not self._kept_for_later(type_, txt) and self.paste(txt, type_):
                        self._record_history(type_, txt, "remote")
                        self.notification_manager.notify_clipboard_received(txt, type_)
            elif type_ == "image":
                raw = binary.original_content(content, type_)
                img = Image.open(io.BytesIO(raw))
                img.load()
                img = upright(img)
                if self.is_content_size_within_limit(len(raw)):
                    if is_current() and not self._kept_for_later(type_, raw) and self.paste(img, type_):
                        self._record_history(type_, raw, "remote")
                        self.notification_manager.notify_clipboard_received(img, type_)
            elif type_ == "files":
                file_objects = {name: io.BytesIO(value) for name, value in
                                binary.original_content(content, type_).items()}
                if self.is_clipboard_size_within_limit(file_objects, type_):
                    if is_current() and self.paste(file_objects, type_):
                        self.notification_manager.notify_clipboard_received(file_objects, type_)
        except Exception as e:
            logging.error("Failed to apply clipboard content: %s", kind_of(e))

    def _kept_for_later(self, kind, content):
        """While sync is paused, what arrives goes to the history and leaves the clipboard alone."""
        pause = self.pause
        if not self.is_paused:
            return False
        self.previous_clipboard_hash = 0  # It is not on the clipboard, so sent once more after the pause it is news.
        pause.arrived()
        if not self._record_history(kind, content, "remote", (PAUSED,), on_lost=pause.lost):
            pause.lost()
        return True

    @staticmethod
    def execute_command(*args, input_data):
        """
        Execute a command with input data.

        Parameters:
        - *args: Positional arguments for the command.
        - input_data: Input data to be passed to the command.
        """
        if PLATFORM.startswith(LINUX):
            try:
                subprocess.run(
                    args,
                    input=input_data,
                    check=True,
                )
            except Exception as e:
                logging.error("Failed to execute command: %s", kind_of(e))
                raise

    def _write_text(self, text):
        if PLATFORM == MACOS:
            clipboard_monitor.write_to_pasteboard(text, pasteboard.String)
        elif PLATFORM == WINDOWS:
            pyperclip.copy(text)
        elif PLATFORM.startswith(LINUX):
            if XMODE and self.is_x_clipboard_owner:
                ClipboardManager.execute_command(
                    "xclip", "-selection", "clipboard", input_data=text.encode("utf-8"),
                )
            else:
                ClipboardManager.execute_command("wl-copy", input_data=text.encode("utf-8"))

    def _write_image(self, image, received):
        """Put an image on the clipboard; only a received one must not be sent back.

        On Windows, returns the bytes that are there now.
        """
        if PLATFORM == WINDOWS:
            # Save the image to a binary buffer in BMP format
            with io.BytesIO() as output:
                without_transparency(image).save(output, format="BMP")
                bmp_data = output.getvalue()[14:]  # Skip BMP header (14 bytes)

            if not clipboard_monitor._open_clipboard_with_retry():
                raise RuntimeError("Clipboard is in use by another application")
            try:
                win32clipboard.EmptyClipboard()
                if received:
                    clipboard_monitor.enable_block_image_once()  # Block image copy to prevent deadlock
                win32clipboard.SetClipboardData(win32clipboard.CF_DIB, bmp_data)
            finally:
                win32clipboard.CloseClipboard()
            return bmp_data
        elif PLATFORM == MACOS:
            # A re-copied image goes out to other devices again, so keep it as
            # small PNG. Received ones stay TIFF as before.
            format_, pb_type = ("TIFF", pasteboard.TIFF) if received else ("PNG", pasteboard.PNG)
            with io.BytesIO() as output:
                without_transparency(image).save(output, format=format_)
                data = output.getvalue()

            clipboard_monitor.write_to_pasteboard(data, pb_type, received=received)
        elif PLATFORM.startswith(LINUX):
            # Save the image to a binary buffer in PNG format
            with io.BytesIO() as output:
                keep = image.mode in ("1", "L", "LA", "P", "RGB", "RGBA")  # What PNG can hold.
                (image if keep else image.convert("RGB")).save(output, format="PNG")
                png_data = output.getvalue()

            if received:
                clipboard_monitor.enable_block_image_once()  # Block image copy to prevent deadlock
            if XMODE and self.is_x_clipboard_owner:
                ClipboardManager.execute_command(
                    "xclip", "-selection", "clipboard", "-t", "image/png", input_data=png_data,
                )
            else:
                ClipboardManager.execute_command(
                    "wl-copy", "--type", "image/png", input_data=png_data,
                )

    def forget_received(self):
        """Drop leftover echo marks, so the next clipboard change counts as the user's own."""
        self._received_texts.clear()
        clipboard_monitor.disable_block_image_once()

    def copy_from_history(self, kind, content, here=False):
        """Put a saved item back on the clipboard as if the user had just copied it.

        The monitor then reports it like any local copy, which also sends it on. While sync is paused
        nobody looks, so it is sent from here. What stays `here` is never sent.

        Returns what was written, for find_copied of the monitor on Windows.
        """
        written = content
        self.forget_received()
        paused = self.is_paused
        if here:
            self._keep_here(kind, content)
        here = here or paused and self.hold is not None and self.hold.take()
        if kind == "text":
            if here and not paused:
                self._expect_own_text(content)
            self._write_text(content)
        else:
            image = Image.open(io.BytesIO(content))
            image.load()
            written = self._write_image(upright(image), received=here and not paused)
        if here or paused:
            self._record_history(kind, content, marks=(HERE,) if here else ())
        if paused and not here and not self._withhold(kind, content):
            self.send_by_hand(kind, content)
        return kind, written

    def _keep_here(self, kind, content):
        # Two changes in quick succession are reported twice, both times with the later content. The
        # second report must not make a private copy look like one more of the user's own.
        self._stays_here = kind, content if kind == "text" else None, time.monotonic() + _STAYS_HERE_SEC

    def _is_kept_here(self, kind, content):
        if self._stays_here is None or time.monotonic() > self._stays_here[2]:
            self._stays_here = None
            return False
        return self._stays_here[:2] == (kind, content if kind == "text" else None)

    def _expect_own_text(self, text):
        with self._received_lock:
            self._received_texts.append(text)

    def send_by_hand(self, kind, content):
        """Send this now because the user asked for it. Returns False if nothing could be handed over."""
        if self._update_worker is None or not self.config.data.get("send_clipboard", True):
            return False
        self._update_worker.submit(kind, content)
        return True

    def read_now(self):
        """(kind, text) for a command about what was just copied; see the monitors."""
        if PLATFORM.startswith(LINUX):
            return clipboard_monitor.read_now(XMODE and self.is_x_clipboard_owner)
        return clipboard_monitor.read_now()

    def remove_formatting(self):
        """Leave only the text on the clipboard. Returns what was there: text, image, files, private, busy or None.

        The copy itself was already sent, or kept here for a reason, so this is never one more copy to send.
        """
        kind, text = self.read_now()
        if kind == "text":
            # Asked for right after copying, the copy itself may not have been noticed yet. It goes first.
            deadline = time.monotonic() + _NOTICED_SEC
            while self._callback is not None and not self.is_paused and self._latest_text != text \
                    and time.monotonic() < deadline:
                time.sleep(0.05)
            self._keep_here(kind, text)
            self._expect_own_text(text)
            self._write_text(text)
        return kind

    def paste(self, payload: any, payload_type: str = "text") -> bool:
        """Apply received content, returning whether it was accepted locally."""
        if not self.config.data.get("receive_clipboard", True):
            return False
        try:
            if payload_type != "text":
                self._received_texts.clear()
            self.reset_files_download()

            if payload_type == "text":
                self._expect_own_text(payload)
                self._write_text(payload)

            elif payload_type == "image":
                self._write_image(payload, received=True)

            elif payload_type == "files":
                if (
                    payload is not None
                    and isinstance(payload, dict)
                    and len(payload) > 0
                ):
                    if self.sys_tray is not None:
                        self.is_files_download_enabled = True
                        self.sys_tray.enable_files_download(files=payload)
                        return True
                return False
            else:
                return False

            return True

        except Exception as e:
            logging.error("Failed to copy data to clipboard: %s", kind_of(e))
            raise

    def stop(self):
        if self._update_worker is not None:
            self._update_worker.stop()
            self._update_worker = None
        self.reset_files_download()
        with _monitor_lock:
            closing = self.history is None or self.history.closing
            if not closing and _monitor_owner is not self:
                return  # Never started, or the other transport has taken it over.
            self._history_only = not closing
            if not closing and self.history.enabled:
                # Stopping sync does not stop the history.
                self._watch_for_history()
            else:
                self._stop_monitor()

    @staticmethod
    def calculate_cumulative_file_size(files: tuple | list | dict) -> int:
        """
        Calculate the cumulative size of a list of files.

        Args:
            files (tuple or list): A tuple of file paths.
            files (dict): A dictionary of files with file names as keys and file object as values.

        Returns:
            int: The cumulative size of the files in bytes.

        Raises:
            IOError: If a file cannot be read or processed.
        """
        cumulative_size = 0
        if isinstance(files, tuple | list):
            for file_path in files:
                try:
                    if os.path.isfile(file_path):
                        cumulative_size += os.path.getsize(file_path)
                except Exception as e:
                    raise IOError(
                        f"Failed to calculate size for file '{file_path}' {e}."
                    ) from e

        if isinstance(files, dict):
            for file_name, file_object in files.items():
                try:
                    cumulative_size += file_object.getbuffer().nbytes
                except Exception as e:
                    raise IOError(
                        f"Failed to calculate size for file '{file_name}' {e}."
                    ) from e

        return cumulative_size

    @staticmethod
    def convert_files_to_base64(file_paths: tuple | list) -> str:
        """
        Converts a list of files to base64-encoded strings and returns them as a JSON string.

        Args:
            file_paths (tuple or list): A tuple of file paths to be converted.

        Returns:
            str: A JSON string where file names are keys and base64-encoded content is values.

        Raises:
            IOError: If a file cannot be read or processed.
        """
        return encode_files(file_paths)

    @staticmethod
    def convert_base64_to_files(base64_json: dict) -> dict:
        """
        Converts a JSON string with base64-encoded file content to a dictionary of file-like objects.

        Args:
            base64_json (str): A JSON string where file names are keys and base64-encoded content is values.

        Returns:
            dict: A dictionary where keys are file names, and values are BytesIO objects containing the decoded file data.
        """
        file_objects = {}
        try:
            validated = binary.original_content(base64_json, "files")
            file_objects = {
                file_name: io.BytesIO(decoded_content)
                for file_name, decoded_content in validated.items()
            }
        except Exception as e:
            raise IOError(f"Error processing base64 JSON. {e}") from e

        return file_objects

    @staticmethod
    def get_image_size(img: Image.Image | bytes) -> int:
        """
        Calculate the size of an image in bytes.

        Args:
            img (Image.Image | bytes): The image to calculate the size for.

        Returns:
            int: The size of the image in bytes.

        Raises:
            IOError: If the image cannot be processed or saved.
        """
        try:
            if isinstance(img, bytes):
                size_in_bytes = len(img)
            if isinstance(img, Image.Image):
                with io.BytesIO() as buffer:
                    img.save(buffer, format=img.format or "PNG")
                    size_in_bytes = buffer.tell()

            return size_in_bytes
        except Exception as e:
            raise IOError(f"Failed to calculate the image size. {e}") from e

    @staticmethod
    def convert_image_to_base64(img: Image.Image | bytes) -> str:
        """
        Converts an image to a base64-encoded string.

        Args:
            img (Image.Image | bytes): The image to be converted.

        Returns:
            str: The base64-encoded string representation of the image.

        Raises:
            IOError: If the image cannot be processed or saved.
        """
        try:
            if isinstance(img, bytes):
                base64_string = base64.b64encode(img).decode("utf-8")
            if isinstance(img, Image.Image):
                with io.BytesIO() as buffered:
                    img.save(buffered, format=img.format or "PNG")
                    base64_string = base64.b64encode(buffered.getvalue()).decode(
                        "utf-8"
                    )

            return base64_string
        except Exception as e:
            raise IOError(f"Failed to convert the image to base64. {e}") from e

    @staticmethod
    def convert_base64_to_image(base64_img: str) -> Image.Image:
        """
        Converts a base64-encoded string to a PIL Image object.

        Args:
            base64_img (str): The base64-encoded string to be converted.

        Returns:
            Image.Image: A PIL Image object representing the decoded image.

        Raises:
            ValueError: If the base64 string is invalid.
            IOError: If the image cannot be processed.
        """
        try:
            # Decode the base64 string
            image_data = base64.b64decode(base64_img)
        except base64.binascii.Error as e:
            raise ValueError("Invalid base64 string.") from e

        try:
            # Load the image from the decoded bytes
            with io.BytesIO(image_data) as image_stream:
                image = Image.open(image_stream)
                image.load()
            return image
        except IOError as e:
            raise IOError(f"Failed to process the image. {e}") from e
