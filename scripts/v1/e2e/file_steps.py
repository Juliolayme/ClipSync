"""What the checks of sending files do with an app: send, look, wait for the end, compare."""
import hashlib
import os
import shutil
import time
import unicodedata

from harness import WINDOWS, WORK, Device, wait

MIB = 1024 * 1024
NAMES = {}  # App: what the others call it.
source = WORK / "source"
source.mkdir(parents=True, exist_ok=True)
_long_files = []


def files(app, do, **values):
    return app.ask("files", do=do, **values)


def names(app):
    return sorted(device["name"] for device in files(app, "state")["devices"])


def find(app, transfer_id):
    return next((found for found in files(app, "state")["transfers"] if found["id"] == transfer_id), None)


def see_each_other(*group, seconds=30):
    started = time.monotonic()
    for app in group:
        expected = {NAMES[other] for other in group if other is not app}
        wait(lambda: expected <= set(names(app)), f"{app.name} to see {expected}", seconds, 0.05)
    return time.monotonic() - started


def send(app, target, *paths):
    transfer_id, = files(app, "send", to=NAMES[target], paths=[str(path) for path in paths])
    return transfer_id


def moving(app, transfer_id, seconds=30, least=1):
    """Until some of it is written on the other side."""
    def look():
        found = find(app, transfer_id)
        assert found is None or found["reason"] is None, f"{app.name}: ended early: {found['reason']}"
        return found is not None and found["done"] >= least and found

    return wait(look, f"{app.name} to be in the middle of it", seconds, 0.005)


def end(app, transfer_id, seconds=60):
    def look():
        found = find(app, transfer_id)
        return found is not None and found["phase"] == "ended" and found

    return wait(look, f"{app.name}: the end of the transfer", seconds, 0.02)


def ends(expected, transfer_id, seconds=60):
    """`expected` is {app: reason}."""
    found = {app: end(app, transfer_id, seconds) for app in expected}
    reasons = {app.name: transfer["reason"] for app, transfer in found.items()}
    assert reasons == {app.name: reason for app, reason in expected.items()}, reasons
    return next(iter(found.values()))


def digest(path):
    with open(path, "rb") as content:
        return hashlib.file_digest(content, "sha256").digest()


def random_file(name, size):
    path = source / name
    with open(path, "wb") as target:
        for start in range(0, size, MIB):
            target.write(os.urandom(min(MIB, size - start)))
    return path


def long_file(name, mib):
    """Large, but takes no time to make. For transfers that are not meant to end. Replaces the one before."""
    path = source / name
    for old in _long_files:
        old.unlink(missing_ok=True)
    _long_files[:] = [path]
    path.write_bytes(b"start")
    if WINDOWS:
        import windows_desktop
        windows_desktop.stretch(path, mib * MIB)  # Python's own way writes every zero, and the disk is busy for minutes.
    else:
        os.truncate(path, mib * MIB)
    return path


def saved(app):
    return sorted(path.name for path in app.received.iterdir()) if app.received.exists() else []


def empty(app):
    for path in app.received.iterdir() if app.received.exists() else ():
        shutil.rmtree(path) if path.is_dir() else path.unlink()


def nothing_left(app):
    """Not even a hidden part file. Windows may need a moment to let go of it."""
    wait(lambda: not saved(app), f"{app.name} to clean up; it still has {saved(app)}", 5)


def tree(top):
    """{path: content} of everything in a folder."""
    return {path.relative_to(top).as_posix(): path.read_bytes() for path in top.rglob("*") if path.is_file()}


def vietnamese_folder(count):
    """Names in both Unicode forms, hidden ones, some that differ only in a letter that means the same to some systems."""
    top = source / "Ảnh Đà Lạt"
    shutil.rmtree(top, ignore_errors=True)
    contents = {".gitignore": b"1", ".git/config": b"2", "Straße.txt": b"3", "Strasse.txt": b"4", "trống": b"", "phim.bin": os.urandom(5 * MIB),
                "/".join(["sâu"] * 20) + "/đáy.txt": b"5"}
    contents |= {f"Ngày {number % 9}/Huế {number}.txt": b"%d " % number * (number % 200) for number in range(count)}
    for name, content in contents.items():
        path = top / unicodedata.normalize("NFD" if name.startswith("Ngày") else "NFC", name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return top, contents


def arrives_whole(app, target, *paths, way, seconds=60):
    empty(target)
    started = time.monotonic()
    transfer_id = send(app, target, *paths)
    found = ends({app: "done", target: "done"}, transfer_id, seconds)
    took = time.monotonic() - started
    assert found["way"] == way, f"it went by {found['way']}"
    assert saved(target) == sorted(path.name for path in paths), saved(target)
    for path in paths:
        assert digest(target.received / path.name) == digest(path), f"{path.name} differs"
    empty(target)
    return took


def leave(app):
    app.quit()


def come_back(app):
    app.start()
    if isinstance(app, Device):
        return
    app.wait_ready(40)
