"""Links with an end date, and links with which others send files (docs/v1/HELD.md, section 6): the real server, the real
desktop app, the phone's own code without a phone, and somebody without an account in a real Chrome, who has nothing but
the link.

"An" is always a real app with its windows. On Linux it has a password store of its own, "Bình" is a second one without a
password store, and the phone's code (phone/Phone.kt) is there too. On Windows, where two apps would share the screen, Bình
is the app's own code without a window (keys_device.py).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import zipfile

import requests

import held_steps as steps
import read_qr
from file_steps import MIB, NAMES, digest, empty, random_file, saved, source, tree, vietnamese_folder
from harness import WINDOWS, WORK, Device, KeyDevice, Network, Report, Server, print_logs, wait
from held_steps import do, ended, look, new_app, received, row
from phone_program import NAME as PHONE, Phone
from share_partner import Browser

import keys_reference
from files.network import own_addresses

ACCOUNT, PASSWORD, NEXT = "minh", "Mat-khau-2026-moi", "Con-meo-den-2027"
OLDER_ACCOUNT = "lan"  # Without a key of its own.
AN, BINH, PLAIN, LAST = "Máy của An", "Máy của Bình", "Máy không mã hóa", "Máy còn lại"
DAY, ROOM = 86_400, 1 << 30
SLOW = 12 * MIB  # Bytes per second, so that something can happen in the middle.
STRANGER = "<img src=x onerror=window.hacked=1><b>Mẹ</b> & “bạn” 👋🏽"
GONE, ENDED = "Link này không còn dùng được", "Link đã dừng trước khi tải xong"
NO_MORE, OFF = "Link này không nhận tệp nữa", "Máy chủ này chưa bật link"
IN_DESKTOP_WORDS = {"server": "link_old_server", "off": "held_off", "links": "link_off", "plain": "link_http"}

report = Report(f"Links, {'Windows' if WINDOWS else 'Linux'}")
server = Server(18270, JAVA_TOOL_OPTIONS="-Xmx256m", CC_LINKS_ENABLED="true", CC_FILE_RELAY_DAILY_MiB="-1",
                CC_NEW_ACCOUNTS_WITH_OWN_KEY="true")
networks = {}
an = binh = phone = visitor = None
password = PASSWORD
devices, others, helpers = [], [], []
told_names, secrets = set(), set()  # What no log may have.

if WINDOWS:
    import win32con

    import windows_desktop as desktop

    KEYS = {"Return": win32con.VK_RETURN, "Tab": win32con.VK_TAB, "Escape": win32con.VK_ESCAPE, "o": ord("O")}


CHROMES_OWN = "downloads.htm"  # Lies there for a moment while Chrome does not know the name of the file yet.


class Visitor(Browser):
    """Chrome, as it is for somebody who was sent a link."""

    def __init__(self):
        self.folder = WORK / "visitor"
        shutil.rmtree(self.folder, ignore_errors=True)
        self.folder.mkdir()
        super().__init__(self.folder)

    def shows(self, part, words="", seconds=30):
        self.wait(
            f"[...document.querySelectorAll('[data-held-state]')].find(part => part.offsetParent)?.dataset.heldState === '{part}'"
            f" && document.querySelector('main').innerText.includes({json.dumps(words)})", seconds)

    def opens(self, link, part, words=""):
        self.goto(link)
        self.shows(part, words)
        assert self.run("location.href") == link, "the address is not the link any more"
        assert self.run("window.hacked === undefined && !document.querySelector('main img, main b')"), "a name became part of the page"

    def reads(self, words, seconds=30):
        self.wait(f"document.querySelector('main').innerText.includes({json.dumps(words)})", seconds)

    @staticmethod
    def _removed(path):
        """Windows refuses while Chrome or a virus scanner still has the file open."""
        try:
            path.unlink(missing_ok=True)
        except PermissionError:
            return False
        return True

    def begins(self, link, words=""):
        for path in self.folder.iterdir():
            wait(lambda: self._removed(path), f"{path.name} to be free", 20)
        self.opens(link, "offer", words)
        self.press("#offer-download")

    def has_begun(self, least=4 * MIB):
        self.wait(f"document.getElementById('moving-bar').value > {least}")

    def has_it(self, seconds=120):
        """The file that was saved."""
        self.shows("done", "Đã tải xong", seconds)
        return wait(lambda: next((path for path in self.folder.iterdir() if path.suffix != ".crdownload" and path.name != CHROMES_OWN), None), "the file", 20)

    def download(self, link, words=""):
        self.begins(link, words)
        return self.has_it()

    def sends(self, link, path, name=""):
        """A file or a folder, up to the moment when it is on its way."""
        told_names.add(path.name)
        self.opens(link, "form")
        self.run(f"document.getElementById('give-name').value = {json.dumps(name)}")
        if path.is_dir():
            self.choose_folder(path, field="give-folder")
        else:
            self.choose(path, field="give-files")
        self.shows("form", unicodedata.normalize("NFC", path.name))
        self.press("#give-send")

    def give(self, link, path, name=""):
        self.sends(link, path, name)
        self.shows("done", "Đã gửi xong", 120)


# Computers, the phone and the server ----------------------------------------------------

def with_password_store(app):
    """What a desktop with GNOME has. Stays when the app quits."""
    folder = WORK / app.name / "run"
    folder.mkdir(mode=0o700)
    app.env["XDG_RUNTIME_DIR"] = str(folder)
    bus = subprocess.Popen(
        ["dbus-daemon", "--session", "--nofork", "--print-address=1"], env=app.env, stdout=subprocess.PIPE, text=True)
    helpers.append(bus)
    app.env["DBUS_SESSION_BUS_ADDRESS"] = bus.stdout.readline().strip()
    subprocess.run(["gnome-keyring-daemon", "--unlock", "--components=secrets"], input="mat khau", text=True, env=app.env,
                   check=True, timeout=30, stdout=subprocess.DEVNULL)
    return app


def join(device, title):
    devices.append(device)
    NAMES[device] = title
    networks[device] = networks.get(device) or Network(server.port)
    return device


def url_of(device):
    """An uses the name, as the kit's guide says. On Windows every request would then try IPv6 first, where Network does not listen."""
    url = networks[device].url
    return url.replace("127.0.0.1", "localhost") if device is an and not WINDOWS else url


def start():
    global an, binh, phone, visitor
    server.add_user(ACCOUNT, password, own_key=True)
    server.add_user(OLDER_ACCOUNT, password)
    an = new_app("links-an", "vi", AN)
    if WINDOWS:
        binh = KeyDevice("links-binh", BINH)
    else:
        with_password_store(an)
        binh = new_app("links-binh", "en", BINH)
    sign_in_first(an, AN)
    sign_in_first(binh, BINH)
    if not WINDOWS:
        network = Network(server.port)
        phone = Phone(network.url, ACCOUNT, password, own_key=True)
        networks[phone] = network
        join(phone, PHONE)
    for device in devices:
        wait(lambda: refusal(device) is None, lambda: f"{device.name} to have links; {refusal(device)}", 30)
    visitor = Visitor()


def sign_in_first(device, title, account=ACCOUNT):
    join(device, title)
    device.start()
    steps.first_sign_in(device, url_of(device), account, PASSWORD)
    if not isinstance(device, Device):
        device.wait_ready(60)


def sign_in_again(device, was_started=False):
    if isinstance(device, Phone):
        device.sign_in_again(password)
    else:
        steps.sign_in_again(device, url_of(device), ACCOUNT, password, was_started)


def sign_out(device):
    """From elsewhere."""
    web = server.web(ACCOUNT, password)
    found = next(found["id"] for found in web.get(server.url + "/my-devices", timeout=10).json()["devices"]
                 if found["name"] == NAMES[device])
    assert web.delete(f"{server.url}/my-devices/{found}", timeout=10).status_code == 204


def kept():
    return steps.kept(server)


def nothing_kept(seconds=10):
    steps.nothing_kept(server, seconds)


def as_before():
    """Everybody is on, and there are no links any more."""
    for device in devices:
        networks[device].rate = networks[device].rate_up = None
        if not isinstance(device, Phone) and device.process.poll() is not None:
            steps.come_back(device)

    def is_clean():
        left = [device for device in devices if listed(device)]
        for device in left:
            do(device, "seen")
            do(device, "deleteAll")
        return not left

    wait(is_clean, lambda: f"no links to be left; {[listed(device) for device in devices]}", 60, 0.5)
    nothing_kept(20)
    for device in devices:
        empty(device)


# Links ----------------------------------------------------------------------------------

def id_of(link):
    return link.split(",")[1]


def address(device, link_id):
    """What this device shows, and what others are told."""
    text = do(device, "address", id=link_id)
    assert text and re.fullmatch(re.escape(url_of(device)) + r"/(get#1,[\w-]{22},[\w-]{43}|give#1,[\w-]{22},[\w-]{87})", text), text
    secrets.add(text.split(",")[2])
    return text


def make_link(device, *paths, seconds=DAY, downloads=0):
    told_names.update(path.name for path in paths)
    link = do(device, "link", paths=[str(path) for path in paths], seconds=seconds, downloads=downloads)
    ended(device, link, "done", 120)
    return address(device, link)


def make_inbox(device, seconds=DAY, most=ROOM):
    return address(device, do(device, "inbox", seconds=seconds, bytes=most))


def listed(device):
    """The page with all links, {id: its line}, with the desktop's words."""
    links = look(device)["links"]
    if not isinstance(device, Phone):
        return {found["id"]: found for found in links["rows"]}
    return {found["id"]: {
        **found, "downloads_left": found.get("left"),
        "state": "deleting" if found["removing"] else {None: "ready", "gone": "lost"}.get(found["end"], found["end"])}
        for found in (links["links"] + links["inboxes"] if links else ())}


def says(device, link, state, seconds=30, **more):
    """While the page with all links is open, which asks the server again and again. `state` None: it is not in the list."""
    def is_so():
        do(device, "look")
        found = listed(device).get(id_of(link), {"state": None})
        return found["state"] == state and more.items() <= found.items()

    wait(is_so, lambda: f"{device.name} to say {state} {more or ''}; it has {listed(device).get(id_of(link))}", seconds, 0.3)


def refusal(device):
    """Why it can make no link."""
    links = look(device)["links"]
    if not isinstance(device, Phone):
        return links["refusal"]
    return IN_DESKTOP_WORDS.get(links["problem"]) if links else "not known yet"


def waiting(device):
    """What strangers have sent, as it is shown before anybody has said yes."""
    if not isinstance(device, Phone):
        return look(device)["requests"]
    links = look(device)["links"]
    return [{**found, "count": found["files"], "size": found["bytes"]} for found in links["requests"]] if links else []


def asks(device, seconds=30):
    found, = wait(lambda: waiting(device), f"{device.name} to say that somebody has sent something", seconds)
    return found


def small(name="ghi chú tối qua.txt"):
    path = source / name
    path.write_bytes(os.urandom(100_000))
    return path


def is_the_same(got, path):
    assert digest(got) == digest(path), f"{got.name} differs from what was sent"


def takes(device, path):
    """The person says yes to the only thing that waits."""
    parcel = asks(device)["id"]
    do(device, "accept", id=parcel)
    ended(device, parcel, "done")
    assert saved(device) == [path.name], saved(device)
    is_the_same(device.received / path.name, path)
    empty(device)


# The checks -----------------------------------------------------------------------------

def press(app, *keys, **modifiers):
    for key in keys:
        app.key(KEYS.get(key, key), **modifiers) if WINDOWS else app.screen.key(key, **modifiers)
        time.sleep(0.2)


def window(app, title):
    return desktop.window(title) if WINDOWS else app.screen.window(title)


def open_from_tray(app, key):
    app.ask("click", key=key)
    handle = wait(lambda: window(app, "Gửi tệp"), "the window", 30, 0.05)
    time.sleep(2)
    if WINDOWS:
        desktop.click(handle, 30, 45)


def link_in_window(app):
    """What a camera sees of the page that shows one link, and what the button on it puts on the clipboard."""
    def look_at_code():
        shown = window(app, "Gửi tệp")
        try:
            return read_qr.read(desktop.picture(shown) if WINDOWS else app.screen.picture(shown))[0]
        except (AssertionError, KeyError, StopIteration, UnicodeDecodeError):  # Not drawn, or half drawn.
            return None

    code = wait(look_at_code, "the QR code of the link", 20, 0.3)
    press(app, "Return")  # The cursor is on "Copy link".
    copied = wait(lambda: (text := desktop.clipboard_text() if WINDOWS else app.screen.text()) and "#1," in text and text,
                  "the link on the clipboard", 10)
    assert code == copied, "the QR code says something else than the clipboard"
    return copied


def make_by_hand(app, path):
    """The link to one file, with nothing but the keyboard. The window is open."""
    told_names.add(path.name)
    press(app, "Tab", shift=True)  # The cursor is on "choose files", and before it is the choice of a link.
    press(app, "Return")
    press(app, "o", control=True)
    wait(lambda: window(app, "Chọn tệp để gửi"), "the window for choosing files", 20, 0.05)
    time.sleep(1)
    (app.type if WINDOWS else app.screen.type)(str(path))
    press(app, "Return")
    wait(lambda: not window(app, "Chọn tệp để gửi"), "it to close", 10)
    time.sleep(0.7)
    press(app, "Return")  # Next.
    time.sleep(0.7)
    press(app, "Return")  # Make link.
    link = link_in_window(app)
    assert link == address(app, id_of(link)), "the app has another link"
    return link


def by_hand():
    path = random_file("bao-cao.pdf", 2 * MIB + 17)  # A name that can be typed.
    open_from_tray(an, "files")
    link = make_by_hand(an, path)
    found = listed(an)[id_of(link)]
    assert 86_000 < found["left"] <= DAY and found["downloads"] == 0, found
    got = visitor.download(link, "Link còn dùng được 24 giờ")
    assert got.name == path.name, got.name
    is_the_same(got, path)
    press(an, "Escape", "Escape")
    wait(lambda: not window(an, "Gửi tệp"), "the window to close", 10)


def receive_by_hand():
    open_from_tray(an, "links")
    press(an, "Return")  # The cursor is on "Make a receive link".
    time.sleep(0.7)
    press(an, "Return")
    inbox = link_in_window(an)
    press(an, "Escape")
    time.sleep(0.7)
    press(an, "Escape")  # Now the window itself.
    path = random_file("anh-cua-me.png", 300_000)
    visitor.give(inbox, path, STRANGER)
    parcel = asks(an)["id"]
    time.sleep(2)  # It has to be there for a moment before it can be pressed.
    for _ in range(len(look(an)["devices"]) + 3):  # Back from "choose files": the link, the devices, Decline, Receive.
        press(an, "Tab", shift=True)
    assert not saved(an)
    press(an, "Return")
    ended(an, parcel, "done")
    assert row(an, parcel)["way"] == "link", row(an, parcel)
    is_the_same(an.received / path.name, path)
    if WINDOWS:  # Windows warns before it opens what a stranger has sent.
        with open(f"{an.received / path.name}:Zone.Identifier") as mark:
            assert "ZoneId=3" in mark.read()
    empty(an)
    press(an, "Escape")
    wait(lambda: not window(an, "Gửi tệp"), "the window to close", 10)
    if not WINDOWS:
        told = next((line for line in an.notifications() if "Có người gửi tệp cho bạn" in line), None)
        assert told and path.name in told, an.notifications()
        assert "<" not in told, f"many desktops read this as more than text: {told}"
        return repr(told)


def file_and_folder(sender):
    path = random_file("Báo cáo quý 4 – Đường Nguyễn Huệ.pdf", 3 * MIB + 17)
    link = make_link(sender, path)
    got = visitor.download(link, path.name)
    assert got.name == path.name, got.name
    is_the_same(got, path)
    top, contents = vietnamese_folder(200)
    link = make_link(sender, top)
    got = visitor.download(link, f"{len(contents)} tệp")
    assert got.name == f"{top.name}.zip", got.name
    with zipfile.ZipFile(got) as packed:
        found = {name.replace(" (1)", ""): packed.read(name) for name in packed.namelist()}  # One of Straße and Strasse has it.
    expected = {f"{top.name}/{name}": content for name, content in contents.items()}
    assert found.keys() == expected.keys(), sorted(found.keys() ^ expected.keys())[:6]
    assert found == expected, "a file differs"
    for device in devices:
        says(device, link, "ready")
        assert listed(device)[id_of(link)]["own"] == (device is sender)


def downloads_are_counted(sender):
    path = small()
    link = make_link(sender, path, downloads=2)
    is_the_same(visitor.download(link), path)
    says(sender, link, "ready", downloads_left=1)
    is_the_same(visitor.download(link), path)
    says(sender, link, "usedUp")
    nothing_kept()
    visitor.opens(link, "message", GONE)


def deleted(sender, by):
    link = make_link(sender, small())
    says(by, link, "ready")
    visitor.opens(link, "offer")
    started = time.monotonic()
    do(by, "delete", id=id_of(link))
    nothing_kept(5)
    seconds = time.monotonic() - started
    visitor.press("#offer-download")
    visitor.shows("message", GONE)
    visitor.opens(link, "message", GONE)
    says(sender, link, None if by is sender else "lost")
    return f"off the disk after {seconds:.1f} s"


def deleted_in_the_middle():
    link = make_link(an, random_file("phim.bin", 48 * MIB))
    says(binh, link, "ready")
    networks[an].rate = SLOW
    visitor.begins(link)
    visitor.has_begun()
    do(binh, "delete", id=id_of(link))
    nothing_kept(5)
    visitor.shows("message", ENDED)
    assert not list(visitor.folder.iterdir()), "a part was saved"
    inbox = make_inbox(an)
    networks[an].rate_up = SLOW
    visitor.sends(inbox, source / "phim.bin")
    visitor.has_begun()
    says(binh, inbox, "ready")
    do(binh, "delete", id=id_of(inbox))
    nothing_kept(5)
    visitor.shows("message", NO_MORE)
    says(an, inbox, "lost")


def with_a_receive_link(receiver):
    """A file and a folder from a stranger who tries to be more than text."""
    inbox = make_inbox(receiver)
    # Windows has no files with these names, but the visitor can say anything in the box for a name.
    hostile = "&lt;img src=x&gt;.png" if WINDOWS else "<img src=x onerror=window.hacked=1>.png"
    path = random_file(hostile, 6 * MIB + 5)
    top = source / ("&lt;b&gt;Ảnh gửi mẹ" if WINDOWS else "<b>Ảnh gửi mẹ<b>")
    shutil.rmtree(top, ignore_errors=True)
    contents = {"Ngày 1/Bún chả, cà phê sữa đá.jpg": os.urandom(5 * MIB), "Ngày 2/trống.txt": b"", "Đèo Prenn.txt": b"abc"}
    for name, content in contents.items():
        (top / name).parent.mkdir(parents=True, exist_ok=True)
        (top / name).write_bytes(content)
    in_folder = {f"{top.name}/{name}": content for name, content in contents.items()}
    for sent, expected in ((path, {path.name: path.read_bytes()}), (top, in_folder)):
        size = sum(map(len, expected.values()))
        before = networks[receiver].came
        visitor.give(inbox, sent, STRANGER)
        found = asks(receiver)
        assert found["from"] == STRANGER and (found["count"], found["folders"]) == (len(expected), int(sent is top)), found
        assert plain(found["name"]) == plain(sent.name) and size < found["size"] < size + MIB, found
        assert listed(receiver)[id_of(inbox)]["waiting"] == 1, listed(receiver)
        time.sleep(3)
        assert networks[receiver].came - before < 3 * MIB, "some of it was fetched without a yes"
        assert kept().keys() == {found["id"]} and not saved(receiver) and found["id"] not in received(receiver)
        do(receiver, "accept", id=found["id"])
        ended(receiver, found["id"], "done")
        here = tree(receiver.received)
        assert here == {plain(name): content for name, content in expected.items()}, sorted(here)
        nothing_kept()
        assert not waiting(receiver), waiting(receiver)
        empty(receiver)
    says(receiver, inbox, "ready")


def plain(name):
    """As every app saves it, because Windows allows no more."""
    return re.sub('[<>"|?*]', "_", name)


def declined(receiver):
    inbox = make_inbox(receiver)
    path = small()
    visitor.give(inbox, path)
    parcel = asks(receiver)["id"]
    do(receiver, "decline", id=parcel)
    nothing_kept()
    wait(lambda: not waiting(receiver), "nothing to wait any more", 10)
    time.sleep(2)
    assert not saved(receiver) and parcel not in received(receiver)
    visitor.give(inbox, path)
    takes(receiver, path)


def device_restarts(device):
    """While it is off others use its links. Then it still knows them, and opens what has come."""
    path = random_file("phim.bin", 5 * MIB)
    link, inbox = make_link(device, path), make_inbox(device)
    before = small("trước khi tắt.txt")
    visitor.give(inbox, before)
    asks(device)
    steps.leave(device)
    is_the_same(visitor.download(link), path)
    visitor.give(inbox, path)
    steps.come_back(device)
    wait(lambda: len(waiting(device)) == 2, lambda: f"both to be there; {waiting(device)}", 60)
    assert (address(device, id_of(link)), address(device, id_of(inbox))) == (link, inbox), "it shows other links now"
    assert not saved(device), "something came without a yes"
    for found in waiting(device):
        do(device, "accept", id=found["id"])
        ended(device, found["id"], "done")
    assert saved(device) == sorted([before.name, path.name]), saved(device)
    is_the_same(device.received / path.name, path)
    is_the_same(device.received / before.name, before)


def no_password_store():
    path = small()
    link = make_link(binh, path)
    assert look(binh)["links"]["is_kept"] is False, "it does not say that it will forget the link"
    try:
        make_inbox(binh)
    except RuntimeError as error:
        assert "link_not_kept" in str(error), error
    else:
        raise AssertionError("a receive link was made, and nobody could open what comes")
    steps.leave(binh)
    steps.come_back(binh)
    says(binh, link, "ready")
    assert not listed(binh)[id_of(link)]["own"] and do(binh, "address", id=id_of(link)) is None, listed(binh)
    is_the_same(visitor.download(link), path)
    do(binh, "delete", id=id_of(link))
    nothing_kept()
    visitor.opens(link, "message", GONE)


def server_restarts():
    """While somebody downloads, and while somebody sends. Both pages are open all the time."""
    path = random_file("phim.bin", 48 * MIB)
    link, inbox = make_link(an, path), make_inbox(an)
    waits = small()
    visitor.give(inbox, waits)
    first = asks(an)["id"]
    networks[an].rate = networks[an].rate_up = SLOW
    visitor.begins(link)
    visitor.has_begun()
    steps.restart(server)
    is_the_same(visitor.has_it(), path)
    visitor.sends(inbox, path)
    visitor.has_begun()
    steps.restart(server)
    visitor.shows("done", "Đã gửi xong", 120)
    networks[an].rate = networks[an].rate_up = None
    wait(lambda: len(waiting(an)) == 2, lambda: f"both to be there; {waiting(an)}", 60)
    for found in sorted(waiting(an), key=lambda found: found["id"] != first):
        do(an, "accept", id=found["id"])
        ended(an, found["id"], "done")
    is_the_same(an.received / waits.name, waits)
    is_the_same(an.received / path.name, path)
    assert (address(an, id_of(link)), address(an, id_of(inbox))) == (link, inbox), "it shows other links now"


def signed_out(device, leave):
    """Its receive links end with what waits there. Those to download belong to the account."""
    path = small()
    link, inbox = make_link(device, path), make_inbox(device)
    visitor.give(inbox, path)
    asks(device)
    leave(device)
    wait(lambda: kept().keys() == {id_of(link)}, lambda: f"only the link to be left; {kept()}", 70)
    visitor.opens(inbox, "message", NO_MORE)
    is_the_same(visitor.download(link), path)
    is_out = not isinstance(device, Phone) and device.process.poll() is not None
    if is_out:
        device.start()
    else:
        wait(lambda: not waiting(device), lambda: f"nothing to be asked any more; {waiting(device)}", 60)
    sign_in_again(device, was_started=is_out)
    says(device, link, "ready", 60)
    assert address(device, id_of(link)) == link, "it does not know its own link any more"
    assert listed(device).get(id_of(inbox), {"state": None})["state"] != "ready", listed(device)
    assert not waiting(device) and not saved(device)


def new_password_then_all_deleted():
    global password
    path = small()
    links = {device: make_link(device, path) for device in devices}
    inboxes = {device: make_inbox(device) for device in devices if device is not binh or WINDOWS}
    server.change_password(ACCOUNT, password, NEXT)
    password = NEXT
    for inbox in inboxes.values():
        wait(lambda: requests.get(f"{server.url}/open/inboxes/{id_of(inbox)}", timeout=10).status_code == 404,
             "the receive link to end", 70, 1)
        visitor.opens(inbox, "message", NO_MORE)
    for link in links.values():
        is_the_same(visitor.download(link), path)
    for device in devices:
        sign_in_again(device)
    for device, link in links.items():
        says(device, link, "ready", 60)
        # Bình has forgotten it: it is another run of the app, and there is no password store.
        assert device is binh or address(device, id_of(link)) == link, f"{device.name} shows another link now"
        for other in devices:
            says(other, link, "ready", 60)
    inbox = make_inbox(an)
    says(binh, inbox, "ready")
    do(binh, "deleteAll")
    nothing_kept()
    for link in (*links.values(), inbox):
        visitor.opens(link, "message", NO_MORE if link is inbox else GONE)
    says(an, links[an], "lost")
    says(an, inbox, "lost")


def links_are_off():
    path = small()
    link, other, inbox = make_link(an, path), make_link(an, path), make_inbox(an)
    steps.restart(server, CC_LINKS_ENABLED="false")
    try:
        for device in devices:
            wait(lambda: refusal(device) == "link_off", lambda: f"{device.name} to say so; {refusal(device)}", 60)
        for one in (link, inbox):
            visitor.goto(one)
            visitor.reads(OFF)
        says(an, other, "ready", 60)
        do(an, "delete", id=id_of(other))
        wait(lambda: kept().keys() == {id_of(link)}, lambda: f"one of them to be deleted; {kept()}", 20)
    finally:
        steps.restart(server, CC_LINKS_ENABLED="true")
    wait(lambda: refusal(an) is None, "An to see that they are on again", 60)
    is_the_same(visitor.download(link), path)
    visitor.give(inbox, path)
    takes(an, path)


def time_is_over():
    """There is no setting for that, so the end is changed in the database: nobody asks, somebody downloads, somebody sends."""
    def ends_in(seconds, table, link):
        steps.ends_in(server, seconds, table, f"id = '{id_of(link)}'")

    link = make_link(an, small())
    ends_in(35, "held_parcels", link)
    visitor.opens(link, "offer", "Link còn dùng được 1 giờ")
    says(an, link, "expired", 110)
    nothing_kept()
    visitor.opens(link, "message", GONE)
    link = make_link(an, random_file("phim.bin", 48 * MIB))
    networks[an].rate = MIB
    ends_in(30, "held_parcels", link)
    visitor.begins(link)
    visitor.has_begun(MIB)
    visitor.shows("message", ENDED, 90)
    networks[an].rate = None
    says(an, link, "expired", 60)
    nothing_kept()
    inbox, path = make_inbox(an), small()
    visitor.give(inbox, path)
    asks(an)
    ends_in(1, "held_inboxes", inbox)
    time.sleep(1)
    visitor.opens(inbox, "message", NO_MORE)
    says(an, inbox, "ready", 60, left=0)
    takes(an, path)  # What waits has a time of its own.


def address_of_the_home_network():
    """http:// and not this computer: others could not open the link, so none is made (L2)."""
    addresses = own_addresses()
    assert addresses, "this machine has no private address"
    url = f"http://{addresses[0]}:{server.port}"
    lan = KeyDevice("links-lan", "Máy trong nhà")
    others.append(lan)
    lan.start()
    said = lan.ask("sign_in", server=url, username=ACCOUNT, password=password)
    if "question" in said:
        said = lan.ask("answer", value=True)
    assert said == {"signed_in": True}, said
    here = [lan]
    if not WINDOWS:
        here.append(Phone(url, ACCOUNT, password, own_key=True, folder="links-lan-phone"))
    for device in here:
        wait(lambda: refusal(device) == "link_http", lambda: f"{device.name} to say so; {refusal(device)}", 30)
    for what, values in (("link", {"paths": [str(small())], "downloads": 0}), ("inbox", {"bytes": ROOM})):
        try:
            do(lan, what, seconds=DAY, **values)
        except RuntimeError as error:
            assert "link_http" in str(error), error
        else:
            raise AssertionError(f"it made a link ({what})")
    lan.quit()
    for device in here[1:]:
        steps.remove(device)


def nothing_readable():
    """Everything that the server has while something waits: its files, its log and what is in its database."""
    top, secret, person = source / "so-mat-4711", "khong-ai-duoc-doc", "Nguoi La 4712"
    shutil.rmtree(top, ignore_errors=True)
    top.mkdir()
    (top / "luong-thang-chap.txt").write_text(secret * 100_000)
    told_names.add(person)
    links = [make_link(device, top) for device in devices]
    inboxes = [make_inbox(device) for device in devices if device is not binh or WINDOWS]
    for inbox in inboxes:
        visitor.give(inbox, top, person)
    visitor.download(links[0])
    text, places = steps.everything_it_has(server, "links")
    assert {id_of(link) for link in links} <= {path.name for path in places} and all(id_of(link) in text for link in links + inboxes)
    private = [top.name, "luong-thang-chap", secret, person]
    for link in links + inboxes:
        end = link.partition("#")[2]
        last = end.split(",")[2]
        private += [end, last, keys_reference.unb64u(last, len(last) * 3 // 4)]
    steps.nowhere_in(places, private)
    server.start()
    return f"{len(private)} things looked for in {len(places)} files"


def without_encryption():
    """Links have keys of their own. What is copied goes to the other devices as it is, so a link must not."""
    app = with_password_store(new_app("links-plain", "vi", PLAIN, cipher_enabled=False))
    other = KeyDevice("links-plain-2", f"{PLAIN} 2", encrypted=False)
    sign_in_first(app, PLAIN, OLDER_ACCOUNT)
    sign_in_first(other, f"{PLAIN} 2", OLDER_ACCOUNT)
    path = random_file("khong-ma-hoa.pdf", MIB)
    open_from_tray(app, "files")
    link = make_by_hand(app, path)
    is_the_same(visitor.download(link), path)
    app.screen.copy("sau đó")
    wait(lambda: "sau đó" in other.ask("texts"), "what was copied next to be there", 20)
    assert not any("#1," in text for text in other.ask("texts")), "the link went through the server as plain text"
    inbox = make_inbox(app)
    visitor.give(inbox, path)
    takes(app, path)


def older_server():
    """3.12.0 is put back for a while, with the database of now. That works only for accounts of its kind."""
    group = [KeyDevice("links-older", LAST)]
    sign_in_first(group[0], LAST, OLDER_ACCOUNT)
    if not WINDOWS:
        network = Network(server.port)
        group.append(Phone(network.url, OLDER_ACCOUNT, PASSWORD, folder="links-older-phone"))
        networks[group[1]] = network
        join(group[1], PHONE)
    for device in group:
        wait(lambda: refusal(device) is None, lambda: f"{device.name} to have links; {refusal(device)}", 30)
    path = small()
    links = [(make_link(device, path), make_inbox(device)) for device in group]
    server.saved()
    server.stop()
    server.command = ["java", "-jar", os.environ["E2E_OLDER_JAR"]]
    try:
        server.start()
        for device in group:
            wait(lambda: refusal(device) == "link_old_server", lambda: f"{device.name} to say so; {refusal(device)}", 60)
        try:
            make_link(group[0], path)
        except RuntimeError as error:
            assert "link_old_server" in str(error), error
        else:
            raise AssertionError("it made a link")
    finally:
        server.saved()
        server.stop()
        server.command = None
        server.start()
    for device, (link, inbox) in zip(group, links):
        says(device, link, "ready", 60)
        assert (address(device, id_of(link)), address(device, id_of(inbox))) == (link, inbox), "it shows other links now"
        is_the_same(visitor.download(link), path)
        visitor.give(inbox, path)
        takes(device, path)


def nothing_in_the_logs():
    texts = {"server": server.log(), **{f"{device.name} {kind}": text for device in devices + others if not isinstance(device, Phone)
                                       for kind, text in (("log", device.log()), ("output", device.output()))}}
    found = {name for name, text in texts.items() if any(word in text for word in told_names | secrets | {STRANGER, STRANGER[:20]})}
    assert not found, f"names of files or secrets of links are in {found}"
    return f"{len(told_names)} names and {len(secrets)} secrets looked for"


def main():
    only = sys.argv[1:]  # Parts of titles, to repeat a few checks by hand.

    def check(title, run, groups=None):
        for group in groups or [()]:
            named = title + (f", {' and '.join(NAMES[device] for device in group)}" if group else "")
            if not only or any(part in named for part in only):
                report.check(named, lambda: (as_before(), run(*group))[1])

    report.need("Server starts", lambda: f"{server.start():.1f} s")
    report.need("Everybody is there", start)
    each = [(device,) for device in devices]
    knows = [(an,)] if WINDOWS else [(an,), (phone,)]  # Bình forgets the secrets.
    check("A link made by hand", by_hand)
    check("A receive link made by hand", receive_by_hand)
    check("A file and a folder for somebody else", file_and_folder, each)
    check("The downloads are counted", downloads_are_counted, each)
    pairs = [(an, an), (an, binh)] if WINDOWS else [(an, an), (an, binh), (an, phone), (phone, an), (phone, phone)]
    check("Deleted, also on another device", deleted, pairs)
    check("Deleted in the middle", deleted_in_the_middle)
    check("A file and a folder from a stranger", with_a_receive_link, [(an,), (binh,)] if WINDOWS else knows)
    check("Declined", declined, knows)
    check("The device is off for a while", device_restarts, knows)
    if not WINDOWS:
        check("Without a password store", no_password_store)
    check("The server restarts on the way", server_restarts)
    check("Signed out from elsewhere", lambda device: signed_out(device, sign_out), knows)
    check("Signed out here", lambda: signed_out(an, lambda app: app.quit("logout")))
    check("Links are off on the server", links_are_off)
    check("The time is over", time_is_over)
    check("The address of the home network", address_of_the_home_network)
    check("Nothing readable on the server", nothing_readable)
    check("A new password, then all are deleted", new_password_then_all_deleted)
    if not WINDOWS:
        check("Without encryption", without_encryption)
    check("An older server", older_server)
    check("Nothing in the logs", nothing_in_the_logs)


try:
    main()
finally:
    server.stop()
    logs = [device for device in devices + others if not isinstance(device, Phone) and device.process is not None]
    code = report.finish()
    if code:
        print_logs(logs, [server])
    if visitor is not None:
        visitor.stop()
    for device in devices + others:
        steps.remove(device)
    for helper in helpers:
        helper.terminate()
sys.exit(code)
