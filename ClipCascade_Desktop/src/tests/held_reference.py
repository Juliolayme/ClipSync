"""The calculations of docs/v1/HELD.md, sections 1 and 2, written from the text alone.

scripts/v1/held_vectors.py makes docs/v1/held_vectors.json with it. The apps and the page must not use it: they are
checked against its numbers. Everything is held in memory here, which an app must not do. Needs pycryptodome.
"""
import hashlib
import hmac
import json
import struct

from Crypto.PublicKey import ECC

from keys_reference import hkdf, seal, unseal

PIECE = 1 << 20
OVERHEAD = 28  # Nonce and tag of a record.
MOST_LIST_BYTES = 4 << 20
MOST_FILES = 20_000
MOST_NOTE_BYTES = 2_900
CONTENT, DEVICE, LINK, INBOX = (
    b"clipcascade held v1", b"clipcascade held note v1", b"clipcascade link v1", b"clipcascade inbox v1")


class Refused(ValueError):
    """With the word of the vectors: length, changed, list, sum."""


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


# Content ---------------------------------------------------------------------

def records_of(plain_bytes):
    return (plain_bytes + PIECE - 1) // PIECE


def held_bytes(plain_bytes):
    return plain_bytes + OVERHEAD * records_of(plain_bytes)


def _aad(number, last):
    return CONTENT + struct.pack(">QB", number, last)


def seal_plain(key, plain, nonces):
    """The records of these bytes. `nonces` gives one for each."""
    count = records_of(len(plain))
    return [seal(key, next(nonces), _aad(number, number == count - 1), plain[number * PIECE:(number + 1) * PIECE])
            for number in range(count)]


def plain_of(files):
    """`files`: (path, content)."""
    listed = compact([[path, len(content)] for path, content in files])
    return struct.pack(">I", len(listed)) + listed + b"".join(content for _, content in files)


def open_records(key, records, plain_bytes):
    """What was sealed. Raises Refused."""
    count = records_of(plain_bytes)
    if len(records) != count or sum(map(len, records)) != held_bytes(plain_bytes) or any(
            len(record) != PIECE + OVERHEAD for record in records[:-1]):
        raise Refused("length")
    try:
        return b"".join(unseal(key, _aad(number, number == count - 1), record)
                        for number, record in enumerate(records))
    except ValueError:
        raise Refused("changed") from None


def read_plain(plain):
    """[(path, content)]. Leaves out the rules for paths, which next3_vectors.json has. Raises Refused."""
    length = struct.unpack(">I", plain[:4])[0] if len(plain) >= 4 else 0
    if not 0 < length <= min(MOST_LIST_BYTES, len(plain) - 4):
        raise Refused("list")
    try:
        entries = json.loads(plain[4:4 + length].decode())
        if not isinstance(entries, list) or not 1 <= len(entries) <= MOST_FILES:
            raise ValueError
        for path, size in entries:
            if not isinstance(path, str) or type(size) is not int or not 0 <= size < 2 ** 53:
                raise ValueError
    except (ValueError, TypeError):
        raise Refused("list") from None
    if 4 + length + sum(size for _, size in entries) != len(plain):
        raise Refused("sum")
    files, at = [], 4 + length
    for path, size in entries:
        files.append((path, plain[at:at + size]))
        at += size
    return files


# Notes -----------------------------------------------------------------------

def _device(account_key, parcel, to):
    return hkdf(account_key, DEVICE.decode()), DEVICE + parcel + b"\0" + to.encode()


def _link(secret, parcel):
    return hkdf(secret, LINK.decode()), LINK + parcel


def seal_device_note(account_key, parcel, to, note, nonce):
    key, aad = _device(account_key, parcel, to)
    return seal(key, nonce, aad, compact(note))


def open_device_note(account_key, parcel, to, sealed):
    key, aad = _device(account_key, parcel, to)
    return json.loads(unseal(key, aad, sealed))


def seal_link_note(secret, parcel, note, nonce):
    key, aad = _link(secret, parcel)
    return seal(key, nonce, aad, compact(note))


def open_link_note(secret, parcel, sealed):
    key, aad = _link(secret, parcel)
    return json.loads(unseal(key, aad, sealed))


def key_pair(number):
    """For tests: the pair with this private number."""
    pair = ECC.construct(curve="P-256", d=number)
    return pair, public_bytes(pair)


def public_bytes(pair):
    return b"\x04" + pair.pointQ.x.to_bytes(32) + pair.pointQ.y.to_bytes(32)


def _public(point):
    if len(point) != 65 or point[0] != 4:
        raise ValueError("not a point")
    return ECC.construct(curve="P-256", point_x=int.from_bytes(point[1:33]), point_y=int.from_bytes(point[33:]))


def _inbox(own, other, visitor_point, owner_point, parcel, inbox):
    shared = (_public(other).pointQ * own.d).x.to_bytes(32)
    # The info has bytes in it that are no text, so hkdf() of keys_reference.py does not fit.
    secret = hmac.new(bytes(32), shared, hashlib.sha256).digest()
    key = hmac.new(secret, INBOX + visitor_point + owner_point + b"\x01", hashlib.sha256).digest()
    return key, INBOX + parcel + inbox


def seal_inbox_note(visitor, owner_point, parcel, inbox, note, nonce):
    point = public_bytes(visitor)
    key, aad = _inbox(visitor, owner_point, point, owner_point, parcel, inbox)
    return point + seal(key, nonce, aad, compact(note))


def open_inbox_note(owner, parcel, inbox, sealed):
    key, aad = _inbox(owner, sealed[:65], sealed[:65], public_bytes(owner), parcel, inbox)
    return json.loads(unseal(key, aad, sealed[65:]))

