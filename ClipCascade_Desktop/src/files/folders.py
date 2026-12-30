"""Whole folders: what is in one, the rules for paths from another device, and where received files go.

See docs/v1/NEXT3.md, section 3. Paths between devices use "/" on every system.
"""
import os
import stat
import unicodedata

from files import saving
from files.errors import TransferError
from utils.binary_protocol import (
    MAX_FILENAME_BYTES, _truncate_utf8_filename, is_dangerous_filename, parse_safe_integral, sanitize_os_filename)

MAX_FILES = 20_000
MAX_PARTS = 32
MAX_PATH_BYTES = 1000
# Nothing tells the sender how much of the list has arrived, and the server keeps no more than 8 MiB for a device.
MAX_LIST_BYTES = 4 * 1024 * 1024
_ENTRY_BYTES = len('["",],')  # Of the JSON around each path and size.
_LEFT_OUT = {".ds_store", "thumbs.db", "desktop.ini"}
_LONG, _LONG_SHARE = "\\\\?\\", "\\\\?\\UNC\\"


def extended(path):
    """The spelling with which Windows takes paths of more than 260 characters."""
    if os.name != "nt" or path.startswith(_LONG):
        return path
    path = os.path.abspath(path)
    return _LONG_SHARE + path[2:] if path.startswith("\\\\") else _LONG + path


def plain(path):
    """The usual spelling, for people and other programs."""
    if path.startswith(_LONG_SHARE):
        return "\\\\" + path[len(_LONG_SHARE):]
    return path.removeprefix(_LONG)


def top_name(path):
    """What a chosen folder is called; a whole drive by its letter."""
    path = os.path.abspath(path)
    return os.path.basename(path) or os.path.splitdrive(path)[0].strip("\\/:") or "ClipCascade"


class Names:
    """The names in one folder: every one safe on every system, and none that Windows takes for another one."""

    def __init__(self):
        self._numbers = {}  # Name in lower case: the number to try next when it comes again.

    def add(self, name):
        """The name to use for this one. Raises ValueError for one that could lead somewhere else."""
        # A name that begins with a dot stays as it is. The rules for single files would call .gitignore _file.gitignore.
        rest = name.lstrip(".")
        dots = name[:len(name) - len(rest)] if rest else ""
        clean = sanitize_os_filename(rest or name)
        if dots:
            clean = dots + _truncate_utf8_filename(clean, max(1, MAX_FILENAME_BYTES - len(dots)))
        if clean.lower() not in self._numbers:
            self._numbers[clean.lower()] = 1
            return clean
        while True:
            number = self._numbers[clean.lower()]
            self._numbers[clean.lower()] += 1
            another = saving.numbered(clean, number)
            if another.lower() not in self._numbers:
                self._numbers[another.lower()] = 1
                return another


# Sending --------------------------------------------------------------------

class Selection:
    """The files in what was chosen, as they will be offered."""

    def __init__(self):
        self.paths = []  # Where they are here.
        self.files = []  # (path for the other device, size) in the same order.
        self.names = []  # Of the chosen folders that have something in them.
        self.total = 0
        self.list_bytes = 0
        self.skipped = 0  # Links, and what cannot be read.

    def add(self, path, name, size):
        name_bytes = len(name.encode())
        if name_bytes > MAX_PATH_BYTES:
            raise TransferError("too_deep")
        self.list_bytes += name_bytes + len(str(size)) + _ENTRY_BYTES
        if len(self.files) == MAX_FILES or self.list_bytes > MAX_LIST_BYTES:
            raise TransferError("too_many")
        self.paths.append(path)
        self.files.append((name, size))
        self.total += size


def collect(chosen, counted=lambda number: None, open_each=True):
    """Look through files and folders. Takes a while, so not on a thread that draws.

    `counted` hears again and again how many there are so far; what it raises ends the search.
    With `open_each`, files that cannot be opened are left out now instead of ending the transfer later.
    """
    found, names = Selection(), Names()
    for path in chosen:
        if os.path.isdir(path):
            name = names.add(saving.without_odd_characters(top_name(path)))
            before = len(found.files)
            _look_through(found, extended(path), name, counted, open_each)
            if len(found.files) > before:
                found.names.append(name)
        else:
            try:
                size = os.path.getsize(path)
            except OSError as error:
                raise TransferError("unreadable", os.path.basename(path)) from error
            found.add(path, names.add(saving.without_odd_characters(os.path.basename(path))), size)
        counted(len(found.files))
    if not found.files:
        raise TransferError("empty")
    return found


def _look_through(found, top, top_path, counted, open_each):
    waiting = [(top, top_path, 1)]
    while waiting:
        folder, path, depth = waiting.pop()
        try:
            with os.scandir(folder) as listing:
                entries = sorted(listing, key=lambda entry: entry.name)
        except OSError:
            found.skipped += 1
            continue
        names, folders = Names(), []
        for entry in entries:
            if entry.name.lower() in _LEFT_OUT:
                continue
            try:
                if entry.is_symlink() or entry.is_junction():
                    found.skipped += 1
                elif entry.is_dir(follow_symlinks=False):
                    if depth == MAX_PARTS - 1 and _holds_a_file(entry.path):
                        raise TransferError("too_deep")
                    if depth < MAX_PARTS - 1:
                        folders.append(entry)
                elif not entry.is_file(follow_symlinks=False):
                    found.skipped += 1  # A device or a pipe, which may never end.
                else:
                    size = _size_when_opened(entry.path) if open_each else entry.stat().st_size
                    found.add(entry.path, f"{path}/{names.add(saving.without_odd_characters(entry.name))}", size)
                    if len(found.files) % 250 == 0:
                        counted(len(found.files))
            except OSError:
                found.skipped += 1
        # The names of folders are free only now, so that files keep theirs.
        waiting += reversed([
            (entry.path, f"{path}/{names.add(saving.without_odd_characters(entry.name))}", depth + 1)
            for entry in folders])
        counted(len(found.files))


def _holds_a_file(folder):
    return any(files for _, _, files in os.walk(folder))


def _size_when_opened(path):
    # Windows tells an old size for a file that is being written, or that has two names.
    with open(path, "rb", buffering=0) as stream:
        return os.fstat(stream.fileno()).st_size


# Receiving ------------------------------------------------------------------

def split_path(path):
    """The parts of a path from another device; None when it breaks a rule."""
    if not isinstance(path, str):
        return None
    parts = path.split("/")
    if len(parts) > MAX_PARTS or any(is_dangerous_filename(part) for part in parts):
        return None  # Empty, "." and ".." too, a drive, and characters that hide something.
    if len(path.encode()) > MAX_PATH_BYTES or not unicodedata.is_normalized("NFC", path):
        return None
    return parts


def check_list(entries, total):
    """The files another device lists, as (path, size). Raises when anything about them is wrong."""
    files, names, folders, size_of_all = [], set(), set(), 0
    for entry in entries:
        path, size = entry if isinstance(entry, list) and len(entry) == 2 else (None, None)
        parts, size = split_path(path), parse_safe_integral(size)
        name = path.lower() if parts else None
        if parts is None or size is None or name in names:
            raise TransferError("damaged")
        names.add(name)
        end = name.rfind("/")
        while end > 0 and (folder := name[:end]) not in folders:
            folders.add(folder)
            end = name.rfind("/", 0, end)
        files.append((path, size))
        size_of_all += size
    if size_of_all != total or not names.isdisjoint(folders):
        raise TransferError("damaged")
    return files


def _is_link(path):
    return os.path.islink(path) or os.path.isjunction(path)


class _Folder:
    def __init__(self, path):
        self.path = path
        self.children = {}  # Name from the other device: _Folder.
        self.names = Names()


class Places:
    """Gives every received file its place inside of folders that are made for this transfer alone."""

    def __init__(self, root, files):
        self._root = _Folder(extended(root))
        self._shown_root = root
        tops = {path.partition("/")[0] if "/" in path else None for path, _ in files}
        self._only = tops.pop() if len(tops) == 1 else None

    @property
    def shown(self):
        """The folder to open for what has arrived: its own, when there is exactly one."""
        only = self._root.children.get(self._only)
        return self._shown_root if only is None else plain(only.path)

    def find(self, path):
        """The folder and name for a file. Makes the folder when it is the first one in there."""
        *parents, name = path.split("/")
        folder = self._root
        try:
            for part in parents:
                folder = self._enter(folder, part)
            # Beside the folders, a free name is looked for when the file is complete.
            return folder.path, (folder.names if parents else Names()).add(name)
        except OSError as error:
            raise TransferError(saving.reason_of(error)) from error
        except ValueError as error:
            raise TransferError("damaged") from error

    @staticmethod
    def _enter(parent, part):
        child = parent.children.get(part)
        if child is None:
            while True:
                path = os.path.join(parent.path, parent.names.add(part))
                try:
                    os.mkdir(path)  # Fails for everything that is there already, a link too.
                    break
                except FileExistsError:
                    continue  # Asked again, the name gets the next number.
            child = parent.children[part] = _Folder(path)
        elif _is_link(child.path):
            raise TransferError("folder")  # Somebody put it there meanwhile. It could lead anywhere.
        elif not stat.S_ISDIR(_mode(child.path)):
            os.mkdir(child.path)
        return child


def _mode(path):
    try:
        return os.lstat(path).st_mode
    except FileNotFoundError:
        return 0
