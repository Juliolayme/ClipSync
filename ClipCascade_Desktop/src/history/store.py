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

    def __init__(self, path, key, clock=time.time):
        self._clock = clock
        self._ready = None  # While a window is open: {column: {id: what the sealed value holds}}.
        super().__init__(path, key)

    def _opened(self):
        self._last_used = self._noted_at = None
        self._pin_account = None  # Whose pins are shared with other devices; None while nobody asked for that.
        self._pin_tables = self._pins_saved = None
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
        existing = self._db.execute("SELECT id, preview FROM items WHERE digest = ?", (digest,)).fetchone()
        if existing:
            row_id = existing[0]
            if not pinned:
                # Keep the first source: the OS can report our own write of
                # a received item as one more local copy.
                self._db.execute("UPDATE items SET used_at = ?, keep_from = ? WHERE id = ?", (now, now, row_id))
                self._mark_again(row_id, kind, existing[1], marks)
            return row_id, False
        row_id = secrets.randbits(62) + 1
        seal = self._sealer.seal
        preview = {**preview, **dict.fromkeys(marks, True)}
        self._db.execute(
            "INSERT INTO items (id, kind, source, digest, content, preview, search, thumbnail,"
            " used_at, keep_from, pinned) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (row_id, kind, source, digest,
             seal(content, row_id, kind, "content"),
             seal(json.dumps(preview, ensure_ascii=False).encode("utf-8"), row_id, kind, "preview"),
             seal(search.encode("utf-8"), row_id, kind, "search"),
             seal(thumbnail, row_id, kind, "thumbnail") if thumbnail is not None else None,
             used_at, now, int(pinned)),
        )
        return row_id, True

    def _mark_again(self, row_id, kind, preview, marks):
        """The marks after one more copy of the same content. Call it inside a transaction."""
        try:
            shown = json.loads(self._sealer.open(preview, row_id, kind, "preview"))
        except ValueError:
            return  # Damaged, and list() leaves it out.
        wanted = set(marks)
        if not shown.get(HERE):
            wanted.discard(HERE)  # Other devices got it from an earlier copy.
        self._set_marks(row_id, kind, shown, wanted)

    def _set_marks(self, row_id, kind, shown, marks):
        if {mark for mark in (HERE, PAUSED) if shown.get(mark)} == marks:
            return
        shown = {name: value for name, value in shown.items() if name not in (HERE, PAUSED)}
        shown.update(dict.fromkeys(marks, True))
        self._db.execute("UPDATE items SET preview = ? WHERE id = ?", (
            self._sealer.seal(json.dumps(shown, ensure_ascii=False).encode("utf-8"), row_id, kind, "preview"), row_id))
        if self._ready is not None:
            self._ready["preview"].pop(row_id, None)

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
        self._db.execute("DELETE FROM items WHERE pinned = 0 AND keep_from < ?", (now - MAX_AGE_SEC,))
        self._db.execute(
            "DELETE FROM items WHERE pinned = 0 AND id NOT IN ("
            " SELECT id FROM items WHERE pinned = 0 ORDER BY keep_from DESC, rowid DESC LIMIT ?)",
            (MAX_ITEMS,),
        )
        for kind, limit in (("image", MAX_TOTAL_IMAGE_BYTES), ("text", MAX_TOTAL_TEXT_BYTES)):
            total = 0
            rows = self._db.execute(
                "SELECT id, length(content) + coalesce(length(thumbnail), 0) FROM items"
                " WHERE pinned = 0 AND kind = ? ORDER BY keep_from DESC", (kind,)
            ).fetchall()
            for row_id, size in rows:
                total += size
                if total > limit:
                    self._db.execute("DELETE FROM items WHERE id = ?", (row_id,))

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

    def list(self, query=""):
        """Pinned items first, then the newest. Every word of the query must match."""
        words = normalize_search(query).split()
        with self._lock:
            self._prune()
            rows = self._db.execute(
                "SELECT id, kind, source, thumbnail IS NOT NULL, used_at, pinned FROM items"
                " ORDER BY pinned DESC, used_at DESC"
            ).fetchall()
            kinds = {row[0]: row[1] for row in rows}
            if words:
                searches = self._opened_values("search", kinds)
                kinds = {row_id: kind for row_id, kind in kinds.items()
                         if searches[row_id] is None or all(word in searches[row_id] for word in words)}
            previews = self._opened_values("preview", kinds)
        result = []
        for row_id, kind, source, has_thumbnail, used_at, pinned in rows:
            if row_id not in kinds:
                continue
            shown = previews[row_id]
            if shown is None or words and searches[row_id] is None:
                # One damaged row must not hide the others.
                logging.warning("Clipboard history: skipped an item that could not be read")
                continue
            if shown.get(FOUND):
                shown = {**shown, FOUND: " ".join(shown[FOUND][:PREVIEW_CHARS * 4].split())[:PREVIEW_CHARS]}
            result.append({
                "id": row_id, "kind": kind, "source": source, "used_at": used_at,
                "pinned": bool(pinned), "has_thumbnail": bool(has_thumbnail), **shown,
            })
        return result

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
        found = self._read(row_id, "preview")
        return None if found is None else json.loads(found[1]).get(FOUND)

    def keep_found_text(self, row_id, text):
        """Remember the text on an image, so that a search finds it. Returns False if the image is gone."""
        with self._lock, self._transaction():
            found = self._read(row_id, "preview")
            if found is None or found[0] != "image":
                return False
            shown = {**json.loads(found[1]), FOUND: text}
            for column, value in (("preview", json.dumps(shown, ensure_ascii=False)),
                                  ("search", normalize_search(text[:SEARCH_CHARS]))):
                self._db.execute(f"UPDATE items SET {column} = ? WHERE id = ?", (
                    self._sealer.seal(value.encode("utf-8"), row_id, "image", column), row_id))
                if self._ready is not None:
                    self._ready[column].pop(row_id, None)
            return True

    def is_here(self, row_id):
        """Whether it was kept on this device only."""
        found = self._read(row_id, "preview")
        return found is not None and bool(json.loads(found[1]).get(HERE))

    def was_sent(self, row_id):
        """It has gone to the other devices after all."""
        with self._lock:
            found = self._read(row_id, "preview")
            if found is not None:
                self._set_marks(row_id, found[0], json.loads(found[1]), set())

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
                (int(pinned), self._now(), row_id),
            )
            if self._pin_account is not None:
                self._pin_changed(row_id, pinned)

    def delete(self, row_id):
        with self._lock, self._transaction():
            self._db.execute("DELETE FROM items WHERE id = ?", (row_id,))
            self._forget_ready()
            if self._pin_account is not None and (pin_id := self._pin_of(row_id)) is not None:
                rules.unpin(self._pin_table(), pin_id, keep_row=False)
                self._save_pins()

    def _forget_ready(self):
        """What was deleted does not stay in memory either."""
        if self._ready is not None:
            self._ready = {"preview": {}, "search": {}}

    def clear(self):
        """Delete everything, pinned items included, and shrink the file."""
        with self._lock:
            with self._transaction():
                self._db.execute("DELETE FROM items")
                self._forget_ready()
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

    def _pin_of(self, row_id):
        """The id under which the other devices know this item, or None."""
        return next((pin_id for pin_id, entry in self._pin_table().items() if entry["row"] == row_id), None)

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
        if row is None or not rules.fits(row[0][0], row[1] - _Sealer.NONCE_BYTES - _Sealer.TAG_BYTES) or self.is_here(row_id):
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
            if row_id not in known:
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
                        "UPDATE items SET pinned = ?, keep_from = ? WHERE id = ?", (pinned, self._now(), row_id)).rowcount:
                    table[pin_id]["row"] = None  # It became too old meanwhile.
            self._save_pins()
        return taken

    def stays_here(self, row_id):
        """Why an item is pinned on this device only although nobody chose that: "too_large", "too_many" or None."""
        with self._lock:
            if self._pin_account is None or self._pin_of(row_id) is not None or self.is_here(row_id):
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
