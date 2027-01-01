"""Received files on disk: safe names, part files, nothing replaced, nothing left behind."""
import errno
import glob
import hmac
import itertools
import logging
import os
import re
import shutil
import time
import unicodedata
import uuid

from core.constants import get_downloads_folder
from files import crypto
from files.errors import TransferError
from utils.binary_protocol import (
    MAX_FILENAME_BYTES, _truncate_utf8_filename, is_dangerous_filename, sanitize_os_filename)

FOLDER_NAME = "ClipCascade"
_PART_PREFIX, _PART_SUFFIX = ".clipcascade-", ".part"
_DISK_FULL = (errno.ENOSPC, errno.EDQUOT)
_NOT_IN_A_NAME = re.compile('[\x00-\x1f\x7f/\\\\:\u200e\u200f\u202a-\u202e\u2066-\u2069\ud800-\udfff]')


def default_folder():
    return os.path.join(get_downloads_folder(), FOLDER_NAME)


def receive_folder(config):
    """The folder chosen for received files, otherwise ClipCascade inside the downloads."""
    chosen = config.data.get("default_file_download_location")
    return chosen if chosen and os.path.isdir(chosen) else default_folder()


def without_odd_characters(name):
    """A name with nothing in it that another device would refuse as dangerous."""
    return unicodedata.normalize("NFC", _NOT_IN_A_NAME.sub("_", name))


def outgoing_name(path, used_names):
    """The name the other device gets for a single file."""
    return sanitize_os_filename(without_odd_characters(os.path.basename(path)), used_names, for_send=True)


def numbered(name, number):
    """a (1).txt for a.txt."""
    stem, end = os.path.splitext(name)
    end = f" ({number}){end}"
    return _truncate_utf8_filename(stem + " ", max(1, MAX_FILENAME_BYTES - len(end.encode()))).rstrip(" ") + end


def names_are_safe(names):
    return not any(is_dangerous_filename(name) for name in names)


def remove_leftovers(folder):
    """Part files of a transfer that a crash or a power cut ended."""
    for path in glob.glob(os.path.join(glob.escape(folder), f"{_PART_PREFIX}*{_PART_SUFFIX}")):
        try:
            os.remove(path)
        except OSError as error:
            logging.warning("A part file could not be removed (%s)", type(error).__name__)


def reason_of(error):
    """What an error from the disk means for the user."""
    return "space_here" if error.errno in _DISK_FULL else "folder"


def prepare_folder(folder, size):
    """Raises when the files cannot be saved here."""
    try:
        os.makedirs(folder, exist_ok=True)
        free = shutil.disk_usage(folder).free
    except OSError as error:
        raise TransferError(reason_of(error)) from error
    if free < size:
        raise TransferError("space_here")


def _move_without_replacing(source, target):
    """Raises FileExistsError when the name is in use."""
    if os.name == "nt":
        for attempt in range(10):
            try:
                os.rename(source, target)
                return
            except PermissionError:  # A virus scanner is often still looking at the new file.
                if attempt == 9:
                    raise
                time.sleep(0.2)
    # Elsewhere a rename replaces what is there, so take the name first.
    os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    try:
        os.replace(source, target)
    except OSError:
        os.remove(target)
        raise


def _mark_as_from_the_web(path):
    """Windows then asks before a program runs, as after every download. The mark stays when the file is renamed."""
    if os.name != "nt":
        return
    try:
        with open(f"{path}:Zone.Identifier", "w", encoding="ascii") as mark:
            mark.write("[ZoneTransfer]\nZoneId=3\n")
    except OSError:
        pass  # Not every disk can keep it, for example a USB stick with FAT.


class PartFile:
    """One file while it arrives. Only finish() gives it its name; discard() removes it.

    `find_place`, for a file in a received folder, says in the end where it goes and under which name.
    """

    def __init__(self, folder, name, size, find_place=None, from_stranger=False):
        self.folder, self.name, self.size = os.path.realpath(folder), name, size
        self._find_place = find_place
        self.written = 0
        self._hash = crypto.file_hash()
        self._path = os.path.join(self.folder, f"{_PART_PREFIX}{uuid.uuid4().hex}{_PART_SUFFIX}")
        try:
            self._stream = open(self._path, "xb", buffering=0)
        except OSError as error:
            raise TransferError(reason_of(error)) from error
        if from_stranger:
            _mark_as_from_the_web(self._path)

    def write(self, data):
        if self.written + len(data) > self.size:
            raise TransferError("damaged")
        try:
            position = 0
            while position < len(data):  # An unbuffered file may take only a part, when the disk is nearly full.
                position += self._stream.write(data[position:])
        except OSError as error:
            raise TransferError(reason_of(error)) from error
        self._hash.update(data)
        self.written += len(data)

    def finish(self, expected_hash=None):
        """Check the whole file and give it a free name. Returns its path. No hash: every byte has been proven already."""
        if self.written != self.size or expected_hash is not None and not hmac.compare_digest(
                self._hash.digest(), expected_hash):
            raise TransferError("damaged")
        try:
            self._stream.close()
            if self._find_place is not None:
                folder, name = self._find_place()
            else:
                folder, name = self.folder, self.name
                if os.name == "nt":  # Room for the folder and " (1)" within 260 characters.
                    name = _truncate_utf8_filename(name, max(16, 240 - len(folder) - 1))
            for number in itertools.count():
                target = os.path.join(folder, numbered(name, number) if number else name)
                try:
                    _move_without_replacing(self._path, target)
                    return target
                except FileExistsError:
                    pass
        except (OSError, ValueError) as error:
            raise TransferError(reason_of(error) if isinstance(error, OSError) else "folder") from error

    def discard(self):
        try:
            self._stream.close()
            if os.path.exists(self._path):
                os.remove(self._path)
        except OSError as error:
            logging.warning("A part file could not be removed (%s)", type(error).__name__)
