"""Record copies into the history without ever holding up the clipboard."""
import logging
import os
import queue
import threading

from history.key import delete_files, open_history, saved_files
from history.store import LOCAL, REMOTE, MAX_TEXT_BYTES

_QUEUE_SIZE = 32  # Copies waiting to be saved. More than this means a burst nobody will look up.


class HistoryService:
    """Owns the store. One worker opens it and writes; readers go through the lock in the store."""

    def __init__(self, config, path, open_store=open_history, old_path=None):
        """`old_path` is where earlier versions kept the file."""
        self.config = config
        self.path = path
        self.old_path = old_path if old_path != path else None
        self._open_store = open_store
        self._jobs = queue.Queue(maxsize=_QUEUE_SIZE)
        self._store = None
        self._store_lock = threading.Lock()
        self._persistent = True
        self._closing = False
        self._listeners = []
        self.on_switched = None  # Called after history was turned on or off.
        self._thread = None

    @property
    def enabled(self):
        return bool(self.config.data.get("history_enabled", True)) and not self._closing

    @property
    def closing(self):
        return self._closing

    @property
    def persistent(self):
        """False while the history lives in memory only."""
        return self._persistent

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="ClipboardHistory", daemon=True)
            self._thread.start()

    def add_listener(self, callback):
        """Call back, on some worker thread, after the list changed."""
        self._listeners.append(callback)

    def _changed(self):
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:
                logging.exception("Clipboard history listener failed")

    # Recording --------------------------------------------------------------

    def record(self, kind, content, source=LOCAL, marks=(), on_lost=None):
        """Queue a copied text or image and return at once: False if it is not going to be kept.

        `on_lost` is called when that only turns out later.
        """
        if kind not in ("text", "image") or not content or not self.enabled:
            return False
        if kind == "text" and len(content) > MAX_TEXT_BYTES:
            return False
        try:
            if hasattr(content, "load"):
                # Image files are decoded on first use. Do that before two
                # workers (history and sync) share the image.
                content.load()
            self._jobs.put_nowait((kind, content, source, marks, on_lost))
            return True
        except queue.Full:
            logging.warning("Clipboard history is busy; one copy was not kept")
        except Exception as error:
            logging.error("Could not keep a copied image in the history (%s)", type(error).__name__)
        return False

    def _run(self):
        try:
            if self.enabled:
                self.store()  # An OS unlock prompt belongs here, not on the first click.
        except Exception:
            logging.exception("Clipboard history could not be opened")
        while True:
            job = self._jobs.get()
            kept, on_lost = False, None
            try:
                if job is None:
                    return
                kind, content, source, marks, on_lost = job
                if not self.config.data.get("history_enabled", True):
                    continue
                if isinstance(content, list):  # Windows can hand over an image as a file list.
                    with open(content[0], "rb") as image_file:
                        content = image_file.read()
                store = self.store()
                if store is None:
                    continue
                add = store.add_text if kind == "text" else store.add_image
                if add(content, source, marks) is not None:
                    kept = True
                    self._changed()
            except Exception as error:
                # The message of an image or codec error can quote its input.
                logging.error("Could not keep a copy in the history (%s)", type(error).__name__)
            finally:
                if on_lost is not None and not kept:
                    on_lost()
                job = content = None  # Do not retain the last copy while waiting.
                self._jobs.task_done()

    # Reading and changing ---------------------------------------------------

    def store(self):
        """Open the store on first use. None after closing, or when off with nothing saved."""
        with self._store_lock:
            if self._store is None and not self._closing:
                if self.config.data.get("history_enabled", True) or self.has_saved_files:
                    options = {"old_path": self.old_path} if self.old_path else {}
                    self._store, self._persistent = self._open_store(self.path, **options)
            return self._store

    def _saved_files(self):
        """What is on disk besides the open store."""
        return saved_files(self.path, self.old_path, in_use=self._store is not None and self._persistent)

    @property
    def has_saved_files(self):
        """Whether there are saved items the list cannot show, for example while the key is locked."""
        return bool(self._saved_files())

    def list(self, query=""):
        store = self.store()
        return [] if store is None else store.list(query)

    def thumbnail(self, item_id):
        store = self.store()
        return None if store is None else store.thumbnail(item_id)

    def get(self, item_id):
        store = self.store()
        return None if store is None else store.get(item_id)

    def found_text(self, item_id):
        """What was read from this image before, or None if it was never read."""
        store = self.store()
        return None if store is None else store.found_text(item_id)

    def keep_found_text(self, item_id, text):
        """Returns False if the image is no longer there."""
        store = self.store()
        if store is None or not store.keep_found_text(item_id, text):
            return False
        self._changed()
        return True

    def is_here(self, item_id):
        """Whether it was kept on this device only."""
        store = self.store()
        return store is not None and store.is_here(item_id)

    def was_sent(self, item_id):
        store = self.store()
        if store is not None:
            store.was_sent(item_id)
            self._changed()

    def keep_ready(self, ready):
        """Hold the texts of the list in memory while its window is open; see the store."""
        store = self.store() if ready else self._store
        if store is not None:
            store.keep_ready(ready)

    def set_pinned(self, item_id, pinned):
        store = self.store()
        if store is not None:
            store.set_pinned(item_id, pinned)
            self._changed()
            if pinned and self.config.data.get("sync_pins", True):
                return store.stays_here(item_id)
        return None

    def pins_changed(self):
        """Another device has pinned or unpinned something (pins/service.py)."""
        self._changed()

    def delete(self, item_id):
        store = self.store()
        if store is not None:
            store.delete(item_id)
            self._changed()

    def clear(self):
        """Delete every item, also in files that cannot be opened now. Returns False if one is left."""
        self._drop_pending()
        store = self.store()
        if store is not None:
            store.clear()
        deleted = delete_files(self._saved_files())
        self._changed()
        return deleted

    def set_enabled(self, enabled):
        """Save the switch. Returns False if it could not be saved."""
        if not self.config.save_preferences({"history_enabled": bool(enabled)}):
            return False
        if not enabled:
            self._drop_pending()
        if self.on_switched is not None:
            self.on_switched()
        self._changed()
        return True

    def _drop_pending(self):
        while True:
            try:
                job = self._jobs.get_nowait()
            except queue.Empty:
                return
            self._jobs.task_done()
            if job is None:
                self._jobs.put_nowait(None)
                return

    def flush(self):
        """Wait until everything queued so far is saved (used by tests)."""
        self._jobs.join()

    # Shutdown ---------------------------------------------------------------

    def begin_shutdown(self):
        """From here on nothing is recorded, so the clipboard monitor may really stop."""
        self._closing = True

    def close(self, timeout=2):
        """Save what is already queued, then close the file. Never waits longer than the timeout."""
        self.begin_shutdown()
        if self._thread is not None:
            try:
                self._jobs.put(None, timeout=timeout)
            except queue.Full:
                pass
            self._thread.join(timeout)
        # The worker may be stuck in an OS unlock prompt while it holds this lock.
        if self._store_lock.acquire(timeout=timeout):
            try:
                if self._store is not None:
                    self._store.close()
                    self._store = None
            finally:
                self._store_lock.release()


__all__ = ["HistoryService", "LOCAL", "REMOTE"]
