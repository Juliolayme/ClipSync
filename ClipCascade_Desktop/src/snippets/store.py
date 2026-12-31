"""The user's own snippets: short texts to use again and again, sealed like the history but in a file of their own.

The file shows, in the clear, how many there are, their order and roughly how long they are.
"""
import json
import logging
import secrets

from history.store import SealedFile, normalize_search
from snippets.fill import has_placeholders, questions

MAX_TITLE_CHARS = 80
MAX_TEXT_CHARS = 10_000
MAX_SNIPPETS = 500
PREVIEW_CHARS = 300

_KIND = "snippet"


class Refused(Exception):
    """What was given cannot be kept. The message is a word for the window: empty, long or full."""


def _checked(title, text):
    title = " ".join(title.split())
    if not text.strip():
        raise Refused("empty")
    if len(title) > MAX_TITLE_CHARS or len(text) > MAX_TEXT_CHARS:
        raise Refused("long")
    return title, text


class SnippetStore(SealedFile):
    NAME = "snippets"
    TABLES = (
        "CREATE TABLE IF NOT EXISTS snippets ("
        " id INTEGER PRIMARY KEY, place INTEGER NOT NULL, body BLOB NOT NULL, search BLOB NOT NULL)",
    )

    def _sealed(self, row_id, title, text):
        body = json.dumps({"title": title, "text": text}, ensure_ascii=False).encode("utf-8", errors="replace")
        search = normalize_search(f"{title}\n{text}").encode("utf-8", errors="replace")
        return self._sealer.seal(body, row_id, _KIND, "body"), self._sealer.seal(search, row_id, _KIND, "search")

    def _read(self, row_id, body):
        try:
            return json.loads(self._sealer.open(body, row_id, _KIND, "body"))
        except ValueError:
            logging.warning("Snippets: one could not be read")
            return None

    def count(self):
        with self._lock:
            return self._db.execute("SELECT count(*) FROM snippets").fetchone()[0]

    def list(self, query=""):
        """In the user's own order. Every word of the query must match."""
        words = normalize_search(query).split()
        with self._lock:
            rows = self._db.execute("SELECT id, body, search FROM snippets ORDER BY place, id").fetchall()
        result = []
        for row_id, body, search in rows:
            if words:
                try:
                    haystack = self._sealer.open(search, row_id, _KIND, "search").decode("utf-8")
                except ValueError:
                    logging.warning("Snippets: one could not be searched")
                    continue
                if not all(word in haystack for word in words):
                    continue
            found = self._read(row_id, body)
            if found is not None:
                result.append({
                    "id": row_id, "title": found["title"],
                    "text": " ".join(found["text"][:PREVIEW_CHARS * 4].split())[:PREVIEW_CHARS],
                    "fills": has_placeholders(found["text"]), "asks": questions(found["text"])[:8]})
        return result

    def get(self, row_id):
        """{title, text}, or None."""
        with self._lock:
            row = self._db.execute("SELECT body FROM snippets WHERE id = ?", (row_id,)).fetchone()
        return None if row is None else self._read(row_id, row[0])

    def add(self, title, text):
        """Put a new one at the top. Returns its id."""
        title, text = _checked(title, text)
        row_id = secrets.randbits(62) + 1
        with self._lock, self._transaction():
            if self._db.execute("SELECT count(*) FROM snippets").fetchone()[0] >= MAX_SNIPPETS:
                raise Refused("full")
            first = self._db.execute("SELECT min(place) FROM snippets").fetchone()[0]
            self._db.execute(
                "INSERT INTO snippets (id, place, body, search) VALUES (?, ?, ?, ?)",
                (row_id, 0 if first is None else first - 1, *self._sealed(row_id, title, text)))
        return row_id

    def change(self, row_id, title, text):
        """Returns False if it is no longer there."""
        title, text = _checked(title, text)
        with self._lock, self._transaction():
            return self._db.execute(
                "UPDATE snippets SET body = ?, search = ? WHERE id = ?",
                (*self._sealed(row_id, title, text), row_id)).rowcount == 1

    def move(self, row_id, step):
        """Change places with the one above (-1) or below (1). Returns False at the end of the list."""
        with self._lock, self._transaction():
            rows = self._db.execute("SELECT id, place FROM snippets ORDER BY place, id").fetchall()
            index = next((index for index, row in enumerate(rows) if row[0] == row_id), None)
            if index is None or not 0 <= index + step < len(rows):
                return False
            (_, place), (other_id, other_place) = rows[index], rows[index + step]
            self._db.executemany(
                "UPDATE snippets SET place = ? WHERE id = ?", ((other_place, row_id), (place, other_id)))
            return True

    def delete(self, row_id):
        with self._lock, self._transaction():
            return self._db.execute("DELETE FROM snippets WHERE id = ?", (row_id,)).rowcount == 1

    def clear(self):
        """Delete all of them and shrink the file."""
        with self._lock:
            self._db.execute("DELETE FROM snippets")
            self._db.execute("VACUUM")
