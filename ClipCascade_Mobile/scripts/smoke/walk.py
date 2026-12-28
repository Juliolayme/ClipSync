"""Uses the trial app on an emulator the way a person would, together with a
real server and a second device, and checks what is on screen.

Called by scripts/v1/android_smoke.sh. Prints every visible text with its
position; screenshots go to the output folder.
Usage: walk.py <adb> <output-dir> [<server port> <admin password> <clip helper apk> <server start|stop command>]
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
        raw = adb("exec-out", "f=/sdcard/ui.xml; rm -f $f; uiautomator dump $f >/dev/null 2>&1; cat $f")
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
        if nodes and nodes[0].package == "com.google.android.gms":
            print("note: closed a window of Google Play services")
            shell("input", "keyevent", "4")
            time.sleep(1)
            continue
        return nodes
    raise RuntimeError("The screen could not be read")


def find(nodes, wanted, kind=None):
    return next((n for n in nodes if (n.text == wanted or n.label == wanted) and (kind is None or n.kind == kind)), None)


class StepFailed(Exception):
    pass


def fail(message):
    print_nodes(read_nodes())
    raise StepFailed(message)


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


def wait_all(*wanted, timeout=30):
    """For texts that are only on screen together for a moment."""
    end = time.time() + timeout
    while True:
        nodes = read_nodes()
        if all(find(nodes, item) for item in wanted):
            return nodes
        if time.time() > end:
            fail(f"Not on screen together after {timeout} s: {' + '.join(wanted)}")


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


def type_over(value):
    # Ctrl+A, then the new text replaces the old one
    adb("shell", "input keycombination 113 29; " + shlex.join(["input", "text", value.replace(" ", "%s")]))
    time.sleep(0.4)


def enter(label, value):
    tap_node(reveal(label, "EditText"))
    type_over(value)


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


def ancestors(node):
    while node.parent:
        node = node.parent
        yield node


def check_layout(name, nodes):
    """Texts must not sit on each other, run off the screen or be tiny to tap."""
    ours = [n for n in nodes if n.package == APP]
    if not ours:
        problem(f"{name}: the app is not on screen")
        return
    area = max((n.box for n in ours), key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
    texts = [n for n in ours if n.kind in ("TextView", "View") and n.text and min(n.size) > 0]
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
        # The switch drawing inside a row; the labelled row takes the taps.
        if not node.label and any(n.clickable and n.label for n in ancestors(node)):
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


def run_step(title, action, needed=False):
    """A failed step is reported and the walk goes on, to learn more per run."""
    print(f"\n##### {title}", flush=True)
    try:
        action()
    except Exception as error:  # whatever it was, it is reported below
        problem(f"{title}: {type(error).__name__}: {error}")
        if needed:
            raise SystemExit(1)
        hide_keyboard()
        shell("input", "keyevent", "3")  # Home, which also leaves dialogs behind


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


def sign_in(server, password, expected, timeout=45, with_button=False):
    """Fills the form with the keyboard only: Enter moves on and signs in."""
    scroll(down=False)
    enter(text("vi", "login.server"), server)
    for value in ("admin", password):
        shell("input", "keyevent", "66")  # Enter
        time.sleep(0.4)
        type_over(value)
    if with_button:
        hide_keyboard()
        # The title has the same words; the button is the lower one.
        nodes = [n for n in read_nodes() if text("vi", "login.submit") in (n.text, n.label)]
        tap_node(max(nodes, key=lambda n: n.box[1]))
    else:
        shell("input", "keyevent", "66")
    return wait_for(text("vi", expected), timeout=timeout)


def sign_in_errors(port, password):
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
        hide_keyboard()
        print(f"ok: {name} -> {text('vi', expected)}")
        if number in (1, 7):
            screen(f"login-error-{number}", "light")


def copy_elsewhere(value, sensitive=False):
    tag = str(int(time.time() * 1000))
    shell("am", "start", "-n", f"{APP}.cliphelper/.ClipHelper", "--es", "text", value, "--es", "tag", tag,
          "--ez", "sensitive", "true" if sensitive else "false")
    wait_for(f"copied {tag}")
    # Android shows what was copied in a corner for a while, right on top of
    # the app's tabs. Swipe it away like a person would.
    for _ in range(10):
        if "ClipboardOverlay" not in shell("dumpsys", "window", "windows"):
            return
        shell("input", "swipe", "500", "2080", "10", "2080", "120")
        time.sleep(0.8)


def tile(status):
    """Opens Quick Settings and taps the tile there. Android ignores a tap that
    a tile gets while the panel is closed and its process is gone."""
    shell("cmd", "statusbar", "expand-settings")
    end = time.time() + 30
    while time.time() < end:
        shown = [n for n in read_nodes() if n.package == "com.android.systemui"]
        name = next((n for n in shown if t("tile_label") in (n.text or n.label)), None)
        if name and any(t(status) in n.text or t(status) in n.label for n in shown):
            print("ok: the tile reads", repr(name.text or name.label))
            tap_node(name)
            return
        time.sleep(0.5)
    fail(f"The tile is not in Quick Settings with: {t(status)}")


def stop_server():
    subprocess.run([SERVER, "stop"], check=True)


def start_server():
    subprocess.run([SERVER, "start"], check=True)


def expect_peer(peer, value, what):
    if not peer.wait_for(value):
        fail(f"The second device did not get it: {what}")
    print(f"ok: second device got it: {what}")


def t(key, **values):
    return text("vi", key, **values)


def open_tab(name):
    if not find(read_nodes(), t(f"tab.{name}")):
        launch()
    tap(t(f"tab.{name}"), timeout=40)


class Walk:
    """One person, one phone, one computer. Each method is one step."""

    first = "Xin chào từ máy tính: Đường Nguyễn Huệ"
    second = "Second note from the computer"
    secret = "secret-7391-tile"
    folder = f"/data/data/{APP}"

    def __init__(self, port, password):
        from peer import Peer

        self.port, self.password = port, password
        self.peer = Peer(f"http://localhost:{port}", "admin", password)

    def sign_in_and_start_sync(self):
        sign_in(f"10.0.2.2:{self.port}", self.password, "sync.start", timeout=90, with_button=True)
        screen("home-stopped-vi", "light")
        self.peer.connect()
        tap(t("sync.start"))
        asked = wait_for("Allow", t("sync.connected"), timeout=40)
        if asked.text == "Allow":
            tap_node(asked)
        wait_for(t("sync.connected"), timeout=60)
        screen("home-connected-vi-light", "light")
        dark(True)
        screen("home-connected-vi-dark", "dark")
        dark(False)

    def history_starts_empty_and_explains_itself(self):
        open_tab("history")
        wait_for(t("history.emptyTitle"))
        screen("history-empty-vi", "light")

    def texts_and_an_image_arrive_from_another_device(self):
        open_tab("history")
        self.peer.send(self.first)
        wait_for(self.first)
        self.peer.send(self.second, legacy=True)
        wait_for(self.second)
        self.peer.send(gradient_png(320, 200), "image")
        wait_for(t("history.imageSize", width=320, height=200))
        nodes = screen("history-vi-light", "light")
        order = [n.box[1] for n in (find(nodes, t("history.imageSize", width=320, height=200)), find(nodes, self.second), find(nodes, self.first))]
        if order != sorted(order):
            problem("The newest item is not on top")
        if not any(n.text.startswith(t("history.fromOther")) for n in nodes):
            problem("Items do not say they came from another device")
        dark(True)
        screen("history-vi-dark", "dark")
        dark(False)

    def tap_copies_again_marks_it_and_sends_it_on(self):
        open_tab("history")
        self.peer.forget()
        tap(self.first)
        print_nodes(wait_all(t("history.copied"), t("history.copiedAndSent"), timeout=15))
        expect_peer(self.peer, self.first, "copied again from the history")
        wait_gone(t("history.copiedAndSent"))
        nodes = read_nodes()
        if sum(n.text == self.first for n in nodes) != 1:
            problem("Copying from the history added a second entry")
        if find(nodes, self.first).box[1] > find(nodes, self.second).box[1]:
            problem("The copied item did not move to the top")

    def image_from_the_history(self):
        open_tab("history")
        tap(t("history.imageSize", width=320, height=200))
        wait_for(t("history.copiedAndSent"))
        if not self.peer.wait_for_image():
            problem("The image from the history did not reach the other device")
        wait_gone(t("history.copiedAndSent"))

    def pin_search_without_accents_unpin(self):
        open_tab("history")
        row = wait_for(self.second)
        pins = [n for n in read_nodes() if n.label == t("history.pin")]
        tap_node(min(pins, key=lambda n: abs(n.center[1] - row.center[1])))
        nodes = screen("history-pinned", "light")
        if not any(n.text.startswith(t("history.pinned")) for n in nodes) or find(nodes, self.second).box[1] > find(nodes, self.first).box[1]:
            problem("The pinned item is not on top")
        enter(t("history.search"), "duong nguyen")
        hide_keyboard()
        nodes = screen("history-search", "light")
        if not find(nodes, self.first) or find(nodes, self.second):
            problem("Search without accents did not find exactly the matching item")
        enter(t("history.search"), "zzzz")
        wait_for(t("history.noMatchTitle"))
        tap(t("history.clearSearch"))
        hide_keyboard()
        wait_for(self.second)

    def send_with_the_button(self):
        copy_elsewhere("Copied in another app")
        open_tab("home")
        tap(t("send.action"))
        wait_for(t("send.result.sent"))
        expect_peer(self.peer, "Copied in another app", "Send button")
        screen("home-sent", layout=False)

    def send_with_the_quick_settings_tile_from_another_app(self):
        # A short panel: ours beside two of Android's own, all on one page.
        shell("settings", "put", "secure", "sysui_qs_tiles",
              f"internet,custom({APP}/.QuickSendTileService),flashlight")
        time.sleep(2)
        copy_elsewhere("Sent with the tile")
        tile("tile_ready")
        notice = wait_for(t("quick_send_sent"), timeout=20)
        print("ok: the tile says", repr(notice.text))
        expect_peer(self.peer, "Sent with the tile", "quick settings tile")
        wait_gone(t("quick_send_sent"))
        if not find(read_nodes(), "Clip helper") and not any(n.package == f"{APP}.cliphelper" for n in read_nodes()):
            problem("The tile did not return to the app the person was in")

    def private_content_asked_once_never_kept(self):
        copy_elsewhere(self.secret, sensitive=True)
        tile("tile_ready")
        wait_for(t("quick_send_sensitive"))
        screen("tile-sensitive", layout=False)
        if self.peer.has(self.secret):
            problem("Private content was sent without asking")
        tap(t("quick_send_close"))
        copy_elsewhere(self.secret, sensitive=True)
        open_tab("home")
        if self.peer.has(self.secret):
            problem("Private content was sent on opening the app")
        tap(t("send.action"))
        wait_for(t("send.sensitiveTitle"))
        screen("home-sensitive", layout=False)
        tap_dialog(t("send.sensitiveConfirm"))
        wait_for(t("send.result.sent"))
        expect_peer(self.peer, self.secret, "private content after a yes")

    def no_other_device(self):
        self.peer.disconnect()
        try:
            self.send_to_nobody()
        finally:
            self.peer.connect()

    def send_to_nobody(self):
        time.sleep(3)
        wait_gone(t("send.result.sent"))
        copy_elsewhere("Nobody is listening")
        open_tab("home")
        tap(t("send.action"))
        wait_for(t("send.result.noDevice"))
        tap(t("tab.history"))
        nodes = wait_for("Nobody is listening") and read_nodes()
        if any(self.secret in n.text for n in nodes):
            problem("Private content is in the history")
        if not any(n.text.startswith(t("history.fromHere")) for n in nodes):
            problem("Sent items do not say they came from this device")

    def files_wait_until_the_person_saves_them(self):
        open_tab("home")
        self.peer.send({"ghi chú.txt": b"hello"}, "files")
        wait_for(t("files.available.one"))
        wait_for(t("files.save"))
        screen("home-files", "light")

    def receiving_while_the_screen_is_closed(self):
        open_tab("home")
        shell("input", "keyevent", "4")
        time.sleep(2)
        if any(n.package == APP for n in read_nodes()):
            problem("Back on the first tab does not leave the app")
        self.peer.send("Arrived in the background")
        time.sleep(4)
        open_tab("history")
        wait_for("Arrived in the background")
        shell("input", "keyevent", "4")
        wait_for(t("sync.stop"))
        print("ok: Back on another tab returns to the first one")

    def settings_in_both_themes_languages_and_with_large_text(self):
        open_tab("settings")
        wait_for(t("settings.title"))
        screen("settings-vi-light", "light")
        dark(True)
        screen("settings-vi-dark", "dark")
        dark(False)
        reveal(t("settings.tileAdd"))
        tap(t("settings.tileAdd"))
        wait_for(t("settings.tileAdded"))
        reveal("English")
        tap("English")
        wait_for(text("en", "tab.history"))
        wait_gone(t("settings.tileAdded"))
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
        screen("settings-vi-large-text-end")
        tap_node(reveal(t("guide.open")))
        wait_for(t("common.back"))
        screen("guide-vi-large-text", "light")
        shell("input", "keyevent", "4")
        wait_for(t("tab.settings"))
        if find(read_nodes(), t("common.back")):
            problem("Back did not leave the guide")
        font_scale(1.0)

    def history_can_be_turned_off(self):
        open_tab("settings")
        tap_node(reveal(t("settings.historyKeep")))
        wait_for(t("settings.historyOffTitle"))
        screen("history-off-question", layout=False)
        tap_dialog(t("settings.historyOffKeep"))
        self.peer.send("Not to be kept")
        time.sleep(4)
        tap(t("tab.history"))
        wait_for(t("history.offTitle"))
        if find(read_nodes(), "Not to be kept"):
            problem("An item was kept although history is off")
        tap(t("history.turnOn"))
        wait_gone(t("history.offTitle"))

    def nothing_readable_on_disk_or_in_the_log(self):
        adb("root")
        time.sleep(3)
        adb("wait-for-device", timeout=60)
        listing = shell("ls", "-l", f"{self.folder}/no_backup/history")
        print(listing)
        if "index" not in listing or ".img" not in listing:
            problem("The history files are not where they should be")
        for needle in (self.first, self.second, "Sent with the tile", self.secret):
            found = shell("grep", "-rlF", needle, self.folder).strip()
            if found:
                problem(f"Readable clipboard content on disk: {found}")
            if needle in check_log():
                problem("Clipboard content in the log")
        if shell("grep", "-rlF", "JFIF", f"{self.folder}/no_backup").strip() or shell("grep", "-rl", "IHDR", f"{self.folder}/no_backup").strip():
            problem("Readable image in the history folder")

    def history_survives_a_restart_the_tile_explains_stopped_sync(self):
        # Killed the way Android does it when memory runs out.
        shell("kill", "-9", shell("pidof", APP).strip())
        time.sleep(2)
        copy_elsewhere("Sync is stopped now")
        tile("tile_stopped")
        wait_for(t("quick_send_not_running"), timeout=40)
        screen("tile-stopped", layout=False)
        tap(t("quick_send_open_app"))
        wait_for(t("sync.start"), timeout=60)
        tap(t("tab.history"))
        reveal(self.first)
        print("ok: items are readable again after the process restarted")

    def the_server_goes_away_and_comes_back(self):
        open_tab("home")
        tap(t("sync.start"))
        wait_for(t("sync.connected"), timeout=60)
        stop_server()
        wait_for(t("sync.reconnecting"), timeout=60)
        wait_for(t("sync.detail.cannotReach"), timeout=60)
        screen("home-reconnecting", "light")
        # A restarted server has forgotten who was signed in.
        start_server()
        wait_for(t("sync.detail.signInExpired"), timeout=120)
        screen("home-sign-in-expired", "light")
        tap(t("sync.signInAgain"))
        wait_for(t("login.title"), timeout=40)
        sign_in(f"10.0.2.2:{self.port}", self.password, "sync.start", timeout=90)

    def clear_all_sign_out(self):
        open_tab("history")
        tap(t("history.clear"))
        wait_for(t("history.clearTitle"))
        tap_dialog(t("history.clear"))
        wait_for(t("history.emptyTitle"))
        left = shell("ls", f"{self.folder}/no_backup/history")
        if ".img" in left or ".txt" in left:
            problem(f"Files left after clearing the history: {left}")
        tap(t("tab.settings"))
        tap(t("signOut.action"))
        wait_for(t("signOut.title"))
        tap_dialog(t("signOut.action"))
        wait_for(t("login.title"), timeout=40)
        self.peer.disconnect()

    STEPS = [
        ("sign in and start sync", sign_in_and_start_sync),
        ("history starts empty and explains itself", history_starts_empty_and_explains_itself),
        ("texts and an image arrive from another device", texts_and_an_image_arrive_from_another_device),
        ("tap copies again, marks it and sends it on", tap_copies_again_marks_it_and_sends_it_on),
        ("image from the history", image_from_the_history),
        ("pin, search without accents, unpin", pin_search_without_accents_unpin),
        ("send with the button", send_with_the_button),
        ("send with the quick settings tile, from another app", send_with_the_quick_settings_tile_from_another_app),
        ("private content: asked once, never kept", private_content_asked_once_never_kept),
        ("no other device", no_other_device),
        ("files wait until the person saves them", files_wait_until_the_person_saves_them),
        ("receiving while the screen is closed", receiving_while_the_screen_is_closed),
        ("settings, in both themes, languages and with large text", settings_in_both_themes_languages_and_with_large_text),
        ("history can be turned off", history_can_be_turned_off),
        ("nothing readable on disk or in the log", nothing_readable_on_disk_or_in_the_log),
        ("history survives a restart; the tile explains stopped sync", history_survives_a_restart_the_tile_explains_stopped_sync),
        ("the server goes away and comes back", the_server_goes_away_and_comes_back),
        ("clear all, sign out", clear_all_sign_out),
    ]

    def run(self):
        for number, (title, action) in enumerate(self.STEPS):
            run_step(title, lambda: action(self), needed=number == 0)


density = int(re.findall(r"\d+", shell("wm", "density"))[-1])
print("density", density, "size", shell("wm", "size").strip())
# Messages stay on long enough for the slow screen reader of the emulator.
for kind in ("interactive", "non_interactive"):
    shell("settings", "put", "secure", f"accessibility_{kind}_ui_timeout_ms", "8000")
for setting in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
    shell("settings", "put", "global", setting, "0")
run_step("sign-in screens", signed_out_screens)
if len(sys.argv) > 3:
    server_port, admin_password, helper, SERVER = sys.argv[3:7]
    adb("install", "-r", helper, check=True, timeout=120)
    launch()
    run_step("sign-in errors are told apart", lambda: sign_in_errors(server_port, admin_password))
    launch()
    Walk(server_port, admin_password).run()
print("\n##### end", flush=True)
check_log()
if problems:
    print("\nProblems found:\n" + "\n".join(f"- {item}" for item in problems))
    raise SystemExit(1)
print("\nThe whole walk passed.")
