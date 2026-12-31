"""The window for sending files, seen from the app. It asks for everything over a pipe."""
import os
import threading

from utils.window_process import WindowProcess


def _run_window(connection, options):
    """Entry point of the window process."""
    from gui.files_window import run
    run(connection, options)


class FilesPanel(WindowProcess):
    def __init__(self, service, open_folder, target=_run_window):
        super().__init__(target, "ClipCascadeFiles")
        self.service = service
        self._open_folder = open_folder
        self._window_knows = False
        service.add_listener(self._changed)

    @property
    def closing(self):
        return self.service.stopping

    def _changed(self):
        # Once until the window asks again. A window that has stopped
        # responding must not fill the pipe and hold up a transfer.
        if self._window_knows:
            self._window_knows = False
            self.notify_changed()

    def _answer(self, request):
        operation, service = request["op"], self.service
        if operation == "state":
            self._window_knows = True
            return service.snapshot()
        if operation == "look":
            return service.look()
        if operation == "send":
            return service.send(request["device"], request["paths"]) or ""
        if operation == "cancel":
            return service.cancel(request["id"])
        if operation == "clear":
            return service.clear_ended()
        if operation == "open":
            return self._open(request["id"])
        if operation == "rename":
            return service.rename(request["name"])
        if operation == "receive":
            return service.set_receiving(request["enabled"])
        raise ValueError("Unknown request")

    def _open(self, transfer_id):
        # The window names a transfer, never a folder.
        folder = next((transfer["folder"] for transfer in self.service.snapshot()["transfers"]
                       if transfer["id"] == transfer_id), None)
        if folder is None or not os.path.isdir(folder):
            return False
        # On Linux this can last until the file manager is closed again.
        threading.Thread(target=self._open_folder, args=(folder,), daemon=True).start()
        return True
