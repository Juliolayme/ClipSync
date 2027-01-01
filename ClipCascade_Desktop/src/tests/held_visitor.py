"""Somebody without an account, as the pages /get and /give of the real server work (docs/v1/HELD.md, section 6).

    files = Visitor(server).download(link)                   # {path: content}, `server` being a FakeHeldServer
    Visitor(server).send(link, {"a.txt": b"abc"}, "Hoa")     # The id of what waits now
"""
import base64
import itertools
import os

import held_reference as reference


def _bytes(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _text(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Visitor:
    def __init__(self, server):
        self.server = server
        self.note = None  # What the last link has told.

    def _read(self, link, page):
        address, _, rest = link.partition("#")
        version, link_id, secret = rest.split(",")
        assert (address, version) == (f"{self.server.url}/{page}", "1"), address
        return link_id, _bytes(secret)

    def download(self, link):
        link_id, secret = self._read(link, "get")
        parcel = self.server.download(link_id)
        self.note = reference.open_link_note(secret, _bytes(link_id), _bytes(parcel.asked["note"]))
        plain = reference.open_records(_bytes(self.note["key"]), parcel.records, parcel.plain_bytes)
        self.server.is_downloaded(parcel)
        return dict(reference.read_plain(plain))

    def send(self, link, files, sender="", **lies):
        """`lies` go into the note in place of what is true."""
        inbox, point = self._read(link, "give")
        parcel, key = os.urandom(16), os.urandom(32)
        plain = reference.plain_of(list(files.items()))
        first = next(iter(files))
        note = {"v": 1, "key": _text(key), "name": first.partition("/")[0], "count": len(files),
                "folders": len({path.partition("/")[0] for path in files if "/" in path}),
                "bytes": sum(map(len, files.values())), "from": sender, **lies}
        pair, _ = reference.key_pair(int.from_bytes(os.urandom(31)) + 1)
        self.server.leave(
            inbox, _text(parcel), _text(reference.seal_inbox_note(pair, point, parcel, _bytes(inbox), note, os.urandom(12))),
            len(plain), reference.seal_plain(key, plain, (os.urandom(12) for _ in itertools.count())))
        return _text(parcel)
