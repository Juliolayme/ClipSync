"""Use the platform credential store without selecting a plaintext backend."""

import json
import logging
import sys
import time

SERVICE = "ClipCascade"

# Windows Credential Manager refuses more than 2,560 bytes (1,280 UTF-16
# characters) in one entry. A longer login is split over several entries.
WINDOWS_ENTRY_CHARS = 1200

# How the sign-in is kept. The window shows the translated text in i18n.py (help_keyring).
STORAGE_HELP = (
    "On (default): saved login credentials are kept in Windows Credential Manager, macOS Keychain, "
    "or a Linux Secret Service keyring. "
    "This also protects saved session credentials and encryption keys; "
    "it does not change whether your password is remembered. "
    "A login that an earlier version kept in the DATA file is moved there once.\n\n"
    "Off: saved login credentials are kept in the local DATA file without encryption. "
    "Only your user account may open that file, but any program you run can read it.\n\n"
    "This choice is saved immediately. Turning it on moves the login the next time ClipCascade starts "
    "or you log in; turning it off takes effect after your next successful manual login. "
    "Closing the login form keeps the existing saved credentials in their current location.\n\n"
    "Linux: starting before OS login may leave the credential service unavailable. "
    "A locked keyring may show an unlock popup when a desktop session is available, "
    "including after automatic login.\n\n"
    "macOS: an updated app may ask you to allow Keychain access again. "
    "Allow access to continue using the saved login."
)


class StoreUnavailable(RuntimeError):
    """This computer has no credential store that can be used now. Nobody was asked and nobody refused."""


def is_service_unavailable(error):
    """Recognize availability failures, not evidence that startup is in progress."""
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if sys.platform == "win32" and getattr(error, "winerror", None) == 1312:
            return True  # ERROR_NO_SUCH_LOGON_SESSION
        if sys.platform.startswith("linux"):
            try:
                from secretstorage.exceptions import SecretServiceNotAvailableException
            except ImportError:
                pass
            else:
                if isinstance(error, SecretServiceNotAvailableException):
                    return True
            # keyring's priority check raises this without a chained exception.
            if isinstance(error, RuntimeError) and str(error) == (
                "The Secret Service daemon is neither running nor activatable through D-Bus"
            ):
                return True
        error = error.__cause__ or error.__context__
    return False


def get_password(ref):
    """Read a login saved by set_password, also one that was split. None when it is missing."""
    value = _read(ref)
    count = _part_count(value)
    if not count:
        return value
    parts = [_read(_part_name(ref, number)) for number in range(count)]
    if None in parts:
        raise RuntimeError("A part of the saved entry is missing")
    return "".join(parts)


def set_password(store, ref, value):
    """Save `value`, as several entries where one would be too small."""
    if sys.platform != "win32" or len(value) <= WINDOWS_ENTRY_CHARS:
        store.set_password(SERVICE, ref, value)
        return
    parts = [value[start:start + WINDOWS_ENTRY_CHARS] for start in range(0, len(value), WINDOWS_ENTRY_CHARS)]
    names = [_part_name(ref, number) for number in range(len(parts))]
    try:
        for name, part in zip(names, parts):
            store.set_password(SERVICE, name, part)
        # Last, so that a list of parts never points to a part that was not saved.
        store.set_password(SERVICE, ref, json.dumps({"parts": len(parts)}))
    except Exception:
        # Windows shows no access prompt, so clearing up cannot disturb anyone.
        for name in (ref, *names):
            try:
                store.delete_password(SERVICE, name)
            except Exception:
                pass  # Not saved yet.
        raise


def delete_password(store, ref):
    # Only Windows has split entries. Elsewhere, reading first could show another prompt.
    count = _part_count(store.get_password(SERVICE, ref)) if sys.platform == "win32" else 0
    store.delete_password(SERVICE, ref)
    for number in range(count):
        store.delete_password(SERVICE, _part_name(ref, number))


def _part_name(ref, number):
    return f"{ref}.{number}"


def _part_count(value):
    """How many entries a login was split over; 0 for an ordinary one."""
    try:
        content = json.loads(value)
    except (TypeError, ValueError):
        return 0
    count = content.get("parts") if isinstance(content, dict) and len(content) == 1 else None
    return count if type(count) is int and 0 < count < 1000 else 0


def _read(name):
    """Allow normal OS prompts; retry only recognized service availability errors."""
    delays = (1, 2)
    for attempt in range(len(delays) + 1):
        try:
            return backend().get_password(SERVICE, name)
        except Exception as error:
            if attempt == len(delays) or not is_service_unavailable(error):
                raise
            logging.info("Credential service unavailable; retrying saved credential access")
            time.sleep(delays[attempt])


def backend():
    try:
        if sys.platform == "darwin":
            from keyring.backends.macOS import Keyring
        elif sys.platform == "win32":
            from keyring.backends.Windows import WinVaultKeyring as Keyring
        else:
            from keyring.backends.SecretService import Keyring

        store = Keyring()
        usable = store.priority > 0
    except Exception as error:
        raise StoreUnavailable("Platform credential store is unavailable") from error
    if not usable:
        raise StoreUnavailable("Platform credential store is unavailable")
    return store
