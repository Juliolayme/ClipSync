"""Show a window in a process of its own.

Tk cannot share the main thread with the tray's native event loop. Such a
window therefore runs separately and asks this side for everything over a pipe.
"""
import logging
import multiprocessing
import sys
import threading

import i18n


class WindowProcess:
    def __init__(self, target, name):
        self._target = target  # target(connection, options) shows the window until it is closed.
        self._name = name
        self._lock = threading.Lock()  # Guards the two fields below.
        self._process = None
        self._connection = None
        self._send_lock = threading.Lock()
        self._spare = None  # (process, connection) that has started and waits for the next open().

    @property
    def closing(self):
        """Whether the app is quitting, so that no window may open any more."""
        return False

    def _answer(self, request):
        raise NotImplementedError

    def _window_closed(self):
        """The window is gone, whoever closed it."""

    @property
    def is_open(self):
        with self._lock:
            return self._process is not None and self._process.is_alive()

    def notify_changed(self):
        """Tell the open window, if any, to ask again."""
        self._send({"event": "changed"})

    def open(self):
        """Open the window, or bring the open one to the front. Safe from any thread."""
        try:
            with self._lock:
                if self.closing:
                    return
                if self._process is not None and self._process.is_alive():
                    self._allow_foreground(self._process.pid)
                    if self._send({"event": "focus"}, self._connection):
                        return
                options = {"language": i18n.current_language()}
                process, connection = self._take_spare(options) or self._start_process(options)
                self._process, self._connection = process, connection
                self._allow_foreground(process.pid)
            threading.Thread(
                target=self._serve, args=(process, connection), name=f"{self._name}Pipe", daemon=True,
            ).start()
        except Exception:
            logging.exception("Could not open a window (%s)", self._name)

    def _start_process(self, options):
        # Spawn on every platform: a fork would copy the state of the
        # native tray loop into the window process.
        context = multiprocessing.get_context("spawn")
        connection, window_end = context.Pipe()
        process = context.Process(
            target=self._target, args=(window_end, options), name=self._name, daemon=True)
        process.start()
        window_end.close()
        return process, connection

    def prepare(self):
        """Start the process for the next open() now. It loads its code and then only waits, without a window.

        For a window that has to be there at once. The target gets None and reads its options from the pipe.
        """
        try:
            with self._lock:
                if self._spare is None and not self.closing:
                    self._spare = self._start_process(None)
        except Exception:
            logging.exception("Could not prepare a window (%s)", self._name)

    def _take_spare(self, options):
        if self._spare is None:
            return None
        (process, connection), self._spare = self._spare, None
        if process.is_alive() and self._send(options, connection):
            return process, connection
        connection.close()
        return None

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
                    # Database, image and file errors can quote what they were given.
                    logging.error("A window's request failed (%s, %s)", self._name, type(error).__name__)
                    value = None
                self._send({"reply": request.get("seq"), "value": value}, connection)
        except (EOFError, OSError):
            pass
        finally:
            with self._lock:
                was_current = self._process is process
                if was_current:
                    self._process = self._connection = None
            with self._send_lock:
                connection.close()
            if was_current:  # Otherwise the next window is already open.
                self._window_closed()
            process.join(timeout=5)

    def close(self):
        """Close the window, if any, at shutdown."""
        with self._lock:
            process, connection = self._process, self._connection
            spare, self._spare = self._spare, None
        if spare is not None:
            spare[1].close()
            spare[0].terminate()  # It holds nothing yet.
            spare[0].join(timeout=1)
        if process is None:
            return
        self._send({"event": "close"}, connection)
        process.join(timeout=1)
        if process.is_alive():
            process.terminate()
