"""Two real desktop apps on one account through the real server, in relay mode."""
import sys
import threading
import time

import linux_checks as checks
from harness import App, Network, Report, Server, picture, print_logs, same_picture, wait
from screen import Screen, sign_in

ACCOUNT, PASSWORD, NEW_PASSWORD = "lan", "Mat-khau-2026", "Mat-khau-moi-2027"
HISTORY_TITLES = ("Clipboard history", "Lịch sử sao chép")

report = Report("Relay mode, two Linux desktops")
server = Server(18080)
networks = {}


def computer(name, language, **settings):
    app = App(name, language, settings, Screen())
    networks[name] = Network(server.port)
    return app


an = computer("an", "vi")
binh = computer("binh", "en")
stranger = computer("stranger", "en")
plain = computer("plain", "en", cipher_enabled=False)
apps = [an, binh, stranger, plain]


def first_start():
    seconds = server.start()
    server.add_user(ACCOUNT, PASSWORD)
    server.add_user("minh", PASSWORD)
    return f"server up in {seconds:.1f} s"


def sign_in_on_two_computers():
    an.start()
    sign_in(an, PASSWORD, networks["an"].url, ACCOUNT)
    binh.start()
    sign_in(binh, "sai-mat-khau", networks["binh"].url, ACCOUNT)
    wait(lambda: "Login failed: bad_credentials" in binh.log(), "the refusal", 15)
    time.sleep(0.5)
    assert binh.screen.window("ClipCascade"), "the window closed after a wrong password"
    sign_in(binh, PASSWORD)  # The rejected password is selected, so typing replaces it.
    an.wait_ready()
    binh.wait_ready()
    return "typed into the sign-in window; a wrong password first on one of them"


def histories():
    """Both lists hold the same copies and say where each came from."""
    text, back = f"lịch sử {time.time()}", f"history {time.time()}"
    checks.arrives(an, binh, text)
    checks.settle(an.screen, binh.screen)
    checks.arrives(binh, an, back)
    checks.settle(an.screen, binh.screen)
    content = picture(77)
    an.screen.copy_image(content)
    wait(lambda: same_picture(binh.screen.image(), content), "the picture", 15)
    checks.settle(an.screen, binh.screen)
    for app, sources in ((an, ["local", "remote", "local"]), (binh, ["remote", "local", "remote"])):
        shown = [(item["kind"], item.get("text"), item["source"]) for item in app.history()[:3]]
        expected = list(zip(("image", "text", "text"), (None, back, text), sources))
        assert shown == expected, f"{app.name} shows {shown}"
    assert [item["text"] for item in binh.history("lich su")][0] == text, "searching without accents"
    return "text and image, with the right source on each side"


def open_history(app, rows=True):
    """Seconds until the window is there, and until it shows its rows."""
    started = time.monotonic()
    app.ask("click", key="history")
    window = wait(lambda: next(filter(None, map(app.screen.window, HISTORY_TITLES)), None),
                  "the history window", 20, 0.01)
    visible = time.monotonic() - started
    if rows:
        wait(lambda: app.screen.colors(window, 20, 70, 300, 200) > 6, "rows in the window", 20, 0.01)
    return visible, time.monotonic() - started


def close_history(app):
    app.screen.key("Escape")
    wait(lambda: not any(map(app.screen.window, HISTORY_TITLES)), "the history window to close", 10)


def copy_again_from_history():
    old = f"tim lai {time.time()}"
    checks.arrives(an, binh, old)
    checks.settle(an.screen, binh.screen)
    checks.arrives(binh, an, "nội dung mới hơn")
    checks.settle(an.screen, binh.screen)
    before = len(binh.screen.changes)
    open_history(an)
    time.sleep(0.4)
    an.screen.type(old)
    time.sleep(0.6)
    an.screen.key("Return")
    wait(lambda: binh.screen.text() == old, "the old text on the other computer", 10)
    wait(lambda: not any(map(an.screen.window, HISTORY_TITLES)), "the window to close by itself", 10)
    checks.settle(an.screen, binh.screen)
    assert an.screen.text() == old
    assert len(binh.screen.changes) - before == 1, "it arrived more than once"
    # The same for something received, sent back to where it came from.
    open_history(an)
    time.sleep(0.4)
    an.screen.type("noi dung moi hon")
    time.sleep(0.6)
    an.screen.key("Return")
    wait(lambda: binh.screen.text() == "nội dung mới hơn", "a received text copied again", 10)
    return "searched, pressed Enter; it was sent on"


def paused():
    try:
        return copies_while_paused()
    finally:
        if an.ask("pause")["active"]:
            an.ask("click", key="resume")  # Or every later check would find nothing arriving.
            time.sleep(1)


def copies_while_paused():
    """Copies made while paused stay here, also after a lost connection, a restart and the end of the pause."""
    checks.arrives(an, binh, "trước khi tạm dừng")
    checks.settle(an.screen, binh.screen)
    an.ask("click", key="pause_15")
    wait(lambda: an.ask("status")["state"].startswith("Tạm dừng đến "), "the menu to say so", 5)
    time.sleep(1)
    changes, sent = len(binh.screen.changes), networks["an"].sent
    an.screen.copy("chép khi tạm dừng 1")
    time.sleep(2)
    assert networks["an"].sent - sent < 300, f"{networks['an'].sent - sent} bytes went to the server"

    binh.screen.copy("đến khi tạm dừng")
    wait(lambda: any(item.get("text") == "đến khi tạm dừng" for item in an.history()), "the arrival in the history", 15)
    assert an.screen.text() == "chép khi tạm dừng 1", "what arrived replaced what was being copied"
    newest = an.history()[0]
    assert newest["source"] == "remote" and newest.get("paused"), newest
    wait(lambda: "Nhận khi tạm dừng: 1 mục…" in an.ask("status")["menu"], "the number in the menu", 5)

    networks["an"].cut()
    wait(lambda: not an.ask("status")["connected"], "noticing the loss", 10)
    an.wait_ready(40)
    an.screen.copy("chép khi tạm dừng 2")
    time.sleep(1)
    an.quit()
    an.start()
    an.wait_ready(20)
    assert an.ask("pause")["active"], "a restart ended the pause"
    an.screen.copy("chép khi tạm dừng 3")
    time.sleep(1.5)
    assert len(binh.screen.changes) == changes + 1, "something else than its own copy reached the other computer"

    an.ask("click", key="resume")
    time.sleep(3)
    assert len(binh.screen.changes) == changes + 1, "the end of the pause sent what was copied during it"
    assert not [item for item in an.history() if "chép khi tạm dừng" in item.get("text", "")]
    checks.arrives(an, binh, "sau khi tạm dừng")
    checks.settle(an.screen, binh.screen)
    checks.arrives(binh, an, "đi về bình thường")
    return f"kept over a lost connection and a restart; {an.notifications()[-1:]}"


def next_copy_stays():
    checks.settle(an.screen, binh.screen)
    changes = len(binh.screen.changes)
    an.ask("click", key="hold_next")
    an.screen.copy("chỉ ở máy này")
    wait(lambda: any(item.get("text") == "chỉ ở máy này" and item.get("here") for item in an.history()),
         "the mark in the history", 10)
    time.sleep(1.5)
    assert len(binh.screen.changes) == changes, "it was sent"
    an.screen.copy("<b>đậm</b>, giữ nguyên  mọi ký tự\t")
    wait(lambda: binh.screen.text() == "<b>đậm</b>, giữ nguyên  mọi ký tự\t", "the copy after it", 15)
    checks.settle(an.screen, binh.screen)
    changes = len(binh.screen.changes)
    an.ask("click", key="plain_text")
    wait(lambda: any("Đã bỏ định dạng" in line for line in an.notifications()), "the word that it is done", 10)
    time.sleep(1.5)
    assert an.screen.text() == "<b>đậm</b>, giữ nguyên  mọi ký tự\t" and len(binh.screen.changes) == changes
    an.screen.copy("https://example.com/?id=1&utm_source=x")
    wait(lambda: binh.screen.text() == "https://example.com/?id=1&utm_source=x", "the link", 15)
    an.ask("click", key="clean_link")
    window = wait(lambda: an.screen.window("Lịch sử sao chép"), "the window for the link", 20)
    wait(lambda: an.screen.colors(window, 20, 70, 300, 200) > 6, "its text", 20)
    time.sleep(0.4)
    an.screen.key("Return")
    wait(lambda: binh.screen.text() == "https://example.com/?id=1", "the clean link on the other computer", 15)
    return "kept here, plain text not sent twice, a clean link sent as a new copy"


def history_window_with_1000():
    assert an.ask("fill_history", count=1000) >= 1000
    times = []
    for _ in range(3):
        times.append(open_history(an))
        close_history(an)
        time.sleep(0.5)
    return "; ".join(f"window {visible:.2f} s, rows {shown:.2f} s" for visible, shown in times)


def another_account():
    stranger.start()
    sign_in(stranger, PASSWORD, networks["stranger"].url, "minh")
    stranger.wait_ready()
    before = len(stranger.screen.changes)
    checks.arrives(an, binh, "chỉ dành cho Lan")
    content = picture(88)
    binh.screen.copy_image(content)
    wait(lambda: same_picture(an.screen.image(), content), "the picture", 15)
    mine = len(an.screen.changes), len(binh.screen.changes)
    time.sleep(2)
    assert len(stranger.screen.changes) == before and not stranger.history(), "another account received something"
    stranger.screen.copy("của Minh")
    time.sleep(2)
    assert (len(an.screen.changes), len(binh.screen.changes)) == mine, "another account's copy arrived"
    stranger.quit()


def without_encryption():
    """The third computer has encryption switched off; the other two have it on."""
    plain.start()
    sign_in(plain, PASSWORD, networks["plain"].url, ACCOUNT)
    plain.wait_ready()
    time.sleep(1)
    before = len(plain.screen.changes)
    checks.arrives(an, binh, "vẫn chạy giữa hai máy có mã hóa")
    mine = len(an.screen.changes), len(binh.screen.changes)
    plain.screen.copy("không mã hóa")
    time.sleep(2)
    assert len(plain.screen.changes) == before + 1, "something unreadable reached the clipboard"
    assert (len(an.screen.changes), len(binh.screen.changes)) == mine, "unencrypted text was accepted"
    checks.settle(an.screen, binh.screen)
    checks.arrives(binh, an, "và vẫn chạy sau đó")
    return "the two encrypted computers keep working; nothing unreadable reaches a clipboard"


def mismatch_message():
    """Both sides received something they could not read, more than once, and each is told once."""
    told = {app.name: [line for line in app.notifications() if "ncrypt" in line or "ã hóa" in line]
            for app in (an, binh, plain)}
    assert all(len(lines) == 1 for lines in told.values()), f"told: {told}"
    return told["an"][0]


def network_lost():
    for name in ("an", "binh"):
        networks[name].down()
    wait(lambda: not an.ask("status")["connected"], "noticing the loss", 10)
    state = an.ask("status")["state"]
    an.screen.copy("chép lúc mất mạng")
    time.sleep(12)
    for name in ("an", "binh"):
        networks[name].up()
    started = time.monotonic()
    an.wait_ready(40)
    binh.wait_ready(40)
    seconds = time.monotonic() - started
    time.sleep(2)
    late = "arrived" if binh.screen.text() == "chép lúc mất mạng" else "never arrived"
    checks.arrives(an, binh, "có mạng lại rồi")
    checks.settle(an.screen, binh.screen)
    checks.arrives(binh, an, "network is back")
    return (f"menu said {state!r}; both back {seconds:.0f} s after the network; a copy made meanwhile {late}; "
            f"notifications: {an.notifications()[-2:]}")


def idle_while_the_other_is_cut_off():
    """Saves a minute: the next check needs one computer to be cut off for that long."""
    networks["an"].freeze()  # As when a laptop leaves the Wi-Fi.
    network = networks["an"]
    network.frozen_at, network.noticed_at = time.monotonic(), None

    def watch():
        while an.ask("status")["connected"]:
            time.sleep(0.5)
        network.noticed_at = time.monotonic()

    threading.Thread(target=watch, daemon=True).start()
    return checks.idle_cost(binh)


def silent_loss():
    """The connection is dead but nobody was told. The app gives up after 30 s without a sign of life."""
    network = networks["an"]
    try:
        wait(lambda: network.noticed_at, "the menu still says connected 75 s after the network died",
             network.frozen_at + 75 - time.monotonic(), 0.5)
    finally:
        network.thaw()
    noticed = network.noticed_at - network.frozen_at
    assert noticed < 40, f"noticed only after {noticed:.0f} s"
    started = time.monotonic()
    an.wait_ready(40)
    time.sleep(1)
    checks.arrives(binh, an, "sau khi mất mạng âm thầm")
    return f"noticed after {noticed:.0f} s, back {time.monotonic() - started:.0f} s after the network returned"


def app_restart():
    text = "trước khi khởi động lại"
    checks.arrives(an, binh, text)
    binh.quit()
    an.screen.copy("mới hơn, chép khi máy kia tắt")
    time.sleep(0.5)
    binh.start()
    binh.wait_ready(20)
    assert "Login successful" not in binh.log(), "it asked the server for a new sign-in"
    time.sleep(1.5)
    assert an.screen.text() == "mới hơn, chép khi máy kia tắt", "starting the app sent its old clipboard to the others"
    checks.arrives(an, binh, "sau khi khởi động lại")
    history = binh.ask("history")
    kept = [item["text"] for item in history["items"] if item["kind"] == "text"]
    if history["persistent"]:
        assert text in kept, "the history is gone"
        return "still signed in, history kept"
    assert text not in kept, "an old copy came back as a new one"
    assert not (binh.folder / "CLIPBOARD_HISTORY").exists() and not binh.history_file.exists(), (
        "something was written to disk")
    return "still signed in; without a keyring the history starts empty and nothing is on disk"


def start_without_network():
    """The computer is on before its Wi-Fi is."""
    binh.quit()
    networks["binh"].down()
    binh.start()
    wait(lambda: binh.ask("status")["tray"], "the tray without a connection", 30, 0.2)
    state = binh.ask("status")["state"]
    assert not binh.screen.window("ClipCascade"), "it asked to sign in although only the network was missing"
    time.sleep(1.5)
    binh.screen.copy("chép khi chưa có mạng")
    wait(lambda: [item.get("text") for item in binh.history()][:1] == ["chép khi chưa có mạng"],
         "the copy in the history", 10, 0.2)
    networks["binh"].up()
    started = time.monotonic()
    binh.wait_ready(30)
    seconds = time.monotonic() - started
    time.sleep(1)
    checks.arrives(an, binh, "có mạng rồi")
    checks.settle(an.screen, binh.screen)
    checks.arrives(binh, an, "gửi được luôn")
    return f"menu said {state!r}; connected {seconds:.0f} s after the network came up, without a question"


def restart_server(patience=45):
    server.stop()
    wait(lambda: not an.ask("status")["connected"], "noticing that the server is gone", 15)
    time.sleep(2)
    server.start()
    started = time.monotonic()
    an.wait_ready(patience)
    binh.wait_ready(patience)
    seconds = time.monotonic() - started
    time.sleep(1)
    checks.arrives(an, binh, f"máy chủ đã chạy lại {time.time()}")
    checks.settle(an.screen, binh.screen)
    checks.arrives(binh, an, f"server is back {time.time()}")
    return f"both back {seconds:.0f} s after the server"


def sign_in_again(app, password):
    if app.process.poll() is None:
        app.quit("logout")
    app.start()
    sign_in(app, password)
    app.wait_ready()


def told_to_sign_in(app, before):
    words = ("sign in", "đăng nhập")
    status = app.ask("status")
    shown = app.notifications()[before:]
    assert any(word in line.lower() for line in shown + status["menu"][:2] for word in words), (
        f"status {status['state']!r}, notifications {shown}: nothing says to sign in again")
    return f"status {status['state']!r}, notifications {shown}"


def restart_without_saved_sessions():
    """The server can be told to forget sign-ins when it stops. Then the user has to hear about it."""
    before = len(an.notifications())
    server.stop()
    server.start(CC_SESSION_PERSISTENCE_ENABLED="false")
    time.sleep(12)  # Longer than one retry.
    assert not an.ask("status")["connected"], "an old session was let back in"
    return told_to_sign_in(an, before)


def sign_in_after_server_restart():
    for app in (an, binh):
        sign_in_again(app, PASSWORD)
    checks.arrives(an, binh, "đăng nhập lại xong")
    return "signed out from the menu, opened the app and typed only the password"


def photos_with_trial_settings():
    """The trial kit's server takes 20 MiB, so photos and screenshots pass."""
    server.stop()
    server.start(CC_MAX_MESSAGE_SIZE_IN_MiB="20")
    for app in (an, binh):
        app.wait_ready(45)
    photo = checks.picture(7, (1700, 1700), noise=True)
    assert len(photo) > 8 * 1024 * 1024, len(photo)
    for source, target in ((an, binh), (binh, an)):
        checks.arrives(source, target, f"trước ảnh lớn từ {source.name}")
        checks.settle(an.screen, binh.screen)
        started = time.monotonic()
        source.screen.copy_image(photo)
        wait(lambda: checks.same_picture(target.screen.image(), photo), f"the photo from {source.name}", 60)
        seconds = time.monotonic() - started
        checks.settle(an.screen, binh.screen)
    server.stop()
    server.settings.pop("CC_MAX_MESSAGE_SIZE_IN_MiB")
    server.start()
    for app in (an, binh):
        app.wait_ready(45)
    return f"{len(photo) / 1024 / 1024:.1f} MiB both ways, the second in {seconds:.1f} s"


before_password = {}


def password_changed():
    for app in (an, binh):
        before_password[app.name] = len(app.notifications())
    server.change_password(ACCOUNT, PASSWORD, NEW_PASSWORD)
    for app in (an, binh):
        wait(lambda: not app.ask("status")["connected"], f"{app.name}'s old session to be cut", 10)
    time.sleep(12)  # Longer than one retry.
    changes = len(binh.screen.changes)
    an.screen.copy("không được đi đâu cả")
    time.sleep(2)
    assert not an.ask("status")["connected"] and len(binh.screen.changes) == changes, "an old session still syncs"
    return "both old sessions cut at once and not let back in"


def sign_in_with_new_password():
    for app in (an, binh):
        sign_in_again(app, NEW_PASSWORD)
    checks.arrives(an, binh, "mật khẩu mới chạy rồi")


def main():
    pair = an, binh
    only = sys.argv[1:]  # Parts of titles, to repeat a few checks by hand.

    def check(title, run, known_bug=None, always=True):
        if not only or any(part in title for part in only):
            report.check(title, run, known_bug, always)

    report.need("The server starts with a fresh database", first_start)
    report.need("Sign in on two computers", sign_in_on_two_computers)
    check("Text both ways", lambda: checks.texts(*pair))
    check("Empty and blank text", lambda: checks.empty_and_blank(*pair))
    check("Image both ways", lambda: checks.images(*pair))
    check("Transparent image", lambda: checks.transparent_image(*pair))
    check("Image copied right after a received image was replaced", lambda: checks.image_after_replaced_image(*pair))
    check("File both ways", lambda: checks.files(*pair, lambda app: app.folder / "downloads"))
    check("One copy, one update", lambda: checks.one_copy_one_update(*pair, lambda app: networks[app.name].sent))
    check("Rapid copies", lambda: checks.rapid_copies(*pair))
    check("Sync delay", lambda: checks.latency(*pair))
    if not only:
        report.note("Two copies at the same moment", checks.at_the_same_moment(*pair))
    check("History on both computers", histories)
    check("Copy again from the history window", copy_again_from_history)
    check("Paused", paused)
    check("The next copy stays here, plain text, a clean link", next_copy_stays)
    check("Text at the server's limit", lambda: checks.limits(*pair))
    check("Text over the server's limit", lambda: checks.over_the_limit(*pair))
    check("Text over the limit: the user is told", lambda: checks.over_the_limit_message(*pair))
    check("History window with 1,000 items", history_window_with_1000)
    check("Idle cost", idle_while_the_other_is_cut_off)
    check("Connection dies silently", silent_loss)
    check("Another account sees nothing", another_account)
    check("One computer without encryption", without_encryption)
    check("One computer without encryption: the user is told", mismatch_message)
    plain.kill()
    check("Network lost for 12 s", network_lost)
    check("Restart the app", app_restart)
    check("Start the app before the network is there", start_without_network)
    check("Server restart, default settings", restart_server)
    check("Server restart with saved sessions switched off: the user is told", restart_without_saved_sessions)
    server.stop()
    server.settings.pop("CC_SESSION_PERSISTENCE_ENABLED", None)
    server.start()
    check("Sign in again after that", sign_in_after_server_restart)
    check("Second server restart, default settings", restart_server)
    check("Photos with the trial kit's settings", photos_with_trial_settings)
    check("Password changed on the web cuts old sessions", password_changed)
    check("Password changed on the web: the user is told", lambda: told_to_sign_in(an, before_password["an"]))
    check("Sign in with the new password", sign_in_with_new_password)
    check("Quit", lambda: [app.quit() for app in pair] and "from the tray menu")


try:
    main()
finally:
    for app in apps:
        app.kill()
        app.screen.close()
    server.stop()
    code = report.finish()
    if code:
        print_logs([an, binh, plain], [server])
sys.exit(code)
