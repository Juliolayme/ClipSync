"""What the checks of files that lie on the server do with computers, with the phone's own code and with the server."""
import os
import re
import shutil
import subprocess
import time
import zipfile

from file_steps import files
from harness import WINDOWS, WORK, App, Device, wait
from phone_program import Phone

if WINDOWS:
    import win32con

    import windows_desktop as desktop
else:
    from screen import Screen, sign_in as type_sign_in


# Computers and the phone --------------------------------------------------------------

def new_app(name, language, title, **settings):
    if WINDOWS:
        folder = WORK / f"{name}-received"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        app = desktop.WindowsApp(name, language, {
            "device_name": title, "default_file_download_location": str(folder), **settings})
        app.received = folder
    else:
        app = App(name, language, {"device_name": title, **settings}, Screen())
        app.received = app.home / "Downloads" / "ClipCascade"
    return app


def first_sign_in(device, url, account, password):
    if isinstance(device, Device):
        assert device.ask("sign_in", server=url, username=account, password=password) == {"signed_in": True}
    elif WINDOWS:
        desktop.sign_in(device, url, account, password)
    else:
        type_sign_in(device, password, url, account)


def sign_in_again(device, url, account, password, was_started=False):
    """After its login has ended. An app that was started since asks by itself."""
    if isinstance(device, Device):
        return first_sign_in(device, url, account, password)
    if not was_started:
        wait(lambda: "sign_in_again" in device.ask("status")["keys"], f"{device.name} to say that it is out", 60, 0.1)
        device.open_sign_in()
    if WINDOWS:
        handle = wait(lambda: desktop.window("ClipCascade"), "the sign-in window", 60, 0.1)
        time.sleep(1.5)
        desktop.click(handle)
        device.type(password)
        device.key(win32con.VK_RETURN)
    else:
        type_sign_in(device, password)
    device.wait_ready(60)


def leave(device):
    """It is switched off."""
    device.ask("off") if isinstance(device, Phone) else device.quit()


def come_back(device):
    if isinstance(device, Phone):
        device.ask("on")
        return
    device.start()
    if isinstance(device, Device):
        assert device.ask("come_back") == {"signed_in": True}
    else:
        device.wait_ready(60)


def remove(device):
    """For good."""
    if isinstance(device, Phone):
        device.process.kill()
    else:
        device.kill()
        if not WINDOWS and not isinstance(device, Device):
            device.screen.close()


# What is under way ----------------------------------------------------------------------

def do(device, what, **values):
    """Most of this has the same name in phone/Phone.kt and in probe/file_operations.py."""
    return device.ask(what, **values) if isinstance(device, Phone) else files(device, what, **values)


def look(device):
    return do(device, "state")


def row(device, parcel):
    """The line of it in the list, with the desktop's words for how it ended."""
    found = next((found for found in look(device)["transfers"] if found["id"] == parcel), None)
    if found is None or not isinstance(device, Phone):
        return found
    outcome = found["outcome"] and re.sub("([A-Z])", r"_\1", found["outcome"]).lower()
    return {**found, "done": found["moved"], "reason": "cancelled_here" if outcome == "cancelled" else outcome}


def ended(device, parcel, reason, seconds=60):
    def over():
        found = row(device, parcel)
        return found and found["reason"]

    found = wait(over, lambda: f"{device.name}: the end; {row(device, parcel)}", seconds, 0.05)
    assert found == reason, f"{device.name} says {found}, not {reason}"


def moved(device, parcel, least, seconds=60):
    """Until so many bytes are there."""
    def far_enough():
        found = row(device, parcel)
        assert found is None or found["reason"] is None, f"{device.name}: ended early: {found['reason']}"
        return found and found["done"] >= least and found["done"]

    return wait(far_enough, lambda: f"{device.name}: {least} bytes; {row(device, parcel)}", seconds, 0.02)


def cancel(device, parcel):
    do(device, "cancel", id=parcel)


def received(device):
    """What is in the list of a device about files that came to it: {id: the line}."""
    return {found["id"]: found for found in look(device)["transfers"]
            if not (found["outgoing"] if isinstance(device, Phone) else found["direction"] == "send")}


# The server -----------------------------------------------------------------------------

def kept(server):
    """What lies on the server's disk: {id: size}."""
    found = {}
    for path in (server.folder / "held-files").iterdir():
        try:
            found[path.name] = path.stat().st_size
        except FileNotFoundError:
            pass  # Deleted a moment ago.
    return found


def nothing_kept(server, seconds=10):
    wait(lambda: not kept(server), lambda: f"the server to throw it away; it has {kept(server)}", seconds, 0.05)


def restart(server, **settings):
    server.saved()
    server.stop()
    server.start(**settings)


def database(server, statement):
    """Ask the server's database while the server is stopped, with the tool that comes with it."""
    with zipfile.ZipFile(os.environ["E2E_JAR"]) as jar:
        driver = jar.extract(next(name for name in jar.namelist() if re.fullmatch(r"BOOT-INF/lib/h2-[\d.]+\.jar", name)), WORK)
        settings = jar.read("BOOT-INF/classes/application.properties").decode()
    login = [value for option, name in (("-url", "url"), ("-user", "username"), ("-password", "password"))
             for value in (option, re.search(rf"^spring\.datasource\.{name}=\$\{{\w+:(.*)\}}\s*$", settings, re.M)[1])]
    done = subprocess.run(["java", "-cp", driver, "org.h2.tools.Shell", *login, "-sql", statement],
                          cwd=server.folder, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0 and "Error" not in done.stdout, done.stdout + done.stderr
    return done.stdout


def ends_in(server, seconds, table, where):
    """The time of something is nearly over. There is no setting for that, so the row is changed."""
    server.saved()
    server.stop()
    answer = database(server, f"UPDATE {table} SET ends_at = {int((time.time() + seconds) * 1000)} WHERE {where}")
    assert "Update count: 1" in answer, answer
    server.start()


def everything_it_has(server, name):
    """What is in its database, as text, and all of its files. Stops the server."""
    server.saved()
    server.stop()
    dump = WORK / f"{name}-database.sql"
    dump.unlink(missing_ok=True)
    database(server, f"SCRIPT TO '{dump.as_posix()}'")
    places = {dump, *(path for path in server.folder.rglob("*") if path.is_file())}
    assert any("logs" in path.parts for path in places), places
    return dump.read_text(encoding="utf-8"), places


def nowhere_in(places, private):
    """None of these texts and bytes, also not written as hex."""
    plain = [word.encode() if isinstance(word, str) else word for word in private]
    looked_for = [form for word in plain for form in (word, word.hex().encode(), word.hex().upper().encode())]
    found = {path for path in places if any(word in path.read_bytes() for word in looked_for)}
    assert not found, f"something private is in {found}"
