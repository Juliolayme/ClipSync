"""The window that shows the code for a phone, seen from the app. It asks for everything over a pipe."""
from utils.window_process import WindowProcess


def _run_window(connection, options):
    """Entry point of the window process."""
    from gui.link_window import run
    run(connection, options)


class LinkPanel(WindowProcess):
    def __init__(self, service, target=_run_window):
        super().__init__(target, "ClipCascadeLink")
        self.service = service
        service.set_listener(self.notify_changed)

    @property
    def closing(self):
        return self.service.stopping

    def _answer(self, request):
        operation, service = request["op"], self.service
        if operation == "state":
            return service.snapshot()
        if operation == "new":
            return service.start()
        if operation == "approve":
            return service.approve(request["number"])
        if operation == "refuse":
            return service.refuse()
        raise ValueError("Unknown request")

    def _window_closed(self):
        self.service.end()
