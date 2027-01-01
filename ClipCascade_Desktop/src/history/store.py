"""Clipboard history on this computer: encrypted rows in one small SQLite file.

Everything derived from what was copied (content, preview, search text and
thumbnail) is sealed with AES-256-GCM. The file still shows, in the clear, how
many items there are, their kind, times, pin state, whether they came from
another device, and roughly how large they are.
"""
import hashlib
import hmac
import io
import json
import logging
import os
import secrets
import sqlite3
import threading
import time
import unicodedata

from PIL import Image

from pins import rules
from utils.link_cleaner import is_web_address
from utils.upright import upright

MAX_ITEMS = 1000  # Unpinned items.
MAX_AGE_SEC = 30 * 24 * 60 * 60
# After a longer time without use, either the user was away or the clock is
# wrong. It then counts as one day, so a wrong date cannot empty the history.
MAX_GAP_SEC = 7 * 24 * 60 * 60
COUNTED_GAP_SEC = 24 * 60 * 60
# One item may not crowd out the rest. Larger copies still sync as usual, but
# are not kept: 2 MiB is about 700 pages of text, 20 MiB fits a 4K screenshot.
MAX_TEXT_BYTES = 2 * 1024 * 1024
PHOTOS = ("PNG", "JPEG", "MPO")  # As a phone makes them. As PNG they would be up to ten times as large.
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 64_000_000
MAX_TOTAL_IMAGE_BYTES = 200 * 1024 * 1024  # Unpinned images together.
MAX_TOTAL_TEXT_BYTES = 400 * 1024 * 1024  # Unpinned texts together; only reached by many very long ones.

SECRET_AGE_SEC = 10 * 60  # How long an unpinned text that may be sensitive stays after it was last used.
UNDO_SEC = 8  # What was deleted by hand can be brought back for so long.

PREVIEW_CHARS = 300
SEARCH_CHARS = 20_000  # Search covers the start of very long texts.
THUMBNAIL_SIZE = (192, 128)

LOCAL = "local"
REMOTE = "remote"

# What a row's sealed preview can say about it, besides how it looks. Kept there and not in a column, so
# that the file stays readable for an older version of the app.
HERE = "here"  # Copied here and deliberately not sent to the other devices.
PAUSED = "paused"  # Arrived while sync was paused, and has not been used since.
FOUND = "found"  # The text that was read from an image, once the user asked for it.
SECRET = "secret"  # It may be sensitive, and this is the kind (utils/sensitive.py). The list never holds its text.
ORDINARY = "ordinary"  # The user has said that it is not sensitive.
_LONGEST_JUDGED = 16_000  # Bytes; more than the rules look at.


class WrongKey(Exception):
    """The file was written with another key and cannot be read."""


class UnsupportedVersion(Exception):
    """The file was written by a newer version of the app."""


def normalize_search(text):
    """Ignore case and Vietnamese marks; đ has no decomposition of its own."""
    text = text.replace("đ", "d").replace("Đ", "d")
    text = "".join(
        char for char in unicodedata.normalize("NFD", text)
        if not unicodedata.combining(char)
    )
    return " ".join(text.casefold().split())


class _Sealer:
    """AES-256-GCM for rows, plus a keyed digest used only to spot duplicates."""

    NONCE_BYTES = 12
    TAG_BYTES = 16

    def __init__(self, key, name):
        """`name` belongs to one kind of file, so nothing sealed in one opens in the other."""
        from Crypto.Cipher import AES

        if len(key) != 32:
            raise ValueError("The key must be 32 bytes")
        self._aes = AES
        self._name = f"clipcascade-{name}".encode()
        self._content_key = hmac.new(key, self._name + b"-content", hashlib.sha256).digest()
        self._digest_key = hmac.new(key, self._name + b"-digest", hashlib.sha256).digest()

    def _aad(self, row_id, kind, field):
        # A sealed value moved to another row, kind or column must not open.
        return b"|".join((self._name + b"-v1", str(row_id).encode(), kind.encode(), field.encode()))

    def seal(self, plaintext, row_id, kind, field):
        nonce = secrets.token_bytes(self.NONCE_BYTES)
        cipher = self._aes.new(self._content_key, self._aes.MODE_GCM, nonce=nonce)
        cipher.update(self._aad(row_id, kind, field))
        ciphertext, tag = cipher.encrypt_and_digest(plaintext)
        return nonce + tag + ciphertext

    def open(self, sealed, row_id, kind, field):
        nonce = sealed[:self.NONCE_BYTES]
        tag = sealed[self.NONCE_BYTES:self.NONCE_BYTES + self.TAG_BYTES]
        cipher = self._aes.new(self._content_key, self._aes.MODE_GCM, nonce=nonce)
        cipher.update(self._aad(row_id, kind, field))
        return cipher.decrypt_and_verify(sealed[self.NONCE_BYTES + self.TAG_BYTES:], tag)

    def digest(self, kind, content):
        return hmac.new(self._digest_key, kind.encode() + b"\0" + content, hashlib.sha256).digest()


class SealedFile:
    """One small SQLite file whose rows are sealed: one connection guarded by a lock, safe from any thread.

    Without a path the same file lives in memory and nothing reaches the disk.
    """

    NAME = None  # Goes into the keys, so it never changes.
    SCHEMA_VERSION = 1
    TABLES = ()

    def __init__(self, path, key):
        self.path = path
        self._sealer = _Sealer(key, self.NAME)
        self._lock = threading.RLock()
        if path is not None:
            self._create_private_file(path)
        self._db = sqlite3.connect(path or ":memory:", check_same_thread=False, isolation_level=None)
        try:
            self._open_schema()
            self._opened()
        except BaseException:
            self._db.close()
            raise

    def _opened(self):
        """What a kind of file does each time it is opened."""

    @staticmethod
    def _create_private_file(path):
        # SQLite copies this mode to the journal it creates next to the file.
        # As text, Windows would take a last byte of 0x1A for the end-of-file sign of old and cut it off.
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
        os.close(descriptor)
        if os.name == "posix":
            os.chmod(path, 0o600)

    def _open_schema(self):
        # Overwrite deleted rows with zeros, and keep temporary data off the disk.
        self._db.execute("PRAGMA secure_delete = ON")
        self._db.execute("PRAGMA temp_store = MEMORY")
        self._db.execute("PRAGMA journal_mode = DELETE")
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version > self.SCHEMA_VERSION:
            raise UnsupportedVersion(f"This {self.NAME} file has version {version}, newer than this app")
        check_text = f"clipcascade-{self.NAME}".encode()
        if version == 0:
            with self._transaction():
                self._db.execute("CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value BLOB NOT NULL)")
                for table in self.TABLES:
                    self._db.execute(table)
                # Another process may have been first; its key then has to be the same.
                self._db.execute(
                    "INSERT OR IGNORE INTO meta VALUES ('check', ?)",
                    (self._sealer.seal(check_text, 0, "meta", "check"),),
                )
                self._db.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION}")
        row = self._db.execute("SELECT value FROM meta WHERE name = 'check'").fetchone()
        try:
            if row is None or self._sealer.open(row[0], 0, "meta", "check") != check_text:
                raise WrongKey()
        except ValueError as error:
            raise WrongKey() from error

    def _transaction(self):
        store = self

        class Transaction:
            def __enter__(self):
                store._db.execute("BEGIN IMMEDIATE")

            def __exit__(self, kind, value, traceback):
                store._db.execute("ROLLBACK" if kind else "COMMIT")
                if kind:
                    store._rolled_back()

        return Transaction()

    def _rolled_back(self):
        """Forget what was only true inside the transaction that failed."""

    def close(self):
        with self._lock:
            self._db.close()


def prepare_image(content, keep=("PNG",)):
    """Return (the bytes of a file, pixels for the digest, size, thumbnail), or None if it is too large.

    `keep`: the kinds of file that stay as they are. Everything else becomes a PNG.
    """
    if isinstance(content, (bytes, bytearray)):
        source = bytes(content)
        image = Image.open(io.BytesIO(source))
    else:
        source, image = None, content
    if image.width * image.height > MAX_IMAGE_PIXELS:
        return None
    image.load()
    image = upright(image)
    if source is not None and image.format in keep:
        png = source
    else:
        with io.BytesIO() as output:
            exportable = image if image.mode in ("1", "L", "LA", "P", "RGB", "RGBA") else image.convert("RGB")
            exportable.save(output, format="PNG")
            png = output.getvalue()
    if len(png) > MAX_IMAGE_BYTES:
        return None
    # Each OS re-encodes images, so compare pixels rather than file bytes.
    pixels = b"%dx%d|" % image.size + image.convert("RGB").tobytes()
    thumbnail = image.convert("RGBA")
    thumbnail.thumbnail(THUMBNAIL_SIZE)
    with io.BytesIO() as output:
        thumbnail.save(output, format="PNG")
        return png, pixels, image.size, output.getvalue()


class HistoryStore(SealedFile):
    NAME = "history"
    TABLES = (
        "CREATE TABLE IF NOT EXISTS items ("
        " id INTEGER PRIMARY KEY, kind TEXT NOT NULL, source TEXT NOT NULL,"
        " digest BLOB NOT NULL UNIQUE, content BLOB NOT NULL, preview BLOB NOT NULL,"
        " search BLOB NOT NULL, thumbnail BLOB,"
        " used_at REAL NOT NULL, keep_from REAL NOT NULL, pinned INTEGER NOT NULL DEFAULT 0)",
    )

    def __init__(self, path, key, clock=time.time, steady=time.monotonic):
        self._clock, self._steady = clock, steady
        self._judge = None  # See use_judge().
        self.sends_secrets = True  # Whether what may be sensitive may go to other devices as a shared pin.
        self._leaving = {}  # Deleted by hand and still to be had back: {id: (until when, whose pins, used_at)}.
        self._ready = None  # While a window is open: {column: {id: what the sealed value holds}}.
        super().__init__(path, key)

    def _opened(self):
        self._last_used = self._noted_at = None
        self._pin_account = None  # Whose pins are shared with other devices; None while nobody asked for that.
        self._pin_tables = self._pins_saved = None
        self._finish_from_before()
        self._prune()

    def _rolled_back(self):
        self._last_used = self._noted_at = None  # Read them again.
        self._pin_tables = None

    # Adding -----------------------------------------------------------------

    def add_text(self, text, source=LOCAL, marks=()):
        """Keep a text, or move it to the top if it is already here. Returns its id, or None.

        `marks` are HERE and PAUSED.
        """
        if not text or not text.strip():
            return None
        raw = text.encode("utf-8", errors="replace")
        if len(raw) > MAX_TEXT_BYTES:
            logging.info("Clipboard history: text of %d bytes is over the size limit, not kept", len(raw))
            return None
        return self._add("text", source, marks, **self._text_values(text, raw))

    @staticmethod
    def _text_values(text, raw):
        # Collapse only what can be shown: a long text can be one endless line.
        preview = " ".join(text[:PREVIEW_CHARS * 4].split())[:PREVIEW_CHARS]
        return {"digest_input": raw, "content": raw, "preview": {"text": preview, "chars": len(text)},
                "search": normalize_search(text[:SEARCH_CHARS]), "thumbnail": None}

    def add_image(self, image, source=LOCAL, marks=()):
        """Keep an image given as file bytes or as a PIL image. Returns its id, or None."""
        prepared = prepare_image(image)
        if prepared is None:
            logging.info("Clipboard history: image is over the size limit, not kept")
            return None
        return self._add("image", source, marks, **self._image_values(prepared))

    @staticmethod
    def _image_values(prepared):
        png, pixels, (width, height), thumbnail = prepared
        return {"digest_input": pixels, "content": png, "preview": {"width": width, "height": height},
                "search": "", "thumbnail": thumbnail}

    def _add(self, kind, source, marks, digest_input, content, preview, search, thumbnail):
        with self._lock, self._transaction():
            now = self._now()
            row_id, _ = self._insert(now, now, kind, source, marks, digest_input, content, preview, search, thumbnail)
            self._prune_rows(now)
            return row_id

    def _insert(self, now, used_at, kind, source, marks, digest_input, content, preview, search, thumbnail, pinned=False):
        """Returns (id, whether it is new). One that is pinned on another device does not count as used here."""
        digest = self._sealer.digest(kind, digest_input)
        secret = self._judged(kind, content)
        existing = self._db.execute("SELECT id, preview FROM items WHERE digest = ?", (digest,)).fetchone()
        if existing and existing[0] in self._leaving:
            self._delete_row(existing[0], self._leaving[existing[0]][1])  # This one is another copy, not that one back.
            existing = None
        if existing:
            row_id = existing[0]
            if not pinned:
                # Keep the first source: the OS can report our own write of
                # a received item as one more local copy.
                shown = self._mark_again(row_id, kind, existing[1], marks, secret)
                self._db.execute("UPDATE items SET used_at = ?, keep_from = ? WHERE id = ?",
                                 (now, self._keep_from(now, shown), row_id))
            return row_id, False
        row_id = secrets.randbits(62) + 1
        seal = self._sealer.seal
        preview = {**preview, **dict.fromkeys(marks, True), **({SECRET: secret} if secret else {})}
        self._db.execute(
            "INSERT INTO items (id, kind, source, digest, content, preview, search, thumbnail,"
            " used_at, keep_from, pinned) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (row_id, kind, source, digest,
             seal(content, row_id, kind, "content"),
             seal(json.dumps(preview, ensure_ascii=False).encode("utf-8"), row_id, kind, "preview"),
             seal(search.encode("utf-8"), row_id, kind, "search"),
             seal(thumbnail, row_id, kind, "thumbnail") if thumbnail is not None else None,
             used_at, self._keep_from(now, preview), int(pinned)),
        )
        return row_id, True

    def _mark_again(self, row_id, kind, preview, marks, secret):
        """The marks after one more copy of the same content. Call it inside a transaction."""
        try:
            shown = json.loads(self._sealer.open(preview, row_id, kind, "preview"))
        except ValueError:
            return {}  # Damaged, and list() leaves it out.
        wanted = dict.fromkeys(marks, True)
        if not shown.get(HERE):
            wanted.pop(HERE, None)  # Other devices got it from an earlier copy.
        if secret and not shown.get(ORDINARY):
            wanted[SECRET] = secret
        return self._set_marks(row_id, kind, shown, wanted)

    def _set_marks(self, row_id, kind, shown, marks):
        """Exactly these of HERE, PAUSED and SECRET. Returns the preview as it is then."""
        changed = {name: value for name, value in shown.items() if name not in (HERE, PAUSED, SECRET)}
        changed.update(marks)
        if changed != shown:
            self._set_sealed(row_id, kind, "preview", json.dumps(changed, ensure_ascii=False))
        return changed

    def _set_sealed(self, row_id, kind, column, value):
        self._db.execute(f"UPDATE items SET {column} = ? WHERE id = ?", (
            self._sealer.seal(value.encode("utf-8"), row_id, kind, column), row_id))
        if self._ready is not None:
            self._ready[column].pop(row_id, None)

    # What may be sensitive --------------------------------------------------------

    def use_judge(self, judge):
        """`judge(text)` says what kind of sensitive content a text may be, or None; without a judge nothing is.

        Only what is copied from now on is judged. But what is marked already follows: without a judge it becomes an
        item like any other, and with one it goes when its time is over, also if an older version of the app, which
        knows nothing of the mark, has used it meanwhile.
        """
        with self._lock, self._transaction():
            self._judge = judge
            for row_id, pinned, used_at, sealed in self._db.execute(
                    "SELECT id, pinned, used_at, preview FROM items WHERE kind = 'text'").fetchall():
                try:
                    shown = json.loads(self._sealer.open(sealed, row_id, "text", "preview"))
                except ValueError:
                    continue
                if not shown.get(SECRET):
                    continue
                if judge is None:
                    self._set_marks(row_id, "text", shown, {name: True for name in (HERE, PAUSED) if shown.get(name)})
                    self._db.execute("UPDATE items SET keep_from = max(keep_from, used_at) WHERE id = ?", (row_id,))
                elif not pinned:
                    self._db.execute("UPDATE items SET keep_from = min(keep_from, ?) WHERE id = ?",
                                     (self._keep_from(used_at, shown), row_id))
            self._prune_rows(self._now())

    def _judged(self, kind, content):
        if self._judge is None or kind != "text" or len(content) > _LONGEST_JUDGED:
            return None
        return self._judge(content.decode("utf-8", errors="replace"))

    @staticmethod
    def _keep_from(now, shown):
        """The start of its 30 days, for an item used now. What may be sensitive begins with 10 minutes left.

        So everything that removes old items and looks after the clock works for it too, also in an older version.
        """
        return now - MAX_AGE_SEC + SECRET_AGE_SEC if shown.get(SECRET) else now

    def _preview_of(self, row_id):
        """(kind, preview), or (None, {}) if it is gone or cannot be read."""
        found = self._read(row_id, "preview")
        return (None, {}) if found is None else (found[0], json.loads(found[1]))

    def not_sensitive(self, row_id):
        """The user says so. It is like any other from now on, and stays so. Returns False if it is gone."""
        with self._lock, self._transaction():
            kind, shown = self._preview_of(row_id)
            if kind is None:
                return False
            shown.pop(SECRET, None)
            self._set_sealed(row_id, kind, "preview", json.dumps({**shown, ORDINARY: True}, ensure_ascii=False))
            self._db.execute("UPDATE items SET keep_from = ? WHERE id = ?", (self._now(), row_id))
            return True

    def is_ordinary(self, text):
        """Whether the user has said of this very text that it is not sensitive."""
        digest = self._sealer.digest("text", text.encode("utf-8", errors="replace"))
        with self._lock:
            row = self._db.execute("SELECT id FROM items WHERE digest = ?", (digest,)).fetchone()
            return row is not None and bool(self._preview_of(row[0])[1].get(ORDINARY))

    def _now(self):
        """The time, with the items corrected if the clock was changed. Call it inside a transaction.

        `keep_from` moves along with the clock, so items age only while it runs
        normally. `used_at` is what the user sees and only leaves the future.
        """
        now, last = self._clock(), self._last_used
        if last is None:
            last = self._read_last_used(now)
        if now < last - 60:
            back = now - last - 0.001  # A little before the copy that may be added next.
            self._db.execute("UPDATE items SET keep_from = keep_from + ?", (back,))
            self._db.execute("UPDATE items SET used_at = used_at + ? WHERE used_at > ?", (back, now))
        elif now > last + MAX_GAP_SEC:
            self._db.execute("UPDATE items SET keep_from = keep_from + ?", (now - last - COUNTED_GAP_SEC,))
        self._last_used = now
        if self._noted_at is None or abs(now - self._noted_at) > 3600:
            self._db.execute("INSERT OR REPLACE INTO meta VALUES ('last_used', ?)", (now,))
            self._noted_at = now
        return now

    def _read_last_used(self, now):
        noted = self._db.execute("SELECT value FROM meta WHERE name = 'last_used'").fetchone()
        newest = self._db.execute("SELECT max(used_at) FROM items").fetchone()[0]
        if noted is not None:
            return max(noted[0], newest or 0)  # The note may be up to an hour old.
        # Saved by a version that did not look at the clock. Dates in the future
        # would push out every new copy, so they become the present, in order.
        for column in ("used_at", "keep_from"):
            ahead = self._db.execute(
                f"SELECT id FROM items WHERE {column} > ? ORDER BY {column} DESC", (now,)).fetchall()
            for place, (row_id,) in enumerate(ahead):
                self._db.execute(f"UPDATE items SET {column} = ? WHERE id = ?", (now - place / 1000, row_id))
        return now if newest is None else min(newest, now)

    def _prune(self):
        with self._lock, self._transaction():
            self._prune_rows(self._now())

    def _prune_rows(self, now):
        """Drop unpinned rows that are too old, too many, or too large together."""
        before = self._db.total_changes
        self._db.execute("DELETE FROM items WHERE pinned = 0 AND keep_from < ?", (now - MAX_AGE_SEC,))
        self._db.execute(
            "DELETE FROM items WHERE pinned = 0 AND id NOT IN ("
            # What may be sensitive has an old keep_from, and still is among the newest.
            " SELECT id FROM items WHERE pinned = 0 ORDER BY max(keep_from, used_at) DESC, rowid DESC LIMIT ?)",
            (MAX_ITEMS,),
        )
        for kind, limit in (("image", MAX_TOTAL_IMAGE_BYTES), ("text", MAX_TOTAL_TEXT_BYTES)):
            total = 0
            rows = self._db.execute(
                "SELECT id, length(content) + coalesce(length(thumbnail), 0) FROM items"
                " WHERE pinned = 0 AND kind = ? ORDER BY max(keep_from, used_at) DESC", (kind,)
            ).fetchall()
            for row_id, size in rows:
                total += size
                if total > limit:
                    self._db.execute("DELETE FROM items WHERE id = ?", (row_id,))
        if self._ready is not None and self._db.total_changes != before:
            left = {row_id for row_id, in self._db.execute("SELECT id FROM items")}
            self._ready = {column: {row_id: value for row_id, value in values.items() if row_id in left}
                           for column, values in self._ready.items()}

    # Reading ----------------------------------------------------------------

    def keep_ready(self, ready):
        """Hold what the list and the search need in memory while a window shows them.

        Opening a thousand rows anew for every letter typed would be felt.
        """
        with self._lock:
            if not ready:
                self._ready = None
            elif self._ready is None:
                self._ready = {"preview": {}, "search": {}}

    def list(self, query="", names=None):
        """Pinned items first, then the newest. Every word of the query must match.

        An item that may be sensitive comes without its text, and is only found by what its kind is called; `names`
        has that for each kind.
        """
        words = normalize_search(query).split()
        with self._lock:
            self._prune()
            rows = [row for row in self._db.execute(
                "SELECT id, kind, source, thumbnail IS NOT NULL, used_at, keep_from, pinned FROM items"
                " ORDER BY pinned DESC, used_at DESC") if row[0] not in self._leaving]
            kinds = {row[0]: row[1] for row in rows}
            previews = self._opened_values("preview", kinds)
            searches = self._opened_values("search", kinds) if words else {}
            for row_id, shown in previews.items():
                if words and shown is not None and shown.get(SECRET):
                    searches[row_id] = normalize_search((names or {}).get(shown[SECRET], ""))
            links = {row_id for row_id, shown in previews.items()
                     if shown is not None and kinds[row_id] == "text" and self._is_link(row_id, shown)}
        result = []
        for row_id, kind, source, has_thumbnail, used_at, keep_from, pinned in rows:
            shown = previews[row_id]
            if shown is None or words and searches[row_id] is None:
                # One damaged row must not hide the others.
                logging.warning("Clipboard history: skipped an item that could not be read")
                continue
            if words and not all(word in searches[row_id] for word in words):
                continue
            if shown.get(SECRET):
                shown = {"text": "", **{name: shown[name] for name in (SECRET, HERE, PAUSED) if name in shown},
                         "ends_at": None if pinned else keep_from + MAX_AGE_SEC}
            elif shown.get(FOUND):
                shown = {**shown, FOUND: " ".join(shown[FOUND][:PREVIEW_CHARS * 4].split())[:PREVIEW_CHARS]}
            result.append({
                "id": row_id, "kind": kind, "source": source, "used_at": used_at, "pinned": bool(pinned),
                "has_thumbnail": bool(has_thumbnail), "link": row_id in links, **shown,
            })
        return result

    def _is_link(self, row_id, shown):
        """Whether a text is one web address and nothing else. Of one that may be sensitive nobody says so."""
        if shown.get(SECRET) or not is_web_address(shown["text"]):
            return False
        if shown["chars"] <= len(shown["text"]):
            return True
        # There is more of it than the preview has.
        search = self._opened_values("search", {row_id: "text"})[row_id]
        return search is not None and " " not in search

    def _opened_values(self, column, kinds):
        """{id: value} of one sealed column for these rows; None for what cannot be read."""
        known = {} if self._ready is None else self._ready[column]
        missing = [row_id for row_id in kinds if row_id not in known]
        found = {row_id: known[row_id] for row_id in kinds if row_id in known}
        for start in range(0, len(missing), 500):
            part = missing[start:start + 500]
            for row_id, sealed in self._db.execute(
                    f"SELECT id, {column} FROM items WHERE id IN ({','.join('?' * len(part))})", part):
                try:
                    value = self._sealer.open(sealed, row_id, kinds[row_id], column)
                    found[row_id] = json.loads(value) if column == "preview" else value.decode("utf-8")
                except ValueError:
                    found[row_id] = None
        if self._ready is not None:
            known.update(found)
        return found

    def _read(self, row_id, field):
        with self._lock:
            row = self._db.execute(f"SELECT kind, {field} FROM items WHERE id = ?", (row_id,)).fetchone()
        if row is None or row[1] is None:
            return None
        try:
            return row[0], self._sealer.open(row[1], row_id, row[0], field)
        except ValueError:
            logging.warning("Clipboard history: an item could not be read")
            return None

    def get(self, row_id):
        """Return (kind, content), with text as str and an image as the bytes of a PNG or JPEG file, or None."""
        found = self._read(row_id, "content")
        if found is None:
            return None
        kind, content = found
        return kind, content.decode("utf-8") if kind == "text" else content

    def found_text(self, row_id):
        """The text that was read from this image before, "" if it has none, or None if it was never read."""
        return self._preview_of(row_id)[1].get(FOUND)

    def keep_found_text(self, row_id, text):
        """Remember the text on an image, so that a search finds it. Returns False if the image is gone.

        A text that may be sensitive is not kept: it would stand in the list as long as the picture is there.
        """
        with self._lock, self._transaction():
            kind, shown = self._preview_of(row_id)
            if kind != "image" or row_id in self._leaving:
                return False
            # Pages of text on one picture are longer than what is looked at, so in parts that overlap.
            parts = (text[start:start + 4000] for start in range(0, max(1, len(text)), 3600))
            if not any(self._judged("text", part.encode("utf-8", errors="replace")) for part in parts):
                self._set_sealed(row_id, kind, "preview", json.dumps({**shown, FOUND: text}, ensure_ascii=False))
                self._set_sealed(row_id, kind, "search", normalize_search(text[:SEARCH_CHARS]))
            return True

    def is_here(self, row_id):
        """Whether it was kept on this device only."""
        return bool(self._preview_of(row_id)[1].get(HERE))

    def _is_kept_back(self, row_id):
        """Whether the user does not want it on other devices, so a pin of it is not shared."""
        shown = self._preview_of(row_id)[1]
        return bool(shown.get(HERE) or shown.get(SECRET) and not self.sends_secrets)

    def was_sent(self, row_id):
        """It has gone to the other devices after all."""
        with self._lock:
            kind, shown = self._preview_of(row_id)
            if kind is not None:
                self._set_marks(row_id, kind, shown, {SECRET: shown[SECRET]} if shown.get(SECRET) else {})

    def thumbnail(self, row_id):
        found = self._read(row_id, "thumbnail")
        return None if found is None else found[1]

    def count(self):
        with self._lock:
            return self._db.execute("SELECT count(*) FROM items").fetchone()[0]

    # Changing ---------------------------------------------------------------

    def set_pinned(self, row_id, pinned):
        with self._lock, self._transaction():
            # A pin may have outlived the age limit. Unpinning starts a new
            # 30 days instead of removing the item under the user's hand.
            self._db.execute(
                "UPDATE items SET pinned = ?, keep_from = ? WHERE id = ?",
                (int(pinned), self._keep_from(self._now(), self._preview_of(row_id)[1]), row_id),
            )
            if self._pin_account is not None:
                self._pin_changed(row_id, pinned)

    def delete(self, row_id):
        with self._lock, self._transaction():
            self._delete_row(row_id, self._pin_account)

    def _delete_row(self, row_id, account):
        """`account` is the one whose other devices are told if it was pinned."""
        self._db.execute("DELETE FROM items WHERE id = ?", (row_id,))
        if self._ready is not None:  # What was deleted does not stay in memory either.
            for column in self._ready.values():
                column.pop(row_id, None)
        account = account if account is not None else self._pin_account
        if account is None:
            return
        self._load_pins()
        table = self._pin_tables.get(account, {})
        pin_id = self._pin_of(row_id, table)
        if pin_id is not None:
            rules.unpin(table, pin_id, keep_row=False)
            self._save_pins()

    # A deletion that can be taken back. Until it is final only the list knows of it: the row stays as it is, and
    # so does what other devices are told. A note in the file finishes it after a crash.

    def delete_later(self, row_id, seconds=UNDO_SEC):
        """Gone from the list now, and for good after `seconds`. Returns False if there is no such item."""
        with self._lock:
            row = self._db.execute("SELECT used_at FROM items WHERE id = ?", (row_id,)).fetchone()
            if row is None or row_id in self._leaving:
                return False
            self._leave({**self._leaving, row_id: (self._steady() + seconds, self._pin_account, row[0])})
            return True

    def _leave(self, leaving, deleted=()):
        """What is on its way out now, and what of it is to be deleted. Call it with the lock."""
        with self._transaction():
            for row_id in deleted:
                self._delete_row(row_id, self._leaving[row_id][1])
            if leaving:
                note = json.dumps([[row_id, account, used_at] for row_id, (_, account, used_at) in leaving.items()])
                self._db.execute("INSERT OR REPLACE INTO meta VALUES ('leaving', ?)",
                                 (self._sealer.seal(note.encode("utf-8"), 0, "meta", "leaving"),))
            else:
                self._db.execute("DELETE FROM meta WHERE name = 'leaving'")
        self._leaving = leaving

    def is_leaving(self, row_id):
        """Whether it was deleted by hand, and only undo() can bring it back."""
        with self._lock:
            return row_id in self._leaving

    def last_deleted(self):
        """{id, left} of what undo() would bring back, with the seconds left for it, or None."""
        with self._lock:
            for row_id, (until, _, _) in reversed(self._leaving.items()):
                left = until - self._steady()
                if left > 0 and self._db.execute("SELECT 1 FROM items WHERE id = ?", (row_id,)).fetchone():
                    return {"id": row_id, "left": left}
            return None

    def undo(self):
        """Bring back what was deleted last, as it was and where it was. Returns its id, or None if it is too late."""
        with self._lock:
            last = self.last_deleted()
            if last is None:
                return None
            self._leave({row_id: rest for row_id, rest in self._leaving.items() if row_id != last["id"]})
            return last["id"]

    def finish_deleting(self, only_due=False):
        """Delete for good what was deleted by hand. Returns whether there was anything to do."""
        with self._lock:
            now = self._steady()
            due = [row_id for row_id, (until, _, _) in self._leaving.items() if not only_due or until <= now]
            if not due:
                return False
            rest = {row_id: entry for row_id, entry in self._leaving.items() if row_id not in due}
            try:
                self._leave(rest, due)
            except sqlite3.Error:  # A full disk, for example. It stays out of the list, and this is tried again.
                self._leaving = {**rest, **{row_id: (now + 30, *self._leaving[row_id][1:]) for row_id in due}}
                raise
            return True

    def _finish_from_before(self):
        """The app ended before these deletions were final."""
        with self._lock:
            row = self._db.execute("SELECT value FROM meta WHERE name = 'leaving'").fetchone()
            if row is None:
                return
            try:
                note = json.loads(self._sealer.open(row[0], 0, "meta", "leaving"))
            except ValueError:
                note = []
            # An older version, which does not know the note, may have shown and used it again.
            self._leaving = {row_id: (0, account, used_at) for row_id, account, used_at in note if self._db.execute(
                "SELECT 1 FROM items WHERE id = ? AND used_at = ?", (row_id, used_at)).fetchone()}
            self._leave({}, list(self._leaving))

    # What ends by itself ------------------------------------------------------------

    def next_end(self):
        """Seconds until tidy() has something to do, or None if that is not soon."""
        with self._lock:
            ends = [until - self._steady() for until, _, _ in self._leaving.values()]
            oldest = self._db.execute("SELECT min(keep_from) FROM items WHERE pinned = 0").fetchone()[0]
            if oldest is not None and oldest + MAX_AGE_SEC - self._clock() < 3600:
                ends.append(oldest + MAX_AGE_SEC - self._clock())
            return min(ends, default=None)

    def tidy(self):
        """Delete what is due. Returns whether the list is another one now."""
        with self._lock:
            finished = self.finish_deleting(only_due=True)
            if self.next_end() is None:
                return finished
            before = self.count()
            self._prune()
            return finished or self.count() != before

    def close(self):
        with self._lock:
            try:
                self.finish_deleting()
            except sqlite3.Error as error:  # The note in the file finishes it at the next start.
                logging.warning("Clipboard history: a deletion waits for the next start (%s)", type(error).__name__)
            super().close()

    def clear(self):
        """Delete everything, pinned items included, and shrink the file."""
        with self._lock:
            with self._transaction():
                self._db.execute("DELETE FROM items")
                self._db.execute("DELETE FROM meta WHERE name = 'leaving'")
                self._leaving = {}
                if self._ready is not None:
                    self._ready = {"preview": {}, "search": {}}
                self._load_pins()
                for table in self._pin_tables.values():
                    rules.clear(table)  # The other devices keep theirs.
                self._save_pins()
            self._db.execute("VACUUM")

    # Pins shared with other devices (docs/v1/PINS.md) ----------------------------

    def _load_pins(self):
        if self._pin_tables is not None:
            return
        row = self._db.execute("SELECT value FROM meta WHERE name = 'pins'").fetchone()
        self._pin_tables, self._pins_saved = {}, None
        if row is None:
            return
        try:
            self._pins_saved = self._sealer.open(row[0], 0, "meta", "pins")
            self._pin_tables = json.loads(self._pins_saved)
        except ValueError:
            # The devices compare their tables again, and what is pinned here is taken in anew.
            logging.warning("Clipboard history: what was known about shared pins could not be read")

    def _save_pins(self):
        """Call it inside a transaction."""
        value = json.dumps(self._pin_tables, separators=(",", ":")).encode("ascii")
        if value != self._pins_saved:
            self._db.execute("INSERT OR REPLACE INTO meta VALUES ('pins', ?)", (self._sealer.seal(value, 0, "meta", "pins"),))
            self._pins_saved = value

    def _pin_table(self):
        self._load_pins()
        return self._pin_tables.setdefault(self._pin_account, {})

    def _pin_of(self, row_id, table=None):
        """The id under which the other devices know this item, or None."""
        table = self._pin_table() if table is None else table
        return next((pin_id for pin_id, entry in table.items() if entry["row"] == row_id), None)

    def _pin_changed(self, row_id, pinned):
        """By a person, on this device."""
        table, pin_id = self._pin_table(), self._pin_of(row_id)
        if not pinned:
            if pin_id is not None:
                rules.unpin(table, pin_id)
        elif pin_id is not None:
            rules.pin(table, pin_id, row_id, table[pin_id]["size"])
        else:
            self._take_in_pin(row_id)
        self._save_pins()

    def _take_in_pin(self, row_id):
        """Share an item that is pinned here, unless it was kept back or is too large."""
        row = self._db.execute("SELECT kind, length(content) FROM items WHERE id = ?", (row_id,)).fetchone()
        if row is None or not rules.fits(row[0][0], row[1] - _Sealer.NONCE_BYTES - _Sealer.TAG_BYTES) or self._is_kept_back(row_id):
            return
        found = self._read(row_id, "content")
        if found is not None:
            kind, content = found
            rules.pin(self._pin_table(), rules.name_of(kind, content), row_id, len(content))

    def _compare_pins(self):
        """What is pinned here and not in the table yet. Not what belongs to another account of this device."""
        table = self._pin_table()
        if rules.pinned_count(table) >= rules.MAX_PINNED:
            return table
        known = {entry["row"] for account, other in self._pin_tables.items() for entry in other.values()
                 if account == self._pin_account or entry["p"]}
        for (row_id,) in self._db.execute(
                "SELECT id FROM items WHERE pinned = 1 ORDER BY used_at DESC").fetchall():
            if row_id not in known and row_id not in self._leaving:
                self._take_in_pin(row_id)
        return table

    def _is_pinned_by_another(self, row_id):
        return any(entry["p"] and entry["row"] == row_id for account, table in self._pin_tables.items()
                   if account != self._pin_account for entry in table.values())

    def begin_pins(self, account):
        """From now on pins are shared with the devices of this account. An older version of the app, which knows
        nothing of the table, may have changed the items since it was written."""
        with self._lock, self._transaction():
            self._pin_account = account
            table, rows = self._pin_table(), dict(self._db.execute("SELECT id, pinned FROM items"))
            for pin_id, entry in list(table.items()):
                row_id = entry["row"]
                if row_id is None:
                    continue
                if row_id not in rows:
                    entry["row"], entry["gone"] = None, bool(entry["p"])
                elif entry["p"] and not rows[row_id]:
                    rules.unpin(table, pin_id)
                elif not entry["p"] and rows[row_id] and not self._is_pinned_by_another(row_id):
                    rules.pin(table, pin_id, row_id, entry["size"])
            self._compare_pins()
            self._save_pins()

    def pins(self):
        """The table, with everything that has been pinned since."""
        with self._lock, self._transaction():
            table = self._compare_pins()
            self._save_pins()
            return {pin_id: dict(entry) for pin_id, entry in table.items()}

    def pins_compared(self):
        """The other devices know all of the table now."""
        with self._lock, self._transaction():
            rules.compared(self._pin_table())
            self._save_pins()

    def take_pins(self, entries, apart=False):
        """What another device knows, as in a message. Returns the entries that were news here."""
        taken = []
        with self._lock, self._transaction():
            table = self._compare_pins()
            for entry in entries:
                pin_id, number, flags, size = entry
                pinned = flags & rules.PINNED
                if not rules.take(table, pin_id, number, pinned, size, apart):
                    continue
                taken.append(entry)
                row_id = table[pin_id]["row"]
                if row_id is not None and not self._db.execute(
                        "UPDATE items SET pinned = ?, keep_from = ? WHERE id = ?",
                        (pinned, self._keep_from(self._now(), self._preview_of(row_id)[1]), row_id)).rowcount:
                    table[pin_id]["row"] = None  # It became too old meanwhile.
            self._save_pins()
        return taken

    def stays_here(self, row_id):
        """Why an item is pinned on this device only although nobody chose that: "too_large", "too_many" or None."""
        with self._lock:
            if self._pin_account is None or self._pin_of(row_id) is not None or self._is_kept_back(row_id):
                return None
            found = self._read(row_id, "content")
            if found is None:
                return None
            return "too_many" if rules.fits(found[0], len(found[1])) else "too_large"

    def pin_content(self, pin_id):
        """Return (content as bytes, seconds since it was used), or None."""
        with self._lock:
            entry = self._pin_table().get(pin_id)
            if entry is None or not entry["p"] or entry["row"] is None:
                return None
            found = self._read(entry["row"], "content")
            used = self._db.execute("SELECT used_at FROM items WHERE id = ?", (entry["row"],)).fetchone()
        return None if found is None else (found[1], max(0, self._clock() - used[0]))

    def pin_arrived(self, pin_id, content, age):
        """The content of a wanted pin, as bytes. Returns whether it is kept."""
        try:
            if rules.kind_of(pin_id) == "text":
                text = content.decode("utf-8")
                values = self._text_values(text, content) if text.strip() else None
            else:
                prepared = prepare_image(content, keep=PHOTOS)
                values = None if prepared is None else self._image_values(prepared)
        except Exception as error:  # Whatever the decoder says about a file that is none.
            logging.warning("Clipboard history: a pinned item from another device could not be read (%s)",
                            type(error).__name__)
            values = None
        with self._lock, self._transaction():
            table = self._pin_table()
            entry = table.get(pin_id)
            if entry is None or not rules.is_wanted(entry):
                return False  # Unpinned or deleted meanwhile.
            if values is None:
                entry["gone"] = True  # The same file would come again each time.
                self._save_pins()
                return False
            now = self._now()
            row_id, is_new = self._insert(now, now - age, rules.kind_of(pin_id), REMOTE, (), pinned=True, **values)
            if not is_new:
                self._db.execute("UPDATE items SET pinned = 1, keep_from = ? WHERE id = ?", (now, row_id))
                if rules.kind_of(pin_id) == "image":
                    # The one that is here may be too large to be given to others. This one is not.
                    self._db.execute(
                        "UPDATE items SET content = ? WHERE id = ? AND length(content) > ?",
                        (self._sealer.seal(content, row_id, "image", "content"), row_id, len(content) + 64))
            other = self._pin_of(row_id)
            if other is not None and table[other]["p"]:
                # Two names for the same picture. Every device lets go of the same one.
                kept, left = sorted((pin_id, other))
                rules.unpin(table, left, keep_row=False)
                table[kept]["row"] = row_id
            else:
                if other is not None:
                    table[other]["row"] = None
                entry["row"] = row_id
            self._save_pins()
            return True
