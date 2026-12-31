"""What the receiver of a parcel needs first, sealed for it alone (docs/v1/HELD.md, section 2)."""
import json

from Crypto.Random import get_random_bytes

from account.keys import NONCE_BYTES, b64u, seal, unb64u, unseal
from files import folders
from files.crypto import compact_json, derive_key
from files.saving import without_odd_characters
from files.signaling import clean_name
from utils.binary_protocol import MAX_FILENAME_BYTES, _truncate_utf8_filename, parse_safe_integral

_DEVICE = b"clipcascade held note v1"


def account_key(config):
    """What the devices of an account share, or None with encryption off."""
    if config.data.get("accountKey"):
        return unb64u(config.data["accountKey"], 32)
    return config.data["hashed_password"] if config.data["cipher_enabled"] else None


def write(content_key, name, count, folder_count, size, sender):
    """The note as bytes, not sealed yet."""
    return compact_json({
        "v": 1, "key": b64u(content_key), "name": _truncate_utf8_filename(name, MAX_FILENAME_BYTES), "count": count,
        "folders": folder_count, "bytes": size, "from": sender}).encode()


def read(plain):
    """The note with `key` as bytes and names that can be shown. Raises ValueError."""
    try:
        note = json.loads(plain.decode())
        if type(note["v"]) is not int or note["v"] != 1:
            raise ValueError("Another version")
        count, folder_count, size = (parse_safe_integral(note[field]) for field in ("count", "folders", "bytes"))
        if not count or count > folders.MAX_FILES or folder_count is None or size is None:
            raise ValueError("Numbers that make no sense")
        return {"key": unb64u(note["key"], 32), "name": folders.Names().add(without_odd_characters(note["name"])),
                "count": count, "folders": folder_count, "bytes": size, "from": clean_name(note["from"])}
    except (KeyError, TypeError, RecursionError) as error:
        raise ValueError("Not a note") from error


def _device(key, parcel, to):
    return derive_key(key, b"", _DEVICE), _DEVICE + unb64u(parcel, 16) + b"\0" + to.encode("ascii")


def seal_for_device(key, parcel, to, plain, nonce=None):
    """For the device with the id `to`. `key` is the account's."""
    note_key, aad = _device(key, parcel, to)
    return b64u(seal(note_key, nonce or get_random_bytes(NONCE_BYTES), aad, plain))


def open_for_device(key, parcel, to, sealed):
    """The bytes of the note. Raises ValueError when it was made with another key, or for another device or parcel."""
    note_key, aad = _device(key, parcel, to)
    return unseal(note_key, aad, unb64u(sealed))
