"""Two real desktop apps in direct mode: the server only introduces them to each other."""
import sys
import time

import linux_checks as checks
from harness import App, Network, Report, Server, print_logs, wait
from screen import Screen, sign_in

ACCOUNT, PASSWORD = "lan", "Mat-khau-2026"

report = Report("Direct (P2P) mode, two Linux desktops")
# Without a STUN server the check depends on nothing outside this machine.
server = Server(18090, CC_P2P_ENABLED="true", CC_P2P_STUN_URL="")
an, binh = apps = [App(name, language, {"device_name": name}, Screen()) for name, language in (("p2p-an", "vi"), ("p2p-binh", "en"))]
networks = {app: Network(server.port) for app in apps}


def start():
    server.start()
    server.add_user(ACCOUNT, PASSWORD)
    for app in apps:
        app.start()
        sign_in(app, PASSWORD, networks[app].url, ACCOUNT)
    for app in apps:
        app.wait_ready()
    return f"linked {linked():.1f} s after both signed in"


def linked(seconds=40):
    started = time.monotonic()
    for app in apps:
        wait(lambda: app.ready() and app.ask("status")["peers"] == 1, f"{app.name} to reach the other computer", seconds, 0.1)
    return time.monotonic() - started


def not_through_the_server():
    before = [networks[app].sent for app in apps]
    checks.arrives(an, binh, "x" * 300_000)
    sent = [networks[app].sent - earlier for app, earlier in zip(apps, before)]
    assert max(sent) < 5000, f"the server saw {sent} bytes"
    return f"300000 characters; the apps sent the server {sent} bytes"


def server_away():
    """Everything repairs itself once the server is back."""
    for app in apps:
        networks[app].down()
    time.sleep(3)
    menu = an.ask("status")["menu"][:2]
    an.screen.copy("máy chủ đang tắt")
    time.sleep(8)
    without = "still" if binh.screen.text() == "máy chủ đang tắt" else "not"
    for app in apps:
        networks[app].up()
    started = time.monotonic()
    for app in apps:
        app.wait_ready(40)
    linked()
    seconds = time.monotonic() - started
    checks.settle(an.screen, binh.screen)
    checks.arrives(binh, an, "đã nối lại")
    checks.settle(an.screen, binh.screen)
    checks.arrives(an, binh, "cả hai chiều")
    return f"menu: {menu}; copies {without} sent meanwhile; linked again {seconds:.0f} s after the network returned"


def restart_one():
    binh.quit()
    wait(lambda: an.ask("status")["peers"] == 0, "noticing that the other computer left", 20)
    binh.start()
    binh.wait_ready()
    seconds = linked()
    checks.arrives(an, binh, "chào mừng quay lại")
    checks.settle(an.screen, binh.screen)
    checks.arrives(binh, an, "good to be back")
    return f"signed in from before, linked {seconds:.1f} s after connecting"


def signed_out():
    """From a browser, while neither can reach the server. This one is back first, and has to leave by itself."""
    checks.settle(an.screen, binh.screen)
    checks.arrives(binh, an, "trước khi đăng xuất")
    web = server.web(ACCOUNT, PASSWORD)
    found = {device["name"]: device["id"] for device in web.get(server.url + "/my-devices", timeout=10).json()["devices"]}
    for app in apps:
        networks[app].freeze()  # Or the second would still hear that the first has left the server, and leave it too.
    for app in apps:
        networks[app].down()
    for app in apps:
        networks[app].thaw()
    assert web.delete(f"{server.url}/my-devices/{found[an.name]}", timeout=10).status_code == 204
    time.sleep(2)
    assert an.ask("status")["peers"] == 1, "it already left, so this shows nothing"
    networks[an].up()
    started = time.monotonic()
    wait(lambda: an.ask("status")["peers"] == 0, "the signed-out computer to leave the direct connection", 20, 0.1)
    seconds = time.monotonic() - started
    binh.screen.copy("sau khi đăng xuất")
    time.sleep(4)
    assert an.screen.text() == "trước khi đăng xuất", "it still receives"
    an.screen.copy("từ máy đã đăng xuất")
    networks[binh].up()
    time.sleep(6)
    assert binh.screen.text() == "sau khi đăng xuất", "it still sends"
    return f"left {seconds:.1f} s after it could reach the server again"


def main():
    pair = an, binh
    check = report.check
    report.need("Sign in and link two computers", start)
    check("Text both ways", lambda: checks.texts(*pair))
    check("The content does not pass through the server", not_through_the_server)
    check("Image both ways", lambda: checks.images(*pair))
    check("File both ways", lambda: checks.files(*pair, lambda app: app.folder / "downloads"))
    check("One copy, one update", lambda: checks.one_copy_one_update(*pair))
    check("Rapid copies", lambda: checks.rapid_copies(*pair))
    check("Sync delay", lambda: checks.latency(*pair))
    check("Server away for 11 s", server_away)
    check("Restart one app", restart_one)
    check("Signed out on another device", signed_out)


try:
    main()
finally:
    for app in apps:
        app.kill()
        app.screen.close()
    server.stop()
    code = report.finish()
    if code:
        print_logs(apps, [server])
sys.exit(code)
