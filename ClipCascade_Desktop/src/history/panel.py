"""The history window, seen from the app. The window itself never opens the history file and never sees the key."""
from utils.window_process import WindowProcess


def _run_window(connection, options):
    """Entry point of the window process."""
    from gui.history_window import run
    run(connection, options)


class HistoryPanel(WindowProcess):
    def __init__(self, service, copy, target=_run_window):
        super().__init__(target, "ClipCascadeHistory")
        self.service = service
        self._copy = copy  # copy(kind, content) puts an item on the OS clipboard.
        service.add_listener(self.notify_changed)

    @property
    def closing(self):
        return self.service.closing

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
