"""The window with the file for reporting a fault, seen from the app."""
from utils.window_process import WindowProcess


def _run_window(connection, options):
    """Entry point of the window process."""
    from gui.report_window import run
    run(connection, options)


class ReportPanel(WindowProcess):
    def __init__(self, report, target=_run_window):
        super().__init__(target, "ClipCascadeReport")
        self.report = report  # type= utils.fault_report.FaultReport
        self._closing = False

    @property
    def closing(self):
        return self._closing

    def close(self):
        self._closing = True
        super().close()

    def _answer(self, request):
        if request["op"] == "report":
            return self.report.text()
        raise ValueError("Unknown request")
