"""The history window, seen from the app. The window itself never opens the files and never sees a key."""
import logging
import threading
import time

from ocr import service as reading
from utils.link_cleaner import clean
from utils.window_process import WindowProcess


def _run_window(connection, options):
    """Entry point of the window process. Without options it was started ahead, and waits until it is needed."""
    from gui.history_window import run
    if options is None:
        try:
            options = connection.recv()
        except (EOFError, OSError):  # The app has quit.
            return
    run(connection, options)


class HistoryPanel(WindowProcess):
    def __init__(self, service, copy, target=_run_window, snippets=None, send=None, pause=None, reader=None,
                 paster=None):
        """copy(kind, content, here=False) puts something on the clipboard, send(kind, content) only sends it.

        `reader` reads the text on images; by default there is one where this build can do that.
        `paster` pastes into the window that was in front before, and is there where that can be done.
        """
        super().__init__(target, "ClipCascadeHistory")
        self.service = service
        self.snippets = snippets  # type= snippets.service.SnippetService
        self.pause = pause  # type= utils.pause.Pause
        self._copy, self._send_on = copy, send
        self.reader = reader or (reading.PictureReader() if reading.is_available() else None)
        self.paster = paster  # type= utils.paste.Paster
        self._serving = threading.local()  # .connection is the window that this thread answers.
        self._reads_for = None  # The window that wants what is being read.
        self._stays_prepared = False
        self._view = {}  # What the window should show first, once.
        service.add_listener(self.notify_changed)
        if snippets is not None:
            snippets.add_listener(self.notify_changed)
        if pause is not None:
            pause.add_listener(self.notify_changed)

    @property
    def closing(self):
        return self.service.closing

    def open(self, by_shortcut=False, **view):
        """Open it, or bring it to the front. `view` is tab="snippets" or link={old, new, gone}."""
        if self.paster is not None:
            if not by_shortcut or not self.is_open:
                self.paster.forget()  # Nor is the window from the last time one to paste into.
            if by_shortcut:
                self.paster.remember()
        self._view = view
        if not self.is_open:
            # The window takes a moment to start; have its list ready by then.
            threading.Thread(target=self._get_ready, name="HistoryReady", daemon=True).start()
        super().open()

    def _get_ready(self):
        self.service.keep_ready(True)
        self.service.list()
        time.sleep(0.3)  # The window asks for its first list now, and should not wait for the rest.
        self.service.list(".")  # Opens the texts the search looks at too.
        if not self.is_open:
            self.service.keep_ready(False)

    def _stop_reading(self):
        if self.reader is not None:
            self.reader.stop()

    def close(self):
        self._stop_reading()
        super().close()

    def _serve(self, process, connection):
        self._serving.connection = connection
        try:
            super()._serve(process, connection)
        finally:
            if self._reads_for is connection:  # Also when the next window is open already.
                self._reads_for = None
                self._stop_reading()

    def _window_closed(self):
        self.service.keep_ready(False)
        try:
            self.service.finish_deleting()
        except Exception as error:  # The history tries again, at the latest when it is opened next.
            logging.error("Could not delete an item for good (%s)", type(error).__name__)
        if self._stays_prepared:
            self.prepare()

    def stay_prepared(self):
        """Keep the next window's process waiting: starting Python takes as long as everything else together."""
        self._stays_prepared = True
        self.prepare()

    def _take_view(self):
        view, self._view = self._view, {}
        return view

    def _answer(self, request):
        operation, item_id = request["op"], request.get("id")
        service = self.service
        if operation == "list":
            return {
                "items": service.list(request.get("query", "")),
                "enabled": service.enabled, "persistent": service.persistent,
                "saved": service.has_saved_files, "pause": self.pause and self.pause.snapshot(),
                "view": self._take_view(), "reads_images": self.reader is not None,
                "deleted": service.last_deleted(),
                "pastes": self._pastes,
            }
        if operation == "thumbnail":
            return service.thumbnail(item_id)
        if operation == "copy":
            found = service.get(item_id)
            if found is None:
                return False
            copied = self._copy(*found, **({"here": True} if service.is_here(item_id) else {}))
            return self._after_copy(request, found[0], copied)
        if operation == "copy_text":  # A finished snippet, a cleaned address, or the text on the image `id`.
            # The image may be gone by now; the window knows whether it was only for this device.
            here = request.get("here") or item_id and service.is_here(item_id)
            copied = self._copy("text", request["text"], **({"here": True} if here else {}))
            return self._after_copy(request, "text", copied)
        if operation == "paste_forget":
            return self.paster.forget()
        if operation == "paste_ended":
            return self.paster.ended(request["result"])
        if operation == "read":
            return self._read_image(item_id, request["seq"])
        if operation == "read_stop":
            self._stop_reading()
            return True
        if operation == "send":
            found = service.get(item_id)
            if found is None or self._send_on is None or not self._send_on(*found):
                return False
            service.was_sent(item_id)
            return True
        if operation in ("text", "link"):
            kind, content = service.get(item_id) or (None, None)
            if kind != "text":
                return None
            return content if operation == "text" else clean(content) or {"old": content.strip(), "new": None}
        if operation == "pin":
            return service.set_pinned(item_id, bool(request["pinned"]))
        if operation == "delete":
            return service.delete_later(item_id)
        if operation == "undo":
            return service.undo()
        if operation == "not_sensitive":
            return service.not_sensitive(item_id)
        if operation == "clear":
            return service.clear()
        if operation == "enable":
            return service.set_enabled(request["enabled"])
        if operation == "pause":
            return self.pause.begin(request["minutes"])
        if operation == "resume":
            self.pause.end()
            return True
        return self._answer_about_snippets(operation, item_id, request)

    @property
    def _pastes(self):
        return self.paster is not None and self.paster.ready

    def _after_copy(self, request, kind, copied):
        """True, or how the window goes on to paste it."""
        return self.paster.order(kind, copied) if request.get("paste") and self._pastes else True

    def _read_image(self, item_id, number):
        """{state, text}. While the state is "reading", the rest comes later as an event with this number."""
        kind, content = self.service.get(item_id) or (None, None)
        if kind != "image" or self.reader is None:
            return {"state": "gone", "text": ""}
        text = self.service.found_text(item_id)
        if text:
            return {"state": reading.DONE, "text": text}
        asked_by = self._reads_for = getattr(self._serving, "connection", self._connection)
        job = self.reader.begin()

        def work():
            state, text = reading.FAILED, ""
            try:
                state, text = self.reader.read(content, job)
                # "Nothing found" is not kept, so that a later version can find more.
                if text and not self.service.keep_found_text(item_id, text):
                    state, text = "gone", ""  # Deleted meanwhile, so nothing of it stays.
            except Exception as error:  # The text can still be shown if only keeping it failed.
                logging.error("Could not read an image or keep its text (%s)", type(error).__name__)
            self._send({"event": "read", "number": number, "state": state, "text": text}, asked_by)

        threading.Thread(target=work, name="ReadImage", daemon=True).start()
        return {"state": "reading", "text": ""}

    def _answer_about_snippets(self, operation, snippet_id, request):
        snippets = self.snippets
        if operation == "snippets":
            return {**snippets.snapshot(request.get("query", ""), again=request.get("again", False)),
                    "pause": self.pause and self.pause.snapshot(), "view": self._take_view(), "pastes": self._pastes}
        if operation == "snippet":
            return snippets.get(snippet_id)
        if operation == "snippet_save":
            return snippets.save(request["title"], request["text"], snippet_id)
        if operation == "snippet_delete":
            return snippets.delete(snippet_id)
        if operation == "snippet_move":
            return snippets.move(snippet_id, request["step"])
        if operation == "snippets_clear":
            return snippets.clear()
        if operation == "snippets_start_again":
            return snippets.start_again()
        raise ValueError("Unknown request")
