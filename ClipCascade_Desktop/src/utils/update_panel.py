"""The window about a newer version, seen from the app. It asks for everything over a pipe."""
import logging
import webbrowser

from core.constants import RELEASE_URL
from utils.log_safe import kind_of
from utils.window_process import WindowProcess


def _run_window(connection, options):
    """Entry point of the window process."""
    from gui.update_window import run
    run(connection, options)


class UpdatePanel(WindowProcess):
    def __init__(self, checker, target=_run_window):
        super().__init__(target, "ClipCascadeUpdate")
        self.checker = checker
        self._closing = False
        checker.on_change = self.notify_changed

    @property
    def closing(self):
        return self._closing

    def check(self):
        """Ask now and show what comes out."""
        self.checker.check_now()
        self.open()

    def _answer(self, request):
        operation, checker = request["op"], self.checker
        if operation == "state":
            return checker.snapshot()
        if operation == "check":
            return checker.check_now()
        if operation == "enable":
            return checker.set_enabled(request["enabled"])
        if operation == "later":
            return checker.later(checker.status[1])
        if operation == "skip":
            return checker.skip(checker.status[1])
        if operation == "download":
            return open_download_page()
        raise ValueError("Unknown request")

    def close(self):
        self._closing = True
        super().close()


def open_download_page():
    """Always the same page, whatever version.json says. False if no browser opened."""
    try:
        return bool(webbrowser.open(RELEASE_URL))
    except Exception as error:
        logging.error("Failed to open the browser: %s", kind_of(error))
        return False
