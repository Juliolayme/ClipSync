"""Open the snippets when they are first looked at, and say plainly when they cannot be read or saved.

Unlike the history, snippets were written on purpose. Nothing here is therefore kept in memory only
as if it were saved, and no file is set aside or replaced without the user asking for it.
"""
import logging
import os
import sqlite3
import threading

from history.key import _create_key, _decode_key, _move_aside, _read_key, delete_files, saved_files
from history.store import UnsupportedVersion, WrongKey
from snippets.store import Refused, SnippetStore

# A service of its own, for the reason given in history/key.py.
SERVICE = "ClipCascade Snippets"
KEY_NAME = "snippets-key-v1"

# What the window has to say. In all but READY nothing can be read or saved.
READY = "ready"
NO_STORE = "no_store"  # No place for the key, or it is locked. The file may be fine.
KEY_LOST = "key_lost"  # There is a file, but not the key it was written with.
DAMAGED = "damaged"
NEWER = "newer"  # Written by a newer version of the app.
BUSY = "busy"  # The disk is full, or another program holds the file.
_CAN_START_AGAIN = (KEY_LOST, DAMAGED)


class SnippetService:
    def __init__(self, path, key_name=KEY_NAME):
        self.path = path
        self._key_name = key_name
        self._lock = threading.RLock()
        self._store = None
        self._state = None  # Not looked at yet.
        self._closed = False
        self._listeners = []

    def add_listener(self, callback):
        self._listeners.append(callback)

    def _changed(self):
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:
                logging.exception("Snippets listener failed")

    # Opening ----------------------------------------------------------------

    @property
    def _file_exists(self):
        return os.path.exists(self.path) and os.path.getsize(self.path) > 0

    def _open(self, create=False):
        """Return the store, or None while there is nothing to open. Sets the state."""
        with self._lock:
            if self._store is not None or self._closed:
                return self._store
            try:
                self._store = self._open_file(create)
                self._state = READY
            except WrongKey:
                self._state = KEY_LOST
            except UnsupportedVersion:
                self._state = NEWER
            except sqlite3.OperationalError as error:
                self._state = BUSY
                logging.warning("The snippets cannot be used now (%s)", type(error).__name__)
            except sqlite3.DatabaseError:
                self._state = DAMAGED
            except OSError as error:
                self._state = BUSY
                logging.warning("The snippets cannot be used now (%s)", type(error).__name__)
            except Exception as error:  # Each credential store has errors of its own.
                self._state = NO_STORE
                logging.warning("No usable credential store for the snippets (%s)", type(error).__name__)
            return self._store

    def _open_file(self, create):
        exists = self._file_exists
        value = _read_key(self._key_name, SERVICE)
        key = None if value is None else _decode_key(value)
        if exists and key is None:
            raise WrongKey()
        if not exists and not create:
            return None  # No key and no file for somebody who only looks.
        return SnippetStore(self.path, key or self._first_key())

    def _first_key(self):
        """Create the key, once, even if two copies of the app do so at the same moment."""
        SnippetStore._create_private_file(self.path)
        gate = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        try:
            gate.execute("BEGIN EXCLUSIVE")
            value = _read_key(self._key_name, SERVICE)
            key = None if value is None else _decode_key(value)
            if key is None:
                key = _create_key(self._key_name, SERVICE)
            gate.execute("COMMIT")
            return key
        finally:
            gate.close()

    # What the window asks for ---------------------------------------------------

    def snapshot(self, query="", again=False):
        """{state, items, total, saved}. `again` tries once more after something went wrong.

        `saved` says whether clear() has something to delete, also what cannot be opened now.
        """
        with self._lock:
            if self._state in (None, READY) or again:
                self._open()
            items, total = [], 0
            if self._store is not None:
                try:
                    items, total = self._store.list(query), self._store.count()
                except sqlite3.Error as error:
                    self._failed(error)
            return {"state": self._state, "items": items, "total": total,
                    "saved": bool(total or self._other_files())}

    def _other_files(self):
        """What is on disk besides the open file."""
        return saved_files(self.path, in_use=self._store is not None)

    def _failed(self, error):
        logging.warning("The snippets could not be read or saved (%s)", type(error).__name__)
        damaged = isinstance(error, sqlite3.DatabaseError) and not isinstance(error, sqlite3.OperationalError)
        self._store.close()
        self._store, self._state = None, DAMAGED if damaged else BUSY

    def get(self, snippet_id):
        with self._lock:
            store = self._open()
            return None if store is None else store.get(snippet_id)

    def save(self, title, text, snippet_id=None):
        """Add one, or change the one with this id. Returns "" or what the window should say."""
        def change(store):
            if snippet_id is None or not store.change(snippet_id, title, text):
                store.add(title, text)  # Also when it was deleted meanwhile: what was typed must not be lost.

        return self._change(change, create=True)

    def delete(self, snippet_id):
        return self._change(lambda store: store.delete(snippet_id))

    def move(self, snippet_id, step):
        return self._change(lambda store: store.move(snippet_id, step))

    def clear(self):
        """Delete all of them, also in files that cannot be opened now. Returns False if one is left."""
        with self._lock:
            store = self._open()
            try:
                if store is not None:
                    store.clear()
            except sqlite3.Error as error:
                self._failed(error)
                deleted = False
            else:
                deleted = delete_files(self._other_files())
                if self._store is None and not self._closed:
                    self._state = None  # Look anew: with the files gone, there is nothing left to go wrong.
        self._changed()
        return deleted

    def _change(self, action, create=False):
        with self._lock:
            store = self._open(create)
            if store is None:
                return self._state if self._state != READY else "gone"
            try:
                action(store)
            except Refused as error:
                return str(error)
            except sqlite3.Error as error:
                self._failed(error)
                return self._state
        self._changed()
        return ""

    def start_again(self):
        """Put a file that cannot be read aside, never away, and begin an empty list."""
        with self._lock:
            if self._state in _CAN_START_AGAIN and self._store is None:
                if self._file_exists:
                    try:
                        _move_aside(self.path, "The snippets")
                    except OSError as error:
                        logging.warning("The old snippets could not be set aside (%s)", type(error).__name__)
                        return False
                self._state = None
        self._changed()
        return True

    def close(self):
        with self._lock:
            self._closed = True
            if self._store is not None:
                self._store.close()
                self._store = None
