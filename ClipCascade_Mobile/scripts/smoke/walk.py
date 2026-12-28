"""Uses the trial app on an emulator the way a person would, together with a
real server and a second device, and checks what is on screen.

Called by scripts/v1/android_smoke.sh. Prints every visible text with its
position; screenshots go to the output folder.
Usage: walk.py <adb> <output-dir> [<server jar's port> <admin password> <clip helper apk>]
"""
import json
import re
import shlex
import struct
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

ADB, OUT = sys.argv[1], Path(sys.argv[2])
APP = "com.clipcascade"
SOURCES = Path(__file__).resolve().parents[2] / "src"
BACKGROUND = {"light": (0xF4, 0xF6, 0xF9), "dark": (0x11, 0x15, 0x1C)}
STRINGS = json.loads(subprocess.check_output(
    ["node", "-e", "process.stdout.write(JSON.stringify(require('./Strings.js').STRINGS))"], cwd=SOURCES))
for language, folder in (("en", "values"), ("vi", "values-vi")):
    for item in ET.parse(SOURCES / "android/app/src/main/res" / folder / "strings.xml").iter("string"):
        STRINGS[language][item.get("name")] = item.text
problems = []


def text(language, key, **values):
    value = STRINGS[language][key]
    for name, replacement in values.items():
        value = value.replace("{%s}" % name, str(replacement))
    return value


def adb(*args, timeout=60, check=False):
    result = subprocess.run([ADB, *args], capture_output=True, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(f"adb {args[0]} failed: {result.stderr.decode(errors='replace')}")
    return result.stdout


def shell(*args, **options):
    return adb("shell", shlex.join(args), **options).decode(errors="replace").replace("\r", "")


class Node:
    def __init__(self, element, parent=None):
        self.text = element.get("text") or ""
        self.label = element.get("content-desc") or ""
        self.kind = element.get("class", "").split(".")[-1]
        self.package = element.get("package")
        self.clickable = element.get("clickable") == "true"
        self.scrollable = element.get("scrollable") == "true"
        self.checked = element.get("checked") == "true"
        self.box = tuple(map(int, re.findall(r"-?\d+", element.get("bounds", "[0,0][0,0]"))))
        self.parent = parent

    @property
    def center(self):
        x1, y1, x2, y2 = self.box
        return (x1 + x2) // 2, (y1 + y2) // 2

    @property
    def size(self):
        x1, y1, x2, y2 = self.box
        return x2 - x1, y2 - y1


def read_nodes():
    # An old file must never pass for the current screen.
    for _ in range(6):
        shell("rm", "-f", "/sdcard/ui.xml")
        shell("uiautomator", "dump", "/sdcard/ui.xml")
        raw = adb("exec-out", "cat", "/sdcard/ui.xml")
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            time.sleep(1)
            continue
        nodes = []

        def walk(element, parent):
            node = Node(element, parent) if element.tag == "node" else parent
            if element.tag == "node":
                nodes.append(node)
            for child in element:
                walk(child, node)

        walk(root, None)
        return nodes
    raise RuntimeError("The screen could not be read")


def find(nodes, wanted, kind=None):
    return next((n for n in nodes if (n.text == wanted or n.label == wanted) and (kind is None or n.kind == kind)), None)


def fail(message):
    print(f"::error::{message}")
    print_nodes(read_nodes())
    raise SystemExit(1)


def problem(message):
    print(f"::error::{message}")
    problems.append(message)


def wait_for(*wanted, timeout=30, kind=None):
    end = time.time() + timeout
    while True:
        nodes = read_nodes()
        for item in wanted:
            node = find(nodes, item, kind)
            if node:
                return node
        if time.time() > end:
            fail(f"Not on screen after {timeout} s: {' / '.join(wanted)}")
        time.sleep(0.5)


def wait_gone(wanted, timeout=20):
    end = time.time() + timeout
    while find(read_nodes(), wanted):
        if time.time() > end:
            fail(f"Still on screen after {timeout} s: {wanted}")
        time.sleep(0.5)


def tap_node(node):
    shell("input", "tap", *map(str, node.center))
    time.sleep(0.6)


def tap(wanted, timeout=30, kind=None):
    tap_node(wait_for(wanted, timeout=timeout, kind=kind))


def scroll(down=True):
    start, end = (1500, 700) if down else (700, 1500)
    shell("input", "swipe", "540", str(start), "540", str(end), "400")
    time.sleep(0.7)


def reveal(wanted, kind=None):
    """Scrolls until the text is comfortably on screen."""
    for down in (True, False):
        for _ in range(12):
            node = find(read_nodes(), wanted, kind)
            if node and 120 < node.center[1] < 1980:
                return node
            scroll(down)
    fail(f"Could not scroll to: {wanted}")


def enter(label, value):
    field = reveal(label, "EditText")
    tap_node(field)
    shell("input", "keycombination", "113", "29")  # Ctrl+A
    shell("input", "keyevent", "67")
    shell("input", "text", value.replace(" ", "%s"))
    time.sleep(0.4)
    return field


def hide_keyboard():
    if "mInputShown=true" in shell("dumpsys", "input_method"):
        shell("input", "keyevent", "4")
        time.sleep(0.8)


def tap_dialog(label):
    """A dialog button; a list behind the dialog may carry the same words."""
    buttons = [n for n in read_nodes() if n.kind == "Button" and n.text.lower() == label.lower()]
    if not buttons:
        fail(f"No such dialog button: {label}")
    tap_node(max(buttons, key=lambda n: n.box[1]))


def print_nodes(nodes):
    for node in nodes:
        if node.text or node.label:
            print(list(node.box), node.kind, repr(node.text or node.label))


def pixels(points):
    raw = adb("exec-out", "screencap")
    width, height = struct.unpack("<II", raw[:8])
    header = len(raw) - width * height * 4
    return [tuple(raw[header + (y * width + x) * 4:][:3]) for x, y in ((x % width, y % height) for x, y in points)]


def check_layout(name, nodes):
    """Texts must not sit on each other, run off the screen or be tiny to tap."""
    ours = [n for n in nodes if n.package == APP]
    if not ours:
        problem(f"{name}: the app is not on screen")
        return
    area = max((n.box for n in ours), key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
    texts = [n for n in ours if n.kind == "TextView" and n.text and min(n.size) > 0]
    for i, a in enumerate(texts):
        if a.box[0] < 0 or a.box[2] > area[2]:
            problem(f"{name}: text runs off the screen: {a.text!r} {a.box}")
        for b in texts[i + 1:]:
            w = min(a.box[2], b.box[2]) - max(a.box[0], b.box[0])
            h = min(a.box[3], b.box[3]) - max(a.box[1], b.box[1])
            if w > 4 and h > 4:
                problem(f"{name}: texts overlap: {a.text!r} {a.box} and {b.text!r} {b.box}")
    smallest = round(48 * density / 160) - 2
    for node in ours:
        if not node.clickable or node.kind == "ScrollView":
            continue
        holder = node.parent
        while holder and not holder.scrollable:
            holder = holder.parent
        if holder and (node.box[1] <= holder.box[1] + 2 or node.box[3] >= holder.box[3] - 2):
            continue  # partly scrolled away
        if node.size[1] < smallest or node.size[0] < smallest:
            problem(f"{name}: touch target too small: {node.text or node.label or node.kind!r} {node.box}")


def missing_texts(name, nodes):
    for node in nodes:
        if node.package == APP and re.fullmatch(r"[a-zA-Z]+(\.[a-zA-Z]+)+", node.text or node.label or "") \
                and (node.text or node.label).split(".")[0] in {k.split(".")[0] for k in STRINGS["en"] if "." in k}:
            problem(f"{name}: untranslated key on screen: {node.text or node.label}")


def screen(name, theme=None, layout=True):
    with open(OUT / f"{name}.png", "wb") as image:
        image.write(adb("exec-out", "screencap", "-p"))
    nodes = read_nodes()
    print(f"=== {name}")
    print_nodes(nodes)
    missing_texts(name, nodes)
    if layout:
        check_layout(name, nodes)
    if theme:
        page, status_bar, navigation_bar = pixels([(6, 1100), (300, 8), (6, -8)])
        print(f"colours: page {page}, status bar {status_bar}, navigation bar {navigation_bar}")
        for place, colour in (("page", page), ("status bar", status_bar), ("navigation bar", navigation_bar)):
            if max(abs(a - b) for a, b in zip(colour, BACKGROUND[theme])) > 3:
                problem(f"{name}: {place} is {colour}, not the {theme} background")
    return nodes


def step(title):
    print(f"\n##### {title}", flush=True)


def set_language(tag):
    shell("cmd", "locale", "set-app-locales", APP, "--user", "0", "--locales", tag)


def dark(on):
    shell("cmd", "uimode", "night", "yes" if on else "no")
    time.sleep(1.5)


def font_scale(value):
    shell("settings", "put", "system", "font_scale", str(value))
    time.sleep(3)


def launch():
    shell("am", "start", "-W", "-n", f"{APP}/.MainActivity")


def check_log():
    log = adb("logcat", "-d").decode(errors="replace")
    crash = re.search(r"FATAL EXCEPTION|ANR in com\.clipcascade|ReactNativeJS.*(?:TypeError|ReferenceError)", log)
    if crash:
        lines = [line for line in log.splitlines() if re.search(r"AndroidRuntime|ReactNativeJS|ANR in", line)]
        print("\n".join(lines[-80:]))
        problem(f"The app logged a crash: {crash.group(0)}")
    return log


def gradient_png(width, height):
    def chunk(kind, body):
        data = kind + body
        return struct.pack(">I", len(body)) + data + struct.pack(">I", zlib.crc32(data))
    rows = b"".join(b"\0" + b"".join(bytes((x * 255 // width, y * 255 // height, 160)) for x in range(width)) for y in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def signed_out_screens():
    for language, tag in (("vi", "vi-VN"), ("en", "en-US")):
        step(f"sign-in screen, {language}")
        shell("am", "force-stop", APP)
        set_language(tag)
        launch()
        wait_for(text(language, "login.title"), timeout=60)
        screen(f"login-{language}-light", "light")
        dark(True)
        screen(f"login-{language}-dark", "dark")
        dark(False)
    font_scale(1.3)
    set_language("vi-VN")
    wait_for(text("vi", "login.title"), timeout=30)
    screen("login-vi-large-text", "light")
    tap_node(reveal(text("vi", "login.advanced")))
    for page in range(1, 9):
        scroll()
        nodes = screen(f"login-advanced-vi-large-text-{page}")
        if find(nodes, text("vi", "settings.boot")):
            break
    font_scale(1.0)
    wait_for(text("vi", "login.title"), timeout=30)


def sign_in(server, password, expected, timeout=45):
    for _ in range(3):
        scroll(down=False)
    enter(text("vi", "login.server"), server)
    enter(text("vi", "login.username"), "admin")
    enter(text("vi", "login.password"), password)
    hide_keyboard()
    button = text("vi", "login.submit")
    title = reveal(button, None)
    # The title has the same words as the button; the button is the lower one.
    nodes = [n for n in read_nodes() if n.text == button]
    tap_node(max(nodes, key=lambda n: n.box[1]) if nodes else title)
    return wait_for(text("vi", expected), timeout=timeout)


def sign_in_errors(port, password):
    step("sign-in errors are told apart")
    cases = [
        ("nothing listens there", "10.0.2.2:9", password, "login.error.refused"),
        ("no such host", "http://khong-co.invalid", password, "login.error.unknownHost"),
        ("https to a plain http server", f"https://10.0.2.2:{port}", password, "login.error.tlsNotSupported"),
        ("certificate nobody trusts", "https://10.0.2.2:8443", password, "login.error.tlsUntrusted"),
        ("another web page", "10.0.2.2:8090", password, "login.error.notClipCascade"),
        ("not an address", "http://", password, "login.error.address"),
        ("wrong password", f"10.0.2.2:{port}", "wrong-password", "login.error.credentials"),
    ]
    for number, (name, server, secret, expected) in enumerate(cases, 1):
        sign_in(server, secret, expected)
        print(f"ok: {name} -> {text('vi', expected)}")
        if number in (1, 7):
            screen(f"login-error-{number}", "light")


def copy_elsewhere(value, sensitive=False):
    tag = str(int(time.time() * 1000))
    shell("am", "start", "-n", f"{APP}.cliphelper/.ClipHelper", "--es", "text", value, "--es", "tag", tag,
          "--ez", "sensitive", "true" if sensitive else "false")
    wait_for(f"copied {tag}")


def tile():
    shell("cmd", "statusbar", "click-tile", f"{APP}/.QuickSendTileService")


def expect_peer(peer, value, what):
    if not peer.wait_for(value):
        fail(f"The second device did not get it: {what}")
    print(f"ok: second device got it: {what}")


def signed_in_walk(port, password):
    from peer import Peer

    t = lambda key, **values: text("vi", key, **values)  # noqa: E731
    first = "Xin chào từ máy tính: Đường Nguyễn Huệ"
    second = "Second note from the computer"

    step("sign in and start sync")
    sign_in(f"10.0.2.2:{port}", password, "sync.start", timeout=90)
    screen("home-stopped-vi", "light")
    peer = Peer(f"http://localhost:{port}", "admin", password)
    peer.connect()
    tap(t("sync.start"))
    asked = wait_for("Allow", t("sync.connected"), timeout=40)
    if asked.text == "Allow":
        tap_node(asked)
    wait_for(t("sync.connected"), timeout=60)
    screen("home-connected-vi-light", "light")
    dark(True)
    screen("home-connected-vi-dark", "dark")
    dark(False)

    step("history starts empty and explains itself")
    tap(t("tab.history"))
    wait_for(t("history.emptyTitle"))
    screen("history-empty-vi", "light")

    step("texts and an image arrive from another device")
    peer.send(first)
    wait_for(first)
    peer.send(second, legacy=True)
    wait_for(second)
    peer.send(gradient_png(320, 200), "image")
    wait_for(t("history.imageSize", width=320, height=200))
    nodes = screen("history-vi-light", "light")
    order = [n.box[1] for n in (find(nodes, t("history.imageSize", width=320, height=200)), find(nodes, second), find(nodes, first))]
    if order != sorted(order):
        problem("The newest item is not on top")
    if not any(n.text.startswith(t("history.fromOther")) for n in nodes):
        problem("Items do not say they came from another device")
    dark(True)
    screen("history-vi-dark", "dark")
    dark(False)

    step("tap copies again, marks it and sends it on")
    peer.forget()
    tap(first)
    wait_for(t("history.copiedAndSent"), t("history.copiedNotice"))
    nodes = screen("history-copied", layout=False)
    if not find(nodes, t("history.copiedAndSent")):
        problem("Copying from the history did not reach the other device")
    expect_peer(peer, first, "copied again from the history")
    wait_gone(t("history.copiedAndSent"))
    nodes = read_nodes()
    if sum(n.text == first for n in nodes) != 1:
        problem("Copying from the history added a second entry")
    if find(nodes, first).box[1] > find(nodes, second).box[1]:
        problem("The copied item did not move to the top")

    step("image from the history")
    tap(t("history.imageSize", width=320, height=200))
    wait_for(t("history.copiedAndSent"))
    if not peer.wait_for_image():
        problem("The image from the history did not reach the other device")
    wait_gone(t("history.copiedAndSent"))

    step("pin, search without accents, unpin")
    row = find(read_nodes(), second)
    pins = [n for n in read_nodes() if n.label == t("history.pin")]
    tap_node(min(pins, key=lambda n: abs(n.center[1] - row.center[1])))
    nodes = screen("history-pinned", "light")
    if not any(n.text.startswith(t("history.pinned")) for n in nodes) or find(nodes, second).box[1] > find(nodes, first).box[1]:
        problem("The pinned item is not on top")
    enter(t("history.search"), "duong nguyen")
    hide_keyboard()
    nodes = screen("history-search", "light")
    if not find(nodes, first) or find(nodes, second):
        problem("Search without accents did not find exactly the matching item")
    enter(t("history.search"), "zzzz")
    wait_for(t("history.noMatchTitle"))
    tap(t("history.clearSearch"))
    hide_keyboard()
    wait_for(second)

    step("send with the button")
    copy_elsewhere("Copied in another app")
    launch()
    tap(t("tab.home"))
    tap(t("send.action"))
    wait_for(t("send.result.sent"))
    expect_peer(peer, "Copied in another app", "Send button")
    screen("home-sent", layout=False)

    step("send with the quick settings tile, from another app")
    shell("cmd", "statusbar", "add-tile", f"{APP}/.QuickSendTileService")
    copy_elsewhere("Sent with the tile")
    tile()
    wait_for(t("quick_send_sent"), timeout=20)
    expect_peer(peer, "Sent with the tile", "quick settings tile")
    wait_gone(t("quick_send_sent"))
    if not find(read_nodes(), "Clip helper") and not any(n.package == f"{APP}.cliphelper" for n in read_nodes()):
        problem("The tile did not return to the app the person was in")

    step("private content: asked once, never kept")
    secret = "secret-7391-tile"
    copy_elsewhere(secret, sensitive=True)
    tile()
    wait_for(t("quick_send_sensitive"))
    screen("tile-sensitive", layout=False)
    if peer.has(secret):
        problem("Private content was sent without asking")
    tap(t("quick_send_close"))
    copy_elsewhere(secret, sensitive=True)
    launch()
    tap(t("tab.home"))
    if peer.has(secret):
        problem("Private content was sent on opening the app")
    tap(t("send.action"))
    wait_for(t("send.sensitiveTitle"))
    screen("home-sensitive", layout=False)
    tap_dialog(t("send.sensitiveConfirm"))
    wait_for(t("send.result.sent"))
    expect_peer(peer, secret, "private content after a yes")

    step("no other device, then sync stopped")
    peer.disconnect()
    time.sleep(3)
    wait_gone(t("send.result.sent"))
    copy_elsewhere("Nobody is listening")
    launch()
    tap(t("send.action"))
    wait_for(t("send.result.noDevice"))
    tap(t("tab.history"))
    nodes = wait_for("Sent with the tile") and read_nodes()
    if any(secret in n.text for n in nodes):
        problem("Private content is in the history")
    if not any(n.text.startswith(t("history.fromHere")) for n in nodes):
        problem("Sent items do not say they came from this device")
    peer.connect()

    step("receiving while the screen is closed")
    tap(t("tab.home"))
    shell("input", "keyevent", "4")
    time.sleep(2)
    if any(n.package == APP for n in read_nodes()):
        problem("Back on the first tab does not leave the app")
    peer.send("Arrived in the background")
    time.sleep(4)
    launch()
    tap(t("tab.history"))
    wait_for("Arrived in the background")
    shell("input", "keyevent", "4")
    wait_for(t("sync.stop"))
    print("ok: Back on another tab returns to the first one")

    step("settings, in both themes, languages and with large text")
    tap(t("tab.settings"))
    wait_for(t("settings.title"))
    for page in range(1, 9):
        nodes = screen(f"settings-vi-{page}", "light" if page == 1 else None)
        if find(nodes, t("settings.source")):
            break
        scroll()
    dark(True)
    screen("settings-vi-dark", "dark")
    dark(False)
    reveal(t("settings.tileAdd"))
    tap(t("settings.tileAdd"))
    wait_for(t("settings.tileAdded"))
    wait_gone(t("settings.tileAdded"))
    reveal("English")
    tap("English")
    wait_for(text("en", "tab.history"))
    screen("settings-en", "light")
    if "en" not in shell("cmd", "locale", "get-app-locales", APP, "--user", "0"):
        problem("Android does not know about the language chosen in the app")
    set_language("vi-VN")
    wait_for(t("tab.history"))
    font_scale(1.3)
    for tab_name in ("home", "history", "settings"):
        tap(t(f"tab.{tab_name}"), timeout=40)
        time.sleep(1)
        screen(f"{tab_name}-vi-large-text", "light")
    tap_node(reveal(t("settings.advanced")))
    tap_node(reveal(t("guide.open")))
    wait_for(t("common.back"))
    screen("guide-vi-large-text", "light")
    shell("input", "keyevent", "4")
    wait_for(t("tab.settings"))
    if find(read_nodes(), t("common.back")):
        problem("Back did not leave the guide")
    font_scale(1.0)

    step("history can be turned off")
    tap(t("tab.settings"), timeout=40)
    tap_node(reveal(t("settings.historyKeep")))
    wait_for(t("settings.historyOffTitle"))
    screen("history-off-question", layout=False)
    tap_dialog(t("settings.historyOffKeep"))
    peer.send("Not to be kept")
    time.sleep(4)
    tap(t("tab.history"))
    wait_for(t("history.offTitle"))
    if find(read_nodes(), "Not to be kept"):
        problem("An item was kept although history is off")
    tap(t("history.turnOn"))
    wait_gone(t("history.offTitle"))

    step("nothing readable on disk or in the log")
    adb("root")
    time.sleep(3)
    adb("wait-for-device", timeout=60)
    folder = f"/data/data/{APP}"
    listing = shell("ls", "-l", f"{folder}/no_backup/history")
    print(listing)
    if "index" not in listing or ".img" not in listing:
        problem("The history files are not where they should be")
    for needle in (first, second, "Sent with the tile", secret):
        found = shell("grep", "-rlF", needle, folder).strip()
        if found:
            problem(f"Readable clipboard content on disk: {found}")
        if needle in check_log():
            problem("Clipboard content in the log")
    if shell("grep", "-rlF", "JFIF", f"{folder}/no_backup").strip() or shell("grep", "-rl", "IHDR", f"{folder}/no_backup").strip():
        problem("Readable image in the history folder")

    step("history survives a restart; the tile explains stopped sync")
    shell("am", "force-stop", APP)
    copy_elsewhere("Sync is stopped now")
    tile()
    wait_for(t("quick_send_not_running"), timeout=40)
    screen("tile-stopped", layout=False)
    tap(t("quick_send_open_app"))
    wait_for(t("sync.start"), timeout=60)
    tap(t("tab.history"))
    wait_for(first)
    print("ok: items are readable again after the process restarted")
    wait_for(second)

    step("clear all, sign out")
    tap(t("history.clear"))
    wait_for(t("history.clearTitle"))
    tap_dialog(t("history.clear"))
    wait_for(t("history.emptyTitle"))
    left = shell("ls", f"{folder}/no_backup/history")
    if ".img" in left or ".txt" in left:
        problem(f"Files left after clearing the history: {left}")
    tap(t("tab.settings"))
    tap(t("signOut.action"))
    wait_for(t("signOut.title"))
    tap_dialog(t("signOut.action"))
    wait_for(t("login.title"), timeout=40)
    peer.disconnect()


density = int(re.findall(r"\d+", shell("wm", "density"))[-1])
print("density", density, "size", shell("wm", "size").strip())
for setting in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
    shell("settings", "put", "global", setting, "0")
signed_out_screens()
if len(sys.argv) > 3:
    server_port, admin_password, helper = sys.argv[3:6]
    adb("install", "-r", helper, check=True, timeout=120)
    launch()
    wait_for(text("vi", "login.title"))
    sign_in_errors(server_port, admin_password)
    signed_in_walk(server_port, admin_password)
check_log()
if problems:
    print("\nProblems found:\n" + "\n".join(f"- {item}" for item in problems))
    raise SystemExit(1)
print("\nThe whole walk passed.")
