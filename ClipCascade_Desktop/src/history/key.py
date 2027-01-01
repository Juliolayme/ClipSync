"""Open the history with a key kept in the OS credential store.

The key does not depend on how the login is stored. Without a usable
credential store, history stays in memory and nothing is written to disk.
"""
import base64
import logging
import os
import secrets
import shutil
import sqlite3
import time

from history.store import HistoryStore, UnsupportedVersion, WrongKey
from utils import secret_storage
from utils.private_file import is_own_file

# A service of its own: some backends rewrite the entries of a service while
# adding one, and the login may be saved at the same moment.
SERVICE = "ClipCascade History"
KEY_NAME = "history-key-v1"
_SIDE_FILES = ("-journal", "-wal", "-shm")
_ASIDE = ".unreadable-"


def _decode_key(value):
    try:
        key = base64.b64decode(value, validate=True)
    except ValueError:
        return None
    return key if len(key) == 32 else None


def _read_key(name, service=None):
    """Return the saved value or None; raise when the store cannot answer."""
    for delay in (1, 2, None):
        try:
            return secret_storage.backend().get_password(service or SERVICE, name)
        except Exception as error:
            if delay is None or not secret_storage.is_service_unavailable(error):
                raise
            time.sleep(delay)


def _create_key(name, service=None):
    key = secrets.token_bytes(32)
    value = base64.b64encode(key).decode("ascii")
    store = secret_storage.backend()
    store.set_password(service or SERVICE, name, value)
    if store.get_password(service or SERVICE, name) != value:
        raise RuntimeError("Credential store did not retain the key")
    return key


def _move_aside(path, what="Clipboard history"):
    """Keep a file nobody can read under another name instead of deleting it."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for attempt in range(100):
        target = f"{path}{_ASIDE}{stamp}" + (f"-{attempt}" if attempt else "")
        if not os.path.exists(target):
            break
    os.rename(path, target)
    for suffix in _SIDE_FILES:
        if os.path.exists(path + suffix):
            os.rename(path + suffix, target + suffix)
    logging.warning("%s could not be read and was set aside as %s", what, os.path.basename(target))


def saved_files(path, old_path=None, in_use=False):
    """Every file the history has on disk, without the one that is open while `in_use`.

    `old_path` lies in the program folder. There, files can belong to another
    account of this computer; those are left out.
    """
    found = []
    for base in filter(None, (path, old_path)):
        folder, name = os.path.split(base)
        try:
            entries = sorted(os.listdir(folder))
        except OSError:
            continue
        own = () if in_use and base == path else (name, *(name + suffix for suffix in _SIDE_FILES))
        for entry in entries:
            file = os.path.join(folder, entry)
            try:
                if (entry in own or entry.startswith(name + _ASIDE)) and (base == path or is_own_file(file)):
                    found.append(file)
            except Exception as error:  # pywin32 has an error class of its own.
                logging.warning("Could not see whose history file %s is (%s)", entry, type(error).__name__)
    return found


def delete_files(files):
    """Return False if one of them is still there."""
    deleted = True
    for file in files:
        try:
            os.remove(file)
        except FileNotFoundError:
            pass
        except OSError as error:
            deleted = False
            logging.error("Could not delete %s (%s)", os.path.basename(file), type(error).__name__)
    return deleted


def _bring_over(old_path, path, key, clock):
    """Move the file from where earlier versions kept it, if it is this user's.

    With several accounts, those versions set the file of the previous account
    aside each time, so the newest one that opens with this key is looked for.
    """
    files = [file for file in saved_files(old_path) if not file.endswith(_SIDE_FILES)]
    for file in sorted(files, key=lambda file: (file != old_path, -os.path.getmtime(file))):
        try:
            if not os.path.getsize(file):
                continue
            HistoryStore(file, key, clock).close()
        except (WrongKey, UnsupportedVersion, sqlite3.Error, OSError):
            continue
        # A copy gets the permissions of the new folder, and works across drives.
        temporary = f"{path}{_ASIDE}moving"
        shutil.copyfile(file, temporary)
        os.replace(temporary, path)
        delete_files([file])
        logging.info("Clipboard history moved to the folder of this user")
        return


def usable_key(path, key_name, service=None, what="Clipboard history"):
    """(key, whether it was there before). Raises when the credential store cannot be used: the file is then left alone."""
    value = _read_key(key_name, service)
    key = None if value is None else _decode_key(value)
    if key is None:
        # Save the new key first: if that fails, the old file stays put.
        key = _create_key(key_name, service)
        if os.path.exists(path) and os.path.getsize(path) > 0:
            _move_aside(path, what)
    return key, value is not None


def open_or_begin_anew(open_file, path, what="Clipboard history"):
    """`open_file()`, if need be once more after setting aside what nobody can read."""
    try:
        return open_file()
    except (WrongKey, sqlite3.DatabaseError) as error:
        # OperationalError means a locked file or a full disk, not a damaged file.
        if isinstance(error, sqlite3.OperationalError):
            raise
        _move_aside(path, what)
        return open_file()


def open_history(path, key_name=KEY_NAME, clock=time.time, old_path=None):
    """Return (store, persistent). Never raises for a missing or locked credential store."""
    try:
        key, was_there = usable_key(path, key_name)
    except Exception as error:
        # Locked, denied or absent. The key may still exist, so leave any file alone.
        logging.warning(
            "No usable credential store (%s); clipboard history is kept in memory only", type(error).__name__)
        return HistoryStore(None, secrets.token_bytes(32), clock), False
    try:
        if was_there and old_path and not os.path.exists(path):
            _bring_over(old_path, path, key, clock)
        return open_or_begin_anew(lambda: HistoryStore(path, key, clock), path), True
    except (OSError, sqlite3.Error, UnsupportedVersion) as error:
        logging.warning(
            "Clipboard history file cannot be used (%s); history is kept in memory only", type(error).__name__)
        return HistoryStore(None, key, clock), False
