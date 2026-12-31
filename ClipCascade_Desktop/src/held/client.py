"""The requests of docs/v1/HELD.md, section 4. Records go out and come in one at a time, however many a request has."""
import http.cookiejar
import logging
import re

import requests

from account.client import AccountClient, LoginEnded, NoAnswer
from held.content import record_bytes, records_of
from utils import login_errors
from utils.login_errors import LoginFailure
from utils.request_manager import RequestManager

URL = "/held"
MOST_RECORDS = 8
QUICK_SEC, SLOW_SEC = 2, 20  # A request that took less lets the next one be larger, one that took more smaller.
SLICE = 64 * 1024  # Each has the whole time limit, so a slow line is enough.
UPLOAD_TIMEOUT = (10, 120)  # Much can still be on its way when the last byte has been handed over.
STATES = ("coming", "ready", "saved", "unreadable", "damaged", "declined", "expired", "signedOut")


class Refused(Exception):
    """The server said no and why: one of the words of HELD.md. `more` is what it said besides."""

    def __init__(self, reason, more):
        super().__init__(reason)
        self.reason, self.more = reason, more

    def number(self, name):
        value = self.more.get(name)
        return value if type(value) is int and value >= 0 else None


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
        self.used_up = False  # Whether the server had traffic left for the account when it gave the last list.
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
        """What the server has for this device and from it, and how much the account has there."""
        found = self._object(self._ask("GET", URL))
        self.used_up = "usedUp" in found
        for_me = [parcel for parcel in self._parcels(found, "forMe") if parcel.get("kind") == "device"]
        mine = [parcel for parcel in self._parcels(found, "mine") if parcel.get("kind") == "device"
                and parcel.get("state") in STATES and isinstance(parcel.get("to"), str)]
        return for_me, mine

    def _parcels(self, found, name):
        parcels = found.get(name)
        if not isinstance(parcels, list):
            raise self._failure(login_errors.UNKNOWN, "(not a list)")
        return [
            parcel for parcel in parcels
            if isinstance(parcel, dict) and isinstance(parcel.get("note"), str) and isinstance(parcel.get("id"), str)
            and re.fullmatch("[A-Za-z0-9_-]{22}", parcel["id"])
            and all(type(parcel.get(field)) is int and parcel[field] >= 0 for field in ("plainBytes", "secondsLeft"))]

    def create(self, parcel, to, note, plain_bytes):
        """Returns how many records are there. More than none when the server has heard this before."""
        return self._received(self._ask("POST", URL, json={
            "id": parcel, "kind": "device", "to": to, "note": note, "plainBytes": plain_bytes}))

    def _received(self, answer):
        received = self._object(answer).get("received")
        if type(received) is not int or received < 0:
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
