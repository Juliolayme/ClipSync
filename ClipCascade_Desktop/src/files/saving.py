"""Received files on disk: safe names, part files, nothing replaced, nothing left behind."""
import errno
import glob
import hmac
import logging
import os
import re
import shutil
import time
import uuid

from core.constants import get_downloads_folder
from files import crypto
from files.errors import TransferError
from utils.binary_protocol import _truncate_utf8_filename, is_dangerous_filename, sanitize_os_filename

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


def outgoing_name(path, used_names):
    """The name the other device gets. What it would refuse as dangerous is replaced."""
    return sanitize_os_filename(_NOT_IN_A_NAME.sub("_", os.path.basename(path)), used_names, for_send=True)


def names_are_safe(names):
    return not any(is_dangerous_filename(name) for name in names)


def remove_leftovers(folder):
    """Part files of a transfer that a crash or a power cut ended."""
    for path in glob.glob(os.path.join(glob.escape(folder), f"{_PART_PREFIX}*{_PART_SUFFIX}")):
        try:
            os.remove(path)
        except OSError as error:
            logging.warning("A part file could not be removed (%s)", type(error).__name__)


def _reason(error):
    return "space_here" if error.errno in _DISK_FULL else "folder"


def prepare_folder(folder, size):
    """Raises when the files cannot be saved here."""
    try:
        os.makedirs(folder, exist_ok=True)
        free = shutil.disk_usage(folder).free
    except OSError as error:
        raise TransferError(_reason(error)) from error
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


class PartFile:
    """One file while it arrives. Only finish() gives it its name; discard() removes it."""

    def __init__(self, folder, name, size):
        self.folder, self.name, self.size = os.path.realpath(folder), name, size
        self.written = 0
        self._hash = crypto.file_hash()
        self._path = os.path.join(self.folder, f"{_PART_PREFIX}{uuid.uuid4().hex}{_PART_SUFFIX}")
        try:
            self._stream = open(self._path, "xb", buffering=0)
        except OSError as error:
            raise TransferError(_reason(error)) from error

    def write(self, data):
        if self.written + len(data) > self.size:
            raise TransferError("damaged")
        try:
            position = 0
            while position < len(data):  # An unbuffered file may take only a part, when the disk is nearly full.
                position += self._stream.write(data[position:])
        except OSError as error:
            raise TransferError(_reason(error)) from error
        self._hash.update(data)
        self.written += len(data)

    def finish(self, expected_hash):
        """Check the whole file and give it a free name. Returns its path."""
        if self.written != self.size or not hmac.compare_digest(self._hash.digest(), expected_hash):
            raise TransferError("damaged")
        used_names = set()
        name = self.name
        if os.name == "nt":  # Room for the folder and " (1)" within 260 characters.
            name = _truncate_utf8_filename(name, max(16, 240 - len(self.folder) - 1))
        try:
            self._stream.close()
            while True:
                target = os.path.join(self.folder, sanitize_os_filename(name, used_names))
                try:
                    _move_without_replacing(self._path, target)
                    return target
                except FileExistsError:
                    continue  # Asked again, the name gets the next number.
        except (OSError, ValueError) as error:
            raise TransferError(_reason(error) if isinstance(error, OSError) else "folder") from error

    def discard(self):
        try:
            self._stream.close()
            if os.path.exists(self._path):
                os.remove(self._path)
        except OSError as error:
            logging.warning("A part file could not be removed (%s)", type(error).__name__)
