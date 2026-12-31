"""Somebody without an account who was given a link of the phone (docs/v1/HELD.md, section 6), with the calculations of
held_reference.py. What the browser does has checks of its own in ClipCascade_Server/web-tests. The server is the real one.
"""
import os

import requests
from Crypto.PublicKey import ECC

from held_peer import b64u, ref, unb64u


class LinkVisitor:
    """The way through localhost is the same on this computer as on the phone."""

    def __init__(self, link):
        address, secret = link.split("#")
        self.server, self.page = address.rsplit("/", 1)
        version, self.id, key = secret.split(",")
        if version != "1" or self.page not in ("get", "give"):
            raise ValueError("Not a link")
        self.key = unb64u(key)

    def _ask(self, method, path, ticket=None, data=None, **more):
        headers = {"X-Ticket": ticket} if ticket else {}
        if data is not None:
            headers["Content-Type"] = "application/octet-stream"
        return requests.request(method, f"{self.server}/open/{path}", headers=headers, data=data, timeout=60, **more)

    def _done(self, *args, **more):
        answer = self._ask(*args, **more)
        answer.raise_for_status()
        return answer

    def is_gone(self):
        return self._ask("GET", f"{'links' if self.page == 'get' else 'inboxes'}/{self.id}").status_code == 404

    def load(self):
        """The note and {path: bytes}."""
        shown = self._done("GET", f"links/{self.id}").json()
        note = ref.open_link_note(self.key, unb64u(self.id), unb64u(shown["note"]))
        ticket = self._done("POST", f"links/{self.id}/downloads").json()["ticket"]
        records = [self._done("GET", f"links/{self.id}/records/{number}?count=1", ticket).content
                   for number in range(ref.records_of(shown["plainBytes"]))]
        self._done("DELETE", f"links/{self.id}/downloads", ticket)
        return note, dict(ref.read_plain(ref.open_records(unb64u(note["key"]), records, shown["plainBytes"])))

    def send(self, files, name, sender, folders=0):
        """`files`: {path: bytes}."""
        parcel, key, visitor = os.urandom(16), os.urandom(32), ECC.generate(curve="P-256")
        plain = ref.plain_of(list(files.items()))
        note = {"v": 1, "key": b64u(key), "name": name, "count": len(files), "folders": folders,
                "bytes": sum(map(len, files.values())), "from": sender}
        ticket = self._done("POST", f"inboxes/{self.id}/parcels", json={
            "id": b64u(parcel), "plainBytes": len(plain),
            "note": b64u(ref.seal_inbox_note(visitor, self.key, parcel, unb64u(self.id), note, os.urandom(12)))}).json()["ticket"]
        records = ref.seal_plain(key, plain, iter(lambda: os.urandom(12), None))
        path = f"inboxes/{self.id}/parcels/{b64u(parcel)}"
        for at in range(0, len(records), 8):
            self._done("PUT", f"{path}/records/{at}", ticket, data=b"".join(records[at:at + 8]))
        self._done("POST", f"{path}/ready", ticket)
