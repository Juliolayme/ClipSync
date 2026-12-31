"""Pinned items on two real desktop apps at the real server (docs/v1/PINS.md): with an account as it is today, and with
one that has a key of its own. Linux only, because it needs two screens. There is no password store on the machine
that runs this, so an app that ends takes its history with it and begins like a new device."""
import sys
import time

from harness import App, Report, Server, print_logs, wait
from screen import Screen, sign_in

PASSWORD = "Mat-khau-2026-moi"
LONG = "Mục dài: " + "nội dung cần giữ lại " * 20_000

report = Report("Pinned items, Linux")
server = Server(18130)
pair = ()


def pinned(app):
    return {item.get("text", "image")[:40] for item in app.history() if item["pinned"]}


def alike(expected, what, seconds=20):
    try:
        wait(lambda: all(pinned(app) == expected for app in pair), what, seconds)
    except AssertionError as error:
        raise AssertionError(f"{error}; {[pinned(app) for app in pair]}") from None


def copy_and_pin(app, text):
    app.screen.copy(text)
    wait(lambda: any(item.get("text") == text[:300] or item.get("text", "").startswith(text[:40]) for item in app.history()), "the copy in the history", 15)
    app.ask("pins", do="pin", text=next(item["text"] for item in app.history() if item.get("text", "").startswith(text[:40])))


def start(account, own_key):
    global pair
    for app in pair:
        app.quit()
        app.screen.close()
    if own_key:
        server.saved()
        server.stop()
        server.start(CC_NEW_ACCOUNTS_WITH_OWN_KEY="true")
    pair = tuple(App(f"pins-{account}-{name}", "vi", {"device_name": name}, Screen()) for name in ("an", "binh"))
    server.add_user(account, PASSWORD, own_key=own_key)
    for app in pair:
        app.start()
        sign_in(app, PASSWORD, server.url, account)
        app.wait_ready(90)
    assert all(app.ask("account")["own_key"] == own_key for app in pair)
    for one, other in (pair, pair[::-1]):
        wait(lambda: any(device["features"][-1:] == ["pins"] for device in one.ask("files", do="state")["devices"]), "each other", 30)
    return "two apps signed in"


def both_ways():
    an, binh = pair
    copy_and_pin(an, "số tài khoản của An")
    alike({"số tài khoản của An"}, "the pin on the other one")
    copy_and_pin(binh, LONG)
    alike({"số tài khoản của An", LONG[:40]}, "the long one the other way")
    binh.ask("pins", do="unpin", text="số tài khoản của An")
    alike({LONG[:40]}, "the unpin")
    before = an.screen.text()
    an.ask("pins", do="pin", text="số tài khoản của An")
    alike({"số tài khoản của An", LONG[:40]}, "pinned again")
    assert an.screen.text() == before, "the clipboard changed"


def one_is_off():
    an, binh = pair
    binh.quit()
    copy_and_pin(an, "ghim lúc máy kia tắt")
    an.ask("pins", do="delete", text="số tài khoản của An")
    time.sleep(1)
    binh.start()
    binh.wait_ready(60)
    alike({"ghim lúc máy kia tắt", LONG[:40]}, "what happened while it was off")
    assert len(binh.history()) == 2, "more than what is pinned"


def the_server_restarts():
    an, binh = pair
    server.saved()
    server.stop()
    an.ask("pins", do="unpin", text="ghim lúc máy kia tắt")
    copy_and_pin(binh, "ghim lúc máy chủ tắt")
    server.start()
    alike({"ghim lúc máy chủ tắt", LONG[:40]}, "after the restart", 90)


def switched_off_and_cleared():
    an, binh = pair
    binh.ask("pins", do="switch", on=False)
    copy_and_pin(an, "ghim lúc công tắc tắt")
    time.sleep(2)
    assert "ghim lúc công tắc tắt" not in pinned(binh)
    binh.ask("pins", do="switch", on=True)
    alike({"ghim lúc máy chủ tắt", "ghim lúc công tắc tắt", LONG[:40]}, "switched on again")
    kept = pinned(an)
    binh.ask("pins", do="clear")
    time.sleep(3)
    assert (pinned(an), binh.history()) == (kept, []), (pinned(an), binh.history())


def nothing_readable():
    for app in pair:
        assert "ghim lúc" not in app.log() + app.output()
    for folder in (server.folder, *(app.user_data for app in pair)):
        for path in folder.rglob("*"):
            assert not path.is_file() or "ghim lúc".encode() not in path.read_bytes(), path
    return "neither in the files of the server nor in those and the logs of the apps"


def main():
    report.need("Server starts", lambda: f"{server.start():.1f} s")
    for account, own_key, name in (("lan", False, "today's way"), ("minh", True, "a key of its own")):
        report.need(f"Sign in, {name}", lambda: start(account, own_key))
        for title, run in (
                ("Pin and unpin both ways", both_ways), ("What happened while one was off", one_is_off),
                ("The server restarts", the_server_restarts), ("Switched off, and cleared on one", switched_off_and_cleared),
                ("Nothing readable on any disk", nothing_readable)):
            report.check(f"{title}, {name}", run)


try:
    main()
finally:
    for app in pair:
        app.kill()
        app.screen.close()
    server.stop()
    code = report.finish()
    if code:
        print_logs([app for app in pair if app.process is not None], [server])
sys.exit(code)
