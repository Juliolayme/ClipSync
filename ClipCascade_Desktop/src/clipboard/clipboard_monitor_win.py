import logging
import win32gui
import win32api
import win32con
import win32clipboard
import threading
import ctypes
import time
from PIL import ImageGrab

from utils.log_safe import kind_of

STOP_TIMEOUT = 5  # seconds

_clipboard_thread = None
_hwnd = None  # Store the window handle
_callback_update = None
_ask_rule = None  # Says what the user decided about the program that owns the clipboard now.
_block_image_once = False
_listening = threading.Event()
_session = 0  # Counts stops, so that what was read before one is never reported after the next start.


_CF_EXCLUDE_MONITOR = win32clipboard.RegisterClipboardFormat(
    "ExcludeClipboardContentFromMonitorProcessing"
)
_CF_CAN_INCLUDE_HISTORY = win32clipboard.RegisterClipboardFormat(
    "CanIncludeInClipboardHistory"
)
_CF_CAN_UPLOAD_CLOUD = win32clipboard.RegisterClipboardFormat(
    "CanUploadToCloudClipboard"
)
# Only spreadsheets offer copied cells in these formats.
_CF_SPREADSHEET_CELLS = [win32clipboard.RegisterClipboardFormat(name) for name in ("Biff12", "Biff8")]
_CLIPBOARD_OPEN_MAX_ATTEMPTS = 5
_CLIPBOARD_OPEN_RETRY_DELAY_SEC = 0.02


def _open_clipboard_with_retry(
    max_attempts=_CLIPBOARD_OPEN_MAX_ATTEMPTS,
    retry_delay=_CLIPBOARD_OPEN_RETRY_DELAY_SEC,
):
    """Retry transient OpenClipboard() busy errors cleanly; fail closed if permanently busy."""
    for attempt in range(max_attempts):
        try:
            win32clipboard.OpenClipboard()
            return True
        except Exception as exc:
            if attempt + 1 >= max_attempts:
                logging.warning("Failed to open Windows clipboard after %d attempts: %s", max_attempts, kind_of(exc))
                return False
            time.sleep(retry_delay)
    return False


def _read_dword_marker_allows_sync(fmt_id, fmt_name):
    """
    When a Windows DWORD privacy marker is absent, synchronization is permitted.
    When present, fail closed if value == 0, malformed, or unreadable.
    """
    if not win32clipboard.IsClipboardFormatAvailable(fmt_id):
        return True
    try:
        raw = win32clipboard.GetClipboardData(fmt_id)
    except Exception as exc:
        logging.warning("Failing closed: could not read %s marker (%s)", fmt_name, type(exc).__name__)
        return False
    if isinstance(raw, (bytes, bytearray)) and len(raw) >= 4:
        return int.from_bytes(raw[:4], "little") != 0
    logging.warning("Failing closed: malformed %s marker payload", fmt_name)
    return False


def _is_sensitive_clipboard():
    """
    Respect all three Windows sensitive-clipboard markers inside an open clipboard session.
    Fail closed on any marker inspection error.
    """
    try:
        # Excel puts this marker on every copy of ordinary cells, so there it says
        # nothing about secrets. The two markers below still count for cells too.
        if (win32clipboard.IsClipboardFormatAvailable(_CF_EXCLUDE_MONITOR)
                and not any(map(win32clipboard.IsClipboardFormatAvailable, _CF_SPREADSHEET_CELLS))):
            return True
        if not _read_dword_marker_allows_sync(_CF_CAN_INCLUDE_HISTORY, "CanIncludeInClipboardHistory"):
            return True
        if not _read_dword_marker_allows_sync(_CF_CAN_UPLOAD_CLOUD, "CanUploadToCloudClipboard"):
            return True
        return False
    except Exception as exc:
        logging.warning("Failing closed on Windows sensitive clipboard inspection: %s", type(exc).__name__)
        return True


def _read_text_beside_image():
    """
    Spreadsheets offer copied cells as text and as a picture of the cells; the text
    is what people paste elsewhere. A picture with no text, or a blank one, stays a picture.
    """
    if not win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
        return None
    try:
        text = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
    except Exception as exc:
        logging.info("Could not read the text beside a picture (%s); using the picture", type(exc).__name__)
        return None
    return text if text and text.strip() else None


def _get_clipboard_sequence_number():
    return ctypes.windll.user32.GetClipboardSequenceNumber()


def position():
    """The number of the latest change of the clipboard."""
    return _get_clipboard_sequence_number()


def read_now():
    """What the user wants to use from the clipboard at this moment: (kind, text), without waiting for a change.

    The kind is text, image, files, private, busy or None. Only a text is read.
    """
    if not _open_clipboard_with_retry(max_attempts=20):
        return "busy", None
    try:
        if _is_sensitive_clipboard():
            return "private", None
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_HDROP):
            return "files", None
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
            text = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
            if text:
                return "text", text
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_BITMAP):
            return "image", None
        return None, None
    except Exception as exc:
        logging.warning("Could not read the clipboard (%s)", type(exc).__name__)
        return "busy", None
    finally:
        win32clipboard.CloseClipboard()


def find_copied(copied):
    """The number of the clipboard's latest change if it holds just what copy_from_history put there, otherwise None."""
    kind, content = copied
    if not _open_clipboard_with_retry(max_attempts=20):
        return None
    try:
        if kind == "text":
            # A text ends at the first zero for Windows.
            same = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT) == content.split("\0", 1)[0]
        else:
            same = win32clipboard.GetClipboardData(win32con.CF_DIB)[:len(content)] == content
        return _get_clipboard_sequence_number() if same else None
    except Exception as exc:
        logging.warning("Could not look at what was copied (%s)", type(exc).__name__)
        return None
    finally:
        win32clipboard.CloseClipboard()


def _get_clipboard_content(enable_image_monitoring=False, enable_file_monitoring=False, copy=None):
    """
    Inspect sensitive clipboard markers and read clipboard content atomically within a single
    OpenClipboard() session (with sequence-number consistency guard for ImageGrab).
    Fail closed on any clipboard access or marker error.

    `copy` has the rule for the program that owned the clipboard when the change was reported. That
    program may be gone by now, and another one may have copied something since.
    """
    time.sleep(0.5)
    clipboard_type = None
    clipboard_content = None
    needs_image_grab = False
    seq_before = None

    if not _open_clipboard_with_retry():
        return (None, None)

    try:
        if copy is not None:
            now = _get_clipboard_sequence_number()  # Nobody can change it while it is open here.
            if now != copy["position"]:
                copy.update(position=now, rule=_ask_rule() if _ask_rule else None)
            if copy["rule"] == "nothing":
                logging.info("Not reading what a program on the user's list has copied")
                return (None, None)
        if _is_sensitive_clipboard():
            logging.info("Skipping sensitive clipboard content marked excluded by source application")
            return (None, None)

        text_beside_image = None
        has_hdrop = enable_file_monitoring and win32clipboard.IsClipboardFormatAvailable(win32con.CF_HDROP)
        has_bitmap = enable_image_monitoring and win32clipboard.IsClipboardFormatAvailable(win32con.CF_BITMAP)

        if has_bitmap and not has_hdrop:
            text_beside_image = _read_text_beside_image()

        if text_beside_image is not None:
            clipboard_type, clipboard_content = "text", text_beside_image
        elif has_bitmap and not has_hdrop:
            # ImageGrab.grabclipboard() opens the clipboard itself; record sequence number
            # while we hold the lock to detect any concurrent swap before/during image capture.
            seq_before = _get_clipboard_sequence_number()
            needs_image_grab = True
        elif has_hdrop:
            clipboard_type = "files"
            clipboard_content = win32clipboard.GetClipboardData(win32con.CF_HDROP)
        elif win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
            clipboard_type = "text"
            clipboard_content = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
        elif win32clipboard.IsClipboardFormatAvailable(win32con.CF_TEXT):
            clipboard_type = "text"
            clipboard_content = win32clipboard.GetClipboardData(win32con.CF_TEXT).decode("mbcs")
    except Exception as exc:
        logging.warning("Failing closed on Windows clipboard read error: %s", type(exc).__name__)
        return (None, None)
    finally:
        try:
            win32clipboard.CloseClipboard()
        except Exception:
            pass

    if needs_image_grab:
        try:
            img = ImageGrab.grabclipboard()
        except Exception as exc:
            logging.warning("Failing closed on Windows image grab error: %s", type(exc).__name__)
            return (None, None)
        if _get_clipboard_sequence_number() != seq_before:
            logging.info("Discarding image read because clipboard changed during capture")
            return (None, None)
        clipboard_type = "image"
        clipboard_content = img

    return (clipboard_type, clipboard_content)


def _process_message(
    hwnd: int,
    msg: int,
    wparam: int,
    lparam: int,
    enable_image_monitoring=False,
    enable_file_monitoring=False,
):
    global _block_image_once
    WM_CLIPBOARDUPDATE = 0x031D
    if msg == WM_CLIPBOARDUPDATE:
        session, extra = _session, {}
        if _ask_rule is not None:
            # At once: the program that copied may close before the content is read.
            extra["copy"] = {"position": _get_clipboard_sequence_number(), "rule": _ask_rule()}
        clip = _get_clipboard_content(enable_image_monitoring, enable_file_monitoring, **extra)
        if session != _session:
            return 0  # Stopped while reading, for example because the user paused sync.

        try:
            if clip[0] == "text" and _callback_update:
                _callback_update(clip[0], clip[1], **extra)

            if enable_image_monitoring and clip[0] == "image" and _callback_update:
                if _block_image_once:
                    _block_image_once = False
                else:
                    _callback_update(clip[0], clip[1], **extra)

            if enable_file_monitoring and clip[0] == "files" and _callback_update:
                _callback_update(clip[0], clip[1], **extra)
        except Exception as e:
            logging.error("Error processing clipboard update: %s", kind_of(e))
    return 0


def _create_window(enable_image_monitoring=False, enable_file_monitoring=False):
    # A name for each thread: one given up on in stop() may still hold its own.
    className = f"ClipboardHook{threading.get_ident()}"
    wc = win32gui.WNDCLASS()
    wc.lpfnWndProc = lambda hwnd, msg, wparam, lparam: _process_message(
        hwnd, msg, wparam, lparam, enable_image_monitoring, enable_file_monitoring
    )
    wc.lpszClassName = className
    wc.hInstance = win32api.GetModuleHandle(None)
    class_atom = win32gui.RegisterClass(wc)
    hwnd = win32gui.CreateWindow(
        class_atom, className, 0, 0, 0, 0, 0, 0, 0, wc.hInstance, None
    )
    return hwnd, className


def _runner(enable_image_monitoring=False, enable_file_monitoring=False):
    global _hwnd
    hwnd, className = _create_window(enable_image_monitoring, enable_file_monitoring)
    _hwnd = hwnd
    ctypes.windll.user32.AddClipboardFormatListener(hwnd)
    _listening.set()
    try:
        win32gui.PumpMessages()
    finally:
        ctypes.windll.user32.RemoveClipboardFormatListener(hwnd)
        win32gui.DestroyWindow(hwnd)
        win32gui.UnregisterClass(className, win32api.GetModuleHandle(None))


def _start(enable_image_monitoring=False, enable_file_monitoring=False):
    global _clipboard_thread
    if not _clipboard_thread:
        _listening.clear()
        _clipboard_thread = threading.Thread(
            target=_runner,
            args=(enable_image_monitoring, enable_file_monitoring),
            daemon=True,
        )
        _clipboard_thread.start()


def stop():
    global _ask_rule, _clipboard_thread, _hwnd, _callback_update, _block_image_once, _session
    _session += 1
    if _clipboard_thread:
        _listening.wait(STOP_TIMEOUT)  # Before its window exists it could not be told to stop.
    if _clipboard_thread and _hwnd:
        win32gui.PostMessage(
            _hwnd, win32con.WM_QUIT, 0, 0
        )  # Send WM_QUIT to the window
        # Reading waits for the program that owns the clipboard. When that
        # program does not respond, quitting must not wait for it for ever.
        _clipboard_thread.join(STOP_TIMEOUT)
        if _clipboard_thread.is_alive():
            logging.warning("The clipboard monitor is still busy; going on without it")
        _clipboard_thread = None
        _hwnd = None
        _callback_update = _ask_rule = None
        _block_image_once = False
        logging.info("Clipboard monitor stopped")


def wait():
    global _clipboard_thread
    if _clipboard_thread:
        _clipboard_thread.join()


def enable_block_image_once():
    global _block_image_once
    _block_image_once = True


def disable_block_image_once():
    global _block_image_once
    _block_image_once = False


def on_update(callback, enable_image_monitoring=False, enable_file_monitoring=False, ask_rule=None):
    """With `ask_rule`, the callback also gets copy={"rule", "position"}."""
    global _callback_update, _ask_rule
    _callback_update, _ask_rule = callback, ask_rule
    _start(enable_image_monitoring, enable_file_monitoring)
