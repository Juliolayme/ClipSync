"""What this device has to remember about its links: the secret that stands only in the link, and what the link is for.

Sealed like the history, in a file of its own. While the credential store of the computer cannot be used, everything
is in memory only and `is_kept` says so.
"""
import json
import logging
import os
import threading

from history.key import open_or_begin_anew, usable_key
from history.store import SealedFile

# A service of its own, for the reason given in history/key.py.
SERVICE = "ClipCascade Links"
KEY_NAME = "links-key-v1"
_KIND = "link"
_WHAT = "The list of links"


class LinkStore(SealedFile):
    NAME = "links"
    TABLES = ("CREATE TABLE IF NOT EXISTS links (id TEXT PRIMARY KEY, body BLOB NOT NULL)",)

    def all(self):
        """{id: entry}, without those that cannot be read."""
        with self._lock:
            rows = self._db.execute("SELECT id, body FROM links").fetchall()
        found = {}
        for link, body in rows:
            try:
                found[link] = json.loads(self._sealer.open(body, link, _KIND, "body"))
            except ValueError:
                logging.warning("Links: one could not be read")
        return found

    def put(self, link, entry):
        body = self._sealer.seal(json.dumps(entry, ensure_ascii=False).encode(), link, _KIND, "body")
        with self._lock, self._transaction():
            self._db.execute("INSERT OR REPLACE INTO links (id, body) VALUES (?, ?)", (link, body))

    def drop(self, link):
        with self._lock, self._transaction():
            self._db.execute("DELETE FROM links WHERE id = ?", (link,))


class LinkBook:
    """Safe from any thread. Without a path nothing reaches the disk."""

    def __init__(self, path=None, key_name=KEY_NAME):
        self._path, self._key_name = path, key_name
        self._lock = threading.RLock()
        self._store = None
        self._entries = {}
        self.is_kept = True  # False after the credential store or the file could not be used.

    def open(self):
        """Read what there is. Asks again after it did not work, and that may ask the person to unlock something."""
        with self._lock:
            if self._store is None and self._path is not None and os.path.exists(self._path):
                self._open()

    def _open(self):
        try:
            key, _ = usable_key(self._path, self._key_name, SERVICE, _WHAT)
            store = open_or_begin_anew(lambda: LinkStore(self._path, key), self._path, _WHAT)
            for link, entry in self._entries.items():  # Those from before it could be opened.
                store.put(link, entry)
            self._entries = store.all()
            self._store, self.is_kept = store, True
        except Exception as error:  # Each credential store has errors of its own.
            logging.warning("The links are kept in memory only (%s)", type(error).__name__)
            self.is_kept = False

    def entries(self):
        with self._lock:
            return dict(self._entries)

    def get(self, link):
        with self._lock:
            return self._entries.get(link)

    def put(self, link, entry):
        """Returns False when it is forgotten once the app quits."""
        with self._lock:
            self._entries[link] = entry
            if self._path is None:
                return True
            if self._store is None:
                self._open()  # This one along with the others.
            else:
                self._write(lambda store: store.put(link, entry))
            return self.is_kept

    def drop(self, link):
        with self._lock:
            if self._entries.pop(link, None) is not None and self._store is not None:
                self._write(lambda store: store.drop(link))

    def _write(self, change):
        try:
            change(self._store)
        except Exception as error:
            logging.warning("The links could not be saved (%s)", type(error).__name__)
            self.is_kept = False
            self.close()  # The next one opens it anew and saves all of them.

    def close(self):
        with self._lock:
            if self._store is not None:
                self._store.close()
                self._store = None
