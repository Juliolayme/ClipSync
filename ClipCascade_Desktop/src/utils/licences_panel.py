"""The window with the licences, seen from the app."""
from utils import licences
from utils.window_process import WindowProcess


def _run_window(connection, options):
    """Entry point of the window process."""
    from gui.licences_window import run
    run(connection, options)


class LicencesPanel(WindowProcess):
    def __init__(self, target=_run_window):
        super().__init__(target, "ClipCascadeLicences")
        self._closing = False

    @property
    def closing(self):
        return self._closing

    def close(self):
        self._closing = True
        super().close()

    def _answer(self, request):
        if request["op"] == "licences":
            return licences.read()
        raise ValueError("Unknown request")
