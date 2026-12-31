"""A phone signs in with the code on a computer's screen: the real server, the real desktop app and its window.

The phone is written twice: in Python from docs/v1/LINK.md, and the Android app's own JavaScript under node.
Both only know what the window shows. The server is reached at a localhost address, as for most people who
run it themselves, so the code has to name this computer in a way a phone can use.
"""
import base64
import sys
import time
from urllib.parse import urlsplit

import requests
from PIL import Image, ImageGrab

import read_qr
from harness import WINDOWS, App, Report, Server, print_logs, wait
from link_phone import AppPhone, NewPhone, Phone, own_addresses

ACCOUNT, PASSWORD, NEW_PASSWORD = "lan", "Mat-khau-2026", "Mat-khau-moi-2027"
OWN_ACCOUNT = "mai"  # With a key of its own.
TITLES = ("Thêm điện thoại", "Add a phone")

report = Report(f"Sign in with a code, {'Windows' if WINDOWS else 'Linux'}")
server = Server(18200, CC_SHARE_ENABLED="true", CC_NEW_ACCOUNTS_WITH_OWN_KEY="true")
app_phones = []

if WINDOWS:
    import win32con
    import win32gui

    import windows_desktop as desktop

    def make(name, language, **settings):
        return desktop.WindowsApp(name, language, settings)

    KEYS = {"Return": win32con.VK_RETURN, "Tab": win32con.VK_TAB, "Escape": win32con.VK_ESCAPE, "space": win32con.VK_SPACE}
else:
    from Xlib import X

    from screen import Screen, sign_in as type_sign_in

    def make(name, language, **settings):
        return App(name, language, settings, Screen())

# One at a time, because on Windows they share the screen and the clipboard.
computer, elsewhere = make("link-an", "vi"), make("link-elsewhere", "en")
plain = make("link-plain", "en", cipher_enabled=False)
own_key = make("link-own-key", "vi")
apps = [computer, elsewhere, plain, own_key]


# The person at the computer --------------------------------------------------

def sign_in(app, address, password=PASSWORD, account=ACCOUNT):
    app.start()
    if WINDOWS:
        desktop.sign_in(app, address, account, password)
    else:
        type_sign_in(app, password, address, account)
    if urlsplit(address).hostname != "127.0.0.1":
        app.goes_on_over_an_open_line()
    app.wait_ready(60)


def press(app, *keys):
    for key in keys:
        app.key(KEYS[key]) if WINDOWS else app.screen.key(key)
        time.sleep(0.1)


def window(app):
    find = desktop.window if WINDOWS else app.screen.window
    return next(filter(None, map(find, TITLES)), None)


def picture(app):
    shown = window(app)
    if WINDOWS:
        return ImageGrab.grab(bbox=win32gui.GetWindowRect(shown))
    size = shown.get_geometry()
    raw = shown.get_image(0, 0, size.width, size.height, X.ZPixmap, 0xFFFFFFFF).data
    return Image.frombytes("RGB", (size.width, size.height), raw, "raw", "BGRX")


def view(app):
    return app.ask("link")


def reach(app, phase, *reasons, seconds=20):
    def look():
        found = view(app)
        return found["phase"] == phase and found

    found = wait(look, f"the window to say {phase!r}; it says {view(app)}", seconds, 0.05)
    assert found.get("reason") in (reasons or (None,)), found
    time.sleep(0.5)  # The window follows a moment later.
    return found


def code_on_screen(app, other_than=None, seconds=20):
    """What a camera reads."""
    problem = "nothing yet"

    def look():
        nonlocal problem
        try:
            text, width = read_qr.read(picture(app))
        except (AssertionError, KeyError, StopIteration, UnicodeDecodeError) as error:  # Not drawn, or half drawn.
            problem = error
            return None
        return text != other_than and (text, width)

    try:
        text, width = wait(look, "", seconds, 0.3)
    except AssertionError:
        raise AssertionError(f"no new code on the screen after {seconds} s ({problem})") from None
    assert width >= 280, f"only {width} pixels wide"
    return text


def open_window(app):
    """Choose the entry of the tray menu. Returns what the QR code in the window says."""
    if window(app):  # Left by a check that failed.
        close_window(app)
    app.ask("click", key="link")
    shown = wait(lambda: window(app), "the window", 30, 0.05)
    reach(app, "waiting")
    if WINDOWS:
        desktop.click(shown, 30, 45)
    return code_on_screen(app)


def new_code(app, before):
    press(app, "Return")  # The keyboard is on this button.
    return code_on_screen(app, other_than=before)


def close_window(app):
    press(app, "Escape")
    wait(lambda: not window(app), "the window to close", 10)


def let_in(app):
    press(app, "Tab", "Tab", "space")


def say_no(app):
    press(app, "Tab", "space")


def app_phone(code):
    phone = AppPhone(code)
    app_phones.append(phone)
    phone.question = phone.next("question")
    return phone


def not_let_in(phone, seconds=10):
    """The server says so within this time, and there is no session."""
    wait(lambda: phone.finish() == 410, "the end of the link for the phone", seconds, 0.2)


# Clipboards -----------------------------------------------------------------

def both_ways(app, clipboard):
    texts = f"từ máy tính {time.time()}", f"từ điện thoại {time.time()}"
    time.sleep(1)
    desktop.copy("text", texts[0]) if WINDOWS else app.screen.copy(texts[0])
    assert clipboard.wait_for(texts[0]), "the computer's text did not reach the phone"
    clipboard.send(texts[1])
    wait(lambda: (desktop.clipboard_text() if WINDOWS else app.screen.text()) == texts[1],
         "the phone's text on the computer", 20, 0.1)


# The checks -----------------------------------------------------------------

def start():
    seconds = server.start()
    server.add_user(ACCOUNT, PASSWORD)
    sign_in(computer, server.url)
    return f"server up in {seconds:.1f} s"


def signs_in():
    code = open_window(computer)
    phone = Phone(code)
    address = urlsplit(phone.server)
    assert address.scheme == "http" and address.port == server.port and not address.hostname.startswith("127."), phone.server
    page = requests.get(phone.server + "/link", timeout=10)
    assert page.ok and "link.js" in page.text and not page.cookies, "the page behind the code"
    number = phone.claim()
    shown = reach(computer, "claimed")
    assert (shown["number"], shown["name"], shown["kind"]) == (number, "RMX3301", "android"), shown
    assert phone.claim() == number, "asking again gave another number"
    press(computer, "Return")
    press(computer, "Tab", "Tab", "Return")  # Not even with the keyboard on "Let it in".
    time.sleep(1.5)
    assert phone.finish() == 202 and view(computer)["phase"] == "claimed", "Enter let the phone in"
    press(computer, "space")
    wait(lambda: phone.finish() == 200, "the phone to be let in", 10, 0.2)
    assert phone.finish() == 410, "it can be done twice"
    assert phone.account["encryption"] is True and len(base64.b64decode(phone.account["key"])) == 32
    assert phone.signed_in()
    reach(computer, "done")
    signs_in.phone = phone
    clipboard = phone.clipboard()
    try:
        both_ways(computer, clipboard)
    finally:
        clipboard.disconnect()
    close_window(computer)
    return f"at {phone.server}, also {phone.hosts}; text both ways with the key from the code"


def the_apps_own_phone():
    code = open_window(computer)
    phone = app_phone(code)
    assert phone.question["addresses"][0] == Phone(code).server, phone.question
    number = phone.next("number")["number"]
    shown = reach(computer, "claimed")
    assert (shown["number"], shown["name"]) == (number, "Máy của Lan"), shown
    let_in(computer)
    end = phone.next("end")
    assert "reason" not in end and end["session"] == "OK" and end["settings"]["server_mode"] == "P2S", end
    Phone.private += [end["account"]["key"], end["cookies"]["JSESSIONID"]]
    signed_in = Phone(code)
    signed_in.server, signed_in.account = end["address"], end["account"]
    signed_in.web.cookies.update(end["cookies"])
    clipboard = signed_in.clipboard()
    try:
        both_ways(computer, clipboard)
    finally:
        clipboard.disconnect()
    reach(computer, "done")
    close_window(computer)
    return f"at {end['address']}, text both ways"


def share_entry(app, state):
    """The entry is always in the tray menu. What it does follows what the server says."""
    wait(lambda: app.ask("status")["share"] == state, f"the app to know that Share is {state}", 20, 0.2)
    assert "share" in app.ask("status")["keys"], "no entry in the menu"


def share_page_in_the_tray():
    share_entry(computer, "on")
    info = requests.get(server.url + "/share-info", timeout=10).json()
    assert info["enabled"] is True and requests.get(server.url + "/share", timeout=10).ok, info
    return "the server offers it and the menu has it"


def refused():
    code = open_window(computer)
    phone = Phone(code)
    phone.claim()
    reach(computer, "claimed")
    say_no(computer)
    reach(computer, "failed", "refused")
    not_let_in(phone)
    second = new_code(computer, code)
    phone = app_phone(second)
    phone.next("number")
    reach(computer, "claimed")
    say_no(computer)
    end = phone.next("end")
    assert end["reason"] == "refused" and not end["mayBeSignedIn"], end
    assert Phone(code).try_claim().status_code == 410 and Phone(second).try_claim().status_code == 410
    close_window(computer)


def second_phone():
    code = open_window(computer)
    first, second = Phone(code), Phone(code, "Máy lạ")
    number = first.claim()
    assert second.try_claim().status_code == 409 and second.finish() == 410
    late = app_phone(code)
    assert late.next("end")["reason"] == "taken"
    shown = reach(computer, "claimed")
    assert (shown["number"], shown["name"]) == (number, "RMX3301"), "the second phone took the place of the first"
    let_in(computer)
    wait(lambda: first.finish() == 200, "the first phone to be let in", 10, 0.2)
    assert second.finish() == 410 and first.signed_in()
    close_window(computer)


def closing_the_window():
    phone = Phone(open_window(computer))
    close_window(computer)
    wait(lambda: phone.try_claim().status_code == 410, "the end of a code nobody used", 10, 0.2)
    phone = Phone(open_window(computer))
    phone.claim()
    reach(computer, "claimed")
    close_window(computer)
    not_let_in(phone)


def the_phone_cancels():
    """The computer stops asking and shows a new code. The window stays open for the next check."""
    code = open_window(computer)
    phone = app_phone(code)
    phone.next("number")
    reach(computer, "claimed")
    started = time.monotonic()
    phone.cancel()
    assert phone.next("end")["reason"] == "cancelled"
    assert reach(computer, "waiting", seconds=10)["cancelled"] is True, view(computer)
    seconds = time.monotonic() - started
    newer = code_on_screen(computer, other_than=code)
    assert Phone(code).try_claim().status_code == 410 and Phone(newer).id != Phone(code).id
    return f"the window says so after {seconds:.1f} s and shows a new code"


def runs_out():
    """Goes on where the last check ended: with a new code, or with the button for one."""
    started = time.monotonic()
    code = code_on_screen(computer) if view(computer)["phase"] == "waiting" else new_code(computer, None)
    old = Phone(code)
    left = view(computer)["left"]
    assert 100 < left <= 120, left
    newer = code_on_screen(computer, other_than=code, seconds=135)
    seconds = time.monotonic() - started
    assert seconds > 100, f"already after {seconds:.0f} s"
    assert old.try_claim().status_code == 410, "the old code still works"
    end = app_phone(code).next("end")
    assert end["reason"] == "expired", end
    phone = Phone(newer)
    assert (phone.server, phone.hosts) == (old.server, old.hosts) and phone.secret != old.secret and phone.id != old.id
    phone.claim()
    reach(computer, "claimed")
    let_in(computer)
    wait(lambda: phone.finish() == 200, "the phone with the new code", 10, 0.2)
    reach(computer, "done")
    close_window(computer)
    return f"a new code by itself after {seconds:.0f} s"


def server_restarts():
    code = open_window(computer)
    phone = app_phone(code)
    phone.next("number")
    reach(computer, "claimed")
    server.stop()
    server.start(CC_SHARE_ENABLED="false")
    end = phone.next("end", 30)
    assert end["reason"] in ("interrupted", "refused"), end
    found = reach(computer, "failed", "left", "connection", seconds=30)
    computer.wait_ready(45)
    share_entry(computer, "off")
    again = Phone(new_code(computer, code))
    again.claim()
    reach(computer, "claimed")
    let_in(computer)
    wait(lambda: again.finish() == 200, "a phone after the restart", 10, 0.2)
    close_window(computer)
    assert signs_in.phone.signed_in(), "a phone that was let in before has to sign in again"
    return f"the phone says {end['reason']!r}, the computer {found['reason']!r}; a new code works"


def share_switched_off():
    """After the restart above: a window that says so, not a missing entry."""
    find = desktop.window if WINDOWS else computer.screen.window
    title = "Chia sẻ với người khác"
    computer.ask("click", key="share")
    wait(lambda: find(title), "the window that says why", 20)
    time.sleep(1)
    press(computer, "Escape")
    wait(lambda: not find(title), "the window to close", 10)
    return "the entry opens a window that says why"


def signing_out():
    phone = Phone(open_window(computer))
    phone.claim()
    reach(computer, "claimed")
    started = time.monotonic()
    computer.quit("logout")
    assert phone.finish() == 410, "the link outlived the sign-in"
    assert not window(computer), "the window is still there"
    assert signs_in.phone.signed_in(), "a phone that was let in earlier went with it"
    return f"{time.monotonic() - started:.1f} s"


def another_address():
    """Then the code names that one and no other."""
    address = f"http://{own_addresses()[0]}:{server.port}"
    sign_in(elsewhere, address)
    phone = Phone(open_window(elsewhere))
    assert (phone.server, phone.hosts) == (address, []), (phone.server, phone.hosts)
    phone.claim()
    reach(elsewhere, "claimed")
    let_in(elsewhere)
    wait(lambda: phone.finish() == 200, "the phone to be let in", 10, 0.2)
    close_window(elsewhere)
    another_address.phone = phone


def password_changes():
    """In the middle of it, on the web page. Nobody gets in, and who was let in before is out as well."""
    phone = Phone(open_window(elsewhere))
    phone.claim()
    reach(elsewhere, "claimed")
    server.change_password(ACCOUNT, PASSWORD, NEW_PASSWORD)
    assert phone.finish() == 410, "the link outlived the password"
    assert not another_address.phone.signed_in(), "a phone that was let in earlier is still signed in"
    reach(elsewhere, "failed", "sign_in")
    close_window(elsewhere)


def without_encryption():
    sign_in(plain, server.url, password=NEW_PASSWORD)
    phone = Phone(open_window(plain))
    phone.claim()
    reach(plain, "claimed")
    let_in(plain)
    wait(lambda: phone.finish() == 200, "the phone to be let in", 10, 0.2)
    assert phone.account["encryption"] is False and phone.account["key"] == "", "a key that nobody uses was handed over"
    clipboard = phone.clipboard()
    try:
        both_ways(plain, clipboard)
    finally:
        clipboard.disconnect()
    close_window(plain)
    plain.quit()


def a_key_of_its_own():
    """Content v 2: the box is made when somebody lets the phone in, with keys that both have made for it."""
    server.add_user(OWN_ACCOUNT, PASSWORD, own_key=True)
    sign_in(own_key, server.url, account=OWN_ACCOUNT)
    Phone.private.extend(own_key.ask("secrets"))
    code = open_window(own_key)
    assert Phone(code).try_claim().status_code == 403, "a phone that does not know the new key got further"
    phone = NewPhone(code)
    number = phone.claim()
    shown = reach(own_key, "claimed")
    assert shown["number"] == number, shown
    let_in(own_key)
    wait(lambda: phone.finish() == 200, "the phone to be let in", 10, 0.2)
    reach(own_key, "done")
    close_window(own_key)
    login = own_key.ask("account")
    assert login["own_key"] and phone.account["keyId"] == login["keyId"], "another key"
    answer = phone.web.get(phone.server + "/account-protection", timeout=10).json()
    assert answer == {"v": 2, "keyId": login["keyId"]}, answer
    own_key.quit()
    return "the phone has the key of the account; one from before is refused and the code stays good"


def nothing_private_in_logs():
    texts = {"server": server.log(), **{f"{app.name} {kind}": text for app in apps
                                       for kind, text in (("log", app.log()), ("output", app.output()))}}
    assert Phone.private and all(texts[name] for name in ("server", "link-an log")), "no logs"
    found = {name for name, text in texts.items() for private in Phone.private if private in text}
    assert not found, f"something private is in {found}"
    return f"{len(set(Phone.private))} secrets looked for"


def main():
    only = sys.argv[1:]  # Parts of titles, to repeat a few checks by hand.

    def check(title, run):
        if not only or any(part in title for part in only):
            report.check(title, run)

    report.need("Sign in on the computer, with the server at localhost", start)
    check("A phone signs in with what the window shows", signs_in)
    check("The Android app's own code signs in", the_apps_own_phone)
    check("The Share page in the tray menu", share_page_in_the_tray)
    check("Not my phone", refused)
    check("A second phone with the same code", second_phone)
    check("Closing the window ends it", closing_the_window)
    check("Cancel on the phone", the_phone_cancels)
    check("A code runs out", runs_out)
    check("The server restarts meanwhile", server_restarts)
    check("Share is switched off on the server", share_switched_off)
    check("Signing out on the computer meanwhile", signing_out)
    computer.kill()
    check("The computer uses an address others can reach", another_address)
    check("The password changes meanwhile", password_changes)
    elsewhere.kill()
    check("A computer without encryption", without_encryption)
    check("An account with a key of its own", a_key_of_its_own)
    check("Nothing private in the logs", nothing_private_in_logs)


try:
    main()
finally:
    server.stop()
    for phone in app_phones:
        phone.kill()
    for app in apps:
        app.kill()
        if not WINDOWS:
            app.screen.close()
    code = report.finish()
    if code:
        print_logs([app for app in apps if app.process is not None], [server])
sys.exit(code)
