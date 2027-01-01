"""Writes docs/v1/held_vectors.json, the numbers that the apps and the pages must agree on for docs/v1/HELD.md.

    python scripts/v1/held_vectors.py            # writes the file
    python scripts/v1/held_vectors.py --check    # fails when the file says something else

Needs pycryptodome. Contents of more than one record are described by a rule instead of being written out.
"""
import hashlib
import json
import pathlib
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ClipCascade_Desktop" / "src" / "tests"))

import held_reference as ref  # noqa: E402
from keys_reference import b64u  # noqa: E402

TARGET = ROOT / "docs" / "v1" / "held_vectors.json"


def run(start, length):
    return bytes((start + step) % 256 for step in range(length))


def nonces(start):
    while True:
        yield run(start, 12)
        start += 12


def changed(data, place):
    return data[:place] + bytes([data[place] ^ 1]) + data[place + 1:]


def pattern(length):
    """Byte i is (i * 31 + i // 256) mod 256."""
    return bytes((i * 31 + (i >> 8)) & 255 for i in range(length))


KEY = run(10, 32)
ACCOUNT_KEY, OTHER_KEY, SECRET = run(100, 32), run(150, 32), run(200, 32)
PARCEL, OTHER_PARCEL, INBOX = run(1, 16), run(2, 16), run(33, 16)
TO, OTHER_TO = b64u(run(65, 16)), b64u(run(66, 16))
NOTE = {"v": 1, "key": b64u(KEY), "name": "Ảnh Đà Lạt", "count": 12, "folders": 1, "bytes": 81234567, "from": "Máy của Lan"}


def sizes():
    for plain in (5, ref.PIECE - 1, ref.PIECE, ref.PIECE + 1, 3 * ref.PIECE, 2 ** 31 + 7, 2 ** 40):
        yield {"plainBytes": plain, "records": ref.records_of(plain), "heldBytes": ref.held_bytes(plain)}


def contents():
    for name, files in (
        ("one short file", [("a.txt", b"xin ch\xc3\xa0o")]),
        ("an empty file, folders, names with marks", [
            ("trống.txt", b""), ("Ảnh Đà Lạt/Ngày 1/a.jpg", run(0, 40)), ("Ảnh Đà Lạt/b.jpg", run(9, 3))]),
    ):
        plain = ref.plain_of(files)
        records = ref.seal_plain(KEY, plain, nonces(7))
        assert ref.read_plain(ref.open_records(KEY, records, len(plain))) == files
        yield {"name": name, "files": [[path, b64u(content)] for path, content in files], "key": b64u(KEY),
               "firstNonce": b64u(run(7, 12)), "plain": b64u(plain), "records": [b64u(record) for record in records]}


def large():
    """Three records; the file's bytes follow the rule of pattern()."""
    content = pattern(2 * ref.PIECE + 1000)
    plain = ref.plain_of([("lớn.bin", content)])
    records = ref.seal_plain(KEY, plain, nonces(7))
    return {"path": "lớn.bin", "size": len(content), "contentSha256": hashlib.sha256(content).hexdigest(),
            "key": b64u(KEY), "nonces": [b64u(record[:12]) for record in records], "plainBytes": len(plain),
            "recordSha256": [hashlib.sha256(record).hexdigest() for record in records]}


def bad_records():
    content = pattern(2 * ref.PIECE)
    plain = ref.plain_of([("a", content)])
    good = ref.seal_plain(KEY, plain, nonces(7))
    small = ref.seal_plain(KEY, ref.plain_of([("a.txt", b"abc")]), nonces(7))[0]
    size = len(ref.plain_of([("a.txt", b"abc")]))
    for name, record, number, last in (
        ("as it should be", small, 0, True),
        ("a byte of the content changed", changed(small, 20), 0, True),
        ("the nonce changed", changed(small, 0), 0, True),
        ("the tag changed", changed(small, len(small) - 1), 0, True),
        ("in another place", small, 1, True),
        ("the end was cut off, so this is not the last one", small, 0, False),
    ):
        yield {"name": name, "key": b64u(KEY), "record": b64u(record), "n": number, "last": last,
               "opens": name == "as it should be"}
    # The same with whole lists of records, for the reference itself.
    for records, plain_bytes in (([good[1], good[0], good[2]], len(plain)), (good[:2], len(plain)),
                                 (good[:2], 2 * ref.PIECE), ([small + b"\0"], size)):
        try:
            ref.open_records(KEY, records, plain_bytes)
        except ref.Refused:
            continue
        raise AssertionError("Opened what it should not")


def bad_plains():
    def listed(text, rest=b"", length=None):
        text = text.encode() if isinstance(text, str) else text
        return struct.pack(">I", len(text) if length is None else length) + text + rest

    for name, plain in (
        ("no list", listed("")), ("the list is longer than everything", listed("[]", length=900)),
        ("more than 4 MiB of list", listed("[]", length=(4 << 20) + 1)),
        ("no files", listed("[]")), ("not JSON", listed("[[")), ("no list but an object", listed('{"a":1}')),
        ("half a letter", listed(b'[["\xc3",0]]')),
        ("a size below 0", listed('[["a",-1]]')), ("a size that is no number", listed('[["a","1"]]', b"x")),
        ("a size with a fraction", listed('[["a",1.5]]', b"xx")), ("true as a size", listed('[["a",true]]', b"x")),
        ("three things in an entry", listed('[["a",1,1]]', b"x")), ("no path", listed("[[1,1]]", b"x")),
        ("too few bytes", listed('[["a",2]]', b"x")), ("too many bytes", listed('[["a",1]]', b"xx")),
    ):
        try:
            ref.read_plain(plain)
        except ref.Refused as reason:
            yield {"name": name, "plain": b64u(plain), "why": str(reason)}
        else:
            raise AssertionError(name)


def notes():
    text = ref.compact(NOTE).decode()
    device = ref.seal_device_note(ACCOUNT_KEY, PARCEL, TO, NOTE, run(7, 12))
    link = ref.seal_link_note(SECRET, PARCEL, NOTE, run(7, 12))
    owner, owner_point = ref.key_pair(int.from_bytes(run(50, 32)))
    visitor, _ = ref.key_pair(int.from_bytes(run(90, 32)))
    inbox = ref.seal_inbox_note(visitor, owner_point, PARCEL, INBOX, NOTE, run(7, 12))
    assert ref.open_device_note(ACCOUNT_KEY, PARCEL, TO, device) == NOTE
    assert ref.open_link_note(SECRET, PARCEL, link) == NOTE
    assert ref.open_inbox_note(owner, PARCEL, INBOX, inbox) == NOTE
    off_curve = changed(inbox, 64)
    return {
        "json": text, "nonce": b64u(run(7, 12)),
        "device": {"accountKey": b64u(ACCOUNT_KEY), "id": b64u(PARCEL), "to": TO, "note": b64u(device), "bad": [
            {"name": "another account key", "accountKey": b64u(OTHER_KEY), "id": b64u(PARCEL), "to": TO, "note": b64u(device)},
            {"name": "another parcel", "accountKey": b64u(ACCOUNT_KEY), "id": b64u(OTHER_PARCEL), "to": TO, "note": b64u(device)},
            {"name": "another device", "accountKey": b64u(ACCOUNT_KEY), "id": b64u(PARCEL), "to": OTHER_TO, "note": b64u(device)},
            {"name": "changed", "accountKey": b64u(ACCOUNT_KEY), "id": b64u(PARCEL), "to": TO, "note": b64u(changed(device, 30))},
            {"name": "shorter than nonce and tag", "accountKey": b64u(ACCOUNT_KEY), "id": b64u(PARCEL), "to": TO, "note": b64u(device[:20])},
        ]},
        "link": {"secret": b64u(SECRET), "id": b64u(PARCEL), "note": b64u(link), "bad": [
            {"name": "another secret", "secret": b64u(OTHER_KEY), "id": b64u(PARCEL), "note": b64u(link)},
            {"name": "another parcel", "secret": b64u(SECRET), "id": b64u(OTHER_PARCEL), "note": b64u(link)},
            {"name": "the note of a device", "secret": b64u(SECRET), "id": b64u(PARCEL), "note": b64u(device)},
        ]},
        "inbox": {"private": b64u(run(50, 32)), "public": b64u(owner_point), "id": b64u(PARCEL), "inbox": b64u(INBOX),
                  "visitorPrivate": b64u(run(90, 32)), "note": b64u(inbox), "bad": [
            {"name": "another inbox", "private": b64u(run(50, 32)), "id": b64u(PARCEL), "inbox": b64u(OTHER_PARCEL), "note": b64u(inbox)},
            {"name": "another owner", "private": b64u(run(51, 32)), "id": b64u(PARCEL), "inbox": b64u(INBOX), "note": b64u(inbox)},
            {"name": "a key that is not on the curve", "private": b64u(run(50, 32)), "id": b64u(PARCEL), "inbox": b64u(INBOX), "note": b64u(off_curve)},
            {"name": "shorter than a key", "private": b64u(run(50, 32)), "id": b64u(PARCEL), "inbox": b64u(INBOX), "note": b64u(inbox[:60])},
        ]},
    }


def text():
    return json.dumps({
        "about": "docs/v1/HELD.md, sections 1 and 2. Made by scripts/v1/held_vectors.py. Bytes are b64u. Byte i of the "
                 "large file is (i * 31 + floor(i / 256)) mod 256.",
        "sizes": list(sizes()), "contents": list(contents()), "large": large(), "badRecords": list(bad_records()),
        "badPlains": list(bad_plains()), "notes": notes(),
    }, ensure_ascii=False, indent=1) + "\n"


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(0 if TARGET.read_text(encoding="utf-8") == text() else "docs/v1/held_vectors.json is not up to date")
    TARGET.write_text(text(), encoding="utf-8", newline="\n")
