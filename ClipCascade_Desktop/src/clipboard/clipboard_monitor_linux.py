import logging
import os
import re
import subprocess
import threading
import time

from core.constants import *

_callback_update = None
_ask_rule = None  # Says what the user decided about the program that owns the clipboard now.
_clipboard_thread = None

_block_image_once = False

# KeePassXC, Bitwarden and others add this next to a copied password.
PASSWORD_HINT = "x-kde-passwordManagerHint"
_COMMAND_TIMEOUT_SEC = 30  # Enough for a large picture.
_XCLIP_FIRST_TIMEOUT_SEC = 3
_slow_commands = set()  # Did not finish in the first, short time; get the long one next.

_is_gdk_running = False
_run_poll = threading.Event()
_stopping = threading.Event()
_wl_watch_proc = None


def position():
    """X11 does not number the changes of its clipboard."""
    return None


def read_now(x_mode):
    """What the user wants to use from the clipboard at this moment: (kind, text), without waiting for a change.

    The kind is text, image, files, private, busy or None. Only a text is read.
    """
    success, offered = execute_command(
        *(("xclip", "-selection", "clipboard", "-t", "TARGETS", "-o") if x_mode else ("wl-paste", "-l")))
    if not success:
        return None, None
    offered = [line.strip() for line in offered.decode("utf-8", errors="replace").splitlines() if line.strip()]
    if PASSWORD_HINT in offered:
        return "private", None
    if "text/uri-list" in offered:
        return "files", None
    mime = next((mime for mime in TEXT_MIMES if mime in offered), None)
    if mime is not None:
        success, content = _read_text(mime, x_mode)
        if not success:
            return "busy", None
        text = _decode_clipboard_text(content, mime)
        if text:
            return "text", text
    return ("image" if any(mime.startswith("image/") for mime in offered) else None), None


def _report(kind, content, rule):
    """Tell the app about a copy, with what the user decided about the program it came from."""
    if _ask_rule is None:
        _callback_update(kind, content)
        return
    # Another program may have copied while this was read. The stricter of the two rules counts.
    now = _ask_rule()
    if now != "nothing":
        _callback_update(kind, content, copy={"rule": rule or now, "position": None})


def _on_clipboard_changed(
    clipboard, event=None, enable_image_monitoring=False, enable_file_monitoring=False
):
    global _block_image_once

    from gi.repository import Gdk

    rule = _ask_rule() if _ask_rule else None  # First: the program may close before the content is read.
    if rule == "nothing":
        logging.info("Not reading what a program on the user's list has copied")
        return
    if clipboard.wait_is_target_available(Gdk.atom_intern(PASSWORD_HINT, False)):
        logging.info("Skipping sensitive clipboard content marked by a password manager")
        return

    # Files
    if enable_file_monitoring:
        uris = clipboard.wait_for_uris()
        if uris is not None and len(uris) > 0:
            if _callback_update:
                _report("files", uris, rule)
            return

    # Text, also when it comes with a picture of itself. Blank text gives way to a picture.
    text = clipboard.wait_for_text()
    if text is not None and len(text) > 0 and (
            text.strip() or not enable_image_monitoring or not clipboard.wait_is_image_available()):
        if _callback_update:
            _report("text", text, rule)
        return

    # Image
    if enable_image_monitoring:
        pixbuf = clipboard.wait_for_image()
        if pixbuf is not None:
            if _block_image_once:
                _block_image_once = False
                return
            if _callback_update:
                success, buffer = pixbuf.save_to_bufferv("png")
                if success:
                    _report("image", bytes(buffer), rule)
                else:
                    logging.error("Failed to convert image(pixbuf) to buffer")
                return


def _monitor_x_wl_clipboard(
    x_mode: bool,
    enable_image_monitoring=False,
    enable_file_monitoring=False,
):
    global _block_image_once
    last_error = None
    previous_clipboard: str | bytes | None = None
    # What is already there was copied before the app started. Reporting it
    # would send it over something newer on the other devices.
    first_look = True
    offered = None
    ignore_patterns = [
        r"target .+ not available",  # xclip pattern
        r"no suitable type of content copied",  # wl-clipboard pattern
    ]

    if LINUX_CLIPBOARD_POLL_INTERVAL_SEC is not None:
        timeout = LINUX_CLIPBOARD_POLL_INTERVAL_SEC
        logging.info(f"Clipboard polling interval (--polling): {timeout}s")
    elif x_mode:
        timeout = 0.3  # xclip seconds
    else:
        timeout = 3  # wl-clipboard seconds

    while _run_poll.is_set():
        rule = _ask_rule() if _ask_rule else None
        if rule == "nothing":
            # Not read, now or at a later look. The next copy by another program is news, whatever it holds.
            previous_clipboard, first_look = None, False
            time.sleep(timeout)
            continue
        if x_mode:
            success, mime_list = execute_command(
                "xclip", "-selection", "clipboard", "-t", "TARGETS", "-o"
            )
        else:
            success, mime_list = execute_command("wl-paste", "-l")
        if not success:
            error_msg = f"Failed to retrieve MIME types: {mime_list}"
            if error_msg != last_error:
                logging.error(error_msg)
                last_error = error_msg
            first_look = False
            time.sleep(timeout)
            continue

        mime_list = mime_list.decode("utf-8")
        mime_list = mime_list.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        mime_list = [m.strip() for m in mime_list if len(m.strip()) > 0]
        if mime_list != offered:
            # Something else than what took too long to read.
            _slow_commands.clear()
            first_look = first_look and offered is None
            offered = mime_list
        type_ = convert_mime_to_generic_type(mime_list, enable_image_monitoring, enable_file_monitoring)
        image_mime = "image/png" if "image/png" in mime_list else next((m for m in mime_list if m.startswith("image/")), None)
        text_mime = next((m for m in TEXT_MIMES if m in mime_list), None)
        type_, text_read = _prefer_text(type_, text_mime, x_mode)

        # Text
        if type_ == "text":
            success, text = text_read or _read_text(text_mime, x_mode)
            if success:
                text = _decode_clipboard_text(text, text_mime)
                if len(text) > 0 and text != previous_clipboard:
                    previous_clipboard = text
                    if _callback_update and not first_look:
                        _report("text", text, rule)
            else:
                error_msg = f"Failed to retrieve text content from clipboard. {text}"
                if error_msg != last_error:
                    if not any(
                        re.search(pattern, error_msg.lower())
                        for pattern in ignore_patterns
                    ):
                        logging.error(error_msg)
                    last_error = error_msg

        # Image
        if type_ == "image" and enable_image_monitoring:
            if x_mode:
                success, image = execute_command(
                    "xclip",
                    "-selection",
                    "clipboard",
                    "-t",
                    image_mime,
                    "-o",
                )
            else:
                success, image = execute_command("wl-paste", "-t", image_mime)
            if success:
                if image != previous_clipboard:
                    previous_clipboard = image
                    if first_look:
                        pass
                    elif _callback_update and not _block_image_once:
                        _report("image", image, rule)
                    else:
                        _block_image_once = False
            else:
                error_msg = f"Failed to retrieve image content from clipboard. {image}"
                if error_msg != last_error:
                    if not any(
                        re.search(pattern, error_msg.lower())
                        for pattern in ignore_patterns
                    ):
                        logging.error(error_msg)
                    last_error = error_msg

        # Files
        if type_ == "files" and enable_file_monitoring:
            if x_mode:
                success, files = execute_command(
                    "xclip",
                    "-selection",
                    "clipboard",
                    "-t",
                    "text/uri-list",
                    "-o",
                )
            else:
                success, files = execute_command(
                    "wl-paste", "-t", "text/uri-list", "-n"
                )
            if success:
                files = files.decode("utf-8")
                files = files.replace("\r\n", "\n").replace("\r", "\n").split("\n")
                files = [f.strip() for f in files if len(f.strip()) > 0]
                if files != previous_clipboard:
                    previous_clipboard = files
                    if _callback_update and not first_look:
                        _report("files", files, rule)
            else:
                error_msg = f"Failed to retrieve files content from clipboard. {files}"
                if error_msg != last_error:
                    if not any(
                        re.search(pattern, error_msg.lower())
                        for pattern in ignore_patterns
                    ):
                        logging.error(error_msg)
                    last_error = error_msg

        first_look = first_look and bool(_slow_commands)  # Old content that is still to be read.
        time.sleep(timeout)


def _monitor_wl_watch(enable_image_monitoring=False, enable_file_monitoring=False):
    """Event-driven Wayland clipboard monitoring using wl-paste --watch.
    Uses the wlr-data-control-v1 protocol which does not create visible
    surfaces or steal focus. Supported by wlroots-based compositors
    (Sway, Hyprland, etc.) and KDE Plasma on Wayland.
    Returns True if watch mode ran successfully, False to fall back to polling."""
    global _block_image_once, _wl_watch_proc

    existing, started = True, time.monotonic()
    last_error = None
    previous_clipboard = None
    ignore_patterns = [
        r"target .+ not available",
        r"no suitable type of content copied",
    ]

    try:
        _wl_watch_proc = subprocess.Popen(
            ["wl-paste", "--watch", "echo"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        time.sleep(0.5)
        if _wl_watch_proc.poll() is not None:
            stderr_out = _wl_watch_proc.stderr.read().decode("utf-8", errors="ignore")
            logging.warning(
                f"wl-paste --watch exited immediately: {stderr_out.strip()}"
            )
            _wl_watch_proc = None
            return False

        logging.info(
            "Using wl-paste --watch for clipboard monitoring (no focus stealing)"
        )

        while _run_poll.is_set():
            line = _wl_watch_proc.stdout.readline()
            if not line:
                break
            if not _run_poll.is_set():
                break
            if existing:
                # The first line can be about what was there before the app started or the pause ended.
                existing = False
                if time.monotonic() - started < 1:
                    continue

            rule = None  # Wayland does not say which program copied.
            success, mime_output = execute_command("wl-paste", "-l")
            if not success:
                error_msg = f"Failed to retrieve MIME types: {mime_output}"
                if error_msg != last_error:
                    logging.error(error_msg)
                    last_error = error_msg
                continue

            mime_list = mime_output.decode("utf-8")
            mime_list = mime_list.replace("\r\n", "\n").replace("\r", "\n").split("\n")
            mime_list = [m.strip() for m in mime_list if len(m.strip()) > 0]
            type_ = convert_mime_to_generic_type(mime_list, enable_image_monitoring, enable_file_monitoring)
            image_mime = "image/png" if "image/png" in mime_list else next((m for m in mime_list if m.startswith("image/")), None)
            text_mime = next((m for m in TEXT_MIMES if m in mime_list), None)
            type_, text_read = _prefer_text(type_, text_mime, x_mode=False)

            # Text
            if type_ == "text":
                success, text = text_read or _read_text(text_mime, x_mode=False)
                if success:
                    text = _decode_clipboard_text(text, text_mime)
                    if len(text) > 0 and text != previous_clipboard:
                        previous_clipboard = text
                        if _callback_update:
                            _report("text", text, rule)
                else:
                    error_msg = (
                        f"Failed to retrieve text content from clipboard. {text}"
                    )
                    if error_msg != last_error:
                        if not any(
                            re.search(pattern, error_msg.lower())
                            for pattern in ignore_patterns
                        ):
                            logging.error(error_msg)
                        last_error = error_msg

            # Image
            elif type_ == "image" and enable_image_monitoring:
                success, image = execute_command("wl-paste", "-t", image_mime)
                if success:
                    if image != previous_clipboard:
                        previous_clipboard = image
                        if _callback_update and not _block_image_once:
                            _report("image", image, rule)
                        else:
                            _block_image_once = False
                else:
                    error_msg = (
                        f"Failed to retrieve image content from clipboard. {image}"
                    )
                    if error_msg != last_error:
                        if not any(
                            re.search(pattern, error_msg.lower())
                            for pattern in ignore_patterns
                        ):
                            logging.error(error_msg)
                        last_error = error_msg

            # Files
            elif type_ == "files" and enable_file_monitoring:
                success, files = execute_command(
                    "wl-paste", "-t", "text/uri-list", "-n"
                )
                if success:
                    files = files.decode("utf-8")
                    files = (
                        files.replace("\r\n", "\n").replace("\r", "\n").split("\n")
                    )
                    files = [f.strip() for f in files if len(f.strip()) > 0]
                    if files != previous_clipboard:
                        previous_clipboard = files
                        if _callback_update:
                            _report("files", files, rule)
                else:
                    error_msg = (
                        f"Failed to retrieve files content from clipboard. {files}"
                    )
                    if error_msg != last_error:
                        if not any(
                            re.search(pattern, error_msg.lower())
                            for pattern in ignore_patterns
                        ):
                            logging.error(error_msg)
                        last_error = error_msg

        return True
    except FileNotFoundError:
        logging.warning("wl-paste not found, cannot use --watch mode")
        return False
    except Exception as e:
        logging.warning(f"wl-paste --watch failed: {e}")
        return False
    finally:
        if _wl_watch_proc is not None:
            _wl_watch_proc.terminate()
            try:
                _wl_watch_proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                _wl_watch_proc.kill()
            _wl_watch_proc = None


TEXT_MIMES = (
    "UTF8_STRING", "text/plain;charset=utf-8", "text/plain", "STRING",
    "TEXT", "COMPOUND_TEXT",
)


def _read_text(mime, x_mode):
    if x_mode:
        return execute_command("xclip", "-selection", "clipboard", "-t", mime, "-o")
    return execute_command("wl-paste", "-t", mime, "-n")


def _prefer_text(type_, text_mime, x_mode):
    """
    Spreadsheets offer copied cells as text and as a picture of the cells; the text
    is what people paste elsewhere. A picture with no text, or a blank one, stays a picture.

    Returns the type to use, and the answer of _read_text if it was needed to find out.
    """
    if type_ != "image" or text_mime is None:
        return type_, None
    answer = _read_text(text_mime, x_mode)
    if answer[0] and _decode_clipboard_text(answer[1], text_mime).strip():
        return "text", answer
    return "image", None


def _decode_clipboard_text(content, mime):
    # X11 STRING uses Latin-1. Prefer UTF-8 targets above when available.
    try:
        return content.decode("latin-1" if mime == "STRING" else "utf-8")
    except UnicodeDecodeError:
        # A malformed clipboard item must not stop monitoring later copies.
        logging.warning("Ignoring clipboard text with invalid encoding for %s", mime)
        return ""


def convert_mime_to_generic_type(mime_list, enable_image_monitoring=True, enable_file_monitoring=True):
    if PASSWORD_HINT in mime_list:
        return "unknown"  # Marked sensitive: neither synced nor kept in the history.

    if enable_file_monitoring and "text/uri-list" in mime_list:
        return "files"

    if enable_image_monitoring and any(mime.startswith("image/") for mime in mime_list):
        return "image"

    if any(t_mime in mime_list for t_mime in TEXT_MIMES):
        return "text"

    return "unknown"


def execute_command(*args) -> tuple:
    """
    Executes a command with the given arguments and returns the output or error.

    Parameters:
        *args: Variable-length argument list to be passed as the command and arguments.

    Returns:
        tuple: (success: bool, result: str)
               success is True if the command executed successfully, False otherwise.
               result is the output or error of the command.
    """
    # xclip waits forever when a large content is replaced while it reads, or when another program
    # reads the same large picture at that moment. Until that ends no later copy is noticed, so the
    # first try is short. The next look then has time for content that really is slow.
    short = args[0] == "xclip" and args not in _slow_commands
    _slow_commands.discard(args)
    process = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    end = time.monotonic() + (min(_XCLIP_FIRST_TIMEOUT_SEC, _COMMAND_TIMEOUT_SEC) if short else _COMMAND_TIMEOUT_SEC)
    while True:
        try:
            output, error = process.communicate(timeout=max(0, min(0.2, end - time.monotonic())))
            break
        except subprocess.TimeoutExpired:
            if time.monotonic() < end and not _stopping.is_set():
                continue
            process.kill()
            process.communicate()
            if short:
                _slow_commands.add(args)
            return (False, f"No answer from {args[0]}")
    if process.returncode == 0:  # Success
        return (True, output)
    else:  # Failure
        return (False, error.decode())


def is_x_clipboard_owner():
    # Only next to Wayland can the clipboard be out of xclip's reach. On plain
    # X11 a missing answer just means that nothing has been copied yet.
    if not os.environ.get("WAYLAND_DISPLAY"):
        return True
    return execute_command("xclip", "-selection", "clipboard", "-t", "TARGETS", "-o")[0]


def _start_clipboard_polling(enable_image_monitoring, enable_file_monitoring):
    if XMODE:
        x_clipboard_owner = is_x_clipboard_owner()
        if not x_clipboard_owner:
            logging.warning(
                "x-clip is not owned by the current user. Switching to wl-clipboard."
            )
        _monitor_x_wl_clipboard(
            x_mode=x_clipboard_owner,
            enable_image_monitoring=enable_image_monitoring,
            enable_file_monitoring=enable_file_monitoring,
        )
    else:
        if not _monitor_wl_watch(
            enable_image_monitoring=enable_image_monitoring,
            enable_file_monitoring=enable_file_monitoring,
        ):
            logging.info(
                "Falling back to wl-paste polling mode for clipboard monitoring"
            )
            _monitor_x_wl_clipboard(
                x_mode=False,
                enable_image_monitoring=enable_image_monitoring,
                enable_file_monitoring=enable_file_monitoring,
            )


def _runner(enable_image_monitoring=False, enable_file_monitoring=False):
    global _is_gdk_running, _run_poll
    logging.info(f"XMODE: {XMODE}")
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gtk, Gdk

        if "x11" in str(type(Gdk.Display.get_default())).lower():  # X11
            logging.info("Starting GTK clipboard monitoring for X11 display server.")
            clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            watching = clipboard.connect(
                "owner-change",
                lambda clip, event: _on_clipboard_changed(
                    clip, event, enable_image_monitoring, enable_file_monitoring
                ),
            )
            _is_gdk_running = True
            try:
                Gtk.main()
            finally:
                # GTK keeps one clipboard object. Left connected, every later
                # start would report each copy once more.
                clipboard.disconnect(watching)
        else:
            logging.warning(
                f"Unsupported display server detected ${str(type(Gdk.Display.get_default())).lower()}. Starting polling mode for {detect_linux_display_server()} server as fallback."
            )
            _start_clipboard_polling(enable_image_monitoring, enable_file_monitoring)
    except Exception as e:
        logging.error(
            f"Failed to start clipboard monitor: Error {e}\nStarting polling mode for {detect_linux_display_server()} server as fallback."
        )
        _start_clipboard_polling(enable_image_monitoring, enable_file_monitoring)


def _start(enable_image_monitoring=False, enable_file_monitoring=False):
    global _clipboard_thread
    if not _clipboard_thread:
        _run_poll.set()  # Before the thread runs, or a stop right after this would be missed.
        _clipboard_thread = threading.Thread(
            target=_runner,
            args=(enable_image_monitoring, enable_file_monitoring),
            daemon=True,
        )
        _clipboard_thread.start()


def stop():
    global _ask_rule, _clipboard_thread, _callback_update, _block_image_once, _run_poll, _is_gdk_running, _wl_watch_proc
    if _clipboard_thread:
        if _is_gdk_running:
            import gi

            gi.require_version("Gtk", "3.0")
            from gi.repository import Gtk

            Gtk.main_quit()
            _is_gdk_running = False
        _run_poll.clear()
        _stopping.set()
        if _wl_watch_proc is not None:
            _wl_watch_proc.terminate()
        _clipboard_thread.join()  # Wait for the thread to finish
        _stopping.clear()
        _slow_commands.clear()
        _clipboard_thread = None
        _callback_update = _ask_rule = None
        _block_image_once = False
        _wl_watch_proc = None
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
