"""Files that the server keeps for a device that is off, or for a link. See docs/v1/HELD.md.

    held = HeldService(config, files, pause, book)  # With files/service.py, whose list and window it shares.
    held.start(); held.stop()

One thread asks the server what is there, another one receives, and a third one sends: what waits for the network
here must not hold up files that go straight to another device.
"""
import logging
import os
import queue
import threading
import time

from account.client import LoginEnded, NoAnswer
from files import saving
from files.errors import TransferError
from files.signaling import READY, SIGN_IN
from held import notes
from held.client import HeldClient, Listed, Refused
from held.link_book import LinkBook
from held.links import Links
from held.transfer import Download, Kept, Upload
from i18n import t
from link import client as link
from utils.signed_in import SignedInClient

APPS = ("windows", "mac", "linux", "android", "computer")
REMEMBERED = 1000  # Ids in each of the two lists below.
# Two, because a server can make up any number of ends, and then give out again what was taken before.
TAKEN, TOLD = "held_over", "held_told"  # Settings: what became of parcels here, and what the person has heard of others.
WAITS = "waits"  # What the person has heard of something that came with a link.
RETRY_SEC = (3, 10, 30, 60)
# What became of a parcel, as a key under "files_end.".
ENDS = {"saved": "done", "unreadable": "held_unreadable", "damaged": "held_damaged", "declined": "cancelled_there",
        "expired": "held_expired", "signedOut": "held_signed_out"}


class HeldService:
    def __init__(self, config, files, pause=None, book=None, on_request=lambda request: None):
        """on_request(request) once for each time that somebody has sent files with a link, on a thread of its own."""
        self._config, self.files, self._pause, self._on_request = config, files, pause, on_request
        self.links = Links(self, config, book or LinkBook())
        self._client, self._signed_in = self.new_client(), SignedInClient(config)
        self._devices = []  # As the server lists the logins of the account.
        self._over = {name: dict(config.data.get(name) or ()) for name in (TAKEN, TOLD)}  # Id: what became of it.
        self._results = {}  # Id: what the server still has to hear about a parcel for this device.
        self._deleted = set()  # Ids of parcels from this device that the server still has to throw away.
        self._waiting = []  # Parcels for this device, as the server lists them.
        self._requests = {}  # Id: the note, of those among them that somebody with a link has sent.
        self._accepted = set()  # Ids of those that the person wants.
        self._put_off = set()  # Ids of those that could not be saved. Tried again on the next connection.
        self._told = {}  # Those whose person has heard why. Id: the reason, as a key under "files_end.".
        self._used_up = None  # "day" or "month" while the server had no traffic left for the account in its last list.
        self._download = None
        self._outbox = queue.SimpleQueue()
        self._known = None  # The connection, the devices on it and the setting when the server was asked last.
        self._stopped = False
        self._wake = threading.Event()
        self._condition = threading.Condition()  # Guards what the threads share.
        self._sender = threading.Thread(target=self._send_queued, name="HeldSend", daemon=True)
        self._threads = [threading.Thread(target=self._run, name="Held", daemon=True),
                         threading.Thread(target=self._receive, name="HeldReceive", daemon=True), self._sender]
        files.held = self
        files.add_listener(self._seen)
        if pause is not None:
            pause.add_listener(self._nudge)

    def start(self):
        for thread in self._threads:
            thread.start()

    def stop(self):
        """Before the FileService, which ends what is under way."""
        with self._condition:
            self._stopped = True
            self._condition.notify_all()
        self._outbox.put(None)
        self._wake.set()

    def new_client(self):
        return HeldClient(self._config)

    def look(self):
        """Ask the server what is there. Returns at once."""
        self._wake.set()

    def _seen(self):
        signals = self.files.signals
        known = (signals.state, signals.own_id, tuple(device["id"] for device in signals.devices),
                 self._config.data["receive_files"])
        with self._condition:
            before, self._known = self._known, known
            if before is not None and before[1] != known[1]:
                self._put_off.clear()
        if known != before:
            self._nudge()
            self.look()

    def _nudge(self):
        """Files may come now, or no longer."""
        with self._condition:
            self._condition.notify_all()
            download = self._download
        if download is not None:
            download.devices_changed()

    # What is possible -----------------------------------------------------------------

    @property
    def holds_back(self):
        """Whether the person here wants nothing to come now."""
        return self._pause is not None and self._pause.active or not self._config.data["receive_files"]

    @property
    def key(self):
        return notes.account_key(self._config)

    def room(self, name):
        """One of the limits of the server, docs/v1/HELD.md, section 3."""
        return (self.files.signals.held or {}).get(name, 0)

    @property
    def limit(self):
        return self.room("accountBytes")

    @property
    def refusal(self):
        """Why nothing can be sent to a device that is off, as a key under "files_end."; None when it can."""
        if self.files.signals.held is None:
            return "held_old_server"
        if not self.limit:
            return "held_off"
        return None if self.files.encrypts else "held_encryption"

    def snapshot(self):
        """The devices that are off, the last used first, and why nothing can be sent to any of them.

        `old`: this name and kind were used later by another login. Mostly it is the same machine, signed in
        anew since, and the old login never comes back.
        """
        refusal, later, off = self.refusal, set(), []
        for device in self._devices:  # This one comes first, then those that are on, then the last used.
            if device["kind"] not in APPS:
                continue
            looks = device["name"], device["kind"]
            if not device["connected"] and not device["current"]:
                off.append({
                    "id": device["id"], "name": self._name(device), "kind": device["kind"],
                    "held": device["held"] and refusal is None, "used": device["lastUsedAt"], "old": looks in later})
            later.add(looks)
        return {"refusal": refusal, "devices": off}

    def is_on(self, device_id):
        return any(device["id"] == device_id and device["connected"] for device in self._devices)

    @staticmethod
    def _name(device):
        return device["name"] or t(f"devices_unnamed.{device['kind'] if device['kind'] in APPS else 'unknown'}")

    # Sending ---------------------------------------------------------------------------

    def send(self, device_id, paths):
        """Queue files and folders for a device that is off. Returns None, or a key under "files_end."."""
        device = next((found for found in self._devices if found["id"] == device_id), None)
        if device is None:
            return "held_signed_out"
        if self.refusal is not None:
            return self.refusal
        if not all(os.path.isdir(path) or os.path.isfile(path) for path in paths):
            return "unreadable"
        self.queue(Upload(self, {"id": device_id, "name": self._name(device), "kind": ""}, list(paths)))
        return None

    def queue(self, upload):
        """It has its turn after what was to be sent before."""
        upload.thread = self._sender
        self.files.add(upload)
        self._outbox.put(upload)
        self.files.changed()

    def _send_queued(self):
        for upload in iter(self._outbox.get, None):
            upload.run()

    def keep(self, upload):
        """Everything is on the server. From now on its list says how it goes on."""
        kept = Kept(
            self, upload.device, upload.id, (self.files.signals.held or {}).get("hours", 24) * 3600, name=upload.name,
            count=upload.count, folder_count=upload.folder_count, total=upload.total)
        self.files.replace(upload, kept)
        return kept

    def forget(self, parcel):
        """The person has cleared this end from the list."""
        with self._condition:
            self._deleted.add(parcel)
        self.look()

    # Asking the server --------------------------------------------------------------------

    def _run(self):
        failures = 0
        while True:
            self._wake.wait(RETRY_SEC[min(failures, len(RETRY_SEC)) - 1] if failures else None)
            if self._stopped:
                return
            self._wake.clear()
            state = self.files.signals.state
            if state == SIGN_IN:
                self.files.drop([kept.id for kept in self._kept()])  # They belong to the login that has ended.
                self.links.signed_out()
                self._take_for_me([])
            if state != READY:
                failures = 0  # Begins anew with the connection.
                continue
            try:
                self._look()
                failures = 0
            except LoginEnded:
                failures = 0  # The connection for files finds that out too, and says it.
            except link.LinkError as error:
                # A server that is too old does not change by being asked again.
                failures = failures + 1 if error.reason not in (link.SIGN_IN, link.NEEDS_UPDATE) else 0
            except (NoAnswer, Refused):
                failures += 1
            except Exception as error:
                logging.error("Could not find out what the server keeps (%s)", type(error).__name__)
                failures += 1

    def _look(self):
        started = time.monotonic()
        self._devices = self._signed_in.devices()
        if self.limit:
            self._say_results()
            self.links.say_deleted(self._client, self._try)
            listed = self._client.list()
        else:
            listed = Listed([], [], [], [])  # A server that was switched off has thrown everything away.
        self._used_up = listed.used_up
        is_possible = self.refusal is None
        # An older server knows nothing, also not that something is gone.
        if self.refusal in (None, "held_off"):
            self._take_mine(listed.mine, started)
        if self.files.signals.held is not None:
            self.links.take(listed, started)
        self._take_for_me([parcel for parcel in listed.for_me if is_possible or parcel["kind"] == "inbox"])
        self.files.changed()

    def _say_results(self):
        """First, so that the list is right."""
        for parcel, result in list(self._results.items()):
            self._try(self._client.taken, parcel, result)
            with self._condition:
                self._results.pop(parcel, None)
                self._leave_out(parcel)
        for parcel in list(self._deleted):
            self._try(self._client.delete, parcel)
            with self._condition:
                self._deleted.discard(parcel)

    @staticmethod
    def _try(ask, *values):
        """Any other refusal than this one would come again, and says that there is nothing left to do."""
        try:
            ask(*values)
        except Refused as refused:
            if refused.reason == "busy":
                raise

    def _leave_out(self, parcel):
        self._waiting = [found for found in self._waiting if found["id"] != parcel]
        self._requests.pop(parcel, None)

    def _kept(self):
        return [found for found in self.files.everything() if isinstance(found, Kept)]

    def _take_mine(self, mine, started):
        """What this device has sent, `started` being the time before the question."""
        known = {found.id: found for found in self.files.everything() if found.direction == "send"}
        older = []
        for parcel in mine:
            found, state = known.get(parcel["id"]), parcel["state"]
            if parcel["id"] in self._deleted:
                continue
            if isinstance(found, Kept):
                self._follow(found, parcel)
            elif found is not None and found.reason is None:
                continue  # On its way. It looks after itself.
            elif found is not None or state == "coming":
                self._try(self._client.delete, parcel["id"])  # Ended here, or by the last end of the app.
            else:
                older.append(self._known_again(parcel))
        self.files.add_older(sorted(older, key=lambda kept: kept.until))
        listed = {parcel["id"] for parcel in mine}
        for kept in self._kept():
            if kept.reason is None and kept.id not in listed and kept.known_at < started:
                kept.become("cancelled_here" if kept.cancelling else "held_lost")

    def _follow(self, kept, parcel):
        if kept.reason is not None or parcel["state"] == "coming":
            return  # Said already, or asked before the last word of the upload.
        kept.still(parcel["secondsLeft"])
        if parcel["state"] in ENDS:
            # Said once, also when this app is started again before the server forgets it.
            kept.become(ENDS[parcel["state"]], quietly=kept.id in self._over[TOLD])
            self._remember(TOLD, kept.id, parcel["state"])
        elif kept.cancelling:
            self._try(self._client.delete, kept.id)
            kept.become("cancelled_here")

    def _known_again(self, parcel):
        """From before this app was started."""
        to = next((device for device in self._devices if device["id"] == parcel["to"]), None)
        try:
            note = notes.read(notes.open_for_device(self.key, parcel["id"], parcel["to"], parcel["note"]))
        except ValueError:  # The key is another one since.
            note = {"name": t("files_held_unnamed"), "count": 1, "folders": 0, "bytes": parcel["plainBytes"]}
        kept = Kept(
            self, {"id": parcel["to"], "name": self._name(to) if to else t("files_held_other_device"), "kind": ""},
            parcel["id"], parcel["secondsLeft"], name=note["name"], count=note["count"], folder_count=note["folders"],
            total=note["bytes"])
        self._follow(kept, parcel)
        return kept

    def _remember(self, name, parcel, result):
        with self._condition:
            over = self._over[name]
            if parcel in over:
                return
            over[parcel] = result
            if len(over) > REMEMBERED:
                del over[next(iter(over))]
            saved = list(map(list, over.items()))
        self._config.save_preferences({name: saved})

    def is_told(self, parcel):
        return parcel in self._over[TOLD]

    def has_told(self, parcel, what):
        self._remember(TOLD, parcel, what)

    # Receiving -----------------------------------------------------------------------------

    def _take_for_me(self, for_me):
        requests = self._read_requests([parcel for parcel in for_me if parcel["kind"] == "inbox"])
        with self._condition:
            for parcel in for_me:
                if parcel["id"] in self._over[TAKEN]:  # The server has not heard that, or gives it out again.
                    self._results.setdefault(parcel["id"], self._over[TAKEN][parcel["id"]])
            self._waiting, self._requests = for_me, requests
            self._accepted.intersection_update(requests)
            self._condition.notify_all()
            if self._results:
                self.look()
        for request in self.requests():
            if not self.is_told(request["id"]):  # Once for each.
                self.has_told(request["id"], WAITS)
                threading.Thread(target=self._on_request, args=(request,), daemon=True).start()

    def _is_over(self, parcel):
        return parcel["id"] in self._over[TAKEN] or parcel["id"] in self._results

    def _next(self):
        if self.files.signals.state != READY:
            return None
        return next((parcel for parcel in self._waiting if parcel["id"] not in self._put_off and not self._is_over(parcel)
                     and (parcel["id"] in self._accepted if parcel["kind"] == "inbox" else not self.holds_back)
                     and not (self._used_up and self._told.get(parcel["id"], "").startswith("held_used_up"))), None)

    # What somebody has sent with a link from here. Nothing of it is fetched before the person has said so.

    def _read_requests(self, parcels):
        notes_of = {}
        for parcel in parcels:
            if self._is_over(parcel):
                continue
            try:
                note = self._requests.get(parcel["id"]) or self.links.note(parcel)
            except ValueError:
                with self._condition:
                    self._results[parcel["id"]] = "unreadable"  # Anybody can make up such a note.
                continue
            if note is not None:
                notes_of[parcel["id"]] = note
        return notes_of

    def requests(self):
        """Those that wait for an answer of the person."""
        with self._condition:
            return [{
                "id": parcel["id"], "name": note["name"], "count": note["count"], "folders": note["folders"],
                "from": note["from"], "size": parcel["plainBytes"], "left": parcel["secondsLeft"]}
                for parcel in self._waiting if (note := self._requests.get(parcel["id"])) is not None
                and parcel["id"] not in self._accepted and not self._is_over(parcel)]

    def accept(self, parcel):
        with self._condition:
            if parcel in self._requests:
                self._accepted.add(parcel)
                self._condition.notify_all()
        self.files.changed()

    def decline(self, parcel):
        if parcel not in self._requests or parcel in self._accepted:
            return
        self._remember(TAKEN, parcel, "declined")
        with self._condition:
            self._results[parcel] = "declined"
            self._leave_out(parcel)
        self.files.changed()
        self.look()

    def _receive(self):
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._stopped or self._next() is not None)
                if self._stopped:
                    return
                parcel = self._next()
            try:
                result = self._fetch(parcel)
            except Exception as error:
                logging.error("Files from the server could not be received (%s)", type(error).__name__)
                result = None
            if result not in (None, "unreadable"):  # Noted down first: it must not come again, whatever happens now.
                self._remember(TAKEN, parcel["id"], result)
            with self._condition:
                self._leave_out(parcel["id"])
                if result is None:
                    self._put_off.add(parcel["id"])
                else:
                    self._results[parcel["id"]] = result
            self.look()

    def _fetch(self, parcel):
        """Returns what the server has to hear, or None when it should keep the files."""
        from_link = parcel["kind"] == "inbox"
        try:
            note = self._requests.get(parcel["id"]) if from_link else self._note_for_device(parcel)
        except ValueError:
            return "unreadable"
        if note is None:
            return None
        root = saving.receive_folder(self._config)
        if parcel["id"] in self._told:
            try:
                saving.prepare_folder(root, parcel["plainBytes"])
            except TransferError:
                return None  # As before. Once is enough to say so.
        download = Download(
            self, note["from"] or t("links_somebody" if from_link else "files_held_other_device"), parcel["id"], note,
            parcel["plainBytes"], parcel["secondsLeft"], root, "link" if from_link else "held")
        download.thread = threading.current_thread()
        with self._condition:
            if self._stopped:
                return None
            self._download = download
        self.files.drop([download.id])  # An earlier try.
        self.files.add(download)
        download.run()
        self._download = None
        if download.reason == "done":
            return "saved"
        self._told[download.id] = download.reason
        if download.declined:
            return "declined"
        return "damaged" if download.reason == "damaged" else None

    def _note_for_device(self, parcel):
        own_id = next((device["id"] for device in self._devices if device["current"]), None)
        return own_id and notes.read(notes.open_for_device(self.key, parcel["id"], own_id, parcel["note"]))
