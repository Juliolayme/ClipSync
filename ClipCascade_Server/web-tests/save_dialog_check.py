"""Files of the Share page, saved with the real window of Chrome for choosing a place. Windows only.

    python save_dialog_check.py <address of a server with CC_SHARE_ENABLED=true>

Two browsers pair with a code. One sends a picture and a file of 50 MB. In the other one, which can be seen, the
mouse presses "Receive", and the window that opens then is answered as a person would, or closed without a choice.
"""
import ctypes
import hashlib
import os
import random
import sys
import tempfile
import time
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ClipCascade_Mobile" / "scripts" / "smoke"))
from share_partner import Browser  # noqa: E402

BM_CLICK, EM_SETSEL, EM_REPLACESEL, WM_GETTEXT = 0x00F5, 0x00B1, 0x00C2, 0x000D
FILE_NAME, SAVE, CANCEL = 1001, 1, 2  # The controls of the system's window.
user32 = ctypes.windll.user32
user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_ssize_t, ctypes.c_void_p]
user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
user32.GetDlgItem.argtypes, user32.GetDlgItem.restype = [ctypes.c_void_p, ctypes.c_int], ctypes.c_void_p
EACH = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
NEWEST = "document.querySelector('#share-log > li[data-kind=files]')"


def children(parent=None):
    found = []

    def take(window, _):
        name, title = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(ctypes.c_void_p(window), name, 256)
        user32.GetWindowTextW(ctypes.c_void_p(window), title, 256)
        if user32.IsWindowVisible(ctypes.c_void_p(window)):
            found.append((window, name.value, title.value, user32.GetDlgCtrlID(ctypes.c_void_p(window))))
        return True

    user32.EnumChildWindows(ctypes.c_void_p(parent), EACH(take), None) if parent else user32.EnumWindows(EACH(take), None)
    return found


def dialog():
    """The window of the system for choosing a place, or None."""
    return next((window for window, name, _, _ in children()
                 if name == "#32770" and any(kind == "Edit" for _, kind, _, _ in children(window))), None)


def wait(condition, what, seconds=30):
    end = time.monotonic() + seconds
    while not (value := condition()):
        assert time.monotonic() < end, f"waited too long for {what}; windows: {[one[1:3] for one in children()]}"
        time.sleep(0.2)
    return value


def answer(place):
    """Save there, or None to cancel."""
    window = wait(dialog, "the window for choosing a place")
    time.sleep(1.5)
    if place is None:
        user32.PostMessageW(user32.GetDlgItem(window, CANCEL), BM_CLICK, None, None)
    else:
        edits = [(one, number) for one, kind, _, number in children(window) if kind == "Edit"]
        field = next((one for one, number in edits if number == FILE_NAME), edits[0][0])
        # As if it was typed. The window does not notice a text that is only set.
        before, after = ctypes.create_unicode_buffer(500), ctypes.create_unicode_buffer(500)
        user32.SendMessageW(field, WM_GETTEXT, 500, before)
        user32.SendMessageW(field, EM_SETSEL, 0, -1)
        user32.SendMessageW(field, EM_REPLACESEL, 1, ctypes.create_unicode_buffer(str(place)))
        user32.SendMessageW(field, WM_GETTEXT, 500, after)
        print(f"the window suggests {before.value!r}, now {after.value!r}; its fields: {[number for _, number in edits]}", flush=True)
        time.sleep(0.5)
        user32.PostMessageW(user32.GetDlgItem(window, SAVE), BM_CLICK, None, None)
    wait(lambda: not dialog(), "that window to close")


def png(side):
    """A picture that does not get smaller when it is packed."""
    def chunk(kind, content):
        return len(content).to_bytes(4, "big") + kind + content + zlib.crc32(kind + content).to_bytes(4, "big")

    rows = b"".join(b"\0" + random.randbytes(side * 3) for _ in range(side))
    size = side.to_bytes(4, "big")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", size * 2 + b"\x08\x02\0\0\0") + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(server):
    # Not in the folder for temporary files: Chrome lets no page save anywhere in AppData, and asks for another place.
    folder = Path(tempfile.mkdtemp(prefix="clipcascade-", dir=Path.home()))
    sent, downloads, chosen = (folder / name for name in ("gui", "tai xuong", "cho da chon"))
    for one in (sent, downloads, chosen):
        one.mkdir()
    files = [sent / "ảnh.png", sent / "phim 50 MB.bin"]
    files[0].write_bytes(png(700))
    files[1].write_bytes(os.urandom(50 * 1024 * 1024))
    phone, computer = Browser(sent), Browser(downloads, "--window")
    try:
        for one in (phone, computer):
            one.goto(f"{server}/share")
        assert computer.run("typeof window.showSaveFilePicker") == "function", "this browser has no such window"
        code = computer.wait("/^\\d{3} \\d{3}$/.test(document.getElementById('share-digits').textContent) && document.getElementById('share-digits').textContent")
        phone.run(f"document.getElementById('tab-enter').click(); document.getElementById('share-code').value = '{code}';"
                  " document.querySelector('#panel-enter [type=submit]').click()")
        for one in (computer, phone):
            one.shows("number")
        computer.press("#number-yes")
        time.sleep(1)
        phone.click("#guest-yes")
        for one in (computer, phone):
            one.shows("ready", 60)

        def offered(file):
            phone.wait("!document.getElementById('share-pick').disabled")
            phone.choose(file)
            computer.wait(f"{NEWEST}?.dataset.status === 'offered' && {NEWEST}.textContent.includes({file.name!r})")

        def done(where):
            computer.wait(f"{NEWEST}.dataset.status === 'done'", 120)
            try:
                wait(lambda: where.exists() and digest(where) == digest(file), f"{where} to be the same as what was sent", 30)
            except AssertionError:
                print("Files of this name:", [(str(one), one.stat().st_size) for one in Path.home().rglob(file.name)], flush=True)
                raise
            print(f"ok: {file.name}, {file.stat().st_size} bytes, is the same in {where.parent.name}", flush=True)

        for file in files:
            offered(file)
            computer.press("#share-log [data-action=accept]")
            computer.wait(f"{NEWEST}.textContent.includes('cửa sổ hỏi chỗ lưu')")
            answer(chosen / file.name)
            done(chosen / file.name)
        print("ok: while the window is open the page says what it waits for")
        for number, file in enumerate(files):
            offered(file)
            if number == 0:
                computer.press("#share-log [data-action=accept]")
                answer(None)
                computer.wait(f"{NEWEST}.dataset.status === 'offered' && {NEWEST}.textContent.includes('chưa có gì được lưu. Bấm Nhận')")
                assert not list(downloads.iterdir()), "something was saved all the same"
                print("ok: after Cancel the page says that nothing is saved, and offers a download")
            computer.press("#share-log [data-action=download]")
            done(downloads / file.name)
    finally:
        phone.stop()
        computer.stop()


main(sys.argv[1])
