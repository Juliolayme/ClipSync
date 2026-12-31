"""The history window, seen from the app. The window itself never opens the files and never sees a key."""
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
    def __init__(self, service, copy, target=_run_window, snippets=None, send=None, pause=None, reader=None):
        """copy(kind, content, here=False) puts something on the clipboard, send(kind, content) only sends it.

        `reader` reads the text on images; by default there is one where this build can do that.
        """
        super().__init__(target, "ClipCascadeHistory")
        self.service = service
        self.snippets = snippets  # type= snippets.service.SnippetService
        self.pause = pause  # type= utils.pause.Pause
        self._copy, self._send_on = copy, send
        self.reader = reader or (reading.PictureReader() if reading.is_available() else None)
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

    def open(self, **view):
        """Open it, or bring it to the front. `view` is tab="snippets" or link={old, new, gone}."""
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

    def _window_closed(self):
        self._stop_reading()
        self.service.keep_ready(False)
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
            }
        if operation == "thumbnail":
            return service.thumbnail(item_id)
        if operation == "copy":
            found = service.get(item_id)
            if found is None:
                return False
            self._copy(*found, **({"here": True} if service.is_here(item_id) else {}))
            return True
        if operation == "copy_text":  # A finished snippet, a cleaned address, or the text on the image `id`.
            self._copy("text", request["text"], **({"here": True} if item_id and service.is_here(item_id) else {}))
            return True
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
            return service.delete(item_id)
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

    def _read_image(self, item_id, number):
        """{state, text}. While the state is "reading", the rest comes later as an event with this number."""
        kind, content = self.service.get(item_id) or (None, None)
        if kind != "image" or self.reader is None:
            return {"state": "gone", "text": ""}
        text = self.service.found_text(item_id)
        if text is not None:
            return {"state": reading.DONE, "text": text}

        def work():
            state, text = self.reader.read(content)
            if state == reading.DONE and not self.service.keep_found_text(item_id, text):
                state, text = "gone", ""  # Deleted meanwhile, so nothing of it stays.
            self._send({"event": "read", "number": number, "state": state, "text": text})

        threading.Thread(target=work, name="ReadImage", daemon=True).start()
        return {"state": "reading", "text": ""}

    def _answer_about_snippets(self, operation, snippet_id, request):
        snippets = self.snippets
        if operation == "snippets":
            return {**snippets.snapshot(request.get("query", ""), again=request.get("again", False)),
                    "pause": self.pause and self.pause.snapshot(), "view": self._take_view()}
        if operation == "snippet":
            return snippets.get(snippet_id)
        if operation == "snippet_save":
            return snippets.save(request["title"], request["text"], snippet_id)
        if operation == "snippet_delete":
            return snippets.delete(snippet_id)
        if operation == "snippet_move":
            return snippets.move(snippet_id, request["step"])
        if operation == "snippets_start_again":
            return snippets.start_again()
        raise ValueError("Unknown request")
