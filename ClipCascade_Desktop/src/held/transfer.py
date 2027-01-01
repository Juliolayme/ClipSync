"""Files that go through the server's keeping: on their way there, waiting there, and coming from there.

They stand in the same list as those that go from device to device, so they are transfers as in files/transfer.py,
with requests in place of a connection. See docs/v1/HELD.md, sections 5 and 6.
"""
import logging
import os
import time

from Crypto.Random import get_random_bytes

from account.client import LoginEnded, NoAnswer
from account.keys import b64u
from files import folders, saving
from files.errors import TransferError
from files.transfer import COUNTING, ENDED, LOST_GRACE_SEC, MOVING, PAUSED, Transfer
from held import content, notes
from held.client import SLICE, Pace, Refused

HELD, CANCELLING = "held", "cancelling"  # Phases of what waits on the server.
KEEP_TRYING_SEC = 600  # How long an upload goes on without getting anything through.
TRY_AGAIN_SEC = (1, 3, 6, 12, 30)  # Sooner when there is news about the connection.
BUSY_SEC = 2
# Why the server does not take or give files, as keys under "files_end.".
REFUSALS = {
    "full": "held_full", "tooLarge": "held_too_large", "serverFull": "held_server_full", "tooMany": "held_too_many",
    "off": "held_off", "noDevice": "held_signed_out", "cannotTake": "held_cannot_take", "gone": "held_gone"}


# The same words said of a link.
LINK_REFUSALS = {**REFUSALS, "off": "link_off", "tooLarge": "link_too_large"}
NOBODY = {"id": "", "name": "", "kind": ""}


def reason_of(refused, refusals=REFUSALS):
    if refused.reason == "usedUp":
        return "held_used_up_month" if refused.more.get("until") == "month" else "held_used_up_day"
    return refusals.get(refused.reason, "held_failed")


class _Held(Transfer):
    needs_server = needs_name = False  # The connection between the devices has no part in it.
    means = "held"  # Or "link", for and from people without an account.

    def __init__(self, held, device, parcel, **known):
        super().__init__(held.files, device, parcel, None, None, **known)
        self.held = held
        self.way = self.means
        self.used = None  # What lay there already, when that was too much.

    def snapshot(self):
        return {**super().snapshot(), "held": True, "limit": self.held.limit, "used": self.used}


class _Moving(_Held):
    """What sending and receiving have in common."""

    def __init__(self, held, device, parcel, **known):
        super().__init__(held, device, parcel, **known)
        self.client = held.new_client()
        self._pace = Pace()
        self._broken = 0  # Tries in a row that brought nothing.

    def _fail(self, error):
        if isinstance(error, LoginEnded):
            self.end("signed_out")
        else:
            super()._fail(error)

    def _went_on(self):
        self._broken = 0
        if self.phase != MOVING:
            self._set_phase(MOVING)

    def _wait_for_news(self, seconds):
        news = self._news
        self._wait_for(lambda: self._news != news, seconds)

    def _wait_after_break(self, until=None):
        """Wait a little before the next try, less when the connection to the server changes."""
        self._broken += 1
        if self._broken == 1:
            logging.info("Files that the server keeps, %s: no answer after %d of %d bytes", self.direction, self.done, self.total)
        with self._condition:
            self._rate_samples.clear()
        seconds = TRY_AGAIN_SEC[min(self._broken, len(TRY_AGAIN_SEC)) - 1]
        if self.phase != PAUSED:
            self._set_phase(PAUSED)
        self._wait_for_news(seconds if until is None else min(seconds, max(0, until - time.monotonic())))


class Upload(_Moving):
    """To the server, for a device that is off. It becomes a Kept once everything is there."""
    direction = "send"
    refusals = REFUSALS

    def __init__(self, held, device, chosen):
        directories = list(filter(os.path.isdir, chosen))
        super().__init__(
            held, device, b64u(get_random_bytes(16)), count=len(chosen), total=0, folder_count=len(directories),
            name=folders.top_name(directories[0]) if directories else os.path.basename(chosen[0]))
        self._chosen = chosen
        self._source = None
        self._key = get_random_bytes(32)
        self._asked = self._said_ready = False  # What the server may have heard.
        self._is_there = False  # Whole, and the server knows it.
        self.kept = None

    def _work(self):
        self._look_through()
        there = None  # Records that the server has. None while that is not known.
        while not self._is_there:
            try:
                if there is None:
                    there = self._begin() if not self._asked else self._find_place()
                    self._show_done(there * content.PIECE)
                    if not self._broken:
                        self._went_on()
                elif there < self._records:
                    there = self._send_records(there)
                else:
                    self._said_ready = True
                    self.client.ready(self.id)
                    self._check_ended()
                    self._is_there = True
                    self._leave_there()
            except Refused as refused:
                if refused.reason == "busy":
                    self._check_time_left()
                    self._wait_for(lambda: False, BUSY_SEC)
                elif refused.reason in ("other", "gone") and self._asked:
                    there = None
                    self._wait_or_give_up()
                else:
                    self.used = refused.number("usedBytes")
                    raise TransferError(reason_of(refused, self.refusals)) from None
            except NoAnswer:
                there = None
                self._pace.broke()
                self._wait_or_give_up()

    def _look_through(self):
        def counted(number):
            self._check_ended()
            self.count = number
            self.hub.changed(progress=True)

        self._set_phase(COUNTING)
        found = folders.collect(self._chosen, counted)
        self.count, self.total, self.skipped = len(found.files), found.total, found.skipped
        self.folder_count, self.name = len(found.names), found.names[0] if found.names else found.files[0][0]
        self._source = content.Source(found.files, found.paths)
        self._records = content.records_of(self._source.plain_bytes)

    def _begin(self):
        # The same words each time, so the server knows them again when its answer got lost.
        self._note = self._seal(notes.write(
            self._key, self.name, self.count, self.folder_count, self.total, self.hub.device_name))
        self._asked = True
        return min(self._records, self._create())

    def _seal(self, note):
        return notes.seal_for_device(self.held.key, self.id, self.device["id"], note)

    def _create(self):
        """Returns how many records the server has."""
        return self.client.create(self.id, self.device["id"], self._note, self._source.plain_bytes)

    @staticmethod
    def _those_like_this(listed):
        return listed.mine

    def _leave_there(self):
        self.kept = self.held.keep(self)
        if self.reason is not None:  # Cancelled in this very moment.
            self.kept.cancel()

    def _find_place(self):
        """After a break: where the server is."""
        found = next((parcel for parcel in self._those_like_this(self.client.list()) if parcel["id"] == self.id), None)
        if found is None:
            return min(self._records, self._create())  # It has not heard of it, or has thrown it away meanwhile.
        if found["state"] == "coming":
            return min(self._records, found.get("received", 0))
        if found["state"] == "signedOut":
            raise TransferError("held_signed_out")
        if not self._said_ready:
            raise TransferError("held_failed")
        return self._records  # It was ready, only the word of it was lost. Saying it again does no harm.

    def _send_records(self, there):
        count = min(self._pace.records, self._records - there)
        size = sum(content.record_bytes(self._source.plain_bytes, number) for number in range(there, there + count))
        started = time.monotonic()
        received = self.client.put(self.id, there, size, lambda: self._sealed(there, count))
        self._pace.took(time.monotonic() - started)
        self._paused_until = 0
        self._went_on()
        return min(self._records, received)

    def _sealed(self, first, count):
        for number in range(first, first + count):
            record = memoryview(content.seal_piece(
                self._key, number, number == self._records - 1, self._source.piece(number),
                get_random_bytes(12)))
            for start in range(0, len(record), SLICE):
                self._check_ended()
                yield record[start:start + SLICE]
                self._show_done(number * content.PIECE + start)

    def _show_done(self, plain_bytes):
        self.finished_files, done = self._source.done(plain_bytes)
        self._advance(done)

    def _check_time_left(self):
        if not self._paused_until:
            self._paused_until = time.monotonic() + KEEP_TRYING_SEC
        if time.monotonic() >= self._paused_until:
            raise TransferError("held_failed")

    def _wait_or_give_up(self):
        self._check_time_left()
        self._wait_after_break(self._paused_until)

    def _clean_up(self):
        if self._source is not None:
            self._source.close()
        if self._asked and not self._is_there:
            try:
                self.client.delete(self.id)
            except (NoAnswer, Refused, LoginEnded):
                pass  # With the next list, or by itself within the hour.

    def _let_go(self):
        super()._let_go()
        self._source = self._chosen = None

    def snapshot(self):
        return super().snapshot() if self.kept is None else self.kept.snapshot()


class LinkUpload(Upload):
    """For whoever gets the link. Where that is and how long it works, held/links.py knows."""
    means = "link"
    refusals = LINK_REFUSALS

    def __init__(self, held, chosen, seconds, downloads):
        super().__init__(held, NOBODY, chosen)
        self.seconds, self.downloads = seconds, downloads
        self._link_secret = b64u(get_random_bytes(32))

    def _seal(self, note):
        self.held.links.remember(self, self._link_secret)  # Before anything is there that only this secret opens.
        return notes.seal_for_link(self._link_secret, self.id, note)

    def _create(self):
        return self.client.create_link(self.id, self._note, self._source.plain_bytes, self.seconds, self.downloads)

    @staticmethod
    def _those_like_this(listed):
        return listed.links

    def _leave_there(self):
        self.held.links.is_there(self.id)
        if self.reason is not None:  # Cancelled in this very moment.
            self.held.links.delete(self.id)

    def _clean_up(self):
        super()._clean_up()
        if not self._is_there:
            self.held.links.forget(self.id)

    def snapshot(self):
        said = super().snapshot()
        return {**said, "limit": self.held.room("linkBytes")} if self.reason == "link_too_large" else said


class Kept(_Held):
    """Waits on the server for its device. Nothing runs here: the list of the server says what becomes of it."""
    direction = "send"

    def __init__(self, held, device, parcel, seconds_left, **known):
        super().__init__(held, device, parcel, **known)
        self.phase, self.done = HELD, self.total
        self.known_at = time.monotonic()
        self.still(seconds_left)

    def still(self, seconds_left):
        self.until = time.monotonic() + seconds_left

    @property
    def cancelling(self):
        return self.phase == CANCELLING

    def end(self, reason, tell=True):
        """It goes on when this app is closed or signed out."""

    def become(self, reason, quietly=False):
        super().end(reason, tell=False)
        self.phase = ENDED
        if not quietly:
            self.hub.transfer_ended(self)

    def cancel(self):
        """Only the server can: the device may have taken it a moment ago."""
        if self.reason is None:
            self._set_phase(CANCELLING)
            self.held.look()

    def forget(self):
        self.held.forget(self.id)

    def snapshot(self):
        return {**super().snapshot(), "waits": max(0, self.until - time.monotonic()) if self.reason is None else None,
                "on": self.held.is_on(self.device["id"])}


class Download(_Moving):
    """What was sent while this device was off, or with a link from here."""
    direction = "receive"

    def __init__(self, held, sender, parcel, note, plain_bytes, seconds_left, root, means="held"):
        self.means = means
        super().__init__(
            held, {**NOBODY, "name": sender}, parcel, count=note["count"], total=note["bytes"],
            name=note["name"], folder_count=note["folders"])
        self._note, self._plain_bytes, self._root = note, plain_bytes, root
        self._until = time.monotonic() + seconds_left
        self._target = None
        self._wrong = None  # The record that did not open.
        self.held_back = False  # By the person here.
        self.declined = False

    @property
    def folder(self):
        target = self._target
        return target.folder if target is not None else self._root

    def cancel(self):
        self.declined = True
        super().cancel()

    def _work(self):
        self._set_phase(MOVING)
        saving.prepare_folder(self._root, self._plain_bytes)
        self._target = content.Target(
            self._root, self._plain_bytes, stranger_said=self._note if self.means == "link" else None)
        there, records = 0, content.records_of(self._plain_bytes)
        while there < records:
            self._wait_while_held_back()
            started, count = time.monotonic(), min(self._pace.records, records - there)
            try:
                for record in self.client.records(self.id, there, count, self._plain_bytes):
                    self._check_ended()
                    if not self._take(there, there == records - 1, record):
                        break
                    there += 1
                self._pace.took(time.monotonic() - started)
            except Refused as refused:
                # The word that this device was signed out can come just after.
                self._wait_for(lambda: False, BUSY_SEC if refused.reason == "busy" else LOST_GRACE_SEC)
                if refused.reason != "busy":
                    raise TransferError(reason_of(refused)) from None
            except NoAnswer:
                if time.monotonic() > self._until:
                    raise TransferError("held_gone") from None
                self._pace.broke()
                self._wait_after_break()

    def _wait_while_held_back(self):
        if self.means == "link" or not self.held.holds_back:
            return  # What came with a link, the person has asked for.
        self.held_back = True
        self._set_phase(PAUSED)
        while self.held.holds_back:
            self._wait_for_news(None)
        self.held_back = False
        self._set_phase(MOVING)

    def _take(self, number, last, record):
        """Returns False when it has to be fetched once more."""
        try:
            piece = content.open_record(self._note["key"], number, last, record)
        except ValueError:
            if self._wrong == number:
                raise TransferError("damaged") from None
            self._wrong = number
            return False
        target = self._target
        knew = target.files is not None
        target.take(piece)
        if target.files is not None and not knew:
            # What the list says counts, whatever the note said.
            tops = list(dict.fromkeys(path.partition("/")[0] for path, _ in target.files if "/" in path))
            self.count, self.total = len(target.files), sum(size for _, size in target.files)
            self.folder_count, self.name = len(tops), tops[0] if tops else target.files[0][0]
        self.finished_files = target.finished
        self._went_on()
        self._advance(target.done)
        return True

    def _clean_up(self):
        if self._target is not None:
            self._target.discard()

    def _let_go(self):
        super()._let_go()
        self._root, self._target = self.folder, None

    def snapshot(self):
        return {**super().snapshot(), "waits": None, "held_back": self.held_back}
