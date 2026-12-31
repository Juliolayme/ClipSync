"""The window for sending files, seen from the app. It asks for everything over a pipe."""
import os
import threading

from utils.window_process import WindowProcess


def _run_window(connection, options):
    """Entry point of the window process."""
    from gui.files_window import run
    run(connection, options)


class FilesPanel(WindowProcess):
    def __init__(self, service, open_folder, target=_run_window, copy=None):
        """copy(text) puts a link on the clipboard."""
        super().__init__(target, "ClipCascadeFiles")
        self.service = service
        self._open_folder, self._copy = open_folder, copy
        self._view = None  # What the window should show first, once.
        self._window_knows = False
        service.add_listener(self._changed)

    @property
    def closing(self):
        return self.service.stopping

    def open(self, view=None):
        """Open it, or bring it to the front. `view` is "links" for the page with all links."""
        self._view = view
        super().open()

    def _with_view(self, state):
        view, self._view = self._view, None
        if view is not None:
            state["view"] = view
        return state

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
            return self._with_view(service.snapshot())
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
        if operation == "accept":
            return service.held.accept(request["id"])
        if operation == "decline":
            return service.held.decline(request["id"])
        return self._answer_about_links(operation, request)

    def _answer_about_links(self, operation, request):
        links = self.service.held.links
        if operation == "links":
            links.open_book()
            return self.service.look()
        if operation == "links_seen":
            return links.seen(request["ids"])
        if operation == "link":
            return links.send(request["paths"], request["seconds"], request["downloads"])
        if operation == "link_inbox":
            return links.create_inbox(request["seconds"], request["bytes"])
        if operation == "link_shown":
            return links.shown(request["id"])
        if operation == "link_copy":
            return self._copy_link(links.shown(request["id"]))
        if operation == "link_delete":
            return links.delete(request["id"])
        if operation == "links_delete":
            return links.delete_all()
        raise ValueError("Unknown request")

    def _copy_link(self, link):
        if link is None:
            return False
        self._copy(link["text"])
        return True

    def _open(self, transfer_id):
        # The window names a transfer, never a folder.
        folder = next((transfer["folder"] for transfer in self.service.snapshot()["transfers"]
                       if transfer["id"] == transfer_id), None)
        if folder is None or not os.path.isdir(folder):
            return False
        # On Linux this can last until the file manager is closed again.
        threading.Thread(target=self._open_folder, args=(folder,), daemon=True).start()
        return True
