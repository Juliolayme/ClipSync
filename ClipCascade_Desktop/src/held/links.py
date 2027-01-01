"""The links of the account, as whoever owns them sees them. See docs/v1/HELD.md, section 6.

A link to download lies on the server like a parcel, and a receive link is an inbox there. Both belong to the
account, but only the device that made one has the secret that stands in it (held/link_book.py). Part of the
HeldService, whose threads ask the server.
"""
import ipaddress
import math
import os
import threading
import time
from urllib.parse import urlsplit

from Crypto.Random import get_random_bytes

from account.client import LoginEnded, NoAnswer
from account.keys import b64u
from held import notes
from held.client import Refused
from held.transfer import LINK_REFUSALS, LinkUpload, reason_of
from utils.share_page import server_address

LINK, INBOX = "link", "inbox"
ENDS = ("expired", "usedUp")
KEEP_OTHERS_SEC = 30 * 86_400  # What belongs to another account of this computer stays so long after its time.
INBOX_REFUSALS = {**LINK_REFUSALS, "tooMany": "link_too_many"}


def is_here_only(address):
    """Whether nobody but this computer reaches a server at this address."""
    host = urlsplit(address).hostname or ""
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


class Links:
    def __init__(self, held, config, book):
        self._held, self._config, self._book = held, config, book
        self._lock = threading.Lock()  # Guards what follows.
        self._rows = []  # What the server has, as the window shows it.
        self._used_up = None  # "day" or "month" while nothing more may pass through the server.
        self._ended = {}  # Id: the same for those that are over and whose end the person has not seen.
        self._deleting = {}  # Id: its kind, until the server has heard of it.
        # Id: since when the server knows it, of those made since the start of the app. A list from before says nothing.
        self._known_since = {}

    # What is possible -----------------------------------------------------------------

    @property
    def address(self):
        return server_address(self._config.data["server_url"])

    @property
    def refusal(self):
        """Why no link can be made, as a key under "files_end."; None when it can."""
        held = self._held.files.signals.held
        if held is None:
            return "link_old_server"
        if not held["accountBytes"]:
            return "held_off"
        if held.get("links") is not True:
            return "link_off"
        return None if self.address.startswith("https://") or is_here_only(self.address) else "link_http"

    def snapshot(self):
        now = time.time()
        with self._lock:
            rows = [{**row, "state": "deleting"} if row["id"] in self._deleting else row for row in self._rows]
            rows += self._ended.values()
        return {"refusal": self.refusal, "most": self._held.room("inboxBytes"), "is_kept": self._book.is_kept,
                "used_up": self._used_up, "rows": [{**row, "left": max(0, row["until"] - now)} for row in rows]}

    def open_book(self):
        """The person looks at the links. If need be the computer may ask to unlock its credential store."""
        self._book.open()

    # Links to download -----------------------------------------------------------------

    def send(self, paths, seconds, downloads):
        """Queue files and folders for a link. Returns its id, and why there is none as a key under "files_end."."""
        if self.refusal is not None:
            return {"id": None, "reason": self.refusal}
        if not all(os.path.isdir(path) or os.path.isfile(path) for path in paths):
            return {"id": None, "reason": "unreadable"}
        upload = LinkUpload(self._held, list(paths), seconds, downloads)
        self._held.queue(upload)
        return {"id": upload.id, "reason": None}

    def remember(self, upload, secret):
        """Before the server hears of it."""
        self._put(upload.id, LINK, secret, upload.seconds, name=upload.name, count=upload.count,
                  folders=upload.folder_count, size=upload.total)

    def is_there(self, link):
        self._change(link, is_there=True, until=time.time() + self._book.get(link)["seconds"])
        self._held.look()

    def forget(self, link):
        self._known_since.pop(link, None)
        self._book.drop(link)

    def _put(self, link, kind, secret, seconds, **more):
        """Returns False when only this run of the app knows it."""
        self._known_since[link] = math.inf
        return self._book.put(link, {
            "kind": kind, "secret": secret, "address": self.address, "account": self._account, "seconds": seconds,
            "until": time.time() + seconds, "is_there": False, **more})

    def _change(self, link, **values):
        self._known_since[link] = time.monotonic()
        self._book.put(link, {**self._book.get(link), **values})

    @property
    def _account(self):
        return [self.address, self._config.data.get("username", "")]

    # Links with which others send files ---------------------------------------------------

    def create_inbox(self, seconds, most_bytes):
        """Waits for the server. Returns the same as send()."""
        if self.refusal is not None:
            return {"id": None, "reason": self.refusal}
        inbox = b64u(get_random_bytes(16))
        if not self._put(inbox, INBOX, notes.new_private_key(), seconds):
            self.forget(inbox)  # What comes could not be opened any more after a new start.
            return {"id": None, "reason": "link_not_kept"}
        client = self._held.new_client()
        for is_last in (False, True):
            try:
                client.create_inbox(inbox, seconds, most_bytes)
                break
            except NoAnswer:
                if is_last:  # If it is there all the same, the next list says so.
                    self._known_since[inbox] = time.monotonic()
                    self._held.look()
                    return {"id": None, "reason": "link_no_answer"}
            except LoginEnded:
                self.forget(inbox)
                return {"id": None, "reason": "signed_out"}
            except Refused as refused:
                self.forget(inbox)
                return {"id": None, "reason": reason_of(refused, INBOX_REFUSALS)}
        self._change(inbox, is_there=True)
        self._held.look()
        return {"id": inbox, "reason": None}

    def forget_inboxes(self):
        """This computer is signed out, and with that they end."""
        for link, entry in self._book.entries().items():
            if entry["kind"] == INBOX and entry["account"] == self._account:
                self.forget(link)

    def note(self, parcel):
        """What somebody has written for this device. None while its key is out of reach. Raises ValueError."""
        entry = self._book.get(parcel["inbox"])
        if entry is None:
            if not self._book.is_kept:
                return None
            raise ValueError("Not a link from here")
        return notes.read(notes.open_for_inbox(entry["secret"], parcel["id"], parcel["inbox"], parcel["note"]))

    # Both -------------------------------------------------------------------------------

    def shown(self, link):
        """The link itself, and until when it works. None when that is not known here, or it is over."""
        entry = self._book.get(link)
        if entry is None or not entry["is_there"] or link in self._ended or link in self._deleting:
            return None
        end = entry["secret"] if entry["kind"] == LINK else notes.public_key(entry["secret"])
        page = "get" if entry["kind"] == LINK else "give"
        return {"id": link, "kind": entry["kind"], "text": f"{entry['address']}/{page}#1,{link},{end}",
                "until": entry["until"], "here_only": is_here_only(entry["address"]), "is_kept": self._book.is_kept}

    def delete(self, link):
        """For good, whoever has it. Returns at once."""
        with self._lock:
            row = next((row for row in self._rows if row["id"] == link), {"kind": LINK})
            self._deleting[link] = row["kind"]
        self._held.files.changed()
        self._held.look()

    def delete_all(self):
        with self._lock:
            self._deleting.update((row["id"], row["kind"]) for row in self._rows)
        self._held.files.changed()
        self._held.look()

    def seen(self, links):
        """The person has read how these ended."""
        for link in links:
            with self._lock:
                row = self._ended.pop(link, None)
                if row is None:
                    continue
                if row["own"]:  # For the others it stays there until they have seen it too.
                    self._deleting[link] = row["kind"]
            if row["own"]:
                self.forget(link)
            if row["state"] in ENDS:
                self._held.has_told(link, row["state"])
        self._held.look()

    # What the server says, on the thread that asks it ----------------------------------------

    def say_deleted(self, client, ask):
        for link, kind in list(self._deleting.items()):
            ask(client.delete if kind == LINK else client.delete_inbox, link)
            self.forget(link)
            with self._lock:
                self._rows = [row for row in self._rows if row["id"] != link]
                del self._deleting[link]

    def take(self, listed, started):
        """`started` is the time before the question."""
        if self._book.is_kept:  # Otherwise it was tried, and is again when the person comes back to it.
            self._book.open()
        self._delete_leftovers(listed.links)
        rows = [self._row(LINK, parcel) for parcel in listed.links] + [self._row(INBOX, inbox) for inbox in listed.inboxes]
        ended = [row for row in rows if row["state"] in ENDS and not self._held.is_told(row["id"])]
        ended += self._look_for_lost_ones({row["id"] for row in rows}, started)
        with self._lock:
            self._rows, self._used_up = [row for row in rows if row["state"] == "ready"], listed.used_up
            self._ended.update((row["id"], row) for row in ended)

    def _delete_leftovers(self, links):
        """What the last end of the app has left half done."""
        for parcel in links:
            link = parcel["id"]
            if parcel["state"] == "coming" and self._book.get(link) is not None and link not in self._known_since:
                self._deleting[link] = LINK
                self._held.look()

    def _look_for_lost_ones(self, listed, started):
        """The rows of those that this device has made and the server does not list any more."""
        lost = []
        for link, entry in self._book.entries().items():
            is_own = entry["account"] == self._account
            if link in listed:
                if not is_own:  # The user has another name now, or the server another address.
                    self._book.put(link, {**entry, "account": self._account, "address": self.address})
            elif not is_own:
                if entry["until"] + KEEP_OTHERS_SEC < time.time():
                    self.forget(link)
            elif self._known_since.get(link, 0) >= started:
                pass  # Newer than the list.
            elif entry["is_there"]:
                lost.append(self._lost(link, entry))
            else:
                self.forget(link)  # The server has never heard of it.
        return lost

    def _row(self, kind, found):
        entry = self._book.get(found["id"]) or {}
        row = {"id": found["id"], "kind": kind, "own": bool(entry), "until": time.time() + found["secondsLeft"],
               "state": "ready"}
        if kind == INBOX:
            return {**row, "mine": found.get("mine") is True, "most": found["mostBytes"], "used": found["usedBytes"],
                    "waiting": found["waiting"]}
        return {**row, "state": found["state"], "name": entry.get("name"), "count": entry.get("count", 1),
                "folders": entry.get("folders", 0), "size": entry.get("size", found["plainBytes"]),
                "downloads": found.get("downloads", 0), "downloads_left": found.get("downloadsLeft", 0)}

    @staticmethod
    def _lost(link, entry):
        return {"id": link, "kind": entry["kind"], "own": True, "mine": True, "until": entry["until"],
                "state": "expired" if entry["until"] <= time.time() else "lost",
                "name": entry.get("name"), "count": entry.get("count", 1), "folders": entry.get("folders", 0)}

    def signed_out(self):
        """What is on the screen belongs to the login that has ended."""
        with self._lock:
            self._rows, self._ended = [], {}
