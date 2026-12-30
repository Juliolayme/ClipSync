"""The window for the programs whose copies stay here, seen from the app."""
from utils import programs
from utils.window_process import WindowProcess


def _run_window(connection, options):
    """Entry point of the window process."""
    from gui.programs_window import run
    run(connection, options)


class ProgramsPanel(WindowProcess):
    def __init__(self, rules, target=_run_window, running=programs.running):
        super().__init__(target, "ClipCascadePrograms")
        self.rules = rules
        self._running = running
        self._closing = False

    @property
    def closing(self):
        return self._closing

    def close(self):
        self._closing = True
        super().close()

    def _answer(self, request):
        operation = request["op"]
        if operation == "rules":
            return self.rules.list()
        if operation == "running":
            return self._running()
        if operation == "set":
            return self.rules.set(request["name"], bool(request["keep"]))
        if operation == "remove":
            return self.rules.remove(request["name"])
        raise ValueError("Unknown request")
