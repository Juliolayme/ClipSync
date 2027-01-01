"""What the server keeps: files as one stream, cut into pieces that are sealed one by one (docs/v1/HELD.md, section 1).

Neither side ever has more than one piece and the list in memory. Checked against docs/v1/held_vectors.json.
"""
import bisect
import itertools
import json
import os
import struct

from account.keys import seal, unseal
from files import crypto, folders
from files.errors import TransferError
from files.saving import PartFile

PIECE = 1 << 20
OVERHEAD = 28  # Nonce and tag of a record.
_LENGTH = struct.Struct(">I")
_AAD = b"clipcascade held v1"


def records_of(plain_bytes):
    return -(-plain_bytes // PIECE)


def record_bytes(plain_bytes, number):
    return min(PIECE, plain_bytes - number * PIECE) + OVERHEAD


def _aad(number, last):
    return _AAD + struct.pack(">Q?", number, last)


def seal_piece(key, number, last, piece, nonce):
    return seal(key, nonce, _aad(number, last), piece)


def open_record(key, number, last, record):
    """Raises ValueError when it was changed or belongs somewhere else."""
    return unseal(key, _aad(number, last), record)


class Source:
    """The files to send, piece by piece. Any piece can be asked for again."""

    def __init__(self, files, paths):
        """`files` as (path for the other device, size), `paths` where they are here."""
        listed = crypto.compact_json(files).encode()
        self._front = _LENGTH.pack(len(listed)) + listed
        self._files, self._paths = files, paths
        self._ends = list(itertools.accumulate(size for _, size in files))
        self.plain_bytes = len(self._front) + self._ends[-1]
        self._stamps = {}  # What each file looked like when it was opened first.
        self._stream = None
        self._index = self._offset = 0  # The file to read next, and where in it.
        self._next = 0  # The piece that begins there.

    def done(self, plain_bytes):
        """How many files, and how many bytes of files, are in the first bytes of the stream."""
        done = max(0, min(plain_bytes, self.plain_bytes) - len(self._front))
        return bisect.bisect_right(self._ends, done), done

    def piece(self, number):
        if number != self._next:
            self._go_to(number)
        start = number * PIECE
        room = min(PIECE, self.plain_bytes - start)
        parts = [self._front[start:start + room]]
        room -= len(parts[0])
        while self._index < len(self._files):
            if self._stream is None:
                self._open()
            left = self._files[self._index][1] - self._offset
            while left and room:
                block = self._read(min(left, room))
                if not block:
                    raise TransferError("changed", self._name())
                parts.append(block)
                left, room, self._offset = left - len(block), room - len(block), self._offset + len(block)
            if left:
                break
            if self._read(1) or self._stamp() != self._stamps[self._index]:
                raise TransferError("changed", self._name())
            self.close()
            self._index, self._offset = self._index + 1, 0
        self._next = number + 1
        return b"".join(parts)

    def close(self):
        if self._stream is not None:
            self._stream.close()
            self._stream = None

    def _go_to(self, number):
        self.close()
        _, done = self.done(number * PIECE)
        self._index = bisect.bisect_right(self._ends, done)
        self._offset = done - (self._ends[self._index - 1] if self._index else 0)

    def _open(self):
        try:
            self._stream = open(self._paths[self._index], "rb", buffering=0)
            self._stream.seek(self._offset)
        except OSError as error:
            raise TransferError("unreadable", self._name()) from error
        stamp = self._stamp()
        if stamp != self._stamps.setdefault(self._index, stamp) or stamp[0] != self._files[self._index][1]:
            raise TransferError("changed", self._name())

    def _stamp(self):
        try:
            found = os.fstat(self._stream.fileno())
        except OSError as error:
            raise TransferError("unreadable", self._name()) from error
        return found.st_size, found.st_mtime_ns

    def _read(self, size):
        try:
            return self._stream.read(size)
        except OSError as error:
            raise TransferError("unreadable", self._name()) from error

    def _name(self):
        return self._files[self._index][0]


class Target:
    """Takes the pieces in their order and makes the files. Nothing is made before the whole list has been checked.

    `stranger_said` is the note of somebody without an account, which has to be true.
    """

    def __init__(self, root, plain_bytes, stranger_said=None):
        self._root, self._plain_bytes, self._stranger_said = os.path.realpath(root), plain_bytes, stranger_said
        self._front = bytearray()
        self._places = None
        self._part = None
        self.files = None  # (path, size), once they are known.
        self.finished = 0  # Files that have their name.
        self.done = 0  # Bytes of files.

    @property
    def folder(self):
        """The one to open for what has arrived."""
        return self._places.shown if self._places is not None else self._root

    def take(self, piece):
        """Raises TransferError when the list is wrong or the files cannot be saved."""
        piece = memoryview(piece)
        if self.files is None:
            self._front += piece
            piece = self._read_list()
            if piece is None:
                return
        while self.finished < len(self.files):
            path, size = self.files[self.finished]
            if self._part is None:
                self._part = PartFile(self._root, path, size, find_place=lambda: self._places.find(path),
                                      from_stranger=self._stranger_said is not None)
            block = piece[:size - self._part.written]
            self._part.write(block)
            self.done += len(block)
            piece = piece[len(block):]
            if self._part.written < size:
                return
            self._part.finish()
            self._part = None
            self.finished += 1

    def _read_list(self):
        """What follows it, or None while the list is not whole."""
        if len(self._front) < _LENGTH.size:
            raise TransferError("damaged")
        length, = _LENGTH.unpack_from(self._front)
        end = _LENGTH.size + length
        if not 0 < length <= min(folders.MAX_LIST_BYTES, self._plain_bytes - _LENGTH.size):
            raise TransferError("damaged")
        if len(self._front) < end:
            return None
        try:
            entries = json.loads(self._front[_LENGTH.size:end].decode())
        except (ValueError, RecursionError):
            entries = None
        if not isinstance(entries, list) or not 1 <= len(entries) <= folders.MAX_FILES:
            raise TransferError("damaged")
        said = self._stranger_said
        if said is not None and (said["count"], said["bytes"]) != (len(entries), self._plain_bytes - end):
            raise TransferError("damaged")
        self.files = folders.check_list(entries, self._plain_bytes - end)
        self._places = folders.Places(self._root, self.files)
        rest, self._front = memoryview(bytes(self._front[end:])), None
        return rest

    def discard(self):
        """Without what has not become a whole file."""
        if self._part is not None:
            self._part.discard()
