"""Open the history with a key kept in the OS credential store.

The key does not depend on how the login is stored. Without a usable
credential store, history stays in memory and nothing is written to disk.
"""
import base64
import logging
import os
import secrets
import sqlite3
import time

from history.store import HistoryStore, UnsupportedVersion, WrongKey
from utils import secret_storage

# A service of its own: some backends rewrite the entries of a service while
# adding one, and the login may be saved at the same moment.
SERVICE = "ClipCascade History"
KEY_NAME = "history-key-v1"
_SIDE_FILES = ("-journal", "-wal", "-shm")


def _decode_key(value):
    try:
        key = base64.b64decode(value, validate=True)
    except ValueError:
        return None
    return key if len(key) == 32 else None


def _read_key(name):
    """Return the saved value or None; raise when the store cannot answer."""
    for delay in (1, 2, None):
        try:
            return secret_storage.backend().get_password(SERVICE, name)
        except Exception as error:
            if delay is None or not secret_storage.is_service_unavailable(error):
                raise
            time.sleep(delay)


def _create_key(name):
    key = secrets.token_bytes(32)
    value = base64.b64encode(key).decode("ascii")
    store = secret_storage.backend()
    store.set_password(SERVICE, name, value)
    if store.get_password(SERVICE, name) != value:
        raise RuntimeError("Credential store did not retain the history key")
    return key


def _move_aside(path):
    """Keep a file nobody can read under another name instead of deleting it."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for attempt in range(100):
        target = f"{path}.unreadable-{stamp}" + (f"-{attempt}" if attempt else "")
        if not os.path.exists(target):
            break
    os.rename(path, target)
    for suffix in _SIDE_FILES:
        if os.path.exists(path + suffix):
            os.rename(path + suffix, target + suffix)
    logging.warning("Clipboard history could not be read and was set aside as %s", os.path.basename(target))


def open_history(path, key_name=KEY_NAME, clock=time.time):
    """Return (store, persistent). Never raises for a missing or locked credential store."""
    try:
        value = _read_key(key_name)
        key = None if value is None else _decode_key(value)
        if key is None:
            # Save the new key first: if that fails, the old file stays put.
            key = _create_key(key_name)
            if os.path.exists(path) and os.path.getsize(path) > 0:
                _move_aside(path)
    except Exception as error:
        # Locked, denied or absent. The key may still exist, so leave any file alone.
        logging.warning(
            "No usable credential store (%s); clipboard history is kept in memory only", type(error).__name__)
        return HistoryStore(None, secrets.token_bytes(32), clock), False
    try:
        try:
            return HistoryStore(path, key, clock), True
        except (WrongKey, sqlite3.DatabaseError) as error:
            # OperationalError means a locked file or a full disk, not a damaged file.
            if isinstance(error, sqlite3.OperationalError):
                raise
            _move_aside(path)
            return HistoryStore(path, key, clock), True
    except (OSError, sqlite3.Error, UnsupportedVersion) as error:
        logging.warning(
            "Clipboard history file cannot be used (%s); history is kept in memory only", type(error).__name__)
        return HistoryStore(None, key, clock), False
