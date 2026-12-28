"""Show the history window in a process of its own.

Tk cannot share the main thread with the tray's native event loop. The window
therefore runs separately and asks this side for everything over a pipe; it
never opens the history file and never sees the key.
"""
import logging
import multiprocessing
import sys
import threading

import i18n


def _run_window(connection, options):
    """Entry point of the window process."""
    from gui.history_window import run
    run(connection, options)


class HistoryPanel:
    def __init__(self, service, copy, target=_run_window):
        self.service = service
        self._copy = copy  # copy(kind, content) puts an item on the OS clipboard.
        self._target = target
        self._lock = threading.Lock()  # Guards the two fields below.
        self._process = None
        self._connection = None
        self._send_lock = threading.Lock()
        service.add_listener(lambda: self._send({"event": "changed"}))

    @property
    def is_open(self):
        with self._lock:
            return self._process is not None and self._process.is_alive()

    def open(self):
        """Open the window, or bring the open one to the front. Safe from any thread."""
        try:
            with self._lock:
                if self.service.closing:
                    return
                if self._process is not None and self._process.is_alive():
                    self._allow_foreground(self._process.pid)
                    if self._send({"event": "focus"}, self._connection):
                        return
                # Spawn on every platform: a fork would copy the state of the
                # native tray loop into the window process.
                context = multiprocessing.get_context("spawn")
                connection, window_end = context.Pipe()
                process = context.Process(
                    target=self._target, args=(window_end, {"language": i18n.current_language()}),
                    name="ClipCascadeHistory", daemon=True,
                )
                process.start()
                window_end.close()
                self._process, self._connection = process, connection
                self._allow_foreground(process.pid)
            threading.Thread(
                target=self._serve, args=(process, connection), name="HistoryWindow", daemon=True,
            ).start()
        except Exception:
            logging.exception("Could not open the clipboard history window")

    @staticmethod
    def _allow_foreground(pid):
        # Windows lets only the program the user is using bring a window to the
        # front. The tray has that right after a click and passes it on.
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(pid)

    def _send(self, message, connection=None):
        connection = connection or self._connection
        if connection is None:
            return False
        try:
            with self._send_lock:
                connection.send(message)
            return True
        except (OSError, ValueError):  # The window is closing or gone.
            return False

    def _serve(self, process, connection):
        """Answer one window until it closes or dies."""
        try:
            while True:
                request = connection.recv()
                try:
                    value = self._answer(request)
                except Exception as error:
                    # Database and image errors can quote what they were given.
                    logging.error("History window request failed (%s)", type(error).__name__)
                    value = None
                self._send({"reply": request.get("seq"), "value": value}, connection)
        except (EOFError, OSError):
            pass
        finally:
            with self._lock:
                if self._process is process:
                    self._process = self._connection = None
            with self._send_lock:
                connection.close()
            process.join(timeout=5)

    def _answer(self, request):
        operation, item_id = request["op"], request.get("id")
        service = self.service
        if operation == "list":
            return {
                "items": service.list(request.get("query", "")),
                "enabled": service.enabled, "persistent": service.persistent,
                "saved": service.has_saved_files,
            }
        if operation == "thumbnail":
            return service.thumbnail(item_id)
        if operation == "copy":
            found = service.get(item_id)
            if found is None:
                return False
            self._copy(*found)
            return True
        if operation == "pin":
            return service.set_pinned(item_id, bool(request["pinned"]))
        if operation == "delete":
            return service.delete(item_id)
        if operation == "clear":
            return service.clear()
        if operation == "enable":
            return service.set_enabled(request["enabled"])
        raise ValueError("Unknown request")

    def close(self):
        """Close the window, if any, at shutdown."""
        with self._lock:
            process, connection = self._process, self._connection
        if process is None:
            return
        self._send({"event": "close"}, connection)
        process.join(timeout=1)
        if process.is_alive():
            process.terminate()
