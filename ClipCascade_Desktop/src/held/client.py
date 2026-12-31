"""The requests of docs/v1/HELD.md, sections 4 and 6, that a signed-in device makes.

Records go out and come in one at a time, however many a request has.
"""
import http.cookiejar
import logging
import re
from dataclasses import dataclass

import requests

from account.client import AccountClient, LoginEnded, NoAnswer
from held.content import record_bytes, records_of
from utils import login_errors
from utils.login_errors import LoginFailure
from utils.request_manager import RequestManager

URL, INBOXES_URL = "/held", "/inboxes"
MOST_RECORDS = 8
QUICK_SEC, SLOW_SEC = 2, 20  # A request that took less lets the next one be larger, one that took more smaller.
SLICE = 64 * 1024  # Each has the whole time limit, so a slow line is enough.
UPLOAD_TIMEOUT = (10, 120)  # Much can still be on its way when the last byte has been handed over.
STATES = ("coming", "ready", "saved", "unreadable", "damaged", "declined", "expired", "signedOut", "usedUp")


def _is_id(value):
    return isinstance(value, str) and bool(re.fullmatch("[A-Za-z0-9_-]{22}", value))


def _is_number(value):
    return type(value) is int and value >= 0


class Refused(Exception):
    """The server said no and why: one of the words of HELD.md. `more` is what it said besides."""

    def __init__(self, reason, more):
        super().__init__(reason)
        self.reason, self.more = reason, more

    def number(self, name):
        value = self.more.get(name)
        return value if _is_number(value) else None


@dataclass(frozen=True)
class Listed:
    """What the server has, as it lists it."""
    for_me: list  # Parcels that wait for this device, also those from people with a link.
    mine: list  # Those that this device has sent to others.
    links: list  # The rest is of the whole account.
    inboxes: list
    used_up: str | None = None  # "day" or "month" while no more may pass through the server.


class Pace:
    """How many records the next request takes."""

    def __init__(self):
        self.records = 1

    def took(self, seconds):
        if seconds < QUICK_SEC:
            self.records = min(MOST_RECORDS, self.records * 2)
        elif seconds > SLOW_SEC:
            self.broke()

    def broke(self):
        """A request counts only as a whole, so on a bad line a smaller one is more likely to get through."""
        self.records = max(1, self.records // 2)


class _Body:
    """Something to send whose size is known, made while it is sent, and anew for another try."""

    def __init__(self, size, chunks):
        self._size, self._chunks = size, chunks

    def __len__(self):
        return self._size

    def __iter__(self):
        return self._chunks()


class HeldClient(AccountClient):
    """For one thread. Raises Refused, NoAnswer and LoginEnded."""

    def __init__(self, config):
        super().__init__(config)
        self._http = requests.Session()
        # The cookie of the login goes along by hand, and none that a server sets may take its place.
        self._http.cookies.set_policy(http.cookiejar.DefaultCookiePolicy(allowed_domains=[]))

    def _failure(self, kind, detail, **values):
        logging.info("No useful answer about files that the server keeps: %s %s", kind, detail)
        return NoAnswer(LoginFailure(kind, **values))

    def _ask(self, method, path, **options):
        for anew in (False, True):
            headers = {} if method == "GET" else {"X-CSRF-TOKEN": self._token(anew)}
            answer = self._request(method, path, headers=headers, **options)
            if 200 <= answer.status_code < 300:
                return answer
            found = self._object(answer)
            if isinstance(found.get("reason"), str):
                raise Refused(found["reason"], found)
            if answer.status_code != 403 and not self._asks_to_sign_in(answer):
                raise self._unclear(path, answer)
        raise LoginEnded

    def list(self):
        found = self._object(self._ask("GET", URL))
        mine = [parcel for parcel in self._parcels(found, "mine") if parcel.get("state") in STATES]
        return Listed(
            for_me=[parcel for parcel in self._parcels(found, "forMe") if parcel.get("kind") == "device"
                    or parcel.get("kind") == "inbox" and _is_id(parcel.get("inbox"))],
            mine=[parcel for parcel in mine if parcel.get("kind") == "device" and isinstance(parcel.get("to"), str)],
            links=[parcel for parcel in mine if parcel.get("kind") == "link"
                   and all(_is_number(parcel.get(field, 0)) for field in ("downloads", "downloadsLeft"))],
            inboxes=self._rows(found, "inboxes", "secondsLeft", "mostBytes", "usedBytes", "waiting"),
            used_up=found.get("usedUp") if found.get("usedUp") in ("day", "month") else None)

    def _rows(self, found, name, *numbers):
        rows = found.get(name)
        if not isinstance(rows, list):
            raise self._failure(login_errors.UNKNOWN, "(not a list)")
        return [row for row in rows if isinstance(row, dict) and _is_id(row.get("id"))
                and all(_is_number(row.get(field)) for field in numbers)]

    def _parcels(self, found, name):
        return [parcel for parcel in self._rows(found, name, "plainBytes", "secondsLeft")
                if isinstance(parcel.get("note"), str)]

    def create(self, parcel, to, note, plain_bytes):
        """Returns how many records are there. More than none when the server has heard this before."""
        return self._received(self._ask("POST", URL, json={
            "id": parcel, "kind": "device", "to": to, "note": note, "plainBytes": plain_bytes}))

    def create_link(self, parcel, note, plain_bytes, seconds, downloads):
        """The same for a link. `downloads` is 0 when nobody counts them."""
        return self._received(self._ask("POST", URL, json={
            "id": parcel, "kind": "link", "note": note, "plainBytes": plain_bytes, "seconds": seconds,
            "downloads": downloads}))

    def _received(self, answer):
        received = self._object(answer).get("received")
        if not _is_number(received):
            raise self._failure(login_errors.UNKNOWN, "(no number of records)")
        return received

    def put(self, parcel, number, size, chunks):
        """Records from this number on. `chunks()` gives their bytes, `size` in all. Returns how many are there now."""
        return self._received(self._ask(
            "PUT", f"{URL}/{parcel}/records/{number}", data=_Body(size, chunks), timeout=UPLOAD_TIMEOUT))

    def records(self, parcel, number, count, plain_bytes):
        """Gives each record from this number on as soon as it is whole. At least one, or it raises."""
        answer = self._ask("GET", f"{URL}/{parcel}/records/{number}?count={count}", stream=True)
        end, record = records_of(plain_bytes), bytearray()
        first = number
        try:
            for chunk in answer.iter_content(SLICE):
                record += chunk
                while number < end and len(record) >= (size := record_bytes(plain_bytes, number)):
                    yield bytes(record[:size])
                    del record[:size]
                    number += 1
        except requests.RequestException as error:
            raise self._failure(login_errors.UNREACHABLE, f"({type(error).__name__})") from None
        finally:
            answer.close()
        if record or number == first:
            raise self._failure(login_errors.UNKNOWN, "(half a record)")

    def ready(self, parcel):
        self._ask("POST", f"{URL}/{parcel}/ready")

    def taken(self, parcel, result):
        self._ask("POST", f"{URL}/{parcel}/taken", json={"result": result})

    def delete(self, parcel):
        self._ask("DELETE", f"{URL}/{parcel}")

    def create_inbox(self, inbox, seconds, most_bytes):
        self._ask("POST", INBOXES_URL, json={"id": inbox, "seconds": seconds, "mostBytes": most_bytes})

    def delete_inbox(self, inbox):
        self._ask("DELETE", f"{INBOXES_URL}/{inbox}")
