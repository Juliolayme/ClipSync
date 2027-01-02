"""Uses the trial app on an emulator the way a person would, together with a
real server and a second device, and checks what is on screen.

Called by scripts/v1/android_smoke.sh. Prints every visible text with its
position; screenshots go to the output folder.
Usage: walk.py <adb> <output-dir> [<part> <server port> <admin password> <clip helper apk> <server start|stop command>]
The parts of the walk are listed in PARTS at the end.
"""
import base64
import hashlib
import json
import os
import re
import shlex
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

ADB, OUT = sys.argv[1], Path(sys.argv[2])
APP = "com.clipcascade"
SOURCES = Path(__file__).resolve().parents[2] / "src"
STRINGS = json.loads(subprocess.check_output(
    ["node", "-e", "process.stdout.write(JSON.stringify(require('./Strings.js').STRINGS))"], cwd=SOURCES))
for language, folder in (("en", "values"), ("vi", "values-vi")):
    for item in ET.parse(SOURCES / "android/app/src/main/res" / folder / "strings.xml").iter("string"):
        STRINGS[language][item.get("name")] = item.text
problems = []
UI_FOLDER = "/data/local/tmp"  # where Android writes down what is on the screen
# A photo, small enough to keep here: 64 x 48 pixels.
PHOTO = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDABsSFBcUERsXFhceHBsgKEIrKCUlKFE6PTBCYFVlZF9VXVtqeJmBanGQc1tdhbWGkJ6jq62rZ4C8ybqmx5mo"
    "q6T/2wBDARweHigjKE4rK06kbl1upKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKT/wAARCAAwAEADASIAAhEB"
    "AxEB/8QAFwABAQEBAAAAAAAAAAAAAAAAAgMEBf/EABYQAAMAAAAAAAAAAAAAAAAAAAABAv/EABcBAQEBAQAAAAAAAAAAAAAAAAIEBgP/xAAWEQEBAQAA"
    "AAAAAAAAAAAAAAACAAH/2gAMAwEAAhEDEQA/AOCoGoKKBqCzVAumoGoKKBqAaqkumoGoKKBqAaqkukoGoKKBqAaqkuxKBqCigagWqzRdNQNQUUDUHPVV"
    "F01AlBVQJQDVUl01A1BRQNQDVUl2JQNQUUDUC1WaLpqBqCigagGqpLpqBKCqgSgGqpLpqBqCigagGqpLv//Z")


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
        self.id = element.get("resource-id", "").split("/")[-1]
        self.clickable = element.get("clickable") == "true"
        self.scrollable = element.get("scrollable") == "true"
        self.checked = element.get("checked") == "true"
        self.focused = element.get("focused") == "true"
        self.enabled = element.get("enabled") != "false"
        self.box = tuple(map(int, re.findall(r"-?\d+", element.get("bounds", "[0,0][0,0]"))))
        self.parent = parent
        self.part = parent.part if parent else "page"  # or "tabs", "notice", "sheet": what floats over the page
        if self.package == APP and self.id in ("tabs", "notice", "sheet"):
            self.part = self.id
        self.cover = None  # the box of the tabs, for what can be hidden behind them

    @property
    def center(self):
        x1, y1, x2, y2 = self.box
        return (x1 + x2) // 2, (y1 + y2) // 2

    @property
    def size(self):
        x1, y1, x2, y2 = self.box
        return x2 - x1, y2 - y1


def read_nodes(behind=False):
    """What is on the screen. While a sheet is open the page behind it is out of reach for people, and left out here
    as well unless it is asked for. Android's tool for this lists it all the same."""
    # An old file must never pass for the current screen. Not on the memory card, where a file picker would show it.
    for attempt in range(8):
        # Android's own tool ends itself over some lists. Leaving out what is not important for a person helps.
        less = "--compressed" if attempt % 4 == 3 else ""
        raw = adb("exec-out", f"f={UI_FOLDER}/ui.xml; rm -f $f; uiautomator dump {less} $f >{UI_FOLDER}/ui.txt 2>&1; cat $f")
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
        sheet = next((n for n in nodes if n.part == "sheet"), None)
        if sheet and not behind:
            above = {id(n) for n in ancestors(sheet)}
            nodes = [n for n in nodes if n.package != APP or n.part == "sheet" or id(n) in above]
        tabs = next((n for n in nodes if n.part == "tabs"), None)
        for node in nodes:
            if tabs and node.part == "page" and node.package == APP:
                node.cover = tabs.box
        return nodes
    print("uiautomator:", shell("cat", f"{UI_FOLDER}/ui.txt").strip())
    print_screen()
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
    """For texts that are on screen only for a moment, together or one after the other."""
    end = time.time() + timeout
    missing = set(wanted)
    while True:
        nodes = read_nodes()
        missing -= {item for item in missing if find(nodes, item)}
        if not missing:
            return nodes
        if time.time() > end:
            fail(f"Never on screen within {timeout} s: {' + '.join(missing)}")


def wait_until(condition, what, timeout=30):
    end = time.time() + timeout
    while not condition(read_nodes()):
        if time.time() > end:
            fail(f"Not after {timeout} s: {what}")
        time.sleep(0.5)


def wait_gone(wanted, timeout=20):
    end = time.time() + timeout
    while find(read_nodes(), wanted):
        if time.time() > end:
            fail(f"Still on screen after {timeout} s: {wanted}")
        time.sleep(0.5)


def is_covered(node):
    """The page goes on behind the tabs, so a part of it can be there and still be out of reach."""
    return bool(node.cover) and node.center[1] >= node.cover[1]


def tap_node(node):
    if is_covered(node):
        raise StepFailed(f"{node.text or node.label!r} {node.box} is behind the tabs")
    shell("input", "tap", *map(str, node.center))
    time.sleep(0.6)


def finger_tap(node):
    """Before Android 12 a tap from `input` does not count as a finger, and
    Android's file picker ignores it. The emulator's own screen makes a real one."""
    if SDK >= 31:
        tap_node(node)
        return
    x, y = map(str, node.center)
    adb("emu", "event", "mouse", x, y, "0", "1", check=True)
    time.sleep(0.1)
    adb("emu", "event", "mouse", x, y, "0", "0", check=True)
    time.sleep(0.6)


def tap(wanted, timeout=30, kind=None):
    node = wait_for(wanted, timeout=timeout, kind=kind)
    tap_node(reveal(wanted, kind) if is_covered(node) else node)


def scroll(down=True):
    start, end = (1500, 700) if down else (700, 1500)
    shell("input", "swipe", "540", str(start), "540", str(end), "400")
    time.sleep(0.7)


def in_view(wanted):
    """Whether it is on the screen as it stands, above the tabs."""
    node = find(read_nodes(), wanted)
    return bool(node) and is_comfortable(node)


def is_comfortable(node):
    """Well on the screen, above the tabs."""
    # A sheet stands at the lower end and is there as a whole, or it scrolls.
    limit = 2250 if node.part == "sheet" else min(1980, node.cover[1] - 40) if node.cover else 1980
    return is_drawn(node) and 120 < node.center[1] < limit


def is_drawn(node):
    """What a list has moved past its upper end is still listed, with its lower edge above its upper one."""
    return node.size[1] > 20


def reveal(wanted, kind=None):
    """Scrolls until the text is comfortably on screen."""
    for down in (True, False):
        before = None
        for _ in range(40):  # The settings are long with large text, and on Android 12 a swipe goes less far.
            node = find(read_nodes(), wanted, kind)
            # At the end of a page it stays where it is, however low.
            if node and (is_comfortable(node) or node.box == before and is_drawn(node) and not is_covered(node)):
                return node
            before = node and node.box
            scroll(down)
    fail(f"Could not scroll to: {wanted}")


def type_over(value):
    """Replaces what is in the box that has the focus. A slow emulator sometimes
    drops letters, so this looks at what arrived; a password shows as dots."""
    # Ctrl+A, then the new text replaces the old one. Before Android 13 there
    # is no such command: go to the end and delete backwards.
    clear = "input keycombination 113 29" if SDK >= 33 else "input keyevent 123" + " 67" * 80
    for _ in range(4):
        adb("shell", f"{clear}; " + shlex.join(["input", "text", value.replace(" ", "%s")]))
        time.sleep(0.4)
        box = next((n for n in read_nodes() if n.focused and n.kind == "EditText"), None)
        if box and box.text in (value, "\u2022" * len(value)):
            return
        print(f"note: {len(box.text) if box else 'none'} of {len(value)} letters arrived, typing again")
    fail("Could not type into the box")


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


def screen_bytes(*options):
    """What is on the screen. A busy emulator sometimes answers with nothing."""
    for _ in range(5):
        taken = adb("exec-out", "screencap", *options)
        if len(taken) > 1000:
            return taken
        time.sleep(2)
    fail("The phone gives no picture of its screen")


def pixels(points):
    raw = screen_bytes()
    width, height = struct.unpack("<II", raw[:8])
    header = len(raw) - width * height * 4
    return [tuple(raw[header + (y * width + x) * 4:][:3]) for x, y in ((x % width, y % height) for x, y in points)]


def contrast_of(nodes):
    """How well the words of each node can be read, from what is on the screen: 4.5 or more is wanted."""
    raw = screen_bytes()
    width, height = struct.unpack("<II", raw[:8])
    header = len(raw) - width * height * 4

    lights = {}  # of each part of a colour, looked up because there are millions

    def light(x, y):
        total = 0
        for part, weight in zip(raw[header + (y * width + x) * 4:][:3] if (y * width + x) * 4 < width * height * 4 else b"\0\0\0", (0.2126, 0.7152, 0.0722)):
            if part not in lights:
                lights[part] = part / 255 / 12.92 if part <= 10 else ((part / 255 + 0.055) / 1.055) ** 2.4
            total += weight * lights[part]
        return total

    found = {}
    for node in nodes:
        left, top, right, bottom = node.box
        step = max(1, int((node.size[0] * node.size[1] / 40_000) ** 0.5))
        points = sorted(light(x, y) for y in range(max(0, top), min(bottom, height), step) for x in range(max(0, left), min(right, width), step))
        if not points:
            continue
        # Most of the box is the ground. The words are its darkest or its lightest points, whichever is further away.
        # A short word in a wide box has few points.
        ground, few = points[len(points) // 2], len(points) // 300
        found[node.text] = round(max((ground + 0.05) / (points[few] + 0.05), (points[-1 - few] + 0.05) / (ground + 0.05)), 1)
    return found


def check_contrast(name, nodes):
    """Every word that is wholly on the screen and not switched off."""
    here = []
    for node in nodes:
        if node.package != APP or not node.text or node.kind not in ("TextView", "Button") or not node.enabled or min(node.size) < 20:
            continue
        if any(not holder.enabled for holder in ancestors(node)):
            continue
        if node.cover and node.box[3] > node.cover[1] - 60 or node.part == "page" and node.box[1] < system_top() + 60:
            continue  # behind the tabs, or where the page fades out
        if set(node.text) & set("•▌") or not any(c.isalnum() for c in node.text):
            continue
        here.append(node)
    found = contrast_of(here)
    worst = sorted(found.items(), key=lambda item: item[1])[:3]
    print("contrast, the lowest:", ", ".join(f"{value} {text[:40]!r}" for text, value in worst))
    for text, value in worst:
        if value < 4.5:
            problem(f"{name}: {text[:60]!r} cannot be read well: {value} to 1")


def system_top():
    global top_of_page
    if top_of_page is None:
        top_of_page = system_areas().get("status", (0, 0, 0, 130))[3]
    return top_of_page


top_of_page = None


def print_screen():
    """A small picture of the screen in the log, for what no text tells."""
    raw = screen_bytes()
    width, height = struct.unpack("<II", raw[:8])
    header = len(raw) - width * height * 4
    rows = b"".join(b"\0" + b"".join(raw[header + (y * width + x) * 4:][:3] for x in range(0, width - 3, 4)) for y in range(0, height - 3, 4))
    print("SCREEN data:image/png;base64," + base64.b64encode(png(len(range(0, width - 3, 4)), len(range(0, height - 3, 4)), rows)).decode())


def system_areas():
    """What Android draws itself right now: {'status': box, 'navigation': box, 'ime': box}."""
    areas = {}
    for kind, x1, y1, x2, y2, visible in re.findall(
            r"InsetsSource\b[^\n]*?type=(\S+) frame=\[(-?\d+),\s*(-?\d+)\]\[(-?\d+),\s*(-?\d+)\] [^\n]*?visible=(\w+)", shell("dumpsys", "window")):
        name = next((n for n, pattern in (("status", r"status_?bars?"), ("navigation", r"navigation_?bars?"), ("ime", r"(?:^|_)ime$"))
                     if re.search(pattern, kind, re.I)), None)
        box = tuple(map(int, (x1, y1, x2, y2)))
        if name and visible == "true" and box[3] > box[1] and box[2] > box[0]:
            areas.setdefault(name, box)
    return areas


def check_keyboard():
    """The box being typed in must stay above the keyboard."""
    keyboard = system_areas().get("ime")
    field = next((n for n in read_nodes() if n.focused and n.kind == "EditText"), None)
    if not keyboard or not field:
        print("note: no keyboard on screen while typing", keyboard, field and field.box)
    elif field.box[3] > keyboard[1]:
        problem(f"The keyboard {keyboard} covers the box being typed in {field.box}")
    else:
        print("ok: the box being typed in is above the keyboard", field.box, keyboard)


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
            if a.part != b.part:
                continue  # The page scrolls through behind what floats over it.
            w = min(a.box[2], b.box[2]) - max(a.box[0], b.box[0])
            h = min(a.box[3], b.box[3]) - max(a.box[1], b.box[1])
            if w > 4 and h > 4:
                problem(f"{name}: texts overlap: {a.text!r} {a.box} and {b.text!r} {b.box}")
    bars = {name: box for name, box in system_areas().items() if name != "ime"}
    if "status" not in bars or "navigation" not in bars:
        problem(f"{name}: the system bars could not be found: {bars}")
    for node in texts + [n for n in ours if n.clickable and (n.text or n.label)]:
        for bar, box in bars.items():
            # What scrolls goes on behind the lower bar; see the_end_of_a_page_is_in_reach() for where it ends.
            if bar == "navigation" and node.part == "page" and any(n.scrollable for n in ancestors(node)):
                continue
            if node.part == "sheet" and node.label == text_now("common.close"):
                continue  # the darkened page around a sheet
            w = min(node.box[2], box[2]) - max(node.box[0], box[0])
            h = min(node.box[3], box[3]) - max(node.box[1], box[1])
            if w > 4 and h > 4:
                problem(f"{name}: {node.text or node.label!r} {node.box} lies behind the {bar} bar {box}")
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
        # Before Android 13, uiautomator cuts off everything below a line above
        # the real end of the screen. Newer versions measure the same buttons.
        if SDK < 33 and node.box[3] == area[3]:
            continue
        if node.size[1] < smallest or node.size[0] < smallest:
            problem(f"{name}: touch target too small: {node.text or node.label or node.kind!r} {node.box}")


def text_now(key):
    """In the language of the app at the moment, for the few places that do not know it."""
    shown = {n.text for n in read_nodes(behind=True)}
    return text("en" if text("en", "tab.settings") in shown else "vi", key)


def the_end_of_a_page_is_in_reach(name):
    """Scrolled as far as it goes, nothing stays behind the tabs or behind Android's own bar."""
    before = None
    for _ in range(50):
        nodes = read_nodes()
        now = [(n.text, n.box) for n in nodes if n.part == "page" and n.text]
        if now == before:
            break
        before = now
        scroll()
    navigation = system_areas().get("navigation", (0, 10_000))[1]
    for node in nodes:
        if node.package == APP and node.part == "page" and (node.text or node.clickable) and node.kind != "ScrollView":
            limit = min(navigation, node.cover[1] if node.cover else navigation)
            if node.box[3] > limit + 2:
                problem(f"{name}: at the end of the page {node.text or node.label!r} {node.box} is still behind what begins at {limit}")


def missing_texts(name, nodes):
    for node in nodes:
        if node.package == APP and re.fullmatch(r"[a-zA-Z]+(\.[a-zA-Z]+)+", node.text or node.label or "") \
                and (node.text or node.label).split(".")[0] in {k.split(".")[0] for k in STRINGS["en"] if "." in k}:
            problem(f"{name}: untranslated key on screen: {node.text or node.label}")


CHECKS_CONTRAST = len(sys.argv) > 3 and sys.argv[3] in ("look", "look-large", "screens")  # It takes some seconds for each picture.


def screen(name, theme=None, layout=True):
    if SDK < 30:  # Nothing here can tell where these versions draw their own bars, and they have no dark mode to switch on.
        theme, layout = None, False
    with open(OUT / f"{name}.png", "wb") as image:
        image.write(screen_bytes("-p"))
    nodes = read_nodes()
    print(f"=== {name}")
    print_nodes(nodes)
    missing_texts(name, nodes)
    if layout:
        check_layout(name, nodes)
    if layout and CHECKS_CONTRAST:
        check_contrast(name, nodes)
    if theme:
        # The wall is light or dark and reaches behind Android's own bars without an edge.
        below = system_areas().get("status", (0, 0, 0, 130))[3] + 4
        for _ in range(3):
            page, status_bar, under_it, navigation_bar = colours = pixels([(6, 1100), (6, 8), (6, below), (6, -8)])
            fits = all(max(c) < 165 if theme == "dark" else min(c) > 120 for c in colours)
            edge = max(abs(x - y) for x, y in zip(status_bar, under_it))
            if fits and edge <= 30:
                break
            time.sleep(1)  # the system bars may still be fading in
        print(f"colours: page {page}, status bar {status_bar} and below it {under_it}, navigation bar {navigation_bar}")
        if not fits:
            problem(f"{name}: this is not the {theme} wall: {colours}")
        if edge > 30:
            problem(f"{name}: there is an edge below the status bar: {status_bar} and {under_it}")
    return nodes


def run_step(title, action, needed=False):
    """A failed step is reported and the walk goes on, to learn more per run."""
    print(f"\n##### {title}", flush=True)
    try:
        action()
    except Exception as error:  # whatever it was, it is reported below
        problem(f"{title}: {type(error).__name__}: {error}")
        print("\n".join(adb("logcat", "-d", "-s", "FileSharing", "DocumentsContract").decode(errors="replace").splitlines()[-25:]))
        if needed:
            raise SystemExit(1)
        font_scale(1.0)  # The next step counts on it.
        hide_keyboard()
        shell("input", "keyevent", "3")  # Home, which also leaves dialogs behind


def set_language(tag):
    if SDK < 33:
        # Set for the whole phone in android_smoke.sh; in Settings people can choose.
        raise RuntimeError("This Android version has no language setting for each app")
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
    # Android's own tools, such as the screen reader of this check, crash now and
    # then too. Android names the app on the line after "FATAL EXCEPTION".
    crash = re.search(
        r"Process: com\.clipcascade(?![.\w])|Fatal signal.*pid \d+ \(\S*clipcascade\)|ANR in com\.clipcascade(?![.\w])"
        r"|ReactNativeJS.*(?:TypeError|ReferenceError)", log)
    if crash:
        lines = [line for line in log.splitlines() if re.search(r"AndroidRuntime|ReactNativeJS|ANR in", line)]
        print("\n".join(lines[-80:]))
        problem(f"The app logged a crash: {crash.group(0)}")
    # The tool of read_nodes() itself notes every text that a list has moved past the edge. Only its own lines are left out.
    return "\n".join(line for line in log.splitlines() if " I AccessibilityNodeInfoDumper: " not in line)


def gradient_png(width, height):
    rows = b"".join(b"\0" + b"".join(bytes((x * 255 // width, y * 255 // height, 160)) for x in range(width)) for y in range(height))
    return png(width, height, rows)


def huge_png(width, height):
    """A few KB as a file, but more than 100 MB when unpacked."""
    return png(width, height, b"".join(b"\0" + bytes((y * 255 // height, 90, 160)) * width for y in range(height)))


def code_png(value):
    """A QR code by the desktop app in the middle of a white sheet, about 1000 pixels wide."""
    from link import qr  # Known since peer.py was imported.

    code = qr.encode(value.encode())
    border = len(code) // 2
    side = len(code) + 2 * border
    zoom = 1000 // side
    pixel = {True: b"\0\0\0", False: b"\xff\xff\xff"}
    lines = []
    for y in range(side):
        row = code[y - border] if border <= y < side - border else [False] * len(code)
        lines.append((b"\0" + b"".join(
            pixel[bool(module)] * zoom for module in [False] * border + list(row) + [False] * border)) * zoom)
    return png(side * zoom, side * zoom, b"".join(lines))


def show_to_camera(image):
    """Hangs a picture in front of the camera of the emulator, see android_smoke.sh."""
    # Under a name of its own, because the emulator reads each file only once.
    picture = Path(os.environ["SCENE_FOLDER"], f"clipcascade-{hashlib.sha256(image).hexdigest()[:12]}.png")
    picture.write_bytes(image)
    print("a new picture on the wall:", adb("emu", "virtualscene-image", "wall", str(picture)).decode(errors="replace").split())


def print_picture():
    """The picture of the camera in letters, to see in the log what was in front of it."""
    x1, y1, x2, y2 = wait_for(t("scan.picture")).box
    columns, rows = 54, 36
    values = pixels([(x1 + (x2 - x1) * (2 * column + 1) // (2 * columns), y1 + (y2 - y1) * (2 * row + 1) // (2 * rows))
                     for row in range(rows) for column in range(columns)])
    for row in range(rows):
        print("|" + "".join(" .:-=+*#%@"[sum(value) * 10 // 766] for value in values[row * columns:(row + 1) * columns]) + "|")


def brightness_around_the_middle():
    """How bright the picture of the camera is above, below, left and right of its middle, 0 to 255."""
    node = wait_for(t("scan.picture"))
    (x, y), reach = node.center, min(node.size) // 6
    spread = [reach * step // 8 for step in range(-8, 9, 2)]
    sides = {
        "above": [(x + across, y - reach) for across in spread], "below": [(x + across, y + reach) for across in spread],
        "left": [(x - reach, y + down) for down in spread], "right": [(x + reach, y + down) for down in spread]}
    found = iter(pixels([point for points in sides.values() for point in points]))
    return {side: sum(sum(next(found)) for _ in points) // (3 * len(points)) for side, points in sides.items()}


def camera_users():
    """Who has a camera open right now."""
    clients = re.search(r"Active Camera Clients:(.*?)(?:Allowed user IDs|\n\s*\n)", shell("dumpsys", "media.camera"), re.S)
    if not clients:
        fail("Android does not say who uses the camera")
    return re.findall(r"Package Name: ([\w.]+)", clients.group(1))


def wait_camera(on, when, timeout=20):
    end = time.time() + timeout
    while (APP in camera_users()) != on:
        if time.time() > end:
            fail(f"The camera is {'not open' if on else 'still open'} {when}")
        time.sleep(0.5)
    print(f"ok: the camera is {'open' if on else 'closed'} {when}")


def answer_android(button, timeout=20):
    """Android's own question for a permission, in whatever language the phone speaks."""
    end = time.time() + timeout
    while True:
        found = next((n for n in read_nodes() if re.fullmatch(button, n.id)), None)
        if found:
            print("Android's question is answered with:", found.text)
            tap_node(found)
            return
        if time.time() > end:
            fail(f"Android did not ask: {button}")
        time.sleep(0.5)


def png(width, height, rows):
    def chunk(kind, body):
        data = kind + body
        return struct.pack(">I", len(body)) + data + struct.pack(">I", zlib.crc32(data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def signed_out_screen():
    shell("am", "force-stop", APP)
    if SDK >= 33:
        set_language("vi-VN")
    launch()
    wait_for(text("vi", "login.title"), timeout=60)
    screen("login-vi-light", "light")
    dark(True)
    screen("login-vi-dark", "dark")
    dark(False)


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


def paste_over(value):
    """For letters that `input text` cannot type. The value is on the clipboard already."""
    shell("input", "keyevent", "279")
    time.sleep(0.6)
    box = next((n for n in read_nodes() if n.focused and n.kind == "EditText"), None)
    if not box or len(box.text) != len(value):
        fail("Could not paste into the box")


def fill_sign_in(server, name, password):
    pasted = not password.isascii()
    if pasted:
        copy_elsewhere(password, sensitive=True)
        launch()
    scroll(down=False)
    enter(text("vi", "login.server"), server)
    for value in (name, password):
        shell("input", "keyevent", "66")  # Enter
        time.sleep(0.4)
        (paste_over if pasted and value == password else type_over)(value)


def sign_in(server, password, *expected, name="admin", timeout=45, with_button=False):
    """Fills the form with the keyboard only: Enter moves on and signs in. A question about the older way to
    sign in, which http:// addresses get the first time (docs/v1/KEYS.md, T12), is answered with yes."""
    question, wrong = t("login.olderWayTitle"), t("login.error.credentials")

    def attempt(*ends):
        shown = send_sign_in(server, password, question, *ends, name=name, timeout=timeout, with_button=with_button)
        if question in (shown.text, shown.label) and question not in expected:
            print("ok: asked about the older way to sign in")
            tap_dialog(t("login.anyway"))
            shown = wait_for(*ends, timeout=timeout)
        return shown

    shown = attempt(*expected, wrong)
    if wrong in (shown.text, shown.label) and wrong not in expected:
        # A busy emulator can change a letter, and dots only show how many there are. This time the letters are
        # shown, so that type_over() compares them, and a right password that is refused is refused again.
        print("note: the server refused what was typed, typing it once more with the letters shown")
        tap_node(reveal(t("login.show"), "Button"))
        shown = attempt(*expected)
    return shown


def send_sign_in(server, password, *expected, name, timeout=60, with_button=False):
    fill_sign_in(server, name, password)
    if with_button:
        check_keyboard()
        hide_keyboard()
        nodes = read_nodes()
        if not any(n.kind == "EditText" and n.text in (password, "\u2022" * len(password)) for n in nodes):
            # A slow emulator gets round to the change from dark to light only now, and that draws the form anew.
            print("note: the form was drawn anew meanwhile, filling it again")
            fill_sign_in(server, name, password)
            hide_keyboard()
            nodes = read_nodes()
        # The title has the same words, and the button can be further down.
        tap_node(reveal(text("vi", "login.submit"), "Button"))
    else:
        shell("input", "keyevent", "66")
    return wait_for(*expected, timeout=timeout)


def sign_in_errors(port, password):
    cases = [
        ("nothing listens there", "10.0.2.2:9", password, "login.error.refused"),
        ("no such host", "khong-co.invalid", password, "login.error.unknownHost"),
        ("https to a plain http server", f"https://10.0.2.2:{port}", password, "login.error.tlsNotSupported"),
        ("certificate nobody trusts", "https://10.0.2.2:8443", password, "login.error.tlsUntrusted"),
        ("another web page", "10.0.2.2:8090", password, "login.error.notClipCascade"),
        ("not an address", "http://", password, "login.error.address"),
        ("wrong password", f"10.0.2.2:{port}", "wrong-password", "login.error.credentials"),
    ]
    for number, (name, server, secret, expected) in enumerate(cases, 1):
        sign_in(server, secret, text("vi", expected))
        hide_keyboard()
        print(f"ok: {name} -> {text('vi', expected)}")
        if number in (1, 7):
            screen(f"login-error-{number}", "light")


def unprotected_address_is_questioned():
    """http:// typed for a server on the internet. Nothing is sent before a yes."""
    sign_in("http://clip.example.com:8080", "wrong-password", t("login.plainTitle"))
    screen("login-plain-question", layout=False)
    tap_dialog(t("common.cancel"))
    wait_gone(t("login.plainTitle"))
    wait_for(t("login.title"))


def too_many_attempts(port):
    from peer import lock_name

    # The server counts for each address. It sees the emulator as 127.0.0.1 too.
    print("wrong tries until the server blocked the name:", lock_name(f"http://127.0.0.1:{port}", "nguoi-la"))
    shown = sign_in(f"10.0.2.2:{port}", "wrong-password", *(t("login.error.locked", minutes=n) for n in range(1, 61)), name="nguoi-la")
    print("ok:", repr(shown.text))
    hide_keyboard()
    screen("login-error-locked", "light")


def a_fault_report_without_a_sign_in():
    """For somebody who cannot get in, which is when it is needed most."""
    sign_in("10.0.2.2:9", "wrong-password", t("login.error.refused"))
    hide_keyboard()
    button = reveal(t("report.open"))
    screen("login-report", "light")
    print_screen()
    tap_node(button)
    wait_for(t("report.all"), timeout=40)
    report = next(n.text for n in read_nodes() if n.text.startswith("== "))
    print(report)
    if " signIn.refused\n" not in report or t("report.place.home") not in report:
        problem("The report does not say why signing in failed, or what kind of server it was")
    for secret in ("10.0.2.2", "admin", "wrong-password"):
        if secret in report:
            problem(f"In the report: {secret}")
    shell("input", "keyevent", "4")
    wait_gone(t("report.all"))
    scroll(down=False)
    wait_for(t("login.title"))
    if not any(n.kind == "EditText" and "10.0.2.2:9" in n.text for n in read_nodes()):
        problem("The form was emptied by looking at the report")


def copy_elsewhere(value, sensitive=False):
    tag = str(int(time.time() * 1000))
    shell("am", "start", "-n", f"{APP}.cliphelper/.ClipHelper", "--es", "text", value, "--es", "tag", tag,
          "--ez", "sensitive", "true" if sensitive else "false")
    wait_for(f"copied {tag}")
    swipe_preview_away()


def swipe_preview_away():
    # Android shows what was copied in a corner for a while, right on top of
    # the app's tabs. Swipe it away like a person would.
    for _ in range(10):
        if "ClipboardOverlay" not in shell("dumpsys", "window", "windows"):
            return
        # Over the tabs and out of the one where it starts. Over the history it would count as a tap on an item.
        shell("input", "swipe", "500", "2150", "10", "2150", "120")
        time.sleep(0.8)


def clipboard():
    """What another app would paste now."""
    tag = str(int(time.time() * 1000))
    shell("am", "start", "-n", f"{APP}.cliphelper/.ClipHelper", "--ez", "show", "true", "--es", "tag", tag)
    start = f"clipboard {tag}: "
    wait_until(lambda nodes: any(n.text.startswith(start) for n in nodes), "the clipboard in another app")
    return next(n.text[len(start):] for n in read_nodes() if n.text.startswith(start))


def is_marked_for_android():
    """Whether what was copied last asks Android to hide it in its own preview."""
    tag = str(int(time.time() * 1000))
    shell("am", "start", "-n", f"{APP}.cliphelper/.ClipHelper", "--ez", "show", "true", "--ez", "hint", "true", "--es", "tag", tag)
    return wait_for(f"hint {tag}: true", f"hint {tag}: false").text.endswith("true")


def turn(turned):
    shell("settings", "put", "system", "accelerometer_rotation", "0")
    shell("settings", "put", "system", "user_rotation", str(turned))
    time.sleep(3)


def check_names(name):
    """Everything that can be tapped has something for the screen reader to say."""
    nodes = read_nodes()
    named = {id(node) for node in nodes if node.text or node.label}
    for node in nodes:
        if node.text or node.label:
            named |= {id(holder) for holder in ancestors(node)}
    for node in nodes:
        if node.package == APP and node.clickable and node.kind != "ScrollView" and id(node) not in named \
                and not any(n.clickable and n.label for n in ancestors(node)):
            problem(f"{name}: a button without a name: {node.kind} {node.box}")


def looks(name, again):
    """One state in all the ways people look at it: dark, with the phone turned, and with large text.
    For another size of text Android opens the screens anew, so `again` leads back to that state."""
    screen(f"{name}-light", "light")
    check_names(name)
    dark(True)
    screen(f"{name}-dark", "dark")
    dark(False)
    turn(1)
    screen(f"{name}-turned")
    turn(0)
    for scale in (1.5, 1.0):
        font_scale(scale)
        again()
        if scale > 1:
            screen(f"{name}-large-text", "light")


def add_tile():
    """A short panel: ours beside two of Android's own, all on one page."""
    shell("settings", "put", "secure", "sysui_qs_tiles",
          f"{'internet' if SDK >= 31 else 'wifi'},custom({APP}/.QuickSendTileService),flashlight")
    if SDK >= 35:  # here the panel no longer follows that setting
        shell("cmd", "statusbar", "add-tile", f"{APP}/.QuickSendTileService")
    time.sleep(2)


def tile(status):
    """Opens Quick Settings and taps the tile there. Android ignores a tap that
    a tile gets while the panel is closed and its process is gone."""
    shell("cmd", "statusbar", "expand-settings")
    end, again = time.time() + 45, time.time() + 20
    while time.time() < end:
        if again and time.time() > again:
            # Android asks the app what stands on the tile when the panel opens, and Android 9 sometimes does not.
            print("note: the tile says nothing yet, opening the panel once more")
            again = 0
            shell("cmd", "statusbar", "collapse")
            time.sleep(2)
            shell("cmd", "statusbar", "expand-settings")
        shown = [n for n in read_nodes() if n.package == "com.android.systemui"]
        name = next((n for n in shown if t("tile_label") in (n.text or n.label)), None)
        if name and any(t(status) in n.text or t(status) in n.label for n in shown):
            print("ok: the tile reads", repr(name.text or name.label))
            tap_node(name)
            return
        if name and SDK < 29 and time.time() > end - 12:
            print("NOT TESTED: what the tile says on Android 9. It is there with its name, and is tapped all the same")
            tap_node(name)
            return
        time.sleep(0.5)
    fail(f"The tile is not in Quick Settings with: {t(status)}")


def services():
    """Which services of the app Android keeps, printed as well."""
    running = shell("dumpsys", "activity", "services", APP)
    names = re.findall(r"ServiceRecord\{\S+ \S+ \S+?/(\S+?)[ }]", running)
    print("services:", names, "started:", len(re.findall(r"startRequested=true", running)))
    return running


def stop_server():
    subprocess.run([SERVER, "stop"], check=True)


def start_server(forget_sign_ins=False):
    env = dict(os.environ, CC_SESSION_PERSISTENCE_ENABLED="false") if forget_sign_ins else None
    subprocess.run([SERVER, "start"], check=True, env=env)


def expect_peer(peer, value, what):
    if not peer.wait_for(value):
        fail(f"The second device did not get it: {what}")
    print(f"ok: second device got it: {what}")


def t(key, **values):
    return text("vi", key, **values)


def keys_name(device):
    from key_peer import keys

    return keys.b64u(keys.key_id(device.key))


def as_root():
    adb("root")
    time.sleep(3)
    adb("wait-for-device", timeout=60)


def rewrite_saved(key, value):
    """Changes a saved setting while the app is closed. Keeps the file itself, with its owner."""
    database = f"/data/data/{APP}/databases/RKStorage"
    shell("am", "force-stop", APP)
    with tempfile.TemporaryDirectory() as folder:
        local = Path(folder, "db")
        for ending in ("", "-wal"):
            Path(f"{local}{ending}").write_bytes(adb("exec-out", f"cat {database}{ending} 2>/dev/null"))
        connection = sqlite3.connect(local)
        changed = connection.execute("UPDATE catalystLocalStorage SET value = ? WHERE key = ?", (json.dumps(value), key)).rowcount
        connection.commit()
        connection.execute("PRAGMA journal_mode = DELETE")
        connection.close()
        adb("push", str(local), "/data/local/tmp/saved", check=True)
    adb("shell", f"cat /data/local/tmp/saved > {database}; rm -f {database}-wal {database}-shm /data/local/tmp/saved")
    if changed != 1:
        fail(f"{key} is not saved")


def airplane_mode(on):
    if SDK >= 30:
        shell("cmd", "connectivity", "airplane-mode", "enable" if on else "disable")
        return
    # Older versions have no command for it. No network at all is the same to the app.
    for network in ("wifi", "data"):
        shell("svc", network, "disable" if on else "enable")


def find_tab(name, timeout=40):
    """The tab itself. The title of a page can be the same word, and a tap there would reach what has scrolled below it."""
    found = wait_for(t(f"tab.{name}"), timeout=timeout)
    same = [n for n in read_nodes() if t(f"tab.{name}") in (n.text, n.label)] or [found]
    return next((n for n in same if n.part == "tabs"), same[-1])


def open_tab(name):
    if not find(read_nodes(), t(f"tab.{name}")):
        hide_keyboard()  # The tabs make room for it.
    if not find(read_nodes(), t(f"tab.{name}")):
        launch()
        time.sleep(1)
        if not find(read_nodes(), t(f"tab.{name}")):
            hide_keyboard()  # Android opens it again for a box that somebody was typing in.
    if SDK < 33:
        tap_node(find_tab(name))
        return
    # The preview of what was copied can take the tap and open Android's own editor for it.
    for _ in range(3):
        swipe_preview_away()
        tap_node(find_tab(name))
        time.sleep(1)
        if any(n.package == APP for n in read_nodes()):
            return
        print("note: something of Android is over the app, opening the app again")
        launch()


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

    @staticmethod
    def may_save():
        """The app asks for it on the first connection."""
        for permission in ("WRITE", "READ"):
            shell("pm", "grant", APP, f"android.permission.{permission}_EXTERNAL_STORAGE")

    def sign_in_and_start_sync(self):
        sign_in(f"10.0.2.2:{self.port}", self.password, t("sync.start"), timeout=90, with_button=True)
        screen("home-stopped-vi", "light")
        self.peer.connect()
        if SDK < 29:
            self.may_save()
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
        # Unpacking it would take more memory than the app may use.
        self.peer.send(huge_png(6000, 6000), "image")
        for picture, width, height in ((None, 6000, 6000), (PHOTO, 64, 48)):
            if picture:
                self.peer.send(picture, "image")
            size = t("history.imageSize", width=width, height=height)
            wait_for(size, timeout=60)
            self.peer.forget()
            tap(size)
            wait_for(t("history.copiedAndSent"), timeout=40)
            if not self.peer.wait_for_image():
                problem(f"The image did not reach the other device: {size}")
            wait_gone(t("history.copiedAndSent"))
        if ("image", PHOTO) not in self.peer.received:
            problem("The photo from the history did not arrive unchanged")

    def search_reaches_the_end_of_a_long_text(self):
        open_tab("history")
        start = "Biên bản họp"
        self.peer.send(start + " lorem" * 2000 + " kết thúc ở Quy Nhơn")
        wait_until(lambda nodes: any(n.text.startswith(start) for n in nodes), "the long text in the history")
        enter(t("history.search"), "o quy nhon")
        hide_keyboard()
        wait_until(lambda nodes: any(n.text.startswith(start) for n in nodes) and not find(nodes, self.first),
                   "only the long text among the results")
        tap(t("history.clearSearch"))
        hide_keyboard()
        reveal(self.second)

    def pin_search_without_accents_unpin(self):
        open_tab("history")
        row = reveal(self.second)
        pins = [n for n in read_nodes() if n.label == t("history.pin")]
        tap_node(min(pins, key=lambda n: abs(n.center[1] - row.center[1])))
        for _ in range(3):
            scroll(down=False)
        nodes = screen("history-pinned", "light")
        # The first text can be further down than the screen reaches.
        pinned, other = find(nodes, self.second), find(nodes, self.first)
        if not any(n.text.startswith(t("history.pinned")) for n in nodes) or not pinned or (other and pinned.box[1] > other.box[1]):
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
        reveal(self.second)

    def send_with_the_button(self):
        copy_elsewhere("Copied in another app")
        open_tab("home")
        tap(t("send.action"))
        wait_for(t("send.result.sent"))
        expect_peer(self.peer, "Copied in another app", "Send button")
        screen("home-sent", layout=False)

    def send_with_the_quick_settings_tile_from_another_app(self):
        add_tile()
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
        tap_node(find_tab("history"))
        nodes = wait_for("Nobody is listening") and read_nodes()
        if any(self.secret in n.text for n in nodes):
            problem("Private content is in the history")
        if not any(n.text.startswith(t("history.fromHere")) for n in nodes):
            problem("Sent items do not say they came from this device")

    def switched_off_sending_is_named(self):
        for on in (False, True):
            open_tab("settings")
            tap_node(reveal(t("settings.send")))
            time.sleep(1)
            if on:
                return
            copy_elsewhere("Sending is off")
            tile("tile_ready")
            wait_for(t("quick_send_all_off"))
            tap(t("quick_send_close"))
            if self.peer.has("Sending is off"):
                problem("Something was sent although sending is off")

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
        if SDK >= 33:
            tap_node(reveal(t("settings.tileAdd")))
            # Android asks, unless an earlier step has put the tile there.
            if wait_for(t("settings.tileAdded"), "Add tile").text == "Add tile":
                tap("Add tile", kind="Button")
                wait_for(t("settings.tileAdded"))
        else:
            reveal(t("settings.tileManual"))
        reveal("English")
        tap("English")
        wait_for(text("en", "tab.history"))
        wait_gone(t("settings.tileAdded"))
        screen("settings-en", "light")
        if SDK >= 33:
            if "en" not in shell("cmd", "locale", "get-app-locales", APP, "--user", "0"):
                problem("Android does not know about the language chosen in the app")
            set_language("vi-VN")
        else:
            tap_node(reveal("Tiếng Việt"))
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
        open_tab("history")
        wait_for(t("history.offTitle"))
        if find(read_nodes(), "Not to be kept"):
            problem("An item was kept although history is off")
        tap(t("history.turnOn"))
        wait_gone(t("history.offTitle"))

    def nothing_readable_on_disk_or_in_the_log(self):
        as_root()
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
        # Other apps read a copied picture from the cache when pasting. Only the
        # last one may lie there, nothing else and nowhere else.
        pictures = shell("grep", "-rlE", "JFIF|IHDR", self.folder).split()
        print("readable pictures:", pictures)
        allowed = [p for p in pictures if re.fullmatch(re.escape(self.folder) + r"/cache/clipboard_image_\d+\.\w+", p)]
        if len(pictures) > 1 or pictures != allowed:
            problem(f"Readable pictures on disk: {pictures}")
        if self.expects_photo:
            if not pictures or not pictures[0].endswith(".jpg") or adb("exec-out", f"cat {pictures[0]}") != PHOTO:
                problem("The copied photo is not in the cache as it was sent")

    def history_survives_a_restart_the_tile_explains_stopped_sync(self):
        # Killed the way Android does it when memory runs out, here in the
        # middle of adding an item: its files are there, the list has no entry.
        shell("kill", "-9", shell("pidof", APP).strip())
        time.sleep(2)
        history = f"{self.folder}/no_backup/history"
        adb("shell", f"cd {history} && for name in lost-1.img lost-1.thumb lost-2.txt.new; do "
            "cat index > $name; chown $(stat -c %u:%g index) $name; chcon $(stat -c %C index) $name; done")
        print(shell("ls", "-lZ", history))
        copy_elsewhere("Sync is stopped now")
        tile("tile_stopped")
        wait_for(t("quick_send_not_running"), timeout=40)
        screen("tile-stopped", layout=False)
        # Nobody turned sync off, so opening the app takes it up again.
        tap(t("quick_send_open_app"))
        wait_for(t("sync.connected"), timeout=90)
        print("ok: sync goes on after the app was ended")
        tap_node(find_tab("history"))
        reveal(self.first)
        print("ok: items are readable again after the process restarted")
        left = shell("ls", history)
        if "lost-" in left or "index" not in left:
            problem(f"Files that no item owns are still there: {left}")
        open_tab("home")
        tap(t("sync.stop"))
        wait_for(t("sync.start"), timeout=60)

    def sync_goes_on_after_an_update(self):
        """The same app installed over itself, as an update does it."""
        open_tab("home")
        if find(read_nodes(), t("sync.start")):
            tap(t("sync.start"))
        wait_for(t("sync.connected"), timeout=60)
        shell("input", "keyevent", "3")
        self.peer.forget()
        installed = shell("pm", "path", APP).strip().split(":", 1)[1]
        shell("cp", installed, "/data/local/tmp/same.apk")
        shell("pm", "install", "-r", "/data/local/tmp/same.apk", timeout=120)
        time.sleep(60)
        # Older versions may let no app start by itself then. A notification says so.
        goes_on = "notifee.core.ForegroundService" in services()
        offered = t("sync_stopped_text") in shell("dumpsys", "notification", "--noredact")
        print("note: goes on by itself:", goes_on, "- offered to go on:", offered)
        if goes_on == offered or (SDK >= 31 and not goes_on):
            problem("Sync neither went on after an update nor offered to, or did both")
        open_tab("home")
        wait_for(t("sync.connected"), timeout=90)
        print("ok: sync goes on after an update")
        # Ended by Android a little later. Whether it comes back alone or not,
        # it must be on once the app is open.
        shell("input", "keyevent", "3")
        time.sleep(30)
        services()
        shell("kill", "-9", shell("pidof", APP).strip())
        time.sleep(15)
        services()
        open_tab("home")
        wait_for(t("sync.connected"), timeout=90)
        print("ok: and after Android ended the updated app")

    def the_tile_answers_at_once_before_the_first_connection(self):
        open_tab("home")
        airplane_mode(True)
        try:
            tap(t("sync.start"))
            wait_for(t("sync.connecting"))
            copy_elsewhere("No network yet")
            tile("tile_ready")
            wait_for(t("quick_send_not_connected"), timeout=6)
            screen("tile-not-connected", layout=False)
            tap(t("quick_send_close"))
        finally:
            airplane_mode(False)
        open_tab("home")
        wait_for(t("sync.connected"), timeout=90)
        if self.peer.has("No network yet"):
            problem("Something was sent after the person was told that it was not")

    def the_server_goes_away_and_comes_back(self):
        open_tab("home")
        if not find(read_nodes(), t("sync.connected")):
            tap(t("sync.start"))
        wait_for(t("sync.connected"), timeout=60)
        stop_server()
        wait_for(t("sync.reconnecting"), timeout=60)
        wait_for(t("sync.detail.cannotReach"), timeout=60)
        screen("home-reconnecting", "light")
        # A restarted server still knows who was signed in, so nobody has to do anything.
        start_server()
        wait_for(t("sync.connected"), timeout=120)
        print("ok: connected again by itself after the server restarted")
        # One that forgot it, as after its data was lost, asks for the password again.
        stop_server()
        wait_for(t("sync.reconnecting"), timeout=60)
        start_server(forget_sign_ins=True)
        wait_for(t("sync.detail.signInExpired"), timeout=120)
        screen("home-sign-in-expired", "light")
        tap(t("sync.signInAgain"))
        wait_for(t("login.title"), timeout=40)
        sign_in(f"10.0.2.2:{self.port}", self.password, t("sync.start"), timeout=90)

    def a_sign_in_that_cannot_be_decrypted_can_be_repeated(self):
        """As after moving to a new phone, where the key of the old one is missing."""
        as_root()
        rewrite_saved("csrf_token", "keystore:v1:" + base64.b64encode(bytes(60)).decode())
        launch()
        wait_for(t("login.error.signInLost"), timeout=60)
        screen("login-sign-in-lost", "light")
        sign_in(f"10.0.2.2:{self.port}", self.password, t("sync.start"), timeout=90)

    def direct_mode(self):
        """The server only introduces the devices; the text goes from one to the other."""
        from peer import DirectPeer

        port = int(self.port) + 1
        if not find(read_nodes(), t("login.title")):
            self.sign_out()
        subprocess.run([SERVER, "start", "direct"], check=True)
        sign_in(f"10.0.2.2:{port}", self.password, t("sync.start"), timeout=90)
        computer = DirectPeer(f"http://localhost:{port}", "admin", self.password)
        computer.connect()
        try:
            tap(t("sync.start"))
            wait_for(t("sync.directPeers.one"), timeout=90)
            if not computer.linked(20):
                fail("The computer has no direct connection to the phone")
            screen("home-direct", "light")
            open_tab("history")
            computer.send("Thẳng từ máy tính")
            wait_for("Thẳng từ máy tính")
            copy_elsewhere("Straight from the phone")
            open_tab("home")
            tap(t("send.action"))
            wait_for(t("send.result.sent"))
            expect_peer(computer, "Straight from the phone", "direct mode")

            from utils.signed_in import SignedInClient
            account = SignedInClient(computer.config)
            for device in account.devices():
                if device["kind"] == "android" and device["connected"]:
                    account.sign_out(device["id"])
            started = time.time()
            while computer.linked(1):
                if time.time() - started > 40:
                    problem("A phone that was signed out keeps its direct connection")
                    break
                time.sleep(0.5)
            print(f"the phone left after {time.time() - started:.1f} s")
            wait_for(t("sync.detail.signInExpired"), timeout=60)
            screen("home-direct-signed-out", "light")
        finally:
            computer.disconnect()

    def an_older_server_cannot_pass_files_on(self):
        response = self.peer.session_get("/file-sharing")
        if response.ok and "json" in response.headers.get("content-type", ""):
            print("note: this server can do it")
            return
        open_tab("home")
        for _ in range(4):
            if find(read_nodes(), t("share.title")):
                problem("Sending files is offered although the server cannot do it")
                break
            scroll()
        reveal(t("send.hintTitle"))
        open_tab("settings")
        reveal(t("settings.sharingOldServer"))
        screen("settings-old-server", "light")

    def share_switched_off_is_explained(self):
        """As after a plain java -jar: the tab is there and says what to do."""
        open_tab("share")
        wait_for(t("shareOff.offTitle"), timeout=20)
        reveal(t("shareOff.offHome"))
        reveal(t("shareOff.offOther"))
        screen("share-off-vi-light", "light")
        dark(True)
        screen("share-off-vi-dark", "dark")
        dark(False)
        font_scale(1.3)  # Android opens the app anew for that, on its first tab.
        open_tab("share")
        reveal(t("shareOff.check"))
        screen("share-off-vi-large-text", "light")
        font_scale(1.0)
        open_tab("share")
        tap_node(reveal(t("shareOff.check")))
        wait_for(t("shareOff.offTitle"))
        open_tab("home")

    computer_name, downloads = "Máy tính thử", "/sdcard/Download/ClipCascade"

    def downloaded(self):
        return [line for line in shell("ls", "-a", self.downloads).splitlines() if line not in (".", "..")]

    def open_link(self, link):
        # As the browser does it: no app is named, so this also checks that
        # ClipCascade is the one that answers.
        started = shell("am", "start", "-W", "-a", "android.intent.action.VIEW", "-c", "android.intent.category.BROWSABLE", "-d", link)
        if "Error" in started:
            fail(f"No app opens the link: {started}")

    def a_code_from_the_computer_is_asked_about_first(self):
        """With a stand-in for the part of the server that newer versions have."""
        from link_computer import LinkComputer

        computer = self.link = LinkComputer(int(self.port) + 3, int(self.port), "admin", self.password)
        launch()
        if wait_for(t("login.title"), t("tab.settings")).text != t("login.title"):
            self.sign_out()  # because the step before did not get that far
        # The app is off the screen and its process is gone, as for most people.
        shell("am", "force-stop", APP)
        self.open_link(computer.new_code())
        wait_for(t("link.title"), timeout=60)
        for shown in (computer.address, t("link.warning")):
            if not find(read_nodes(), shown):
                problem(f"The question does not show: {shown}")
        screen("link-question-vi-light", "light")
        dark(True)
        screen("link-question-vi-dark", "dark")
        dark(False)
        # Turning the phone keeps the question, and it is still the only one.
        for turned in ("1", "0"):
            shell("settings", "put", "system", "accelerometer_rotation", "0")
            shell("settings", "put", "system", "user_rotation", turned)
            time.sleep(3)
            wait_for(t("link.title"))
        if computer.requests or computer.state != "waiting":
            problem(f"Something was sent before the person agreed: {computer.requests}")
        tap(t("common.cancel"))
        wait_for(t("login.title"))
        # Android's list of recent apps repeats how the app was opened.
        recents = shell("dumpsys", "activity", "recents")
        if computer.id in recents or "clipcascade://" in recents:
            problem("The code is still in the list of recent apps")

        def from_recents():
            shell("input", "keyevent", "187")
            time.sleep(3)
            screen("recents", layout=False)
            shell("input", "tap", "540", "1000")

        for again in (from_recents, launch, from_recents):
            shell("input", "keyevent", "3")
            time.sleep(2)
            shell("am", "kill", APP)  # the way Android does it when memory runs out
            again()
            wait_for(t("login.title"), timeout=60)
            time.sleep(2)
            if find(read_nodes(), t("link.title")):
                problem(f"The code came back: {again.__name__}")
        if computer.requests:
            problem(f"Something was sent after Cancel: {computer.requests}")

    def a_no_on_the_computer_is_explained(self):
        computer = self.link
        font_scale(1.3)
        self.open_link(computer.new_code())
        wait_for(t("link.title"), timeout=60)
        screen("link-question-vi-large-text", "light")
        tap_node(reveal(t("login.submit")))
        print("the phone calls itself", computer.wait_claimed())
        wait_for(computer.number)
        screen("link-number-vi-large-text", "light")
        computer.state = "gone"
        wait_for(t("link.error.refused"))
        font_scale(1.0)
        self.open_link(computer.new_code())
        wait_for(t("link.title"), timeout=60)
        time.sleep(1)
        tap(t("login.submit"))
        computer.wait_claimed()
        computer.state = "gone"
        wait_for(t("link.error.refused"))
        screen("link-refused-vi", "light")
        tap(t("common.close"))
        wait_for(t("login.title"))

    def the_scanner_asks_for_the_camera(self):
        launch()
        tap_node(reveal(t("scan.action")))
        wait_for(t("scan.why"))
        screen("scan-why-vi-light", "light")
        dark(True)
        screen("scan-why-vi-dark", "dark")
        dark(False)
        tap(t("common.cancel"))
        tap(t("scan.action"))
        tap(t("scan.continue"))
        answer_android("permission_deny_button")
        wait_for(t("link.scanRefused"))
        screen("scan-refused-vi", "light")
        tap(t("scan.askAgain"))
        answer_android("permission_deny(_and_dont_ask_again)?_button")
        wait_for(t("scan.blocked"))
        screen("scan-blocked-vi", "light")
        if camera_users():
            problem(f"A camera is open without a permission: {camera_users()}")
        tap(t("scan.settings"))
        wait_until(lambda nodes: nodes[0].package == "com.android.settings", "the settings of the app")
        # What the switch there does.
        shell("pm", "grant", APP, "android.permission.CAMERA")
        shell("input", "keyevent", "4")
        wait_for(t("scan.picture"))
        wait_camera(True, "after it was allowed in the settings")

    def the_camera_is_open_only_while_scanning(self):
        launch()
        shell("input", "keyevent", "4")  # Closes the scanner, if it is open.
        launch()
        wait_for(t("login.title"))
        # White above, black below.
        show_to_camera(png(400, 400, b"".join(b"\0" + (b"\xff" if y < 200 else b"\0") * 1200 for y in range(400))))
        tap_node(reveal(t("scan.action")))
        wait_for(t("scan.picture"))
        time.sleep(3)
        for shown in (t("link.scanText"), t("common.cancel")):
            if not find(read_nodes(), shown):
                problem(f"Not beside the picture: {shown}")
        print("a light:", bool(find(read_nodes(), t("scan.torchOn"))))
        screen("scan-vi-light")
        dark(True)
        screen("scan-vi-dark")
        dark(False)
        shell("settings", "put", "system", "accelerometer_rotation", "0")
        for turned in ("1", "3", "0"):
            shell("settings", "put", "system", "user_rotation", turned)
            time.sleep(4)
            wait_for(t("scan.picture"))
            wait_camera(True, f"with the phone turned ({turned})")
            screen(f"scan-vi-turned-{turned}")
            # Only the screen turns here, not the phone, so what is above for
            # the camera stays at the end where the phone has its top.
            bright, dim = {"0": ("above", "below"), "1": ("left", "right"), "3": ("right", "left")}[turned]
            seen = brightness_around_the_middle()
            print("the picture is bright", seen)
            if seen[bright] - seen[dim] < 60:
                problem(f"The picture is not upright with the phone turned ({turned}): {seen}, expected {bright} to be bright")
        shell("input", "keyevent", "3")
        wait_camera(False, "after leaving the app")
        launch()
        wait_for(t("scan.picture"))
        wait_camera(True, "after coming back")
        tap(t("common.cancel"))
        wait_for(t("login.title"))
        wait_camera(False, "after Cancel")
        tap(t("scan.action"))
        wait_camera(True, "on the second scan")
        shell("input", "keyevent", "4")
        wait_for(t("login.title"))
        wait_camera(False, "after Back")
        font_scale(1.3)
        tap_node(reveal(t("scan.action")))
        wait_for(t("scan.picture"))
        time.sleep(3)
        screen("scan-vi-large-text")
        font_scale(1.0)
        wait_camera(False, "after the size of the text has changed")

    def a_code_is_scanned(self):
        computer = self.link
        launch()
        wait_for(t("login.title"))
        show_to_camera(code_png("https://example.org/a-code-for-something-else"))
        tap_node(reveal(t("scan.action")))
        time.sleep(3)
        print_picture()
        wait_for(t("link.scanForeign"), timeout=60)
        if any("example.org" in node.text + node.label for node in read_nodes()):
            problem("The text of another code is on the screen")
        screen("scan-another-code-vi")
        wait_camera(True, "after another code")
        tap(t("common.cancel"))
        computer.new_code()
        show_to_camera(code_png(computer.code))
        tap(t("scan.action"))
        wait_for(t("link.title"), timeout=60)
        wait_camera(False, "after the code was found")
        if not find(read_nodes(), computer.address):
            problem("The question does not show the server of the code")
        screen("scan-found-vi", "light")
        if computer.requests:
            problem(f"Something was sent before the person agreed: {computer.requests}")
        log = check_log()
        if any(part in log for part in (computer.id, computer.secret, "example.org")):
            problem("The text of a code is in the log")
        time.sleep(1)
        tap(t("login.submit"))
        computer.wait_claimed()
        wait_for(computer.number)
        computer.state = "gone"
        wait_for(t("link.error.refused"))
        tap(t("common.close"))

    def the_phone_signs_in_with_a_code_and_syncs(self):
        computer = self.link
        self.open_link(computer.new_code())
        wait_for(t("link.title"), timeout=60)
        time.sleep(1)
        tap(t("login.submit"))
        computer.wait_claimed()
        wait_for(computer.number)
        for wanted in ("link.numberTitle", "link.numberText"):
            if not find(read_nodes(), t(wanted)):
                problem(f"Not beside the number: {t(wanted)}")
        screen("link-number-vi-light", "light")
        dark(True)
        screen("link-number-vi-dark", "dark")
        dark(False)
        self.peer.connect()
        self.peer.forget()
        computer.state = "approved"
        # The person has said yes on both devices, so nothing is left to press.
        wait_for(t("sync.connected"), timeout=60)
        screen("link-signed-in-vi", "light")
        if computer.state != "done":
            problem(f"The phone did not take the sign-in: {computer.state}")
        # What the computer sends opens only with the key from the code, and
        # the other way round.
        open_tab("history")
        self.peer.send("Đi cùng khóa của máy tính")
        wait_for("Đi cùng khóa của máy tính")
        copy_elsewhere("Back with the shared key")
        open_tab("home")
        tap(t("send.action"))
        wait_for(t("send.result.sent"))
        expect_peer(self.peer, "Back with the shared key", "with the key from the code")
        # Signed in now: another code changes nothing by itself.
        self.open_link(computer.new_code())
        wait_for(t("link.signedInTitle"))
        screen("link-already-signed-in-vi", "light")
        tap(t("link.keep"))
        wait_for(t("sync.connected"))
        if any("device-links" in request for request in computer.requests):
            problem(f"A signed-in phone used the code: {computer.requests}")
        for secret in (computer.id, computer.secret):
            if secret in check_log():
                lines = [line.replace(secret, "***") for line in check_log().splitlines() if secret in line]
                problem("The code is in the log: " + " / ".join(lines[:3]))
        self.sign_out()
        self.peer.disconnect()
        for found in computer.problems:
            problem(f"Signing in with a code: {found}")

    def a_code_of_the_real_computer_at_the_real_server(self):
        """No stand-in: the server's own part for codes, and the desktop app's code on the other side."""
        from real_link import RealLink

        computer = RealLink(f"http://localhost:{self.port}", "admin", self.password)
        try:
            self.open_link(computer.link())
            wait_for(t("link.title"), timeout=60)
            time.sleep(1)
            tap(t("login.submit"))
            waiting = computer.reach("claimed")
            print("the computer sees", waiting["name"], waiting["kind"])
            wait_for(waiting["number"])
            if not computer.service.approve(waiting["number"]):
                fail("The computer could not say yes")
            computer.reach("done")
            wait_for(t("sync.start"), t("sync.stop"), timeout=60)
            if find(read_nodes(), t("sync.start")):
                tap(t("sync.start"))
            wait_for(t("sync.connected"), timeout=60)
            computer.peer.connect()
            open_tab("history")
            computer.peer.send("Từ máy tính thật")
            wait_for("Từ máy tính thật")
            copy_elsewhere("Từ điện thoại vừa quét mã")
            open_tab("home")
            tap(t("send.action"))
            wait_for(t("send.result.sent"))
            expect_peer(computer.peer, "Từ điện thoại vừa quét mã", "after signing in with a code of the real server")
            computer.peer.disconnect()
        finally:
            computer.service.stop()
        self.sign_out()

    def files_arrive_straight_from_a_computer(self):
        """With a stand-in for the part of the server that newer versions have."""
        from file_peer import Computer

        port = int(self.port) + 2
        computer = self.computer = Computer(port, int(self.port), self.peer.shared_key())
        sign_in(f"10.0.2.2:{port}", self.password, t("sync.start"), timeout=90)
        tap(t("sync.start"))
        wait_for(t("sync.connected"), timeout=60)
        reveal(t("share.title"))
        screen("home-send-files", "light")
        # Two files have the same name, and the second time all are there already.
        for _ in range(2):
            result = computer.send([("ảnh chụp.png", gradient_png(320, 200)), ("ghi chú.txt", b"one"), ("ghi chú.txt", b"two")])
            if result != "saved":
                fail(f"The phone did not take the files: {result}")
        reveal(t("files.saved.other", count=3, folder=t("share.downloads")))
        screen("home-files-received", "light")
        self.expected = {"ảnh chụp.png", "ảnh chụp (1).png", "ghi chú.txt", "ghi chú (1).txt", "ghi chú (2).txt", "ghi chú (3).txt"}
        if set(self.downloaded()) != self.expected:
            problem(f"Wrong files in Downloads: {self.downloaded()}")
        elif [adb("exec-out", f"cat '{self.downloads}/ghi chú{ending}.txt'") for ending in ("", " (1)", " (2)", " (3)")] != [b"one", b"two"] * 2:
            problem("The saved files have the wrong content")
        if t("files.openFolder") not in shell("dumpsys", "notification", "--noredact"):
            problem("No notification leads to the folder")
        tap_node(reveal(t("share.openFolder")))
        wait_until(lambda nodes: not any(n.package == APP for n in nodes), "the folder in another app")
        screen("downloads-folder", layout=False)

    def send_to_the_computer(self, name, content):
        taken = []
        receiving = threading.Thread(target=lambda: taken.extend(self.computer.receive()), daemon=True)
        receiving.start()
        tap(t("share.sendTo", device=f"{self.computer_name} (Windows)"))
        wait_for(t("share.sent.one"))
        receiving.join(20)
        if taken != [(name, content)]:
            problem(f"The computer got something else: {taken}")

    def a_shared_file_goes_to_one_device(self):
        # The app may read what it has saved itself, so this needs no other app.
        rows = shell("content", "query", "--uri", "content://media/external/downloads", "--projection", "_id:_display_name")
        number = re.search(r"_id=(\d+), _display_name=ghi chú \(1\)\.txt", rows).group(1)
        shell("am", "start", "-n", f"{APP}/.MainActivity", "-a", "android.intent.action.SEND", "-t", "text/plain",
              "--eu", "android.intent.extra.STREAM", f"content://media/external/downloads/{number}")
        wait_for(t("share.chosen.one", size="1 KB"))
        screen("send-files-vi-light", "light")
        dark(True)
        screen("send-files-vi-dark", "dark")
        dark(False)
        self.send_to_the_computer("ghi chú (1).txt", b"two")

    def a_picked_file_goes_to_one_device(self):
        shell("am", "force-stop", "com.google.android.documentsui")
        open_tab("home")
        if not find(read_nodes(), t("share.pick")):
            tap_node(reveal(t("share.title")))
        tap(t("share.pick"))
        # Android's own file picker, with the newest files first.
        wait_until(lambda nodes: not any(n.package == APP for n in nodes), "the file picker")
        time.sleep(2)
        screen("file-picker", layout=False)
        # A tap that comes while the picker still sorts its list does nothing.
        for _ in range(3):
            finger_tap(reveal("ghi chú (3).txt"))
            time.sleep(3)
            if any(n.package == APP for n in read_nodes()):
                break
        wait_for(t("share.chosen.one", size="1 KB"))
        self.send_to_the_computer("ghi chú (3).txt", b"two")

    def a_transfer_through_the_server_can_be_cancelled(self):
        open_tab("home")
        ended = []
        film = os.urandom(1024 * 1024) * 60
        sending = threading.Thread(
            target=lambda: ended.append(self.computer.send([("phim.mp4", film)], relay=True, slow_after=9_000_000)), daemon=True)
        sending.start()
        cancel = f"{t('common.cancel')}: {t('share.titleFrom', device=self.computer_name)}"
        # Nobody should have to scroll to cancel, on either screen.
        wait_for(t("share.viaServer"))
        if not in_view(cancel):
            problem("The home screen does not show the cancel button")
        screen("receiving-vi-light", "light")
        tap_node(reveal(t("share.title")))
        wait_for(t("share.filesTitle"))
        if not in_view(cancel):
            problem("The screen for sending files does not show the cancel button")
        screen("send-files-receiving-vi-light", "light")
        tap(t("common.back"))
        font_scale(1.3)
        reveal(t("share.viaServer"))
        screen("receiving-vi-large-text", "light")
        tap_node(reveal(cancel))
        wait_for(t("share.end.cancelled"))
        font_scale(1.0)
        sending.join(20)
        if ended != ["user"] or set(self.downloaded()) != self.expected:
            problem(f"After cancelling: the computer heard {ended}, in Downloads are {self.downloaded()}")

    def name_and_switch_for_files_then_sign_out(self):
        open_tab("settings")
        enter(t("settings.deviceName"), "Lan phone")
        hide_keyboard()
        tap_node(reveal(t("settings.receiveFiles")))
        screen("settings-files", "light")
        end = time.time() + 20
        while self.computer.phone_name != "Lan phone" and time.time() < end:
            time.sleep(0.5)
        if self.computer.phone_name != "Lan phone":
            problem(f"Other devices still see the phone as {self.computer.phone_name}")
        if (result := self.computer.send([("a.txt", b"a")])) != "off":
            problem(f"Receiving is switched off, but the phone answered {result}")
        self.sign_out()
        if self.computer.phone:
            problem("Signing out did not end the connection for files properly")

    def files_with_the_real_server_and_the_real_computer(self):
        """No stand-in: the server's own part for files, and the desktop app's code on the other side."""
        from real_computer import RealComputer

        sign_in(f"10.0.2.2:{self.port}", self.password, t("sync.start"), timeout=90)
        tap(t("sync.start"))
        wait_for(t("sync.connected"), timeout=60)
        computer = RealComputer(f"http://localhost:{self.port}", "admin", self.password, "Máy tính thật", ADB)
        try:
            phone = computer.phone()
            print("the computer sees", phone)
            count = self.peer.session_get("/connected-devices").json()["count"]
            if count != 1:
                problem(f"The web page shows {count} devices, but only the phone is connected")
            if computer.send("thử.txt", b"x")["reason"] == "declined_off":  # The step before switched it off.
                open_tab("settings")
                tap_node(reveal(t("settings.receiveFiles")))
                time.sleep(2)
                hide_keyboard()
            for way, size in (("tcp", 20_000_000), ("relay", 5_000_000)):
                computer.direct = way == "tcp"
                self.one_file_each_way(computer, way, f"Phim thật {way}.bin", os.urandom(size))
        finally:
            computer.stop()

    def one_file_each_way(self, computer, way, name, content):
        expected = hashlib.sha256(content).hexdigest()
        started = time.time()
        there = computer.send(name, content)
        print(f"to the phone, {way}: {len(content)} bytes, {there['reason']} by {there['way']} after {time.time() - started:.1f} s")
        if (there["reason"], there["way"]) != ("done", way):
            fail(f"To the phone, {way}: {there}")
        path = f"{self.downloads}/{name}"
        if (found := shell("sha256sum", path).split()[:1]) != [expected]:
            fail(f"The phone saved something else: {found}")
        # And the very same file back.
        rows = shell("content", "query", "--uri", "content://media/external/downloads", "--projection", "_id:_display_name")
        number = re.search(rf"_id=(\d+), _display_name={re.escape(name)}", rows).group(1)
        before = computer.known()
        shell("am", "start", "-n", f"{APP}/.MainActivity", "-a", "android.intent.action.SEND", "-t", "application/octet-stream",
              "--eu", "android.intent.extra.STREAM", f"content://media/external/downloads/{number}")
        tap(t("share.sendTo", device=f"{computer.name} (Linux)"))
        started = time.time()
        back = computer.ended("receive", before)
        print(f"from the phone, {way}: {back['reason']} by {back['way']} after {time.time() - started:.1f} s")
        if (back["reason"], back["way"]) != ("done", way):
            fail(f"From the phone, {way}: {back}")
        if computer.digest(name) != expected:
            fail("The computer saved something else")
        wait_for(t("share.sent.one"))
        screen(f"sent-to-the-real-computer-{way}", "light")

    def signed_out_on_another_device(self):
        """At the real server: while the phone syncs and takes a file. Then the phone signs the computer out."""
        from link.client import LinkError
        from real_computer import RealComputer
        from utils.signed_in import SignedInClient

        computer = RealComputer(f"http://localhost:{self.port}", "admin", self.password, "Máy tính thật", ADB)
        account = SignedInClient(computer.config)

        def sign_the_phone_out():
            phones = [device for device in account.devices() if device["kind"] == "android" and device["connected"]]
            if len(phones) != 1 or not phones[0]["name"]:
                fail(f"The computer sees {phones}")
            account.sign_out(phones[0]["id"])

        def open_the_list():
            open_tab("settings")
            tap_node(reveal(t("devices.open")))
            wait_for(computer.name)

        try:
            computer.phone()
            open_the_list()
            wait_for(t("devices.this"))
            screen("devices-vi-light", "light")
            print_screen()
            dark(True)
            screen("devices-vi-dark", "dark")
            dark(False)
            shell("input", "keyevent", "4")
            wait_for(t("settings.title"))

            computer.direct, computer.slow_after = True, 9_000_000
            sending = self.in_background(lambda: computer.send("dở dang.bin", os.urandom(60_000_000)))
            open_tab("home")
            tap_node(find_tab("home"))  # Away from the screen for sending, which an earlier step left open.
            wait_for(f"{t('common.cancel')}: {t('share.titleFrom', device=computer.name)}")
            time.sleep(2)
            started = time.time()
            sign_the_phone_out()
            ended = sending.join(30)
            print(f"the computer after {time.time() - started:.1f} s:", ended)
            if not isinstance(ended, dict) or (ended["reason"], ended["way"]) != ("signed_out_there", "tcp"):
                problem("The computer went on sending to a phone that is signed out")
            wait_for(t("share.end.signedOut"), timeout=15)
            wait_for(t("sync.detail.signInExpired"), timeout=60)
            if not find(read_nodes(), t("sync.signedOut")) or find(read_nodes(), t("sync.reconnectingText")):
                problem("The phone still talks about its connection")
            print(f"the phone says so after {time.time() - started:.1f} s")
            screen("home-signed-out", "light")
            print_screen()
            if "dở dang" in shell("ls", self.downloads):
                problem("Half a file stayed in Downloads")
            open_tab("history")
            wait_for("Từ máy tính thật")  # From an earlier step.
            open_tab("home")
            tap(t("sync.signInAgain"))
            wait_for(t("login.title"), timeout=40)
            sign_in(f"10.0.2.2:{self.port}", self.password, t("sync.start"), timeout=90)

            # The same while the app is closed: it says so when it is opened, and does not come back by itself.
            shell("am", "force-stop", APP)
            for device in account.devices():
                if device["kind"] == "android":
                    account.sign_out(device["id"])
            launch()
            wait_for(t("login.error.signedOut"), timeout=60)
            screen("login-signed-out", "light")
            sign_in(f"10.0.2.2:{self.port}", self.password, t("sync.start"), timeout=90)

            open_the_list()
            tap_node(reveal(t("devices.signOutNamed", name=computer.name)))
            wait_for(t("devices.ask", name=computer.name))
            screen("devices-question-vi", layout=False)
            tap_dialog(t("devices.signOut"))
            wait_for(t("devices.done", name=computer.name))
            screen("devices-done-vi", "light")
            print_screen()
            # The one of an earlier step has the same name, but is not connected.
            if find(read_nodes(), f"{t('devices.kind.linux')} · {t('devices.connected')}"):
                problem("The computer is still in the list")
            try:
                problem(f"The computer still sees {account.devices()}")
            except LinkError as error:
                if error.reason != "sign_in":
                    problem(f"The computer thinks that it is about {error.reason}")
            shell("input", "keyevent", "4")
            wait_for(t("settings.title"))
        finally:
            computer.stop()

    # What goes on after a break, and folders. The computer on the other side is file_peer.py.

    def sync_with_the_computer(self):
        from file_peer import Computer

        if SDK < 29:  # The app would ask for it now, and only once.
            self.may_save()
        port = int(self.port) + 2
        self.computer = Computer(port, int(self.port), self.peer.shared_key())
        try:
            sign_in(f"10.0.2.2:{port}", self.password, t("sync.start"), timeout=90, with_button=True)
        except StepFailed:
            if not find(read_nodes(), t("login.error.credentials")):
                raise
            # A letter of the password got lost between the tools and an old emulator. Only its length can be seen.
            print("note: typing the password again")
            sign_in(f"10.0.2.2:{port}", self.password, t("sync.start"), timeout=90)
        tap(t("sync.start"))
        asked = wait_for("Allow", t("sync.connected"), timeout=40)
        if asked.text == "Allow":
            tap_node(asked)
        wait_for(t("sync.connected"), timeout=60)
        self.film = os.urandom(1024 * 1024) * 40
        end = time.time() + 60
        while not self.computer.phone_id and time.time() < end:
            time.sleep(0.5)
        if self.computer.phone_features != "resume folders pins held":
            problem(f"The phone says that it can do: {self.computer.phone_features}")

    def in_background(self, action):
        """Runs beside the walk. join() on the result gives what it answered."""
        class Work(threading.Thread):
            result = None

            def run(work):
                try:
                    work.result = action()
                except Exception as error:
                    work.result = error

            def join(work, timeout=None):
                super().join(timeout)
                return "still running" if work.is_alive() else work.result

        work = Work(daemon=True)
        work.start()
        return work

    def files_go_on(self, work, name=None, seconds=120):
        """Until the transfer is over. Says how it went on."""
        started = time.time() - 30
        result = work.join(seconds)
        print("over:", result if isinstance(result, (str, Exception)) else f"{len(result)} files, {sum(len(data) for _, data in result)} bytes")
        for line in self.computer.log:
            print("  ", line)
        since = shell("date", "+%m-%d %H:%M:%S.000", "-d", f"@{int(started)}").strip()
        for line in adb("logcat", "-d", "-s", "FileSharing", "-T", since).decode(errors="replace").splitlines()[1:]:
            print("   phone:", line[6:])
        if not any("broken" in line for line in self.computer.log):
            problem("Nothing broke, so nothing was tested")
        if len(set(self.computer.sessions)) != len(self.computer.sessions):
            problem("A session was used twice")
        if name and self.digest(name) != hashlib.sha256(self.film).hexdigest():
            problem(f"{name} is not what was sent")
        return result

    def is_film(self, result):
        """Before Android 10 the address this walk shares a file by says nothing about its name."""
        return isinstance(result, list) and [data for _, data in result] == [self.film] and (SDK < 29 or result[0][0] == "phim về.bin")

    def digest(self, name):
        return (shell("sha256sum", f"{self.downloads}/{name}", timeout=120).split() or [None])[0]

    def notification(self):
        return shell("dumpsys", "notification", "--noredact")

    def waits_for_the_network(self, name):
        """The words on both screens and in the notification, and the way out."""
        words = t("share.phase.paused")
        wait_for(words, timeout=30)
        if not in_view(words) or not in_view(self.cancel_button):
            problem("The card of the transfer is not at the top of the home screen")
        screen(name, "light")
        if words not in self.notification():
            problem("The notification does not say that it waits")
        if "ForegroundService" not in services():
            problem("Nothing keeps the app running while it waits")

    def a_large_file_arrives_although_the_network_goes(self):
        open_tab("home")
        self.cancel_button = f"{t('common.cancel')}: {t('share.titleFrom', device=self.computer_name)}"
        sending = self.in_background(lambda: self.computer.send([("phim về.bin", self.film)], slow_after=9_000_000))
        wait_for(self.cancel_button)
        time.sleep(2)
        airplane_mode(True)
        started = time.time()
        self.waits_for_the_network("waiting-to-receive-vi-light")
        print(f"noticed after {time.time() - started:.1f} s, with reading the screen")
        tap_node(reveal(t("share.title")))
        wait_for(t("share.filesTitle"))
        if not in_view(t("share.phase.paused")):
            problem("The screen for sending does not show at the top that it waits")
        screen("send-files-waiting-vi-light", "light")
        tap(t("common.back"))
        self.computer.hurry.set()
        airplane_mode(False)
        started = time.time()
        if self.files_go_on(sending, "phim về.bin") != "saved":
            problem("The file did not arrive")
        print(f"SPEED over {time.time() - started:.1f} s after the network came back")
        open_tab("home")
        reveal(t("files.saved.one", folder=t("share.downloads")))

    def share_saved(self, name, computer=computer_name, kind="Windows"):
        """As if it was picked in another app."""
        self.open_saved(name)
        tap(t("share.sendTo", device=f"{computer} ({kind})"))

    def open_saved(self, name):
        rows = shell("content", "query", "--uri", "content://media/external/downloads", "--projection", "_id:_display_name")
        found = re.search(rf"_id=(\d+), _display_name={re.escape(name)}", rows)
        address = f"content://media/external/downloads/{found.group(1)}" if found else self.media_address(name)
        shell("am", "start", "-n", f"{APP}/.MainActivity", "-a", "android.intent.action.SEND", "-t", "application/octet-stream",
              "--eu", "android.intent.extra.STREAM", address)

    def media_address(self, name):
        """Before Android 10 there is no table of downloads."""
        rows = shell("content", "query", "--uri", "content://media/external/file", "--projection", "_id:_data")
        return "content://media/external/file/" + re.search(rf"_id=(\d+), _data=\S*/ClipCascade/{re.escape(name)}", rows).group(1)

    def a_large_file_is_sent_although_the_network_goes(self):
        receiving = self.in_background(lambda: self.computer.receive(slow_after=9_000_000))
        self.share_saved("phim về.bin")
        self.cancel_button = f"{t('common.cancel')}: {t('share.titleTo', device=self.computer_name)}"
        wait_for(self.cancel_button)
        time.sleep(2)
        airplane_mode(True)
        wait_for(t("share.phase.paused"), timeout=30)
        screen("waiting-to-send-vi-light", "light")
        if t("share.phase.paused") not in self.notification():
            problem("The notification does not say that sending waits")
        self.computer.hurry.set()
        airplane_mode(False)
        if not self.is_film(self.files_go_on(receiving)):
            problem("The computer did not get the file")
        reveal(t("share.sent.one"))

    def from_wifi_to_mobile_data_in_the_background(self):
        """The person has put the phone away: its screen is off and Android saves power."""
        open_tab("home")
        for direction in ("in", "out"):
            if direction == "in":
                work = self.in_background(lambda: self.computer.send([("phim trong túi.bin", self.film)], pace=0.05))
            else:
                work = self.in_background(lambda: self.computer.receive(pace=0.05))
                self.share_saved("phim về.bin")
            time.sleep(4)
            shell("input", "keyevent", "223")
            shell("cmd", "deviceidle", "force-idle")
            print("power:", shell("cmd", "deviceidle", "get", "deep").strip(), shell("cmd", "deviceidle", "get", "light").strip())
            shell("svc", "wifi", "disable")
            time.sleep(3)
            print(*re.findall(r"Active default network: .*", shell("dumpsys", "connectivity")))
            result = self.files_go_on(work, "phim trong túi.bin" if direction == "in" else None)
            if not (result == "saved" if direction == "in" else self.is_film(result)):
                problem(f"With the screen off and another network it did not go on ({direction})")
            shell("cmd", "deviceidle", "unforce")
            shell("svc", "wifi", "enable")
            shell("input", "keyevent", "224")
            shell("wm", "dismiss-keyguard")
            time.sleep(8)
            launch()

    def a_break_on_the_way_through_the_server(self):
        open_tab("home")
        self.cancel_button = f"{t('common.cancel')}: {t('share.titleFrom', device=self.computer_name)}"
        sending = self.in_background(lambda: self.computer.send([("phim qua máy chủ.bin", self.film)], relay=True, slow_after=9_000_000))
        wait_for(self.cancel_button)
        time.sleep(2)
        airplane_mode(True)
        time.sleep(12)
        self.computer.hurry.set()
        airplane_mode(False)
        if self.files_go_on(sending, "phim qua máy chủ.bin") != "saved":
            problem("The file did not arrive through the server")

    def cancelled_while_it_waits(self):
        open_tab("home")
        before = set(self.all_downloads())
        sending = self.in_background(lambda: self.computer.send([("bỏ.bin", self.film)], slow_after=9_000_000))
        wait_for(self.cancel_button)
        time.sleep(2)
        airplane_mode(True)
        wait_for(t("share.phase.paused"), timeout=30)
        tap(self.cancel_button)
        wait_for(t("share.end.cancelled"))
        time.sleep(1)
        if set(self.all_downloads()) != before:
            problem(f"Something stayed: {set(self.all_downloads()) - before}")
        airplane_mode(False)
        if (said := sending.join(90)) != "user":
            problem(f"The computer was not told that the person cancelled: {said}")

    def in_folder(self, folder):
        found = shell("find", f"{self.downloads}/{folder}", "-type", "f", timeout=120).splitlines()
        return {line.removeprefix(f"{self.downloads}/") for line in found}

    def a_folder_arrives_from_the_computer(self):
        open_tab("home")
        nfd = unicodedata.normalize("NFD", "Đường Nguyễn Huệ")
        files = [("Ảnh Đà Lạt/trống.txt", b""), ("Ảnh Đà Lạt/" + "/".join(["sâu"] * 12) + "/đáy.txt", b"deep"),
                 (f"Ảnh Đà Lạt/{unicodedata.normalize('NFC', nfd)}.png", gradient_png(64, 48))]
        files += [(f"Ảnh Đà Lạt/Ngày {number // 100 + 1}/ảnh {number}.txt", b"%d " % number * (number % 700)) for number in range(1000)]
        started = time.time()
        if (result := self.computer.send(files, folder="Ảnh Đà Lạt")) != "saved":
            fail(f"The phone did not take the folder: {result}")
        seconds = time.time() - started
        print(f"SPEED {len(files)} small files to the phone: {seconds:.1f} s, {seconds / len(files) * 1000:.0f} ms each", flush=True)
        if seconds > 60:
            problem(f"A folder with {len(files)} small files took {seconds:.0f} s")
        reveal(t("files.saved.other", count=len(files), folder=f"{t('share.downloads')}/Ảnh Đà Lạt"))
        screen("folder-received-vi", "light")
        if (there := self.in_folder("Ảnh Đà Lạt")) != {name for name, _ in files}:
            problem(f"Not the same files: {len(there)}, for example {list(there ^ {name for name, _ in files})[:5]}")
        for name, data in files[:4] + files[-2:]:
            if adb("exec-out", f"cat '{self.downloads}/{name}'") != data:
                problem(f"{name} is not what was sent")
        tap_node(reveal(t("share.openFolder")))
        wait_until(lambda nodes: not any(n.package == APP for n in nodes), "the folder in another app")
        time.sleep(3)
        nodes = screen("folder-opened", layout=False)
        # The Files app of Android 9 can only show the downloads.
        if SDK >= 29 and not any("Ngày 1" in (n.text, n.label) for n in nodes):
            problem("Another place than the folder opened")
        self.folder_files = files
        launch()
        # The same again goes beside it, also after a break in the middle.
        sending = self.in_background(lambda: self.computer.send(files, folder="Ảnh Đà Lạt", pace=0.02))
        time.sleep(6)
        airplane_mode(True)
        time.sleep(5)
        airplane_mode(False)
        if self.files_go_on(sending) != "saved":
            problem("The folder did not arrive after a break")
        if self.in_folder("Ảnh Đà Lạt (1)") != {name.replace("Ảnh Đà Lạt/", "Ảnh Đà Lạt (1)/") for name, _ in files}:
            problem("The second folder is not the same")

    def pick_the_folder(self, *path):
        open_tab("home")
        if not find(read_nodes(), t("share.pickFolder")):
            tap_node(reveal(t("share.title")))
        self.use_the_picker(t("share.pickFolder"), *path)

    def use_the_picker(self, button, *path):
        """Android's own picker for folders. On a slow emulator its list sometimes never gets ready."""
        for attempt in (1, 2, 3):
            try:
                self.pick_in_the_picker(button, path)
                return
            except (StepFailed, RuntimeError) as error:
                if attempt == 3:
                    raise
                print(f"note: the picker is closed and opened again: {error}")
                shell("am", "force-stop", self.picker)
                time.sleep(2)
                launch()

    def pick_in_the_picker(self, button, path):
        shell("pm", "clear", self.picker)  # Without its memory it opens at the same place each time.
        tap_node(reveal(button))
        wait_until(lambda nodes: not any(n.package == APP for n in nodes), "the folder picker")
        time.sleep(3)
        nodes = screen("folder-picker", layout=False)
        shown = next((name for name in path if find(nodes, name)), None)
        if not shown:
            if SDK < 29:  # Hides the storage of the phone behind its menu.
                tap(self.words["more"])
                time.sleep(1)
                nodes = screen("folder-picker-menu", layout=False)
                show = next((n for n in nodes if "bộ nhớ" in n.text.lower() or "storage" in n.text.lower()), None)
                if show:
                    tap_node(show)
                else:
                    shell("input", "keyevent", "4")
                time.sleep(1)
            # The storage of the phone, or on older versions the downloads, are in the drawer.
            opener = next((n for n in nodes if n.kind == "ImageButton" and n.center[0] < 200 and n.center[1] < 400), None)
            tap_node(opener) if opener else tap(self.words["roots"])
            time.sleep(2)
            nodes = screen("folder-picker-drawer", layout=False)
            places = [shell("getprop", "ro.product.model").strip(), "Downloads", "Tệp đã tải xuống", "Nội dung tải xuống"]
            root = next((n for place in places for n in nodes if n.id == "title" and n.text.startswith(place)), None)
            finger_tap(root or fail("No place in the picker leads to the folder"))
            time.sleep(2)
            nodes = read_nodes()
            shown = next((name for name in path if find(nodes, name)), None) or fail("The folder is not in the picker")
        for name in path[path.index(shown):]:
            finger_tap(reveal(name))
            time.sleep(2)
        screen("folder-picker-inside", layout=False)
        button = next((n for n in read_nodes() if n.id in ("button1", "action_menu_select")), None)
        finger_tap(button or fail("Nothing to use this folder with"))
        time.sleep(2)
        if (allow := next((n for n in read_nodes() if n.id == "button1" and n.package != APP), None)):
            finger_tap(allow)
        time.sleep(1)

    # In the picker of Android 9, which speaks the language of the phone.
    words = {"more": "Tùy chọn khác", "roots": "Hiển thị gốc"}
    picker_works = True

    def picks_or_skips(self, pick, *args):
        """The picker of the Android 9 emulator may not lead anywhere. Then this is said, not hidden."""
        try:
            if self.picker_works:
                pick(*args)
                return True
        except (StepFailed, RuntimeError):
            if SDK >= 29:
                raise
            self.picker_works = False
            shell("am", "force-stop", self.picker)
            shell("input", "keyevent", "3")
        print("NOT TESTED on this Android version: what comes after picking a folder")
        return False

    @property
    def picker(self):
        return next(name for name in ("com.google.android.documentsui", "com.android.documentsui")
                    if f"package:{name}\n" in shell("pm", "list", "packages", name) + "\n")

    def a_crash_in_the_middle_of_a_folder_leaves_nothing_half_done(self):
        open_tab("home")
        files = [("Hỏng/xong.txt", b"done"), ("Hỏng/dở.bin", self.film)]
        sending = self.in_background(lambda: self.computer.send(files, folder="Hỏng", slow_after=9_000_000))
        end = time.time() + 40
        while "Hỏng/xong.txt" not in self.in_folder("Hỏng") and time.time() < end:
            time.sleep(1)
        time.sleep(3)
        as_root()
        print("while it arrives:", self.hidden_too("Hỏng"))
        shell("kill", "-9", shell("pidof", APP).strip())
        time.sleep(3)
        launch()
        node = wait_for(t("sync.start"), t("sync.connected"), timeout=60)
        if node.text == t("sync.start"):
            tap_node(node)
            wait_for(t("sync.connected"), timeout=60)
        self.computer.hurry.set()
        # The app has forgotten the transfer, and says so.
        if (said := sending.join(90)) != "error":
            problem(f"After the crash the computer heard: {said}")
        time.sleep(3)
        if (left := self.hidden_too("Hỏng")) != {"Hỏng/xong.txt"}:
            problem(f"After a crash there is: {left}")

    def hidden_too(self, folder):
        """With what Android and the app hide because it is not finished."""
        return self.in_folder(folder) | {line for line in self.all_downloads() if ".part" in line or "pending" in line}

    def the_folder_goes_back_to_the_computer(self):
        if not self.picks_or_skips(self.pick_the_folder, "Download", "ClipCascade", "Ảnh Đà Lạt"):
            return
        started = time.time()
        size = sum(len(data) for _, data in self.folder_files)
        wait_until(lambda nodes: any(f"{len(self.folder_files)} tệp" in n.text for n in nodes), "the number of files", 60)
        print(f"SPEED {len(self.folder_files)} files counted within {time.time() - started:.1f} s, with reading the screen")
        screen("send-folder-vi-light", "light")
        if SDK >= 30:
            dark(True)
            screen("send-folder-vi-dark", "dark")
            dark(False)
        # An older app on the other side, then an older server.
        self.computer.features = ""
        self.computer.announce()
        reveal(t("share.folderNeedsDevice", device=self.computer_name))
        screen("send-folder-old-device", "light")
        self.computer.passes_words = False
        self.computer.announce()
        reveal(t("share.folderNeedsServer"))
        screen("send-folder-old-server", "light")
        self.computer.features, self.computer.passes_words = "resume folders", True
        self.computer.announce()
        receiving = self.in_background(self.computer.receive)
        time.sleep(1)
        tap_node(reveal(t("share.sendTo", device=f"{self.computer_name} (Windows)")))
        started = time.time()
        result = receiving.join(120)
        seconds = time.time() - started
        print(f"SPEED {len(self.folder_files)} small files from the phone: {seconds:.1f} s, {size} bytes")
        if isinstance(result, (str, Exception)) or dict(result) != dict(self.folder_files):
            problem(f"The computer got another folder: {result if isinstance(result, (str, Exception)) else len(result)}")
        if self.computer.offered.get("list", {}).get("name") != "Ảnh Đà Lạt":
            problem(f"The folder was offered as {self.computer.offered}")
        reveal(t("share.sent.other", count=len(self.folder_files)))
        screen("folder-sent-vi", "light")
        # And with a break in the middle of it.
        self.pick_the_folder("Download", "ClipCascade", "Ảnh Đà Lạt")
        wait_until(lambda nodes: any(f"{len(self.folder_files)} tệp" in n.text for n in nodes), "the number of files", 60)
        receiving = self.in_background(lambda: self.computer.receive(pace=0.03))
        time.sleep(1)
        tap_node(reveal(t("share.sendTo", device=f"{self.computer_name} (Windows)")))
        time.sleep(3)  # After five seconds a quick runner has sent them all already.
        airplane_mode(True)
        time.sleep(5)
        airplane_mode(False)
        result = self.files_go_on(receiving)
        if isinstance(result, (str, Exception)) or dict(result) != dict(self.folder_files):
            problem("After a break the computer got another folder")

    def a_folder_goes_into_the_chosen_place(self):
        """A folder the person has chosen for received files, which only Android's file provider can write to."""
        shell("mkdir", "-p", "/sdcard/Download/Nhận về")
        open_tab("settings")
        if not self.picks_or_skips(self.use_the_picker, t("settings.folderChoose"), "Download", "Nhận về"):
            return
        time.sleep(2)
        screen("settings-chosen-folder")
        files = self.folder_files[:3] + self.folder_files[3:203] + [("bên cạnh.txt", b"beside")]
        for again in ("", " (1)"):
            started = time.time()
            if (result := self.computer.send(files, folder="Ảnh Đà Lạt")) != "saved":
                fail(f"The phone did not take the folder: {result}")
            seconds = time.time() - started
            print(f"SPEED {len(files)} small files into a chosen folder: {seconds:.1f} s, {seconds / len(files) * 1000:.0f} ms each")
            there = {line.removeprefix("/sdcard/Download/Nhận về/") for line in shell("find", "/sdcard/Download/Nhận về", "-type", "f").splitlines()}
            wanted = {name.replace("Ảnh Đà Lạt/", f"Ảnh Đà Lạt{again}/").replace("cạnh", f"cạnh{again}") for name, _ in files}
            if not wanted <= there or any(".part" in name for name in there):
                problem(f"Not in the chosen folder: {list(wanted - there)[:5]}, too much: {[name for name in there if '.part' in name][:5]}")
        # Android 10 may name a folder in the list of downloads by a number only.
        places = [f"{t('settings.folderInternal')}/Download/Nhận về", t("settings.folderChosen")]
        open_tab("home")
        wait_for(*(t("files.saved.other", count=len(files), folder=place) for place in places))
        screen("folder-in-chosen-place", "light")

    def names_that_mean_something_to_a_computer(self):
        """Hidden files, and names that some systems take for the same."""
        files = [(".dự án/.gitignore", b"1"), (".dự án/.git/config", b"2"), (".dự án/Straße.txt", b"3"), (".dự án/Strasse.txt", b"4"), (".dự án/.nomedia", b""),
                 (".dự án/ảnh.png", gradient_png(64, 48)), (".dự án/..hai chấm.txt", b"5"), (".dự án/src/.env.local", b"6"), (".dự án/không đuôi", b"7")]
        # From Android 10 on nothing hidden can be saved. Android itself puts "_" before it.
        hidden = "_" if SDK >= 29 else ""
        for again in ("", " (1)"):
            if (result := self.computer.send(files, folder=".dự án")) != "saved":
                fail(f"The phone did not take the folder: {result}")
            top = f"{hidden}.dự án{again}"
            wanted = {re.sub(r"(^|/)(?=\.)", rf"\1{hidden}", name).replace(f"{hidden}.dự án", top): data for name, data in files}
            there = {name: adb("exec-out", f"cat '{self.downloads}/{name}'") for name in self.in_folder(top)}
            # To the storage of newer phones these two are the same name. Then one of them has a number.
            same = [{name: data for name, data in found.items() if "/Stra" in name} for found in (wanted, there)]
            print("two names that are nearly the same:", same[1])
            if sorted(same[0].values()) != sorted(same[1].values()):
                problem(f"One of two files with nearly the same name is lost: {same[1]}")
            if wanted.keys() - same[0].keys() != there.keys() - same[1].keys():
                problem(f"Other names on the phone: {sorted(wanted.keys() ^ there.keys())}")
            if any(there.get(name, data) != data for name, data in wanted.items() if name not in same[0]):
                problem("A file is not what was sent")
        reveal(t("files.saved.other", count=len(files), folder=f"{t('share.downloads')}/{hidden}.dự án (1)"))

    # The app and the desktop app's own code, over the real server. Breaks and folders once more, without any stand-in.

    def the_real_computer_is_there(self):
        from real_computer import RealComputer

        sign_in(f"10.0.2.2:{self.port}", self.password, t("sync.start"), timeout=90, with_button=True)
        tap(t("sync.start"))
        asked = wait_for("Allow", t("sync.connected"), timeout=40)
        if asked.text == "Allow":
            tap_node(asked)
        wait_for(t("sync.connected"), timeout=60)
        self.real = RealComputer(f"http://localhost:{self.port}", "admin", self.password, "Máy tính thật", ADB, pins=True)
        found = self.real.phone()
        print("the computer sees", found)
        if set(found["features"]) != {"resume", "folders", "pins", "held"}:
            problem(f"The phone says that it can do: {found['features']}")
        self.film = os.urandom(1024 * 1024) * 24

    def pin_button(self, beside, label):
        """The one in the row of this text."""
        for again in (True, False):
            row = wait_for(beside)
            button = min((n for n in read_nodes() if n.label == t(label)), key=lambda n: abs(n.center[1] - row.center[1]))
            if again and is_covered(button):
                scroll()  # A row at the end of the screen lies behind the tabs.
            else:
                return button

    def pinned_items_are_the_same_on_both(self):
        """The whole app here, the desktop app's own code there, the real server in between (docs/v1/PINS.md)."""
        def there(condition, what, seconds=30):
            end = time.time() + seconds
            while not condition():
                if time.time() > end:
                    fail(f"Not on the computer after {seconds} s: {what}, but {self.real.pinned()}")
                time.sleep(0.2)

        long = "Mục dài đầu tiên " + "nội dung cần giữ lại " * 20_000
        self.real.pin("Ghim trên máy tính")
        self.real.pin(gradient_png(1200, 900))
        self.real.pin(long)
        open_tab("history")
        wait_for("Ghim trên máy tính", timeout=40)
        wait_for(t("history.imageSize", width=1200, height=900), timeout=40)
        wait_until(lambda nodes: any(n.text.startswith("Mục dài đầu tiên") for n in nodes), "the long text", 60)
        nodes = screen("pins-from-the-computer", "light")
        if sum(n.label == t("history.unpin") for n in nodes) != 3:
            problem("Not everything from the computer is pinned")
        print_screen()
        if clipboard() == "Ghim trên máy tính":
            problem("A pinned item went to the clipboard")
        launch()  # The clipboard is read by another app.
        open_tab("history")

        # Unpinned here, it is unpinned there; what is deleted there is only unpinned here.
        tap_node(self.pin_button("Ghim trên máy tính", "history.unpin"))
        there(lambda: "Ghim trên máy tính" not in self.real.pinned(), "the unpin")
        store = self.real.history.store()
        picture = next(item for item in store.list() if item["kind"] == "image")
        self.real.history.delete(picture["id"])
        wait_until(lambda nodes: sum(n.label == t("history.unpin") for n in nodes) == 1, "the picture to be unpinned")
        wait_for(t("history.imageSize", width=1200, height=900))

        # Without a network both go on by themselves, and meet again afterwards.
        airplane_mode(True)
        tap_node(self.pin_button("Ghim trên máy tính", "history.pin"))
        self.real.pin("Ghim lúc mất mạng")
        time.sleep(3)
        airplane_mode(False)
        there(lambda: "Ghim trên máy tính" in self.real.pinned(), "the pin from the time without a network", 120)
        wait_for("Ghim lúc mất mạng", timeout=60)

        # Switched off: nothing comes. On again: everything.
        def switch():
            open_tab("settings")
            tap_node(reveal(t("settings.syncPins")))
            time.sleep(1)
        switch()
        screen("settings-pins", "light")
        self.real.pin("Ghim lúc đang tắt")
        time.sleep(3)
        open_tab("history")
        if find(read_nodes(), "Ghim lúc đang tắt"):
            problem("A pinned item came although that is switched off")
        switch()
        open_tab("history")
        wait_for("Ghim lúc đang tắt", timeout=30)

        # The app ends and begins again: the table is still there, and nothing changes.
        before = self.real.pinned()
        shell("am", "force-stop", APP)
        launch()
        open_tab("history")
        wait_for("Ghim lúc đang tắt", timeout=60)
        wait_for(t("tab.home"))
        open_tab("home")
        if find(read_nodes(), t("sync.start")):
            tap(t("sync.start"))
        wait_for(t("sync.connected"), timeout=90)
        time.sleep(5)
        if self.real.pinned() != before:
            problem(f"A new start of the app changed the pins: {before} → {self.real.pinned()}")

    def all_is_quiet(self):
        """Back in the network, a phone uses mobile data first and its Wi-Fi a moment later: a new connection each time."""
        open_tab("home")
        wait_for(t("sync.connected"), timeout=90)
        end = time.time() + 60
        while time.time() < end:
            before = self.real.phone()["id"]
            time.sleep(6)
            if self.real.phone()["id"] == before:
                return
        fail("The phone connects again and again")

    def goes_on_with_the_real_computer(self, direction, before, break_it, way=None):
        """Something happens in the middle, and then it arrives all the same."""
        self.real.moving(direction, before, 4_000_000)
        break_it()
        started = time.time()
        self.real.pace = 0
        found = self.real.ended(direction, before, 120)
        print(f"{direction}: {found['reason']} by {found['way']}, {time.time() - started:.1f} s after the break")
        if found["reason"] != "done" or way and found["way"] != way:
            fail(f"It did not go on: {found}")

    def the_phone_has_no_network(self, direction, before):
        def happens():
            airplane_mode(True)
            self.real.paused(direction, before)
            wait_for(t("share.phase.paused"), timeout=30)
            airplane_mode(False)
        return happens

    def the_server_restarts(self):
        stop_server()
        start_server()

    def breaks_on_the_way_from_the_real_computer(self):
        path = self.real.write({"phim về.bin": self.film})
        expected = hashlib.sha256(self.film).hexdigest()
        for direct, name in ((True, "phim về.bin"), (False, "phim về (1).bin")):
            self.all_is_quiet()
            self.real.direct, self.real.pace = direct, 0.05
            before = self.real.begin(path)
            self.goes_on_with_the_real_computer(
                "send", before, self.the_phone_has_no_network("send", before) if direct else self.the_server_restarts, "tcp" if direct else "relay")
            if self.digest(name) != expected:
                problem(f"{name} is not what was sent")
        if len(self.all_downloads()) != 2:
            problem(f"Something stayed: {self.all_downloads()}")

    def breaks_on_the_way_to_the_real_computer(self):
        for direct, name in ((True, "phim về.bin"), (False, "phim về (1).bin")):
            self.all_is_quiet()
            self.real.direct, self.real.pace = direct, 0.05
            before = self.real.known()
            self.share_saved("phim về.bin", self.real.name, "Linux")
            self.goes_on_with_the_real_computer(
                "receive", before, self.the_phone_has_no_network("receive", before) if direct else self.the_server_restarts, "tcp" if direct else "relay")
            if self.real.has("")[name] != self.film:
                problem(f"{name} is not what was sent")
        reveal(t("share.sent.one"))

    def cancelled_while_the_real_computer_waits(self):
        """Whoever is away hears of it when it is there again."""
        path = self.real.write({"bỏ.bin": self.film})
        self.real.direct = True
        for who in ("phone", "computer"):
            self.all_is_quiet()
            self.real.pace = 0.05
            before = self.real.begin(path)
            self.real.moving("send", before, 4_000_000)
            airplane_mode(True)
            waiting = self.real.paused("send", before)
            wait_for(t("share.phase.paused"), timeout=30)
            if who == "phone":
                tap(f"{t('common.cancel')}: {t('share.titleFrom', device=self.real.name)}")
                wait_for(t("share.end.cancelled"))
            else:
                self.real.service.cancel(waiting["id"])
            airplane_mode(False)
            found = self.real.ended("send", before)
            if found["reason"] != ("cancelled_there" if who == "phone" else "cancelled_here"):
                problem(f"Cancelled on the {who}, and the computer says {found['reason']}")
            if who == "computer":
                wait_for(t("share.end.cancelledThere"), timeout=60)
            if any("bỏ" in name or ".part" in name or "pending" in name for name in self.all_downloads()):
                problem(f"Something stayed: {self.all_downloads()}")
        self.real.pace = 0

    def a_folder_goes_both_ways_with_the_real_computer(self):
        nfc, nfd = "Đường Nguyễn Huệ", unicodedata.normalize("NFD", "Đường Lê Lợi")
        files = {f"Ảnh Đà Lạt/{(nfd if number % 2 else nfc)}/ảnh {number}.txt": b"%d " % number * (number % 90) for number in range(300)}
        files |= {"Ảnh Đà Lạt/trống.txt": b"", "Ảnh Đà Lạt/" + "/".join(["sâu"] * 12) + "/đáy.txt": b"deep", "Ảnh Đà Lạt/phim.bin": self.film[:8_000_000]}
        wanted = {unicodedata.normalize("NFC", name): data for name, data in files.items()}
        top = self.real.write(files)
        self.all_is_quiet()
        self.real.direct, self.real.pace = True, 0.1
        before = self.real.begin(top)
        self.goes_on_with_the_real_computer("send", before, self.the_phone_has_no_network("send", before))
        if (there := self.in_folder("Ảnh Đà Lạt")) != set(wanted):
            problem(f"Not the same files: {len(there)}, for example {sorted(there ^ set(wanted))[:5]}")
        shutil.rmtree(top[0])
        # And back, through the server.
        self.all_is_quiet()
        self.real.direct, self.real.pace = False, 0.03
        self.pick_the_folder("Download", "ClipCascade", "Ảnh Đà Lạt")
        wait_until(lambda nodes: any(f"{len(wanted)} tệp" in n.text for n in nodes), "the number of files", 60)
        before = self.real.known()
        tap_node(reveal(t("share.sendTo", device=f"{self.real.name} (Linux)")))
        self.goes_on_with_the_real_computer("receive", before, self.the_server_restarts, "relay")
        if (there := self.real.has("Ảnh Đà Lạt")) != wanted:
            problem(f"The computer got another folder: {len(there)}, for example {sorted(set(there) ^ set(wanted))[:5]}")
        self.real.stop()

    # Files that the server keeps for a while (docs/v1/HELD.md). The computer is still signed in, and off from here on.

    def files_wait_for_a_computer_that_is_off(self):
        from held_peer import HeldComputer, SlowLine

        self.sign_out()
        line = SlowLine(int(self.port) + 2, int(self.port))
        self.away = HeldComputer(self.port, self.real.config, self.real.config.data["hashed_password"], self.real.name)
        sign_in(f"10.0.2.2:{line.port}", self.password, t("sync.start"), timeout=90)
        tap(t("sync.start"))
        wait_for(t("sync.connected"), timeout=60)
        self.open_saved("phim về.bin")
        button = t("share.sendTo", device=f"{self.real.name} (Linux)")
        wait_for(t("share.offTitle"), timeout=60)
        # Without old logins of something that is on, or was used later.
        there, off = ({(device["name"], device["kind"]) for device in self.away.devices() if device.get("held") and device["connected"] == is_on}
                      for is_on in (True, False))
        off -= there
        for words in (t("share.offTitle"), t("share.offText", device=self.real.name if len(off) == 1 else t("share.offThat")), button):
            reveal(words)
        screen("send-to-a-computer-that-is-off-vi-light", "light")
        dark(True)
        screen("send-to-a-computer-that-is-off-vi-dark", "dark")
        dark(False)
        line.pace = 0.05
        tap_node(reveal(button))
        wait_for(t("share.heldSending"))
        time.sleep(3)
        airplane_mode(True)
        wait_for(t("share.phase.paused"), timeout=30)
        line.pace = 0
        airplane_mode(False)
        waits = t("share.phase.held", device=self.real.name, hours=24)
        wait_for(waits, timeout=180)  # For the server the first request can go on for a minute, and it takes one at a time.
        screen("waiting-on-the-server-vi-light", "light")
        if len(self.away.waiting()) != 1:
            problem(f"There are {len(self.away.waiting())} parcels on the server")

        # The app ends, and knows afterwards what waits.
        shell("am", "force-stop", APP)
        self.sync_after_a_start()
        wait_for(waits, timeout=60)
        taken = self.away.take()
        if [files for _, files in taken] != [{"phim về.bin": self.film}]:
            fail(f"The computer got something else: {[note for note, _ in taken]}")
        if taken[0][0]["bytes"] != len(self.film) or not taken[0][0]["from"]:
            problem(f"The note says something else: {taken[0][0]}")
        wait_for(t("share.heldTaken", device=self.real.name))
        screen("taken-from-the-server-vi-light", "light")

        self.open_saved("phim về.bin")
        tap_node(reveal(button))
        wait_for(waits, timeout=60)
        tap(f"{t('share.heldCancel')}: {t('share.titleTo', device=self.real.name)}")
        wait_for(t("share.end.cancelled"))
        if self.away.waiting() or any((Path(SERVER).parent / "held-files").iterdir()):
            problem("Something stayed on the server")

    def sync_after_a_start(self):
        launch()
        open_tab("home")
        if find(read_nodes(), t("sync.start")):
            tap(t("sync.start"))
        wait_for(t("sync.connected"), timeout=90)

    def files_from_the_time_when_the_phone_was_off(self):
        phone = self.away.phone()
        shell("am", "force-stop", APP)
        end = time.time() + 180
        while any(device["id"] == phone["id"] and device["connected"] for device in self.away.devices()):
            if time.time() > end:
                fail("The phone does not count as off")
            time.sleep(2)
        files = {f"Ảnh tối qua/Bàn {number % 3}/ảnh {number}.txt": b"%d " % number * (number % 90) for number in range(120)}
        files["Ảnh tối qua/phim.bin"] = self.film[:12_000_000]
        folder = self.away.send(files, phone["id"], "Ảnh tối qua", 1)
        single = self.away.send({"ghi chú tối qua.txt": "Nhớ mua gạo".encode()}, phone["id"], "ghi chú tối qua.txt")
        self.sync_after_a_start()
        wait_until(lambda nodes: self.away.state(single) == "saved", "both to arrive", 120)
        reveal(t("files.saved.one", folder=t("share.downloads")))
        reveal(t("files.saved.other", count=len(files), folder=f"{t('share.downloads')}/Ảnh tối qua"))
        reveal(t("share.heldWhileOff"))
        screen("sent-while-the-phone-was-off-vi-light", "light")
        if (there := self.in_folder("Ảnh tối qua")) != set(files):
            problem(f"Not the same files: {len(there)}, for example {sorted(there ^ set(files))[:5]}")
        if self.digest("Ảnh tối qua/phim.bin") != hashlib.sha256(files["Ảnh tối qua/phim.bin"]).hexdigest():
            problem("The large file is not what was sent")
        if adb("exec-out", f"cat '{self.downloads}/ghi chú tối qua.txt'").decode() != "Nhớ mua gạo":
            problem("The small file is not what was sent")
        if t("share.heldWhileOff") not in self.notification():
            problem("The notification does not say that it was sent while the phone was off")
        states = [self.away.state(parcel) for parcel in (folder, single)]
        if states != ["saved", "saved"]:
            problem(f"The server heard {states}")

        # Now the phone is there, and the server tells it at once.
        self.away.send({"đến ngay.txt": b"now"}, phone["id"], "đến ngay.txt")
        wait_until(lambda nodes: "đến ngay.txt" in self.all_downloads(), "a file that comes at once", 20)

    # Links for people without an account (docs/v1/HELD.md, section 6). The app makes them only for https and for localhost,
    # which browsers trust as well. So adb gives the phone a localhost that is the server, and the app has no switch for this.

    def signed_in_at_localhost(self):
        adb("reverse", f"tcp:{self.port}", f"tcp:{self.port}", check=True)
        sign_in(f"localhost:{self.port}", self.password, t("sync.start"), timeout=90)
        if SDK < 29:
            self.may_save()
        tap(t("sync.start"))
        asked = wait_for("Allow", t("sync.connected"), timeout=60)
        if asked.text == "Allow":
            tap_node(asked)
            wait_for(t("sync.connected"), timeout=60)

    def no_links_from_an_http_address(self):
        """The person hears why, beside the button."""
        self.open_saved("phim về.bin")
        reveal(t("links.problem.plain"))
        screen("links-only-with-https-vi-light", "light")
        launch()
        open_tab("home")
        self.sign_out()

    def link_on_screen(self, page):
        """The same in letters and in the QR code."""
        link = self.read_qr(t("links.qrLabel"))
        reveal(link)
        if not re.fullmatch(rf"http://localhost:{self.port}/{page}#1,[\w-]{{22}},[\w-]{{{43 if page == 'get' else 87}}}", link):
            problem(f"Not a link for others: {link.split('#')[0]}")
        reveal(t("links.local"))
        return link

    def files_come_through_a_receive_link(self):
        """Nothing before a yes. Share is switched off on this server, and the links are there all the same."""
        from link_visitor import LinkVisitor

        self.signed_in_at_localhost()
        open_tab("share")
        wait_for(t("shareOff.offTitle"))
        tap_node(reveal(t("links.title")))
        tap_node(reveal(t("links.receive")))
        wait_for(t("links.receiveMost"))
        tap(t("links.hour"))
        screen("receive-link-choices-vi-light", "light")
        tap_node(reveal(t("links.makeNow")))
        wait_for(t("links.qrLabel"), timeout=20)
        screen("receive-link-vi-light", "light")
        dark(True)
        screen("receive-link-vi-dark", "dark")
        dark(False)
        visitor = self.visitor = LinkVisitor(self.link_on_screen("give"))
        scroll(down=False)
        tap(t("common.back"))
        wait_for(t("links.receiveText"))

        film = os.urandom(5_000_000)
        visitor.send({"Ảnh cưới.bin": film, "đọc trước.txt": "Chúc mừng".encode()}, "Ảnh cưới.bin", "Chị Hoa")
        wait_for(t("links.requestTitle"), timeout=30)
        what = f"Ảnh cưới.bin {t('share.more.one')}"
        for words in (what, t("links.requestFrom", name="Chị Hoa"), t("links.stranger")):
            reveal(words)
        if any("cưới" in name or "đọc trước" in name for name in self.all_downloads()):
            problem("Files of a stranger were saved without a yes")
        scroll(down=False)
        screen("links-request-vi-light", "light")
        dark(True)
        screen("links-request-vi-dark", "dark")
        dark(False)
        font_scale(1.3)
        open_tab("share")
        tap_node(reveal(t("links.title")))
        wait_for(t("links.requestTitle"))
        screen("links-request-vi-large-text", "light")
        font_scale(1.0)
        open_tab("share")
        tap_node(reveal(t("links.title")))
        tap_node(reveal(f"{t('pair.accept')}: {what}"))
        wait_for(t("files.saved.other", count=2, folder=t("share.downloads")), timeout=60)
        reveal(t("links.fromVisitor", name="Chị Hoa"))
        screen("links-received-vi-light", "light")
        if adb("exec-out", f"cat '{self.downloads}/Ảnh cưới.bin'") != film:
            problem("The file from the link is not what was sent")
        if find(read_nodes(), t("links.requestTitle")):
            problem("The request is still there after the yes")

    def a_no_after_the_notice(self):
        """With the app closed the notice comes, once, and leads to the question."""
        shell("input", "keyevent", "3")
        self.visitor.send({"quảng cáo.txt": b"spam"}, "quảng cáo.txt", "")
        end = time.time() + 30
        while t("links.noticeTitle") not in self.notification():
            if time.time() > end:
                fail("No notice that files wait")
            time.sleep(1)
        shell("cmd", "statusbar", "expand-notifications")
        time.sleep(1)
        end = time.time() + 90
        while True:
            nodes = read_nodes()
            if find(nodes, t("links.requestUnnamed")):
                break
            if time.time() > end:
                screen("links-notice", layout=False)
                fail("The notice does not lead to the question")
            # Below those of Google's apps, which miss their Play services here. The first tap may only unfold a group.
            shade = [n for n in nodes if n.package == "com.android.systemui"]
            notice = next((n for n in shade if n.kind == "TextView" and t("links.noticeTitle") in n.text), None)
            if notice:
                tap_node(notice)
            elif shade:
                scroll()
            time.sleep(2)
        tap_node(reveal(f"{t('pair.decline')}: quảng cáo.txt"))
        wait_gone(t("links.requestTitle"))
        time.sleep(3)
        if t("links.noticeTitle") in self.notification():
            problem("The notice is still there after the answer")
        if "quảng cáo.txt" in self.all_downloads():
            problem("A file was saved after a no")

    def a_link_for_somebody_without_the_app(self):
        from link_visitor import LinkVisitor, b64u

        content = adb("exec-out", f"cat '{self.downloads}/Ảnh cưới.bin'")
        self.open_saved("Ảnh cưới.bin")
        tap_node(reveal(t("links.make")))
        reveal(t("links.anybody"))
        screen("link-choices-vi-light", "light")
        dark(True)
        screen("link-choices-vi-dark", "dark")
        dark(False)
        tap_node(reveal("1"))
        tap_node(reveal(t("links.makeNow")))
        wait_for(t("links.ready"), timeout=60)
        tap(t("links.show"))
        wait_for(t("links.qrLabel"))
        screen("link-vi-light", "light")
        link = self.link_on_screen("get")
        visitor = LinkVisitor(link)
        note, files = visitor.load()
        if files != {"Ảnh cưới.bin": content} or note["name"] != "Ảnh cưới.bin" or not note["from"]:
            problem(f"Somebody with the link gets something else: {list(files)}")
        scroll(down=False)
        tap(t("common.back"))
        wait_for(t("links.ended.usedUp"), timeout=30)
        screen("links-ended-vi-light", "light")
        # That is news only once.
        tap(t("common.back"))
        tap_node(reveal(t("links.title")))
        wait_gone(t("links.ended.usedUp"))
        if not visitor.is_gone():
            problem("The link still works after its last download")

        # One that stays, for as long as the person wants.
        launch()
        self.open_saved("Ảnh cưới.bin")
        tap_node(reveal(t("links.make")))
        tap_node(reveal(t("links.makeNow")))
        wait_for(t("links.ready"), timeout=60)
        shell("am", "force-stop", APP)
        self.sync_after_a_start()
        open_tab("share")
        tap_node(reveal(t("links.title")))
        tap_node(reveal("Ảnh cưới.bin"))
        kept = LinkVisitor(self.link_on_screen("get"))
        if kept.load()[1] != files:
            problem("The link does not work after a new start of the app")
        scroll(down=False)
        tap(t("common.back"))
        self.more_of("Ảnh cưới.bin")
        screen("links-sheet-vi-light", "light")
        tap_node(reveal(t("history.delete")))
        wait_gone("Ảnh cưới.bin")
        if not kept.is_gone():
            problem("The link still works after it was deleted")

        self.sign_out()
        if not self.visitor.is_gone():
            problem("The receive link still works after signing out")
        as_root()
        log = check_log() + (OUT / "server.log").read_text(errors="replace")
        for one in (visitor, kept, self.visitor):
            secret = b64u(one.key)
            if secret in log:
                problem("What opens a link is in a log")
            if shell("grep", "-rlF", "-e", secret, self.folder).strip():
                problem("What opens a link is readable on the phone")

    # The Share tab, with a server that offers it: a real page in Chrome on the
    # other side (directly) and the page's protocol under Node (through the server).

    def sign_in_only(self):
        sign_in(f"10.0.2.2:{self.port}", self.password, t("sync.start"), timeout=90, with_button=True)
        wait_for(t("tab.share"), timeout=20)
        self.files = Path(tempfile.mkdtemp())
        self.downloaded_there = Path(tempfile.mkdtemp())
        # Which no guest and no signed-in phone may see in the log.
        self.codes = []

    def code_on_screen(self):
        """The link in the QR code as a camera would read it, and the six digits below it."""
        link = self.read_qr(t("pair.qrLabel"))
        self.codes.append(link.split(",")[2])
        return link, next(n.text for n in read_nodes() if re.fullmatch(r"\d{3} \d{3}", n.text)).replace(" ", "")

    @staticmethod
    def read_qr(label):
        from share_partner import read_code

        x1, y1, x2, y2 = reveal(label).box
        width, height = x2 - x1, y2 - y1
        for version in range(1, 16):
            side = version * 4 + 17
            pixel = round(width / (side + 8))
            if abs(pixel * (side + 8) - width) > 1:
                continue
            values = pixels([(x1 + pixel * (x + 4) + pixel // 2, y1 + pixel * (y + 4) + pixel // 2) for y in range(side) for x in range(side)])
            rows = [[sum(value) < 384 for value in values[y * side:(y + 1) * side]] for y in range(side)]
            try:
                link = read_code(rows)
            except (RuntimeError, UnicodeDecodeError):
                continue
            print(f"ok: the QR code can be read: version {version}, {pixel} pixels for a module, {width} x {height}")
            return link
        fail(f"The QR code cannot be read, {width} x {height}")

    def the_share_tab_shows_a_code(self):
        open_tab("share")
        wait_for(t("pair.sendLink"), timeout=30)
        link, digits = self.code_on_screen()
        if not link.startswith(f"http://10.0.2.2:{self.port}/share#1,"):
            problem(f"The link leads elsewhere: {link.split('#')[0]}")
        if not find(read_nodes(), t("pair.plainServer")):
            reveal(t("pair.plainServer"))
        screen("share-vi-light", "light")
        dark(True)
        screen("share-vi-dark", "dark")
        self.code_on_screen()
        dark(False)
        # With another size of the text Android opens the app anew.
        font_scale(1.3)
        open_tab("share")
        wait_for(t("pair.sendLink"))
        screen("share-vi-large-text", "light")
        reveal(t("pair.plainServer"))
        screen("share-vi-large-text-end")
        font_scale(1.0)
        open_tab("share")
        wait_for(t("pair.sendLink"))
        tap(t("pair.tabEnter"))
        tap(t("pair.connect"))
        wait_for(t("pair.enterWrong"))
        screen("share-enter-vi", "light")
        tap(t("pair.tabMine"))
        if SDK >= 33:
            set_language("en-US")
            wait_for(text("en", "pair.sendLink"))
            screen("share-en", "light")
            set_language("vi-VN")
        wait_for(t("pair.sendLink"))
        # The link goes to another app through Android's own sheet.
        tap_node(reveal(t("pair.sendLink")))
        if SDK >= 33:  # Once, so that the person can hear that somebody has come.
            tap("Allow")
        wait_until(lambda nodes: not any(n.package == APP for n in nodes), "Android's sheet for sharing")
        time.sleep(1)
        screen("share-sheet", layout=False)
        shell("input", "keyevent", "4")
        wait_for(t("pair.sendLink"))
        # Another tab gives the code up.
        before = self.code_on_screen()
        tap_node(find_tab("home"))
        open_tab("share")
        wait_for(t("pair.sendLink"))
        if self.code_on_screen() == before:
            problem("The old code is still there after leaving the tab")

    def agree(self, number, name):
        wait_for(t("pair.askHeading", name=name), timeout=30)
        if not find(read_nodes(), number):
            fail(f"The phone does not show {number}")
        time.sleep(1)
        tap(t("pair.agree"))

    def a_browser_opens_the_link(self):
        from share_partner import Browser

        self.browser = browser = Browser(self.downloaded_there)
        open_tab("share")
        wait_for(t("pair.sendLink"))
        link, _ = self.code_on_screen()
        # The page needs localhost, because Chrome lets no other http page encrypt.
        browser.goto(link.replace("10.0.2.2", "localhost"))
        browser.shows("number")
        number = browser.text("share-number")
        wait_for(number)
        screen("share-asking-vi-light", "light")
        dark(True)
        screen("share-asking-vi-dark", "dark")
        dark(False)
        font_scale(1.3)
        wait_for(number)
        screen("share-asking-vi-large-text", "light")
        font_scale(1.0)
        self.browser_name = "Chrome, Linux"
        self.agree(number, self.browser_name)
        browser.shows("ready", 40)
        wait_for(t("pair.wayDirect"))
        if "nối thẳng" not in browser.text("other-way"):
            problem(f"The page has another way: {browser.text('other-way')}")
        screen("share-connected-vi-light", "light")
        dark(True)
        screen("share-connected-vi-dark", "dark")
        dark(False)

    def newest(self, kind):
        return f"document.querySelector('#share-log > li[data-kind={kind}]')"

    def texts_and_links_go_both_ways(self):
        browser = self.browser
        for value in ("Chào từ trình duyệt", "https://example.org/a?b=1"):
            browser.run(f"document.getElementById('share-text').value = {json.dumps(value)}")
            browser.click("#share-text-send")
            reveal(value)
            browser.wait(f"{self.newest('text')}.querySelector('[data-state=seen]')")
        reveal(t("pair.open", host="example.org"))
        screen("share-texts-vi", "light")
        enter(t("pair.textLabel"), "Hello from the phone")
        hide_keyboard()
        tap_node(reveal(t("pair.textSend")))
        browser.wait(f"{self.newest('text')}?.querySelector('pre').textContent === 'Hello from the phone'")
        reveal(f"{t('pair.mine')} · {t('pair.textSeen')}")

    def make_file(self, name, size):
        file = self.files / name
        file.write_bytes(os.urandom(size))
        return file, hashlib.sha256(file.read_bytes()).hexdigest()

    def check_saved(self, name, digest):
        if (found := shell("sha256sum", f"{self.downloads}/{name}", timeout=120).split()[:1]) != [digest]:
            problem(f"The phone saved something else as {name}: {found}")

    def share_from_the_phone(self, name):
        """As if it was picked in another app. The person then chooses somebody else."""
        rows = shell("content", "query", "--uri", "content://media/external/downloads", "--projection", "_id:_display_name")
        number = re.search(rf"_id=(\d+), _display_name={re.escape(name)}", rows).group(1)
        shell("am", "start", "-n", f"{APP}/.MainActivity", "-a", "android.intent.action.SEND", "-t", "application/octet-stream",
              "--eu", "android.intent.extra.STREAM", f"content://media/external/downloads/{number}")
        wait_for(t("share.filesTitle"), timeout=20)
        time.sleep(1)
        return reveal(t("pair.toSomeone"))

    def files_go_both_ways_directly(self):
        browser = self.browser
        small, digest = self.make_file("ghi chú nhỏ.txt", 3)
        browser.choose(small)
        wait_for(t("pair.offerIn"))
        screen("share-offer-vi-light", "light")
        time.sleep(1)
        tap(t("pair.decline"))
        browser.wait(f"{self.newest('files')}.dataset.status === 'declined'")
        wait_for(t("pair.declinedMe"))
        browser.choose(small)
        wait_for(t("pair.offerIn"))
        time.sleep(1)
        tap(t("pair.accept"))
        browser.wait(f"{self.newest('files')}.dataset.status === 'done'")
        reveal(t("pair.doneIn", folder=t("share.downloads")))
        self.check_saved(small.name, digest)
        screen("share-received-vi", "light")
        tap_node(self.share_from_the_phone(small.name))
        browser.wait(f"{self.newest('files')}.dataset.status === 'offered'")
        browser.click("#share-log [data-action=accept]")
        reveal(t("pair.doneOutReceived"))  # A download, of which the page never hears the end.
        self.arrived_in_the_browser(small.name, digest)

    def a_picture_and_50_mb_are_saved_both_ways_by_a_real_press(self):
        """Trial 3.12.0: the browser asked for a place, and a click by a program could not answer. A press goes through
        Chrome's own input here. Nobody can press the buttons of its window for choosing a place on this machine, so a
        stand-in answers for that window; web-tests/save_dialog_check.py uses the real one, on Windows."""
        browser = self.browser
        shown = self.files / "ảnh màn hình.png"
        shown.write_bytes(screen_bytes("-p"))
        digests = {shown.name: hashlib.sha256(shown.read_bytes()).hexdigest()}
        large, digests["phim 50 MB.bin"] = self.make_file("phim 50 MB.bin", 50 * 1024 * 1024)
        saved = """(async () => { const file = await (await (await navigator.storage.getDirectory()).getFileHandle(%s)).getFile();
            return [...new Uint8Array(await crypto.subtle.digest('SHA-256', await file.arrayBuffer()))].map(byte => byte.toString(16).padStart(2, '0')).join(''); })()"""
        for file in (shown, large):
            digest = digests[file.name]
            open_tab("share")
            browser.choose(file)
            wait_for(t("pair.offerIn"))
            time.sleep(1)
            tap(t("pair.accept"))
            browser.wait(f"{self.newest('files')}.dataset.status === 'done'", 120)
            self.check_saved(file.name, digest)
            for way in ("download", "disk"):
                browser.run("delete window.showSaveFilePicker" if way == "download" else
                            "window.showSaveFilePicker = async ({suggestedName}) => "
                            "(await navigator.storage.getDirectory()).getFileHandle(suggestedName, {create: true}); 1")
                tap_node(self.share_from_the_phone(file.name))
                browser.wait(f"{self.newest('files')}.dataset.status === 'offered'")
                browser.press("#share-log [data-action=accept]")
                browser.wait(f"{self.newest('files')}.dataset.status === 'done'", 120)
                if way == "download":
                    self.arrived_in_the_browser(file.name, digest)
                    reveal(t("pair.doneOutReceived"))
                    continue
                reveal(t("pair.doneOut"))
                if browser.run(saved % json.dumps(file.name)) != digest:
                    problem(f"{file.name} is not the same after it was saved in the chosen place")
            browser.run("delete window.showSaveFilePicker")
            shell("rm", f"{self.downloads}/{file.name}")
            print(f"ok: {file.name}, {file.stat().st_size} bytes, is the same by a download and in a chosen place")

    def arrived_in_the_browser(self, name, digest):
        end = time.time() + 60
        file = self.downloaded_there / name
        while time.time() < end:
            if file.exists() and hashlib.sha256(file.read_bytes()).hexdigest() == digest:
                file.unlink()
                return
            time.sleep(0.5)
        problem(f"The browser did not save {name}: {[(one.name, one.stat().st_size) for one in self.downloaded_there.iterdir()]}")

    LARGE = 200_000_000

    def speed(self, what, started):
        seconds = time.time() - started
        print(f"SPEED {what}: {self.LARGE / 1e6:.0f} MB in {seconds:.1f} s, {self.LARGE / 1e6 / seconds:.1f} MB/s", flush=True)

    def memory(self):
        found = re.search(r"TOTAL PSS:\s+(\d+)|TOTAL\s+(\d+)", shell("dumpsys", "meminfo", APP))
        return int(found.group(1) or found.group(2)) // 1024 if found else 0

    def a_large_file_goes_both_ways_directly(self):
        browser = self.browser
        large, digest = self.make_file("phim thẳng.bin", self.LARGE)
        open_tab("share")
        print("memory before:", self.memory(), "MB")
        browser.choose(large)
        wait_for(t("pair.offerIn"))
        time.sleep(1)
        tap(t("pair.accept"))
        started = time.time()
        time.sleep(3)
        # The person looks at something else meanwhile.
        shell("input", "keyevent", "3")
        if "AndroidShareService" not in services():
            problem("Nothing keeps the app running in the background")
        print("memory while receiving:", self.memory(), "MB")
        browser.wait(f"{self.newest('files')}.dataset.status === 'done'", 300)
        self.speed("from Chrome, directly", started)
        self.check_saved(large.name, digest)
        launch()
        node = self.share_from_the_phone(large.name)
        tap_node(node)
        browser.wait(f"{self.newest('files')}.dataset.status === 'offered'")
        started = time.time()
        browser.click("#share-log [data-action=accept]")
        time.sleep(5)
        print("memory while sending:", self.memory(), "MB")
        browser.wait(f"{self.newest('files')}.dataset.status === 'done'", 300)
        self.speed("to Chrome, directly", started)
        self.arrived_in_the_browser(large.name, digest)
        reveal(t("pair.doneOutReceived"))
        shell("rm", f"{self.downloads}/{large.name}")
        large.unlink()

    def drop_the_network(self, picture, seconds=6):
        """In the middle of a transfer. Answers with the time at which it was there again."""
        airplane_mode(True)
        try:
            wait_for(t("pair.waitsForNetwork"), timeout=45)
            screen(picture, "light")
            time.sleep(seconds)
        finally:
            airplane_mode(False)
        return time.time()

    def moves_in_the_browser(self):
        """The screen of the phone cannot be read while its numbers change all the time."""
        self.browser.wait(f"{self.newest('files')}.querySelector('progress')?.value > 20e6", 60)

    def files_go_on_after_airplane_mode(self):
        """A direct connection, which breaks in the middle and is made again, or replaced by the server."""
        browser = self.browser
        large, digest = self.make_file("phim đứt mạng.bin", self.LARGE)
        waits = f"{self.newest('files')}.textContent.includes('Đang chờ mạng')"
        open_tab("share")
        browser.choose(large)
        wait_for(t("pair.offerIn"))
        time.sleep(1)
        tap(t("pair.accept"))
        self.moves_in_the_browser()
        back = self.drop_the_network("share-waits-for-network-vi")
        browser.wait(f"!({waits})", 60)
        print(f"RESUME from Chrome: goes on {time.time() - back:.1f} s after the network is back, {browser.text('other-way')}")
        browser.wait(f"{self.newest('files')}.dataset.status === 'done'", 300)
        self.check_saved(large.name, digest)
        reveal(t("pair.doneIn", folder=t("share.downloads")))
        tap_node(self.share_from_the_phone(large.name))
        browser.wait(f"{self.newest('files')}.dataset.status === 'offered'")
        browser.click("#share-log [data-action=accept]")
        self.moves_in_the_browser()
        back = self.drop_the_network("share-waits-while-sending-vi")
        browser.wait(f"!({waits})", 60)
        print(f"RESUME to Chrome: goes on {time.time() - back:.1f} s after the network is back, {browser.text('other-way')}")
        browser.wait(f"{self.newest('files')}.dataset.status === 'done'", 300)
        self.arrived_in_the_browser(large.name, digest)
        reveal(t("pair.doneOutReceived"))
        shell("rm", f"{self.downloads}/{large.name}")
        large.unlink()

    FOLDER = "Ảnh Đà Lạt"

    def make_folder(self, count, size):
        """{path: sha256}, with everything in two languages and three levels."""
        made = {}
        for number in range(count):
            place = Path(self.FOLDER, f"Ngày {number % 3 + 1}", *["Hồ Xuân Hương"] * (number % 2), f"ảnh số {number:03}.jpg")
            content = os.urandom(size) if number else b""
            (self.files / place).parent.mkdir(parents=True, exist_ok=True)
            (self.files / place).write_bytes(content)
            made[str(place)] = hashlib.sha256(content).hexdigest()
        return made

    def saved_folder(self, name):
        """What the phone has in Downloads/ClipCascade/<name>, hidden files too."""
        found = shell("find", f"{self.downloads}/{name}", "-type", "f", "-exec", "sha256sum", "{}", "+", timeout=120)
        lines = (line.split("  ", 1) for line in found.splitlines() if "  " in line)
        return {self.FOLDER + path.removeprefix(f"{self.downloads}/{name}"): digest for digest, path in lines}

    def check_folder(self, found, wanted, where):
        if found != wanted:
            missing, more = wanted.keys() - found.keys(), found.keys() - wanted.keys()
            problem(f"{where}: {len(found)} of {len(wanted)} files, missing {sorted(missing)[:3]}, too many {sorted(more)[:3]}, "
                    f"different {[path for path in wanted.keys() & found.keys() if wanted[path] != found[path]][:3]}")
        else:
            print(f"ok: {where}: all {len(found)} files of the folder are the same")

    def pick_folder(self, *path):
        """In Android's own picker, from the storage of the phone down."""
        shell("am", "force-stop", "com.google.android.documentsui")
        tap_node(reveal(t("pair.pickFolder")))
        wait_until(lambda nodes: not any(n.package == APP for n in nodes), "the folder picker")
        time.sleep(3)
        screen("folder-picker", layout=False)
        for name in path:
            finger_tap(reveal(name))
            time.sleep(2)
        answer_android("button1")
        # The same name again, now for the question whether the app may have it.
        wait_until(lambda nodes: any(n.id == "button1" and n.text.upper() == "ALLOW" for n in nodes), "the question")
        answer_android("button1")
        wait_until(lambda nodes: any(n.package == APP for n in nodes), "the app again")

    def a_folder_goes_both_ways_and_the_network_drops(self):
        partner = self.partner
        wanted = self.make_folder(150, 800_000)
        open_tab("share")
        partner.do("sendFolder", folder=str(self.files / self.FOLDER))
        wait_for(t("pair.offerIn"))
        screen("share-folder-offer-vi", "light")
        time.sleep(1)
        tap(t("pair.accept"))
        partner.wait(type="progress", tenth=2, timeout=60)
        back = self.drop_the_network("share-folder-waits-vi")
        partner.wait(type="transfer", status="moving", paused=True)
        partner.wait(type="transfer", status="moving", paused=False, timeout=60)
        print(f"RESUME a folder from Node, through the server: goes on {time.time() - back:.1f} s after the network is back")
        partner.wait(type="transfer", status="done", timeout=300)
        reveal(t("pair.doneIn", folder=f"{t('share.downloads')}/{self.FOLDER}"))
        screen("share-folder-saved-vi", "light")
        self.check_folder(self.saved_folder(self.FOLDER), wanted, "received")

        # It begins only once nobody has to read the screen, which takes long while the numbers change.
        partner.do("accepts", on=False)
        self.pick_folder("Download", "ClipCascade", self.FOLDER)
        offered = partner.wait(type="transfer", direction="in", status="offered", timeout=60)
        if offered["list"]["count"] != len(wanted) or offered["list"]["name"] != self.FOLDER:
            problem(f"The phone offers another folder: {offered['list']}")
        partner.do("accept", t=offered["t"])
        partner.do("accepts", on=True)
        arrived, was_paused = {}, False
        while (event := partner.next())["type"] != "progress" or event["tenth"] < 2:
            if event["type"] == "saved":
                arrived[event["path"]] = event["sha256"]
        back = self.drop_the_network("share-folder-sending-waits-vi")
        while (event := partner.next(timeout=120)).get("status") != "done":
            if event["type"] == "saved":
                arrived[event["path"]] = event["sha256"]
            if event.get("status") in ("failed", "cancelled"):
                fail(f"The folder did not arrive: {event}")
            if event["type"] == "transfer":
                if was_paused and not event["paused"]:
                    print(f"RESUME a folder to Node, through the server: goes on {time.time() - back:.1f} s after the network is back")
                was_paused = event["paused"]
        self.check_folder(arrived, wanted, "sent")
        reveal(t("pair.doneOutReceived"))

        # The same name once more, and stopped in the middle: what is finished stays, in a folder of its own.
        partner.do("pause", ms=2500)
        partner.do("sendFolder", folder=str(self.files / self.FOLDER))
        wait_for(t("pair.offerIn"))
        time.sleep(1)
        tap(t("pair.accept"))
        partner.wait(type="progress", tenth=0, timeout=60)
        time.sleep(12)
        tap_node(reveal(f"{t('pair.stop')}: {self.FOLDER}"))
        partner.wait(type="transfer", status="cancelled", timeout=20)
        partner.do("pause", ms=0)
        reveal(t("pair.stoppedMe"))
        screen("share-folder-stopped-vi", "light")
        time.sleep(2)
        part = self.saved_folder(f"{self.FOLDER} (1)")
        print("kept after stopping:", len(part), "files")
        if not part or not part.items() <= wanted.items():
            problem(f"Something else than finished files stayed: {sorted(part)[:5]}")
        self.check_folder(self.saved_folder(self.FOLDER), wanted, "the first one after that")
        shell("rm", "-r", f"{self.downloads}/{self.FOLDER}", f"{self.downloads}/{self.FOLDER} (1)")

    def a_folder_goes_to_the_browser_as_a_zip_file(self):
        browser = self.browser
        wanted = self.make_folder(12, 50_000)
        open_tab("share")
        browser.choose_folder(self.files / self.FOLDER)
        wait_for(t("pair.offerIn"))
        time.sleep(1)
        tap(t("pair.accept"))
        browser.wait(f"{self.newest('files')}.dataset.status === 'done'", 60)
        self.check_folder(self.saved_folder(self.FOLDER), wanted, "received from Chrome")
        # From a place that has nothing to do with the app.
        shell("mv", f"{self.downloads}/{self.FOLDER}", "/sdcard/Documents/")
        self.pick_folder("Documents", self.FOLDER)
        browser.wait(f"{self.newest('files')}.dataset.status === 'offered'", 60)
        browser.click("#share-log [data-action=accept]")
        browser.wait(f"{self.newest('files')}.dataset.status === 'done'", 60)
        file = self.downloaded_there / f"{self.FOLDER}.zip"
        for _ in range(60):
            if file.exists():
                break
            time.sleep(0.5)
        with zipfile.ZipFile(file) as archive:
            found = {name: hashlib.sha256(archive.read(name)).hexdigest() for name in archive.namelist()}
        self.check_folder(found, wanted, "the zip file of Chrome")
        file.unlink()
        shell("rm", "-r", f"/sdcard/Documents/{self.FOLDER}")
        shutil.rmtree(self.files / self.FOLDER)

    def a_folder_goes_wherever_this_phone_saves(self):
        """Into Downloads, then into a folder the person has chosen: this differs most between versions of Android."""
        wanted = self.make_folder(40, 400_000)
        # Two folders for the computer, one for the phone.
        for place in ("Ngày 1/HOA/a.jpg", "Ngày 1/hoa/b.jpg"):
            path = self.files / self.FOLDER / place
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(place.encode())
            wanted[f"{self.FOLDER}/{place}"] = hashlib.sha256(place.encode()).hexdigest()
        self.receive_folders(wanted, self.downloads, [t("share.downloads")])
        chosen = "/sdcard/Download/Nhận về"
        shell("mkdir", "-p", chosen)
        open_tab("settings")
        if self.picks_or_skips(self.use_the_picker, t("settings.folderChoose"), "Download", "Nhận về"):
            time.sleep(2)
            screen("settings-chosen-folder")
            self.receive_folders(wanted, chosen, [f"{t('settings.folderInternal')}/Download/Nhận về", t("settings.folderChosen")])
        self.partner.do("leave")

    def receive_folders(self, wanted, home, names):
        """The same folder twice, the second time with a break in the middle and one more that is stopped."""
        partner, folder = self.partner, str(self.files / self.FOLDER)
        same = {path.casefold(): digest for path, digest in wanted.items()}

        def there(name):
            found = shell("find", f"{home}/{name}", "-type", "f", "-exec", "sha256sum", "{}", "+", timeout=120)
            lines = (line.split("  ", 1) for line in found.splitlines() if "  " in line)
            return {(self.FOLDER + path.removeprefix(f"{home}/{name}")).casefold(): digest for digest, path in lines}

        for number in ("", " (1)", " (2)"):
            open_tab("share")
            # Android's tool reads a screen only when nothing on it has changed for a second. The third one has to be read on the way.
            partner.do("pause", ms={"": 0, " (1)": 1000, " (2)": 3000}[number])
            partner.do("sendFolder", folder=folder)
            wait_for(t("pair.offerIn"))
            time.sleep(1)
            tap(t("pair.accept"))
            if SDK < 29 and home == self.downloads and not number:
                answer_android("permission_allow_button")
            if number == " (1)":
                partner.wait(type="progress", tenth=2, timeout=60)
                self.drop_the_network(f"share-{'downloads' if home == self.downloads else 'chosen'}-waits")
            if number == " (2)":
                partner.wait(type="progress", tenth=2, timeout=120)
                # After a break the page may say that it goes through the server, and the button is further down.
                tap_node(reveal(f"{t('pair.stop')}: {self.FOLDER}"))
                partner.wait(type="transfer", status="cancelled", timeout=30)
                time.sleep(3)
                part = there(self.FOLDER + number)
                print("kept after stopping:", len(part), "files")
                if not part or not part.items() <= same.items():
                    problem(f"Something else than finished files stayed in {home}: {sorted(part)[:5]}")
                continue
            partner.wait(type="transfer", status="done", timeout=200)
            self.check_folder(there(self.FOLDER + number), same, f"{home}/{self.FOLDER}{number}")
            time.sleep(2)
            said = [t("pair.doneIn", folder=f"{name}/{self.FOLDER}{number}") for name in names]
            wait_for(*said)
        partner.do("pause", ms=0)
        screen(f"share-folder-in-{'downloads' if home == self.downloads else 'chosen'}", "light")
        if any(".part" in name or "pending" in name for name in shell("ls", "-a", home).splitlines()):
            problem(f"Something unfinished stayed in {home}")

    def news_in_the_background_and_the_end(self):
        browser = self.browser
        open_tab("share")
        shell("input", "keyevent", "3")
        time.sleep(2)
        browser.run("document.getElementById('share-text').value = 'Còn đó không?'")
        browser.click("#share-text-send")
        browser.wait(f"{self.newest('text')}.querySelector('[data-state=seen]')")
        time.sleep(2)
        if t("pair.newText") not in shell("dumpsys", "notification", "--noredact"):
            problem("No notification about a message that came in the background")
        launch()
        reveal("Còn đó không?")
        browser.click("#share-leave")
        wait_for(t("pair.end.leftHeading"))
        screen("share-ended-vi", "light")
        time.sleep(3)
        if "AndroidShareService" in services():
            problem("The app still keeps itself running after the end")
        tap(t("pair.again"))
        wait_for(t("pair.sendLink"))
        browser.stop()

    def typed_digits_through_the_server(self):
        from share_partner import Partner

        self.partner = partner = Partner(f"http://localhost:{self.port}")
        open_tab("share")
        tap(t("pair.tabEnter"))
        enter(t("pair.enterLabel"), "000000")
        shell("input", "keyevent", "66")
        wait_for(t("pair.noRoom"), timeout=30)
        hide_keyboard()
        screen("share-no-room-vi", "light")
        partner.do("host")
        code = partner.wait(phase="waiting")["code"]
        enter(t("pair.enterLabel"), code)
        shell("input", "keyevent", "66")
        number = partner.wait(phase="asking")["number"]
        wait_for(number)
        wait_for(t("pair.checkHeading"))
        screen("share-comparing-vi", "light")
        # The yes of the other side alone is not enough: anybody could be there.
        partner.do("approve")
        partner.wait(phase="asking", asks=False)
        time.sleep(3)
        if not find(read_nodes(), t("pair.checkHeading")):
            fail("The phone went on without asking")
        tap(t("pair.yes"))
        partner.wait(phase="ready", way="relay", timeout=40)
        wait_until(lambda nodes: any(n.text.startswith(t("pair.wayRelay")[:-1]) for n in nodes), "the way through the server")
        screen("share-relay-vi", "light")
        partner.do("text", text="Qua máy chủ")
        partner.wait(type="seen")
        reveal("Qua máy chủ")

    def a_large_file_goes_both_ways_through_the_server(self):
        partner = self.partner
        large, digest = self.make_file("phim qua máy chủ.bin", self.LARGE)
        open_tab("share")
        partner.do("send", files=[str(large)])
        wait_for(t("pair.offerIn"))
        time.sleep(1)
        tap(t("pair.accept"))
        started = time.time()
        partner.wait(type="transfer", status="done", timeout=400)
        self.speed("from Node, through the server", started)
        self.check_saved(large.name, digest)
        node = self.share_from_the_phone(large.name)
        tap_node(node)
        partner.wait(type="transfer", direction="in", status="offered")
        started = time.time()
        if partner.wait(type="saved", timeout=400)["sha256"] != digest:
            problem("Something else arrived through the server")
        self.speed("to Node, through the server", started)
        partner.wait(type="transfer", status="done")
        shell("rm", f"{self.downloads}/{large.name}")

    def stopping_leaves_nothing_behind(self):
        partner = self.partner
        file, _ = self.make_file("dừng giữa chừng.bin", 30_000_000)
        partner.do("pause", ms=4000)
        for by_phone in (True, False):
            open_tab("share")
            partner.do("send", files=[str(file)])
            number = partner.wait(type="transfer", status="offered")["t"]
            wait_for(t("pair.offerIn"))
            time.sleep(1)
            tap(t("pair.accept"))
            wait_until(lambda nodes: any(" trên " in n.text for n in nodes), "the progress")
            if by_phone:
                time.sleep(5)
                stop = f"{t('pair.stop')}: {file.name}"
                if not in_view(stop):
                    problem("Nobody sees the button to stop without scrolling")
                screen("share-receiving-vi", "light")
                print("while it arrives:", self.all_downloads())
                tap(stop)
                partner.wait(type="transfer", status="cancelled", by="them", timeout=20)
                reveal(t("pair.stoppedMe"))
            else:
                partner.do("cancel", t=number)
                reveal(t("pair.stoppedThem"))
            time.sleep(2)
            if any("dừng" in name for name in self.all_downloads()):
                problem(f"A part of the file stayed: {self.all_downloads()}")
        # And when Android ends the app in the middle of it.
        as_root()
        partner.do("send", files=[str(file)])
        wait_for(t("pair.offerIn"))
        time.sleep(1)
        tap(t("pair.accept"))
        wait_until(lambda nodes: any(" trên " in n.text for n in nodes), "the progress")
        time.sleep(3)
        if not any("dừng" in name for name in self.all_downloads()):
            print("note: the part of the file cannot be seen from outside", self.all_downloads())
        shell("kill", "-9", shell("pidof", APP).strip())
        # It could come back, so the other side waits for it.
        partner.wait(phase="ready", away=True, timeout=60)
        launch()
        wait_for(t("tab.share"), timeout=60)
        time.sleep(5)
        if any("dừng" in name for name in self.all_downloads()):
            problem(f"A part of the file is still there after a restart: {self.all_downloads()}")
        partner.do("pause", ms=0)
        partner.do("leave")
        partner.wait(phase="ended", reason="self")

    def all_downloads(self):
        """Also what Android hides because it is not finished."""
        return [line for line in shell("ls", "-a", self.downloads).splitlines() if line not in (".", "..")]

    def codes_are_scanned_on_the_share_tab(self):
        partner = self.partner
        shell("pm", "grant", APP, "android.permission.CAMERA")
        open_tab("share")
        wait_for(t("pair.sendLink"))
        secret = "A" * 43
        for link, expected in ((f"http://10.0.2.2:{self.port}/link#1,{'B' * 22},{secret}", "pair.scanSignIn"),
                               ("https://example.org/something-else", "pair.scanForeign")):
            show_to_camera(code_png(link))
            tap(t("pair.tabScan"))
            wait_for(t(expected), timeout=60)
            screen(expected.replace(".", "-"))
            shell("input", "keyevent", "4")
            wait_for(t("pair.sendLink"), timeout=30)
        # Another server is named, and nothing is asked of it before a yes.
        show_to_camera(code_png(f"https://khac.invalid/share#1,{'C' * 22},{secret}"))
        tap(t("pair.tabScan"))
        wait_for(t("pair.otherText", server="https://khac.invalid"), timeout=60)
        screen("share-other-server-vi", "light")
        tap(t("common.cancel"))
        wait_for(t("pair.sendLink"), timeout=30)
        tap(t("pair.tabScan"))
        wait_for(t("pair.otherConnect"), timeout=60)
        tap(t("pair.otherConnect"))
        wait_for(t("pair.unreachable"), timeout=30)
        partner.do("host")
        link = partner.wait(phase="waiting")["link"].replace("localhost", "10.0.2.2")
        self.codes.append(link.split(",")[2])
        show_to_camera(code_png(link))
        tap(t("pair.tabScan"))
        # The first picture can still show the code from before.
        while wait_for(t("pair.otherTitle"), t("pair.compareHeading"), timeout=60).text == t("pair.otherTitle"):
            tap(t("common.cancel"))
            tap(t("pair.tabScan"))
        number = partner.wait(phase="asking")["number"]
        wait_for(number)
        partner.do("reject")
        wait_for(t("pair.end.rejectedHeading"))
        screen("share-rejected-vi", "light")
        tap(t("pair.again"))
        wait_for(t("pair.sendLink"))

    def somebody_comes_while_the_app_is_away(self):
        """The person has sent the link and looks at the chat with the other one."""
        partner = self.partner
        open_tab("share")
        wait_for(t("pair.sendLink"))
        link, _ = self.code_on_screen()
        shell("input", "keyevent", "3")
        time.sleep(20)
        services()
        partner.do("join", link=link)
        number = partner.wait(phase="confirming")["number"]
        time.sleep(2)
        if t("pair.askHeading", name="Máy thử") not in shell("dumpsys", "notification", "--noredact"):
            problem("No notification that somebody wants to connect")
        launch()
        wait_for(number)
        time.sleep(1)
        tap(t("pair.refuse"))
        partner.wait(phase="ended", reason="rejected")
        wait_for(t("pair.sendLink"))

    def a_code_outlives_a_broken_line(self):
        """The link is on its way in a chat while the phone loses its network."""
        partner = self.partner
        open_tab("share")
        wait_for(t("pair.sendLink"))
        link, digits = self.code_on_screen()
        shell("input", "keyevent", "3")
        airplane_mode(True)
        try:
            time.sleep(5)
            partner.do("join", link=link)
            try:
                partner.wait(phase="connecting", away=True, timeout=10)
                print("ok: the other side hears that the phone is away")
            except RuntimeError:
                print("note: the server has not noticed yet that the line is broken")
            launch()
            reveal(t("pair.reconnecting"))
            screen("share-reconnecting-vi", "light")
            shell("input", "keyevent", "3")
        finally:
            airplane_mode(False)
        launch()
        number = partner.wait(phase="confirming", timeout=60)["number"]
        wait_for(number)
        # Once more, now while the person looks for the number in another app.
        shell("input", "keyevent", "3")
        airplane_mode(True)
        try:
            launch()
            wait_for(t("pair.numberOffline"))
            screen("share-number-offline-vi", "light")
        finally:
            airplane_mode(False)
        wait_gone(t("pair.numberOffline"), timeout=50)
        wait_for(number)
        print("ok: the same number is still there after the line broke")
        time.sleep(1)
        tap(t("pair.refuse"))
        # "left" would mean that the server had given up the place.
        partner.wait(phase="ended", reason="rejected")
        wait_for(t("pair.sendLink"))
        if self.code_on_screen()[1] == digits:
            problem("The code that somebody has used is still there")

    def something_from_another_app_waits_for_somebody(self):
        """Without sync, straight to a person who comes later."""
        partner = self.partner
        shell("am", "start", "-n", f"{APP}/.MainActivity", "-a", "android.intent.action.SEND", "-t", "text/plain",
              "--es", "android.intent.extra.TEXT", "Nho-xem-giup")
        wait_for("Nho-xem-giup", timeout=30)
        screen("share-where-text-vi", "light")
        tap(t("pair.toSomeone"))
        wait_for(t("pair.waitingTitle"))
        screen("share-waiting-vi", "light")
        _, digits = self.code_on_screen()
        partner.do("join", code=digits)
        number = partner.wait(phase="confirming")["number"]
        scroll(down=False)
        self.agree(number, "Máy thử")
        wait_for(t("pair.awaitGuestHeading"))
        screen("share-awaiting-vi", "light")
        partner.do("approve")
        partner.wait(phase="ready", timeout=60)
        if partner.wait(type="text")["text"] != "Nho-xem-giup":
            problem("The text from the other app did not go")
        tap(t("pair.leave"))
        wait_for(t("pair.end.selfHeading"))
        partner.wait(phase="ended", reason="left")

    def the_share_tab_with_sync_on(self):
        """The choice between the person's own devices and somebody else."""
        open_tab("home")
        tap(t("sync.start"))
        asked = wait_for("Allow", t("sync.connected"), timeout=40)
        if asked.text == "Allow":
            tap_node(asked)
        wait_for(t("sync.connected"), timeout=60)
        self.peer.connect()
        self.peer.forget()
        send = ("am", "start", "-n", f"{APP}/.MainActivity", "-a", "android.intent.action.SEND", "-t", "text/plain",
                "--es", "android.intent.extra.TEXT")
        shell(*send, "Cho-may-cua-toi")
        wait_for("Cho-may-cua-toi", timeout=30)
        time.sleep(2)
        if self.peer.has("Cho-may-cua-toi"):
            problem("A shared text went out before the person has chosen")
        tap(t("pair.toAll"))
        expect_peer(self.peer, "Cho-may-cua-toi", "a shared text, for all devices")
        self.peer.disconnect()

    def no_code_in_the_log_then_sign_out(self):
        log = check_log()
        for secret in self.codes:
            if secret in log:
                problem("The secret of a code is in the log")
        self.partner.stop()
        self.sign_out()
        if find(read_nodes(), t("tab.share")):
            problem("The tab is there without a sign-in")

    # Finding the server at home. Broadcasts do not leave the emulator, so clip-helper/HomeDouble.java stands inside it
    # for the server, at addresses of the emulator's own network, and passes everything on to the real one.

    def stand_in(self, kind, address):
        """Puts the server, or a stranger, at an address. Returns the file with what it is asked."""
        log = f"/data/local/tmp/{kind}-{address}"
        code = shell("pm", "path", f"{APP}.cliphelper").strip().removeprefix("package:")
        more = f"/data/local/tmp/home-key 10.0.2.2 {self.port}" if kind == "real" else ""
        shell("ip", "addr", "add", f"{address}/24", "dev", self.network)
        adb("shell", f"rm -f {log} {log}.out; CLASSPATH={code} nohup app_process / com.clipcascade.cliphelper.HomeDouble "
                     f"{kind} {address} 9080 {log} {more} >{log}.out 2>&1 </dev/null & echo $! >/data/local/tmp/{kind}.pid")
        wait_until(lambda _: "ready" in shell("cat", f"{log}.out"), f"{kind} at {address}", 40)
        return log

    @staticmethod
    def stop_stand_in(kind):
        adb("shell", f"kill $(cat /data/local/tmp/{kind}.pid)")
        time.sleep(1)

    def saved(self, key):
        with tempfile.TemporaryDirectory() as folder:
            local = Path(folder, "db")
            for ending in ("", "-wal"):
                Path(f"{local}{ending}").write_bytes(adb("exec-out", f"cat {self.folder}/databases/RKStorage{ending} 2>/dev/null"))
            connection = sqlite3.connect(local)
            row = connection.execute("SELECT value FROM catalystLocalStorage WHERE key = ?", (key,)).fetchone()
            connection.close()
        return json.loads(row[0]) if row else None

    def a_server_in_the_network_is_offered(self):
        as_root()
        addresses = shell("ip", "-o", "-4", "addr")
        print(addresses)
        self.network = "wlan0" if " wlan0 " in addresses else "eth0"
        self.old, self.new = "10.0.2.77", "10.0.2.78"
        self.stand_in("real", self.old)
        shell("am", "force-stop", APP)
        launch()
        wait_for(t("login.found"), timeout=60)
        wait_for(t("login.foundUse", name="Máy của Lan", address=f"{self.old}:9080"))
        screen("login-found-vi-light", "light")
        dark(True)
        screen("login-found-vi-dark", "dark")
        dark(False)
        set_language("en-US")
        wait_for(text("en", "login.found"), timeout=60)
        screen("login-found-en-light", "light")
        set_language("vi-VN")
        wait_for(t("login.found"), timeout=60)
        tap(t("login.foundUse", name="Máy của Lan", address=f"{self.old}:9080"))
        about = t("login.foundFilled", address=f"{self.old}:9080")
        wait_for(about)
        if find(read_nodes(), t("login.foundUse", name="Máy của Lan", address=f"{self.old}:9080")):
            problem("The server can still be pressed although its address is there already")
        screen("login-found-filled-vi-light", "light")
        if not any(n.kind == "EditText" and n.text == f"http://{self.old}:9080" for n in read_nodes()):
            fail("The address was not filled in")
        enter(t("login.username"), "admin")
        enter(t("login.password"), self.password)
        shell("input", "keyevent", "66")
        # The first sign-in at an http:// address, see sign_in().
        if wait_for(t("login.olderWayTitle"), t("sync.start"), timeout=90).text == t("login.olderWayTitle"):
            tap_dialog(t("login.anyway"))
        wait_for(t("sync.start"), timeout=90)
        self.peer.connect()
        tap(t("sync.start"))
        asked = wait_for("Allow", t("sync.connected"), timeout=40)
        if asked.text == "Allow":
            tap_node(asked)
        wait_for(t("sync.connected"), timeout=60)
        wait_until(lambda _: self.saved("server_id"), "the app to keep the server's id", 20)

    def the_server_moves_and_is_found_again(self):
        self.stop_stand_in("real")
        shell("ip", "addr", "del", f"{self.old}/24", "dev", self.network)
        stranger = self.stand_in("stranger", self.old)
        real = self.stand_in("real", self.new)
        started = time.monotonic()
        wait_until(lambda _: self.saved("server_url") == f"http://{self.new}:9080", "the app to find the server", 150)
        print(f"ok: found after {time.monotonic() - started:.0f} s")
        wait_for(t("sync.serverMoved", address=f"{self.new}:9080"), t("sync.connected"), timeout=60)
        screen("home-server-moved", layout=False)  # The line about it lies over the page for a moment.
        wait_for(t("sync.connected"), timeout=60)
        self.peer.send("Sau khi máy chủ đổi địa chỉ")
        open_tab("history")
        wait_for("Sau khi máy chủ đổi địa chỉ", timeout=40)
        time.sleep(20)  # Files and everything else have tried again by now.
        asked = shell("cat", stranger).split("\n")
        print("the stranger was asked:", sorted(set(asked)), len(asked))
        if any("SECRET" in line for line in asked) or not any("/server-identity nothing" in line for line in asked):
            problem("The device at the old address got something it should not get, or was not even asked")
        if not any("SECRET" in line for line in shell("cat", real).split("\n")):
            problem("The real server got no sign-in, so the log of the other one shows nothing")
        # And after a restart of the app.
        shell("am", "force-stop", APP)
        launch()
        open_tab("home")
        wait_for(t("sync.connected"), timeout=90)
        open_tab("settings")
        wait_for(t("sync.account", username="admin", server=f"{self.new}:9080"), timeout=20)
        self.sign_out()
        self.peer.disconnect()
        self.stop_stand_in("real")
        self.stop_stand_in("stranger")

    def clear_all_sign_out(self):
        open_tab("history")
        tap(t("history.clear"))
        try:
            wait_for(t("history.clearTitle"), timeout=15)
        except StepFailed:
            # The app was started again just before, and a tap can get lost while the list is still being drawn.
            print("note: the first tap on the button did nothing, tapping once more")
            tap(t("history.clear"))
            wait_for(t("history.clearTitle"))
        tap_dialog(t("history.clear"))
        wait_for(t("history.emptyTitle"))
        left = shell("ls", f"{self.folder}/no_backup/history")
        if ".img" in left or ".txt" in left:
            problem(f"Files left after clearing the history: {left}")
        pictures = shell("grep", "-rlE", "JFIF|IHDR", self.folder).split()
        if pictures:
            problem(f"Pictures left after clearing the history: {pictures}")
        self.sign_out()
        self.peer.disconnect()

    def sign_out(self):
        open_tab("settings")
        tap_node(reveal(t("signOut.action")))
        wait_for(t("signOut.title"))
        tap_dialog(t("signOut.action"))
        wait_for(t("login.title"), timeout=40)

    # Pausing, clean links, snippets and a full history (docs/v1/GROUP1.md).

    def sending_by_itself(self):
        """The way this version has for it: the clipboard listener up to Android 9, from then on Android's log and the overlay."""
        if SDK >= 29 and "granted=true" not in "".join(re.findall(r"READ_LOGS: .*", shell("dumpsys", "package", APP))):
            open_tab("home")
            tap(t("sync.stop"))
            wait_for(t("sync.start"), timeout=60)
            shell("pm", "grant", APP, "android.permission.READ_LOGS")
            shell("am", "force-stop", APP)  # it counts from the next start of the app
            shell("appops", "set", APP, "SYSTEM_ALERT_WINDOW", "allow")
            launch()
            if not find(read_nodes(), t("sync.stop")):
                tap(t("sync.start"), timeout=60)
        self.allow_log()
        wait_for(t("sync.connected"), t("pause.on"), timeout=90)

    def allow_log(self):
        """From Android 13 on the person is asked on each start of sync."""
        if SDK >= 33:
            try:
                answer_android("log_access_dialog_allow_button", timeout=15)
            except StepFailed:
                print("note: Android did not ask about its log")

    def goes_by_itself(self, value):
        copy_elsewhere(value)
        expect_peer(self.peer, value, "copied, and sent by itself")

    def stays_here(self, value, seconds=6):
        copy_elsewhere(value)
        time.sleep(seconds)
        if self.peer.has(value):
            problem(f"Sent although sync is paused: {value}")

    def notification_of_sync(self):
        records = shell("dumpsys", "notification", "--noredact").split("NotificationRecord(")
        return next((record for record in records if f"pkg={APP} " in record and re.search(r"channel=ClipCascade\b(?!_)", record)), "")

    def wait_notification(self, wanted, timeout=20):
        end = time.time() + timeout
        while wanted not in self.notification_of_sync():
            if time.time() > end:
                print(self.notification_of_sync()[:3000])
                fail(f"The notification does not say: {wanted}")
            time.sleep(1)
        print("ok: the notification says", repr(wanted))

    def pause_choices(self):
        open_tab("home")
        tap(t("pause.action"))
        wait_for(t("pause.choose"))

    def choose_pause(self, choice):
        self.pause_choices()
        tap_node(reveal(choice))
        wait_for(t("pause.on"))

    def paused_nothing_is_read_or_sent(self):
        self.sending_by_itself()
        self.goes_by_itself("Before the pause")
        self.pause_choices()
        looks("pause-choices", self.pause_choices)
        tap_node(reveal(t("pause.open")))
        wait_for(t("pause.on"))
        wait_for(t("pause.noEnd"))
        self.wait_notification(t("notify.paused"))
        self.peer.forget()
        for number in range(3):
            self.stays_here(f"Copied while paused {number}")
        open_tab("history")
        wait_for("Before the pause")
        if any(n.text.startswith("Copied while paused") for n in read_nodes()):
            problem("Something copied while paused is in the history")

    def what_arrives_waits_in_the_history(self):
        self.peer.send(self.first)
        self.peer.send(self.second)
        self.peer.send(gradient_png(320, 200), "image")
        open_tab("history")
        wait_for(t("history.imageSize", width=320, height=200))
        marked = [n for n in read_nodes() if n.text.endswith(t("history.whilePaused"))]
        if len(marked) != 3:
            problem(f"{len(marked)} of 3 items carry the mark of the pause")
        screen("history-while-paused", "light")
        if clipboard() != "Copied while paused 2":
            problem("Something that arrived has replaced the clipboard")
        open_tab("home")
        wait_for(t("pause.kept.other", count=3))
        self.wait_notification(t("notify.cameWhilePaused.other", count=3))
        looks("home-paused", lambda: open_tab("home"))

    def a_tap_still_sends(self):
        copy_elsewhere("Sent with a tap while paused")
        open_tab("home")
        tap_node(reveal(t("send.action")))
        wait_for(t("send.result.sent"))
        expect_peer(self.peer, "Sent with a tap while paused", "Send button while paused")
        add_tile()
        copy_elsewhere("Sent with the tile while paused")
        tile("tile_ready")
        expect_peer(self.peer, "Sent with the tile while paused", "tile while paused")
        print("the tile and Android:", re.findall(r"ClipTile: (.*)", adb("logcat", "-d", "-s", "ClipTile").decode(errors="replace")) or "nothing unusual")
        wait_gone(t("quick_send_sent"))
        open_tab("history")
        self.peer.forget()
        tap_node(reveal(self.first))
        expect_peer(self.peer, self.first, "copied from the history while paused")

    def the_pause_outlives_the_app_and_the_phone(self):
        self.peer.forget()
        as_root()
        shell("input", "keyevent", "3")
        shell("kill", "-9", shell("pidof", APP).strip())
        time.sleep(3)
        launch()
        self.allow_log()
        wait_for(t("pause.on"), timeout=90)
        self.stays_here("Copied after the app was ended")
        open_tab("home")
        tap_node(reveal(t("sync.stop")))
        wait_for(t("pause.waitsOpen"), timeout=60)
        screen("home-stopped-while-paused", "light")
        tap_node(reveal(t("sync.start")))
        self.allow_log()
        wait_for(t("pause.on"), timeout=60)
        self.stays_here("Copied after sync was started again")
        # The phone itself, with sync starting by itself where Android lets it.
        open_tab("settings")
        tap_node(reveal(t("settings.advanced")))
        tap_node(reveal(t("settings.boot")))
        time.sleep(2)
        shell("cmd", "appops", "write-settings")  # Android keeps them for a while before it writes them down
        adb("reboot")
        time.sleep(15)
        adb("wait-for-device", timeout=180)
        end = time.time() + 240
        while shell("getprop", "sys.boot_completed").strip() != "1":
            if time.time() > end:
                fail("The phone did not start again")
            time.sleep(3)
        time.sleep(25)
        for key in ("224", "82"):  # wake up, unlock
            shell("input", "keyevent", key)
        time.sleep(3)
        print("sync started with the phone:", "notifee.core.ForegroundService" in services())
        self.stays_here("Copied after the phone was started again")
        launch()
        self.allow_log()
        wait_for(t("pause.on"), timeout=120)
        self.stays_here("Copied after the app was opened again")
        if SDK >= 33:
            # Sync that started with the phone may not read the log: Android asks only an app that is on the screen.
            open_tab("home")
            tap_node(reveal(t("sync.stop")))
            wait_for(t("pause.waitsOpen"), timeout=60)
            tap_node(reveal(t("sync.start")))
            self.allow_log()
            wait_for(t("pause.on"), timeout=60)
        self.peer.disconnect()
        self.peer.connect()

    def the_notification_ends_it(self):
        open_tab("home")
        wait_for(t("pause.linked"), timeout=60)
        copy_elsewhere("In the clipboard when the pause ends")
        shell("cmd", "statusbar", "expand-notifications")
        end = time.time() + 90
        while True:
            nodes = [n for n in read_nodes() if n.package == "com.android.systemui"]
            button = next((n for n in nodes if (n.text or n.label).lower() == t("pause.resume").lower()), None)
            if button:
                break
            if time.time() > end:
                screen("notifications", layout=False)
                fail("No button in the notification")
            # Below those of Google's apps, which miss their Play services here. Folded, the arrow beside it opens it.
            ours = next((n for n in nodes if n.kind == "TextView" and t("notify.paused") in n.text), None)
            arrows = [n for n in nodes if n.label in ("Expand", "Mở rộng") and ours and abs(n.center[1] - ours.center[1]) < 200]
            if arrows:
                tap_node(min(arrows, key=lambda n: abs(n.center[1] - ours.center[1])))
            else:
                scroll()
            time.sleep(1)
        screen("notification-paused", layout=False)
        tap_node(button)
        shell("cmd", "statusbar", "collapse")
        self.wait_notification(t("notify.syncOn"))
        time.sleep(5)
        if self.peer.has("In the clipboard when the pause ends"):
            problem("What was in the clipboard at the end of the pause was sent")
        self.goes_by_itself("Copied after the pause")
        self.peer.send("Back in the clipboard")
        time.sleep(3)
        if clipboard() != "Back in the clipboard":
            problem("After the pause nothing reaches the clipboard")
        open_tab("home")
        wait_for(t("sync.connected"))

    def a_pause_in_direct_mode(self):
        """The same without the server in between."""
        from peer import DirectPeer

        port = int(self.port) + 1
        open_tab("home")
        if find(read_nodes(), t("pause.resume")):  # the step before did not get that far
            tap(t("pause.resume"))
        self.sign_out()
        subprocess.run([SERVER, "start", "direct"], check=True)
        sign_in(f"10.0.2.2:{port}", self.password, t("sync.start"), timeout=90)
        computer = DirectPeer(f"http://localhost:{port}", "admin", self.password)
        computer.connect()
        try:
            tap(t("sync.start"))
            self.allow_log()
            wait_for(t("sync.directPeers.one"), timeout=90)
            if not computer.linked(20):
                fail("The computer has no direct connection to the phone")
            copy_elsewhere("Straight, before the pause")
            expect_peer(computer, "Straight, before the pause", "direct mode, by itself")
            self.choose_pause(t("pause.open"))
            copy_elsewhere("Straight, while paused")
            time.sleep(6)
            computer.send("Thẳng lúc tạm dừng")
            open_tab("history")
            wait_for("Thẳng lúc tạm dừng")
            if not any(n.text.endswith(t("history.whilePaused")) for n in read_nodes()):
                problem("No mark of the pause in direct mode")
            if clipboard() != "Straight, while paused":
                problem("Something that arrived straight has replaced the clipboard")
            if computer.has("Straight, while paused"):
                problem("Sent straight although sync is paused")
            open_tab("home")
            tap_node(reveal(t("send.action")))
            expect_peer(computer, "Straight, while paused", "a tap in direct mode while paused")
            tap_node(reveal(t("pause.resume")))
            scroll(down=False)  # The state stands at the top, and the button may have been further down.
            wait_for(t("sync.connected"))
        finally:
            computer.disconnect()

    @staticmethod
    def close_the_sheet():
        if any(n.part == "sheet" for n in read_nodes()):
            shell("input", "keyevent", "4")
            wait_until(lambda nodes: not any(n.part == "sheet" for n in nodes), "the sheet to go")

    def more_of(self, text_of_item):
        """Opens the sheet with what else can be done with an item."""
        row = reveal(text_of_item)
        dots = [n for n in read_nodes() if n.label == t("history.more")]
        tap_node(min(dots, key=lambda n: abs(n.center[1] - row.center[1])))

    link, clean = "https://example.com/bai?id=5&utm_source=zalo&fbclid=abc#cuoi", "https://example.com/bai?id=5#cuoi"

    def a_pause_of_five_minutes_begins(self):
        self.choose_pause(t("pause.minutes", count=5))
        self.pause_ends = time.time() + 300
        nodes = read_nodes()
        if not any(re.fullmatch(re.escape(t("pause.left", count=5)).replace(r"\{time\}", r"\d+:\d+.*"), n.text) for n in nodes):
            problem(f"The time that is left is not on the first tab: {[n.text for n in nodes if n.text]}")
        self.peer.forget()

    def a_link_is_cleaned(self):
        self.peer.send(self.link)
        open_tab("history")
        wait_for(self.link)

        def open_more():
            open_tab("history")
            self.more_of(self.link)
            reveal(t("history.cleanLink"))

        def open_cleaning():
            open_more()
            tap_node(reveal(t("history.cleanLink")))
            wait_for(t("clean.title"))

        open_more()
        looks("history-more", open_more)
        tap_node(reveal(t("history.cleanLink")))
        wait_for(t("clean.title"))
        for wanted in (self.link, "utm_source=zalo", "fbclid=abc", self.clean):
            if not find(read_nodes(), wanted):
                problem(f"Not shown before copying: {wanted}")
        looks("clean-link", open_cleaning)
        tap_node(reveal(t("clean.copy")))
        expect_peer(self.peer, self.clean, "the clean link")
        reveal(self.link)
        if clipboard() != self.clean:
            problem("The clean link is not in the clipboard")

    def snippets_are_written_and_copied(self):
        def open_draft():
            open_tab("history")  # leads back to what was being written
            wait_for("Loi chao")

        def fill_in():
            self.open_snippets()
            tap("Hen gap")
            enter("XYZ", "ABC-7")
            hide_keyboard()

        self.peer.send(self.first)
        open_tab("history")
        self.more_of(self.first)
        tap_node(reveal(t("history.toSnippet")))
        wait_for(t("snippets.newTitle"))
        enter(t("snippets.fieldTitle"), "Loi chao")
        check_keyboard()
        hide_keyboard()
        looks("snippet-editor", open_draft)
        tap_node(reveal(t("snippets.save")))
        wait_gone(t("snippets.newTitle"))
        tap(t("history.partSnippets"))
        wait_for("Loi chao")
        for title, value in (("Hen gap", "HG {XYZ} {time}, {{KHI}"), ("Dia chi", "05 DL")):
            tap(t("snippets.add"))
            enter(t("snippets.fieldTitle"), title)
            enter(t("snippets.fieldText"), value)
            check_keyboard()
            hide_keyboard()
            tap_node(reveal(t("snippets.save")))
            wait_for(title)
        looks("snippets", self.open_snippets)
        self.peer.forget()
        tap("Dia chi")
        expect_peer(self.peer, "05 DL", "a snippet")
        fill_in()
        wait_until(lambda nodes: any(re.fullmatch(r"HG ABC-7 \d\d:\d\d, \{KHI\}", n.text) for n in nodes), "the finished text")
        looks("snippet-fill", fill_in)
        tap_node(reveal(t("snippets.copyResult")))
        wait_gone(t("snippets.result"))
        if not re.fullmatch(r"HG ABC-7 \d\d:\d\d, \{KHI\}", clipboard()):
            problem("The finished text is not in the clipboard")

    def snippets(self):
        """Their titles from the top."""
        titles = {"Loi chao", "Hen gap", "Dia chi", "Dia chi moi"}
        # A snippet can be moved several times while its sheet is open. The list is behind it then.
        return [n.text for n in sorted(read_nodes(behind=True), key=lambda n: n.box[1]) if n.text in titles and n.part == "page"]

    def open_snippets(self):
        open_tab("history")
        tap(t("history.partSnippets"))
        wait_for(t("snippets.add"))
        time.sleep(1)

    def snippets_are_found_moved_and_changed(self):
        self.open_snippets()
        enter(t("history.search"), "duong nguyen")
        hide_keyboard()
        if self.snippets() != ["Loi chao"]:
            problem(f"Search without accents found {self.snippets()}")
        tap(t("history.clearSearch"))
        hide_keyboard()
        self.more_of("Dia chi")
        tap(t("snippets.down"))
        time.sleep(1)
        if self.snippets() != ["Hen gap", "Dia chi", "Loi chao"]:
            problem(f"Not in the new order: {self.snippets()}")
        tap(t("snippets.edit"))
        enter(t("snippets.fieldTitle"), "Dia chi moi")
        shell("input", "keyevent", "4")  # the keyboard
        shell("input", "keyevent", "4")
        wait_for(t("snippets.leaveTitle"))
        tap_dialog(t("snippets.stay"))
        tap_node(find_tab("home"))
        tap_node(find_tab("history"))
        wait_for("Dia chi moi")
        tap_node(reveal(t("snippets.save")))
        wait_for(t("snippets.saved"))

    def the_pause_runs_out_by_itself(self):
        self.stays_here("Copied late in the pause", 2)
        shell("input", "keyevent", "3")
        left = self.pause_ends - time.time()
        print(f"{left:.0f} seconds of the pause are left")
        if left < 0:
            problem("The steps took longer than the pause")
        time.sleep(max(0, left - 8))
        self.wait_notification(t("notify.pausedUntil").split("{")[0], 1)
        time.sleep(12)
        self.wait_notification(t("notify.syncOn"), 10)
        if self.peer.has("Copied late in the pause"):
            problem("What was copied during the pause was sent after it")
        self.goes_by_itself("Copied after five minutes")

    def snippets_survive_everything(self):
        as_root()
        kept = ["Hen gap", "Dia chi moi", "Loi chao"]
        self.open_snippets()
        if self.snippets() != kept:
            problem(f"Before: {self.snippets()}")
        # Not readable on the disk, and in a place of their own.
        print(shell("ls", "-l", f"{self.folder}/no_backup", f"{self.folder}/no_backup/snippets"))
        for needle in ("05 DL", "Loi chao", "{XYZ}", "ABC-7"):
            found = shell("grep", "-rlF", needle, self.folder).strip()
            if found:
                problem(f"Readable on the disk: {found}")
            if needle in check_log():
                problem("A snippet is in the log")
        tap(t("history.partHistory"))
        tap(t("history.clear"))
        wait_for(t("history.clearTitle"))
        tap_dialog(t("history.clear"))
        wait_for(t("history.emptyTitle"))
        self.open_snippets()
        if self.snippets() != kept:
            problem(f"After clearing the history: {self.snippets()}")
        # Without any room on the disk.
        tap(t("snippets.add"))
        enter(t("snippets.fieldText"), "KCC 123")
        hide_keyboard()
        # What is on the screen goes into memory meanwhile, which only root may do.
        global UI_FOLDER
        UI_FOLDER = "/dev"
        print("filling the disk:", shell("sh", "-c",
              "f=/data/local/tmp/fill; n=0; for size in 1048576 65536 4096 1024; do "
              "while dd if=/dev/zero of=$f.$n bs=$size count=1024 2>/dev/null; do n=$((n+1)); done; n=$((n+1)); done; df -k /data | tail -1", timeout=400).strip())
        try:
            tap_node(reveal(t("snippets.save")))
            wait_for(t("snippets.saveFailed"), t("snippets.saved"))
            screen("snippet-no-room", layout=False)
            if find(read_nodes(), t("snippets.saved")):
                print("note: there was still room for it")
            elif not find(read_nodes(), "KCC 123"):
                problem("The text that could not be saved is gone")
            shell("kill", "-9", shell("pidof", APP).strip())
        finally:
            shell("sh", "-c", "rm -f /data/local/tmp/fill.* /dev/ui.xml /dev/ui.txt")
            UI_FOLDER = "/data/local/tmp"
        time.sleep(3)
        launch()
        self.allow_log()
        wait_for(t("tab.history"), timeout=90)
        self.open_snippets()
        if self.snippets() != kept:
            problem(f"After a full disk: {self.snippets()}")
        installed = shell("pm", "path", APP).strip().split(":", 1)[1]
        shell("cp", installed, "/data/local/tmp/same.apk")
        shell("pm", "install", "-r", "/data/local/tmp/same.apk", timeout=120)
        launch()
        self.allow_log()
        wait_for(t("tab.history"), timeout=90)
        self.open_snippets()
        if self.snippets() != kept:
            problem(f"After an update: {self.snippets()}")
        self.more_of("Hen gap")
        tap(t("snippets.delete"))
        wait_for(t("snippets.deleteTitle"))
        tap_dialog(t("snippets.delete"))
        wait_gone("Hen gap")

    # The look (docs/v1/ui/LOOK.md): glass, sheets, large text, and the plain version.

    def glass_says(self, wanted):
        """What the app wrote down about its glass the last time that changed."""
        end = time.time() + 15
        while time.time() < end:
            said = re.findall(r"ClipLook: (.*)", adb("logcat", "-d", "-s", "ClipLook").decode(errors="replace"))
            if said and wanted in said[-1]:
                print("ok:", said[-1])
                return
            time.sleep(1)
        problem(f"The glass does not say {wanted!r}: {said[-1:]}")

    def fewer_effects_come_by_themselves_and_go(self):
        """The emulator draws without a graphics chip, which makes it a slow phone. And then the switch in the settings."""
        said = re.findall(r"ClipLook: (.*)", adb("logcat", "-d", "-s", "ClipLook").decode(errors="replace"))
        print("the glass so far:", said)
        if SDK >= 31 and "blurs" not in said[0]:
            problem(f"A phone that nobody knows yet begins without glass: {said}")
        self.movement("1")
        open_tab("settings")
        for number in range(30):
            scroll(down=number % 6 < 3)
            if find(read_nodes(), t("settings.fewerEffectsSlow")):
                break
        if SDK >= 31:
            self.glass_says("draws it slowly")
        reveal(t("settings.fewerEffectsSlow"))
        screen("look-effects-slow", "light")
        switch = lambda: next(n for n in read_nodes() if n.label == t("settings.fewerEffects"))
        for less, says in ((False, "blurs"), (True, "fewer effects were chosen")):
            tap_node(switch())
            wait_for(t("settings.fewerEffectsHelp"))
            if SDK >= 31:
                self.glass_says(says)
        screen("look-effects-less", "light")
        for name in ("home", "history", "settings"):
            open_tab(name)
        # It stays like that, also after the app has ended.
        shell("am", "force-stop", APP)
        launch()
        open_tab("history")
        screen("look-effects-less-history", "light")
        open_tab("settings")
        reveal(t("settings.fewerEffectsHelp"))
        tap_node(switch())
        if SDK >= 31:
            self.glass_says("blurs")
        self.movement("0")
        open_tab("home")

    def glass_whatever_the_phone_can_do(self):
        """Or the app would leave it out after a while, because the emulator is slow."""
        self.fewer_effects(False)

    def movement(self, on):
        for setting in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
            shell("settings", "put", "global", setting, on)

    def every_tab_on_a_small_phone(self):
        """320 dp wide, the narrowest phone that Android still wants apps to fit on."""
        global density
        usual = density
        density = 540
        shell("wm", "density", str(density))
        try:
            for size in (1.0, 1.3):
                font_scale(size)
                launch()
                for name in ("home", "history", "share", "settings"):
                    open_tab(name)
                    time.sleep(1)
                    at = f"look-{name}-320-{round(size * 100)}"
                    screen(at, "light")
                    if name in ("home", "settings"):
                        scroll()
                        screen(f"{at}-2", "light")
                    the_end_of_a_page_is_in_reach(at)
                open_tab("home")
                for _ in range(6):
                    scroll(down=False)
                tap_node(reveal(t("share.title")))
                wait_for(t("share.filesTitle"))
                screen(f"look-send-320-{round(size * 100)}", "light")
                shell("input", "keyevent", "4")
                open_tab("history")
                for _ in range(6):
                    scroll(down=False)
                tap_node(reveal(t("history.more")))
                wait_for(t("history.copy"))
                screen(f"look-sheet-320-{round(size * 100)}", "light")
                self.close_the_sheet()
        finally:
            font_scale(1.0)
            shell("wm", "density", "reset")
            density = usual
            time.sleep(3)
            launch()

    def the_first_tab_in_the_new_look(self):
        for number in range(12):
            self.peer.send(f"Mục thứ {number}: " + ["Mua sữa, trứng và bánh mì", "https://example.com/tin?utm_source=zalo", "Họp lúc 9 giờ 30 sáng thứ Hai, phòng tầng 3. Nhớ mang bản in báo cáo tháng 12 và danh sách khách mời."][number % 3])
            time.sleep(0.4)
        if SDK >= 31:
            self.glass_says("blurs")
        open_tab("home")
        screen("look-home", "light")
        reveal(t("home.latest"))
        for _ in range(3):
            scroll(down=False)
        scroll()
        screen("look-home-scrolled", "light")
        the_end_of_a_page_is_in_reach("home")
        screen("look-home-end", "light")
        tap_node(reveal(t("send.hintTitle")))
        wait_for(t("send.hintTile"))
        screen("look-sheet-hints", "light")
        shell("input", "keyevent", "4")
        wait_gone(t("send.hintTile"))
        wait_for(t("tab.history"))

    def sheets_close_in_every_way(self):
        open_tab("home")
        tap_node(reveal(t("pause.action")))
        wait_for(t("pause.choose"))
        screen("look-sheet-pause-light", "light")
        if find(read_nodes(), t("tab.history")):
            problem("The page behind a sheet can be reached")
        dark(True)
        screen("look-sheet-pause-dark", "dark")
        dark(False)
        shell("input", "keyevent", "4")
        wait_gone(t("pause.choose"))
        wait_for(t("sync.stop"))
        tap_node(reveal(t("pause.action")))
        wait_for(t("pause.choose"))
        shell("input", "tap", "540", "300")  # the darkened page
        wait_gone(t("pause.choose"))
        wait_for(t("sync.stop"))

    def the_history_in_the_new_look(self):
        open_tab("history")
        scroll()
        screen("look-history-scrolled-light", "light")
        dark(True)
        screen("look-history-scrolled-dark", "dark")
        dark(False)
        the_end_of_a_page_is_in_reach("history")
        for _ in range(4):
            scroll(down=False)
        dots = [n for n in read_nodes() if n.label == t("history.more")]
        tap_node(dots[1])
        wait_for(t("history.cleanLink"), t("history.toSnippet"))
        screen("look-sheet-item-light", "light")
        dark(True)
        screen("look-sheet-item-dark", "dark")
        dark(False)
        # With the sheet gone: everything behind it has to have changed its colours as well.
        self.close_the_sheet()
        dark(True)
        for _ in range(4):
            scroll(down=False)
        dark(False)
        screen("look-history-light-again", "light")
        dark(True)
        screen("look-history-dark-again", "dark")
        dark(False)
        tap_node([n for n in read_nodes() if n.label == t("history.more")][1])
        wait_for(t("history.cleanLink"), t("history.toSnippet"))
        turn(1)
        screen("look-sheet-item-turned")
        reveal(t("history.delete"))
        screen("look-sheet-item-turned-end")
        turn(0)
        tap_node(reveal(t("history.pin")))
        wait_for(t("history.recent"))
        screen("look-history-pinned", "light")
        tap(t("history.unpin"))

    def every_tab_at_twice_the_size(self):
        font_scale(2.0)
        for name in ("home", "history", "share", "settings"):
            open_tab(name)
            time.sleep(1)
            screen(f"look-{name}-200", "light")
            scroll()
            screen(f"look-{name}-200-2", "light")
            the_end_of_a_page_is_in_reach(f"{name}, 200%")
        open_tab("history")
        for _ in range(8):
            scroll(down=False)
        tap_node(reveal(t("history.more")))
        wait_for(t("history.copy"))
        screen("look-sheet-item-200", "light")
        reveal(t("history.delete"))
        screen("look-sheet-item-200-end", "light")
        shell("input", "keyevent", "4")
        wait_gone(t("history.copy"))
        font_scale(1.0)
        open_tab("settings")
        the_end_of_a_page_is_in_reach("settings")

    def the_other_pages_at_twice_the_size(self):
        self.peer.send(self.code)
        font_scale(2.0)
        open_tab("history")
        reveal(t("sensitive.kind.otp"))
        screen("look-hidden-200", "light")
        tap_node(reveal(t("sensitive.show")))
        reveal(t("sensitive.release"))
        if SDK >= 33:  # Before, Android gives no picture at all while a code is shown, see setScreenPrivate().
            screen("look-shown-200", "light")
        open_tab("home")
        tap_node(reveal(t("share.title")))
        wait_for(t("share.filesTitle"))
        screen("look-send-200", "light")
        reveal(t("links.make"))
        screen("look-send-200-2", "light")
        tap_node(reveal(t("links.title")))
        wait_for(t("common.back"))
        screen("look-links-200", "light")
        for name, wanted in (("sensitive", "sensitive.limits"), ("report", "report.open"), ("licences", "licences.title")):
            open_tab("settings")
            if name == "licences":
                shell("input", "keyevent", "4")  # from the page before
            found = reveal(t(wanted))
            if name != "sensitive":
                tap_node(found)
                time.sleep(4)
            screen(f"look-{name}-200", "light")
        shell("input", "keyevent", "4")
        font_scale(1.0)

    def the_glass_makes_room_for_the_battery(self):
        """In battery saver, and with text of high contrast, the same screens with a plain pane."""
        if SDK < 31:
            return
        open_tab("history")
        scroll()
        for what, on, off, says in (
                ("battery", (), ("settings put global low_power 0",), "battery saver"),
                ("contrast", ("settings put secure high_text_contrast_enabled 1",), ("settings put secure high_text_contrast_enabled 0",), "high contrast")):
            if what == "battery":
                self.battery_saver_on()
            for command in on:
                adb("shell", command)
            self.glass_says(says)
            time.sleep(3)
            theme = "dark" if what == "battery" else "light"  # Android makes the screens dark to save the battery.
            screen(f"look-plain-{what}", theme)
            tap_node(reveal(t("history.more")))
            wait_for(t("history.copy"))
            screen(f"look-plain-{what}-sheet", theme)
            shell("input", "keyevent", "4")
            for command in off:
                adb("shell", command)
            shell("dumpsys", "battery", "reset")
            self.glass_says("blurs")

    def words_on_glass_over_any_picture(self):
        """A white picture under dark glass and a black one under light glass, in a low window as in split screen."""
        if SDK < 33:  # Older versions do not say where the words are, see check_layout().
            return
        for name, value, is_dark in (("white", 255, True), ("black", 0, False)):
            width = 1700 + value % 2  # so that each has a name of its own
            self.peer.send(png(width, 1000, (b"\0" + bytes((value, value, value)) * width) * 1000), "image")
            self.ask_for_the_text(t("history.imageSize", width=width, height=1000))
            try:
                dark(is_dark)
                shell("wm", "size", "1080x900")
                time.sleep(4)
                with open(OUT / f"look-over-{name}.png", "wb") as image:
                    image.write(screen_bytes("-p"))
                found = contrast_of([n for n in read_nodes() if n.part == "tabs" and n.text])
                print(f"words of the tabs over a {name} picture:", found)
                if len(found) < 4 or min(found.values()) < 4.5:
                    problem(f"The tabs cannot be read well over a {name} picture: {found}")
            finally:
                shell("wm", "size", "reset")
                dark(False)
                time.sleep(3)
            self.leave_the_text()

    def the_glass_survives_all_that_android_does(self):
        """Screens that are made anew, other sizes, three buttons at the lower end, and all of it with a sheet open."""
        def is_whole(what):
            time.sleep(3)
            nodes = read_nodes()
            if not any(n.package == APP and n.text for n in nodes):
                problem(f"Nothing of the app is on the screen: {what}")
            print("ok:" if nodes else "-", what, re.findall(r"Activities:\s+\d+|ViewRootImpl:\s+\d+", shell("dumpsys", "meminfo", APP)))

        open_tab("home")
        tap_node(reveal(t("pause.action")))
        wait_for(t("pause.choose"))
        for turned in (1, 0):
            turn(turned)
            wait_for(t("pause.choose"))
        shell("wm", "size", "1080x1400")
        is_whole("a lower window")
        wait_for(t("pause.choose"))
        shell("wm", "size", "reset")
        time.sleep(3)
        self.close_the_sheet()
        normal = re.findall(r"\d+", shell("wm", "density"))[0]
        for size in ("560", normal, "560", normal):  # Android makes the screen anew for this.
            shell("wm", "density", size)
            is_whole(f"made anew at {size}")
        shell("wm", "density", "reset")
        as_root()
        shell("kill", "-10", shell("pidof", APP).strip())  # asks the app to throw away what nobody holds any more
        time.sleep(5)
        left = re.search(r"Activities:\s+(\d+)", shell("dumpsys", "meminfo", APP))
        print("screens that are still held:", left and left.group(1))
        if left and int(left.group(1)) > 2:
            problem(f"Screens from before are still there: {left.group(0)}")
        launch()
        open_tab("history")
        bars = "com.android.internal.systemui.navbar."
        # On some versions the emulator has the three buttons from the start.
        usual = re.findall(rf"(?m)^\[x\] ({re.escape(bars)}\w+)", shell("cmd", "overlay", "list")) or [bars + "threebutton"]
        try:
            shell("cmd", "overlay", "enable-exclusive", "--category", bars + "threebutton")
            time.sleep(5)
            launch()
            open_tab("history")
            screen("look-three-buttons", "light")
            turn(1)
            screen("look-three-buttons-turned")
            turn(0)
            tap_node(reveal(t("history.more")))
            wait_for(t("history.copy"))
            turn(1)
            screen("look-three-buttons-turned-sheet")
        finally:
            turn(0)
            self.close_the_sheet()
            shell("cmd", "overlay", "enable-exclusive", "--category", usual[0])
            time.sleep(5)
            launch()
        if SDK >= 31:
            self.glass_says("blurs")

    def the_sign_in_in_the_new_look(self):
        self.sign_out()
        for language, tag in (("en", "en-US"), ("vi", "vi-VN")) if SDK >= 33 else ():
            set_language(tag)
            wait_for(text(language, "login.title"), timeout=40)
            screen(f"look-login-{language}", "light")
        scroll()
        screen("look-login-form", "light")
        dark(True)
        screen("look-login-form-dark", "dark")
        dark(False)
        font_scale(2.0)
        wait_for(t("login.title"), timeout=40)
        screen("look-login-200", "light")
        the_end_of_a_page_is_in_reach("sign-in, 200%")
        font_scale(1.0)

    def measured(self, name, action):
        """What drawing costs here. The emulator draws without a graphics chip, so this is only good to compare."""
        shell("dumpsys", "gfxinfo", APP, "reset")
        action()
        time.sleep(1)
        report = shell("dumpsys", "gfxinfo", APP)
        values = {}
        for key, pattern in (("frames", r"Total frames rendered: (\d+)"), ("janky", r"Janky frames: (\d+ \([\d.]+%\))"), ("50%", r"\n50th percentile: (\d+)ms"),
                             ("90%", r"\n90th percentile: (\d+)ms"), ("95%", r"\n95th percentile: (\d+)ms"), ("99%", r"\n99th percentile: (\d+)ms"),
                             ("gpu 50%", r"50th gpu percentile: (\d+)ms"), ("gpu 95%", r"95th gpu percentile: (\d+)ms")):
            found = re.search(pattern, report)
            values[key] = found.group(1) if found else "-"
        # How that is divided for the last frames: the app's own work, which is the same on a phone, and the drawing.
        rows = [line.split(",") for line in shell("dumpsys", "gfxinfo", APP, "framestats").splitlines() if line.count(",") > 12]
        heads = next((row for row in rows if "IntendedVsync" in row), None)
        frames = [{head: int(value) for head, value in zip(heads, row) if value.strip().isdigit()} for row in rows if heads and row[0] == "0" and len(row) == len(heads)]
        for key, start, end in (("app ms", "HandleInputStart", "SyncQueued"), ("recording ms", "DrawStart", "SyncQueued"), ("drawing ms", "IssueDrawCommandsStart", "FrameCompleted"),
                                ("commands ms", "IssueDrawCommandsStart", "SwapBuffers"),
                                ("total ms", "IntendedVsync", "FrameCompleted")):
            spent = sorted((frame[end] - frame[start]) / 1e6 for frame in frames if start in frame and end in frame)
            values[key] = f"{spent[len(spent) // 2]:.1f} (90%: {spent[len(spent) * 9 // 10]:.1f})" if spent else "-"
        memory = shell("dumpsys", "meminfo", APP)
        for key, pattern in (("PSS MB", r"TOTAL PSS:\s+(\d+)"), ("Graphics MB", r"Graphics:\s+(\d+)"), ("Java MB", r"Java Heap:\s+(\d+)"), ("Native MB", r"Native Heap:\s+(\d+)")):
            found = re.search(pattern, memory)
            values[key] = round(int(found.group(1)) / 1024) if found else "-"
        print(f"MEASURED {name}:", ", ".join(f"{key} {value}" for key, value in values.items()), flush=True)

    def says_who_copied(self, name):
        """Android's preview of what was copied lies over the first tab and takes the taps meant for it."""
        seen = "ClipboardOverlay" in shell("dumpsys", "window", "windows")
        nodes = read_nodes()
        copied = [n.text for n in nodes if n.text in (t("history.copiedNotice"), t("history.copiedAndSent"))]
        print(f"{name}: Android shows a preview of what was copied: {seen}; the app says: {copied}")
        keyboard = "mInputShown=true" in shell("dumpsys", "input_method")
        bar = [n.text for n in nodes if n.part == "tabs" and n.text]
        print(f"{name}: keyboard {keyboard}, tabs {bar}, in the box: {[n.text or n.label for n in nodes if n.focused]}")
        if seen:
            print_screen()
            log = adb("logcat", "-d", "-t", "3000").decode(errors="replace").splitlines()
            print("\n".join(line[:240] for line in log if re.search(r"[Cc]lipboard|[Cc]lipCascade|ReactNativeJS", line))[-6000:])
            swipe_preview_away()

    def still_at_the_history(self, name):
        """A window of another app in front takes the taps, and then the figures say nothing. The app itself not answering is a fault."""
        nodes = read_nodes()
        if any(n.text.startswith("Mục số") and n.package == APP for n in nodes):
            return True
        front = " ".join(re.findall(r"mCurrentFocus=.*", shell("dumpsys", "window")))
        print(f"note: not at the history after {name}; in front: {front}")
        print_nodes(nodes)
        print_screen()
        log = adb("logcat", "-d", "-t", "4000").decode(errors="replace").splitlines()
        print("\n".join(line[:220] for line in log if re.search(r"ActivityTaskManager|WindowManager|ANR|clipcascade|ReactNative|AndroidRuntime|OpenGLRenderer|InputDispatcher", line))[-12000:])
        if f"{APP}/" in front:
            problem(f"The app does not answer: {name}")
        return False

    def measure_this_app(self, name):
        shell("setprop", "log.tag.ClipCascadeTime", "DEBUG")
        for setting in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
            shell("settings", "put", "global", setting, "1")
        shell("am", "force-stop", APP)
        launch()
        wait_for(t("tab.history"), timeout=90)
        wait_for(t("sync.connected"), timeout=90)
        time.sleep(5)
        places = {tab: find_tab(tab).center for tab in ("home", "history", "settings")}
        known = len(self.times("open the history"))

        def go(tab):
            shell("input", "tap", *map(str, places[tab]))
            time.sleep(1.2)

        def along():
            for _ in range(15):
                shell("input", "swipe", "540", "1700", "540", "500", "200")
                time.sleep(0.25)
            for _ in range(15):
                shell("input", "swipe", "540", "600", "540", "1800", "200")
                time.sleep(0.25)

        go("history")
        time.sleep(3)
        self.measured(f"{name}, warming up", along)
        for again in (1, 2):
            self.measured(f"{name}, scrolling 500 rows, {again}", along)
        self.says_who_copied(f"{name}, after scrolling")
        for again in (1, 2, 3):
            for _ in range(3):
                self.measured(f"{name}, changing tabs, {again}", lambda: [go(tab) for tab in ("home", "history", "settings", "history") * 3])
                if self.still_at_the_history(f"{name}, changing tabs, {again}"):
                    break
                launch()
                time.sleep(5)
                self.says_who_copied(f"{name}, back in the app")
        print(f"MEASURED {name}, opening the history, ms:", sorted(self.times("open the history")[known:]))
        go("home")
        time.sleep(4)
        self.measured(f"{name}, ten seconds of rest", lambda: time.sleep(10))

    def a_long_history(self):
        shell("input", "keyevent", "3")  # Android's tool cannot read a screen that changes all the time.
        for number in range(500):
            self.peer.send(f"Mục số {number}. " + "Đường Nguyễn Huệ gặp ở quán cà phê bên sông lúc chiều tà. " * (1 + number % 4))
            if number % 10 == 9:
                time.sleep(1)
        for attempt in range(6):
            time.sleep(60)
            try:
                open_tab("history")
                break
            except RuntimeError as error:
                print(f"note: still busy with the items: {error}")
                shell("input", "keyevent", "3")
        wait_until(lambda nodes: any(n.text.startswith("Mục số 499.") for n in nodes), "the newest item", 240)

    def every_idea_is_measured(self):
        """One app with a switch for each idea, see has() in Look.js."""
        self.fewer_effects(False)
        self.a_long_history()
        shell("setprop", "log.tag.ClipCascadeTime", "DEBUG")
        for setting in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
            shell("settings", "put", "global", setting, "1")
        ideas = os.environ["IDEAS"].split()
        now = str(OUT.parent / "now.apk")
        print(adb("pull", shell("pm", "path", APP).strip().split("package:", 1)[1].splitlines()[0], now, timeout=180).decode(errors="replace").strip()[-200:])
        for number, idea in enumerate(ideas):
            is_before = idea.startswith("before")
            if is_before or number and ideas[number - 1].startswith("before"):
                print(adb("install", "-r", "-d", os.environ["APK_BEFORE"] if is_before else now, timeout=180).decode(errors="replace").strip()[-200:])
            shell("setprop", "debug.clip.look", idea)
            shell("am", "force-stop", APP)
            launch()
            wait_for(t("tab.history"), timeout=90)
            wait_for(t("sync.connected"), timeout=90)
            time.sleep(3)
            places = {tab: find_tab(tab).center for tab in ("home", "history", "settings")}
            known = len(self.times("open the history"))
            told = {tab: len(self.times(f"change the tab to {tab}")) for tab in ("home", "history", "settings")}

            def go(tab):
                shell("input", "tap", *map(str, places[tab]))
                time.sleep(1.2)

            def along():
                for start, end in ((1700, 500), (600, 1800)):
                    for _ in range(12):
                        shell("input", "swipe", "540", str(start), "540", str(end), "200")
                        time.sleep(0.25)

            go("history")
            time.sleep(2)
            along()
            if not self.still_at_the_history(idea):
                continue
            if number < len(ideas) / 2:
                print(idea)
                print_screen()
            for again in (1, 2):
                self.measured(f"{idea} | scrolling {again}", along)
            go("home")
            for again in (1, 2):
                self.measured(f"{idea} | tabs {again}", lambda: [go(tab) for tab in ("history", "settings", "history", "home") * 2])
            print(f"MEASURED {idea} | opening the history, ms:", sorted(self.times("open the history")[known:]), flush=True)
            for tab in ():
                print(f"MEASURED {idea} | from the tap to {tab}, ms:", self.times(f"change the tab to {tab}")[told[tab]:], flush=True)

    def fewer_effects(self, less):
        """Chosen in the settings, so that the app does not decide by itself."""
        open_tab("settings")
        for _ in range(6):
            scroll(down=False)
        row = reveal(t("settings.fewerEffects"))
        switch = lambda: next(n for n in read_nodes() if n.label == t("settings.fewerEffects") and n.clickable)
        # Without a choice yet it may already stand where it is wanted.
        if switch().checked == less or not find(read_nodes(), t("settings.fewerEffectsHelp")):
            tap_node(switch())
            time.sleep(1)
        if switch().checked != less:
            tap_node(switch())
            time.sleep(1)
        if switch().checked != less:
            problem(f"The switch for fewer effects does not become {less}")
        open_tab("home")

    def scrolling_is_compared_with_the_app_before(self):
        """APKS: name=file, and ORDER: the names in turn. A name that ends in -less is the same app with fewer effects."""
        self.a_long_history()
        apks = dict(one.split("=", 1) for one in os.environ["APKS"].split())
        installed = None
        for name in os.environ["ORDER"].split():
            app = name.removesuffix("-less")
            if app != installed:
                print(adb("install", "-r", "-d", apks[app], timeout=180).decode(errors="replace").strip()[-200:])
                installed = app
            if app == "new":
                shell("am", "force-stop", APP)
                launch()
                wait_for(t("tab.settings"), timeout=90)
                self.fewer_effects(name != app)
            self.measure_this_app(name)

    def nothing_is_drawn_while_nothing_moves(self):
        """A screen that draws without a reason costs battery. Counted after everything has come to rest."""
        self.movement("1")
        for less in (False, True):
            self.fewer_effects(less)
            for name in ("home", "history", "share", "settings"):
                open_tab(name)
                time.sleep(6)
                shell("dumpsys", "gfxinfo", APP, "reset")
                time.sleep(12)
                frames = int(re.search(r"Total frames rendered: (\d+)", shell("dumpsys", "gfxinfo", APP)).group(1))
                print(f"frames in 12 seconds of rest on {name}, fewer effects {less}: {frames}")
                if frames > 2:  # The time of a copy can change once.
                    problem(f"{name} is drawn {frames} times while nothing moves")
        self.fewer_effects(False)
        self.movement("0")

    def battery_saver_on(self):
        """Android switches it off again while it still believes in the charger, so it is asked until it says yes."""
        for _ in range(4):
            shell("dumpsys", "battery", "unplug")
            time.sleep(2)
            shell("settings", "put", "global", "low_power", "0")
            shell("settings", "put", "global", "low_power", "1")
            time.sleep(3)
            said = re.findall(r"ClipLook: (.*)", adb("logcat", "-d", "-s", "ClipLook").decode(errors="replace"))
            states = re.findall(r"(?m)^\s*((?:Battery saver is currently|mPowerSave|mIsPowerSaveMode|mLowPowerModeEnabled|Enabled)\b.*)$",
                                shell("dumpsys", "power") + shell("dumpsys", "uimode"))
            print("battery saver, Android says:", states[:4], "the app says:", said[-1:])
            # Once Android says so there is no second try: then the app has to know it as well, see glass_says().
            if any(re.search(r"\bON\b|=\s*true\b", state) for state in states) or said and "battery saver" in said[-1]:
                return

    def every_tap_on_a_tab_arrives(self):
        """One after the other, also over a list that goes on behind the tabs."""
        places = {tab: find_tab(tab).center for tab in ("home", "history", "settings")}
        titles = {t("tab.home"): "home", t("history.title"): "history", t("settings.title"): "settings"}
        # From another page each time: the same one stays where it was scrolled to.
        for tab in ("settings", "home", "history", "settings", "history", "home") * 2:
            shell("input", "tap", *map(str, places[tab]))
            time.sleep(1.2)
            first = next((n.text or n.label for n in read_nodes() if n.package == APP and n.part == "page" and (n.text or n.label)), None)
            if titles.get(first) != tab:
                problem(f"After a tap on the tab {tab} the page begins with {first!r}")
        if "ClipboardOverlay" in shell("dumpsys", "window", "windows"):
            problem("Something was copied while only tabs were tapped")

    # The filter, undo, content that may be sensitive, and the file for reporting a fault (docs/v1/GROUP5.md).

    def history_files(self):
        return shell("ls", f"{self.folder}/no_backup/history").split()

    def only_some_of_the_history(self):
        note, pinned, link = "Mua sữa và bánh mì", "Số nhà 12 ngõ 5", "https://example.com/bai-viet"
        size = t("history.imageSize", width=90, height=60)
        for value in (note, pinned, link):
            self.peer.send(value)
        self.peer.send(gradient_png(90, 60), "image")
        open_tab("history")
        wait_for(size)
        tap_node(self.pin_button(pinned, "history.pin"))
        wait_until(lambda nodes: any(n.text.startswith(t("history.pinned")) for n in nodes), "the pin")
        shown = {"all": (note, pinned, link, size), "text": (note, pinned), "link": (link,), "image": (size,), "pinned": (pinned,)}
        for name in ("text", "link", "image", "pinned", "all"):
            tap(t(f"filter.{name}"))
            wait_until(lambda nodes: {one for one in shown["all"] if find(nodes, one)} == set(shown[name]), f"only {name}")
            print("ok: the filter", name)
        # Together with the search, and a way out of an empty result.
        tap(t("filter.image"))
        enter(t("history.search"), "sua")
        hide_keyboard()
        wait_for(t("filter.on", filter=t("filter.image")))

        def nothing_found():
            open_tab("history")  # For another size of text Android opens the screens anew, with everything shown.
            tap_node(reveal(t("filter.image")))
            enter(t("history.search"), "zzzz")
            hide_keyboard()
            reveal(t("filter.off"))

        nothing_found()
        looks("history-filter-empty", nothing_found)
        enter(t("history.search"), "sua")
        hide_keyboard()
        tap_node(reveal(t("filter.off")))
        reveal(note)
        tap_node(reveal(t("history.clearSearch")))
        hide_keyboard()
        # It is still chosen after a look at another tab.
        tap_node(reveal(t("filter.link")))
        open_tab("home")
        open_tab("history")
        wait_for(link)
        nodes = screen("history-filter", "light")
        print_screen()
        if find(nodes, note):
            problem("The filter was forgotten on the way to another tab")
        tap(t("filter.all"))
        wait_for(note)

    def delete(self, item):
        self.more_of(item)
        tap(t("history.delete"))

    def deleting_can_be_taken_back(self):
        # So that there is time to read the screen. Before Android 10 it stays at 8 seconds.
        shell("settings", "put", "secure", "accessibility_interactive_ui_timeout_ms", "30000")
        try:
            self.delete_and_take_back()
        finally:
            shell("settings", "put", "secure", "accessibility_interactive_ui_timeout_ms", "8000")

    def delete_and_take_back(self):
        pinned, long = "Số nhà 12 ngõ 5", "Biên bản " + "cuộc họp buổi sáng " * 90
        self.peer.send(long)
        open_tab("home")
        open_tab("history")  # The time is asked for when the list opens.
        wait_until(lambda nodes: any(n.text.startswith("Biên bản") for n in nodes), "the long text")
        as_root()
        kept = {name for name in self.history_files() if name.endswith(".txt")}
        before = [n.text for n in read_nodes() if n.text in (pinned, "Mua sữa và bánh mì")]
        self.delete(pinned)
        undo = wait_for(t("history.undo"))
        if SDK >= 29:
            nodes = screen("history-undo", "light")
            if find(nodes, pinned):
                problem("A deleted item is still in the list")
        tap_node(undo)
        wait_for(pinned)
        wait_gone(t("history.undo"))
        nodes = read_nodes()
        if [n.text for n in nodes if n.text in before] != before or not any(n.text.startswith(t("history.pinned")) for n in nodes):
            problem("An item that was brought back is not in its place, or not pinned any more")
        # Without that it goes for good, file and all.
        start = next(n.text for n in nodes if n.text.startswith("Biên bản"))
        self.delete(start)
        wait_for(t("history.undo"))
        if {name for name in self.history_files() if name.endswith(".txt")} != kept:
            problem("The file of a deleted item went before the time was over")
        print_screen()  # Here it does not matter that this can take longer than the line stays.
        wait_gone(t("history.undo"), timeout=45)
        gone = kept - set(self.history_files())
        if len(gone) != 1 or find(read_nodes(), start):
            problem(f"Not deleted after the time was over: {gone}")
        # Android ends the app while the line is there: it is deleted, and not back.
        self.delete(pinned)
        wait_for(t("history.undo"))
        shell("kill", "-9", shell("pidof", APP).strip())
        time.sleep(1)
        launch()
        open_tab("history")
        wait_for("Mua sữa và bánh mì", timeout=60)
        if find(read_nodes(), pinned) or find(read_nodes(), t("history.undo")):
            problem("What was deleted just before the app ended is back")
        print("ok: deleted also when the app ends meanwhile")
        open_tab("home")
        wait_for(t("sync.connected"), timeout=90)

    code, digits = "Mã OTP của bạn là 482913. Không chia sẻ cho ai.", "482913"

    def says_nothing(self, nodes, where):
        if any(self.digits in n.text + n.label for n in nodes):
            problem(f"The hidden code is on the screen: {where}")

    def what_may_be_sensitive_is_hidden(self):
        kind = t("sensitive.kind.otp")
        self.peer.send(self.code)
        open_tab("history")
        wait_for(kind)
        self.says_nothing(read_nodes(), "the history")
        if clipboard() != self.code:
            problem("A code from another device did not get to the clipboard")
        if not is_marked_for_android():
            problem("Android was not told that the code is sensitive")
        launch()

        def open_hidden():
            open_tab("history")
            if not find(read_nodes(), t("sensitive.release")):
                self.more_of(kind)
            wait_for(t("sensitive.release"))

        nodes = read_nodes()
        open_hidden()
        if find(read_nodes(), t("history.toSnippet")) or not any(t("sensitive.leaves.one").split(" 1 ")[0] in n.text for n in nodes):
            problem("A hidden item offers what would show it, or does not say when it goes")
        looks("history-hidden", open_hidden)
        dark(True)
        print_screen()
        dark(False)
        self.says_nothing(read_nodes(behind=True), "with its choices open")
        self.close_the_sheet()
        enter(t("history.search"), self.digits)
        hide_keyboard()
        wait_for(t("history.noMatchTitle"))
        enter(t("history.search"), "ma otp")
        hide_keyboard()
        wait_for(kind)
        tap(t("history.clearSearch"))
        hide_keyboard()

        # Shown, until the person leaves the app. Android's picture of it for the recent apps is empty.
        tap_node(reveal(t("sensitive.show")))
        wait_for(self.code)
        wait_for(t("sensitive.release"))  # right there, for an item that was marked by mistake
        shell("input", "keyevent", "3")
        time.sleep(3)
        # Straight from the app newer versions show its living window here; from Home it is the picture that they keep.
        shell("input", "keyevent", "187")
        time.sleep(3)
        self.says_nothing(read_nodes(), "the recent apps")
        print_screen()
        shell("input", "keyevent", "3")
        time.sleep(1)
        launch()
        wait_for(kind)
        self.says_nothing(read_nodes(), "after coming back")

        # Copied as always, and like any other item once the person has said so.
        self.peer.forget()
        tap(kind)
        wait_for(t("history.copiedAndSent"))
        expect_peer(self.peer, self.code, "the hidden code")
        open_hidden()
        tap(t("sensitive.release"))
        wait_for(self.code)
        self.peer.send("Ở giữa")
        wait_for("Ở giữa")
        copy_elsewhere(self.code)
        open_tab("home")
        tap_node(reveal(t("send.action")))
        wait_for(t("send.result.sent"))
        open_tab("history")
        wait_for(self.code)
        if find(read_nodes(), kind):
            problem("What the person called not sensitive was hidden again")

    def choose_for_sensitive(self, mode):
        open_tab("settings")
        tap_node(reveal(t(f"sensitive.mode.{mode}")))
        time.sleep(1)

    def nothing_sensitive_is_sent_or_kept(self):
        open_tab("settings")
        reveal(t("sensitive.limits"))
        screen("settings-sensitive", "light")
        print_screen()
        self.choose_for_sensitive("skip")
        try:
            self.with_nothing_sensitive("Your verification code is 571 204")
        finally:
            shell("cmd", "statusbar", "collapse")
            launch()
            self.choose_for_sensitive("hide")

    def with_nothing_sensitive(self, code):
        self.peer.forget()
        copy_elsewhere(code)
        if SDK < 29:  # There the app hears of every copy by itself.
            open_tab("home")
            wait_for(t("sensitive.notSentText"))
            screen("home-not-sent", "light")
            print_screen()
            self.wait_notification(t("sensitive.notSent"))
            if "571" in self.notification_of_sync():
                problem("The notification holds the code")
        add_tile()
        copy_elsewhere(code)
        tile("tile_ready")
        wait_for(t("quick_send_maybe_sensitive"))
        screen("tile-maybe-sensitive", layout=False)
        tap(t("quick_send_close"))
        open_tab("home")
        tap_node(reveal(t("send.action")))
        wait_for(t("sensitive.askText"))
        if self.peer.has(code):
            problem("Sent without asking although the person does not want that")
        tap_dialog(t("send.sensitiveConfirm"))
        wait_for(t("send.result.sent"))
        expect_peer(self.peer, code, "after a yes")
        open_tab("history")
        wait_for("Ở giữa")
        if any("571" in n.text for n in read_nodes()) or find(read_nodes(), t("sensitive.kind.otp")):
            problem("It was kept although the person does not want that")

    def it_leaves_after_ten_minutes_also_while_the_app_is_closed(self):
        kind, card = t("sensitive.kind.otp"), t("sensitive.kind.card")
        self.peer.send("Your verification code is 604 218")  # another one: what it has just sent is no news to the phone
        self.peer.send("4242 4242 4242 4242")
        open_tab("history")
        wait_for(card)
        wait_for(kind)
        tap_node(self.pin_button(card, "history.pin"))
        wait_until(lambda nodes: any(n.text.startswith(t("history.pinned")) for n in nodes), "the pin")
        time.sleep(2)
        shell("am", "force-stop", APP)
        as_root()
        shell("settings", "put", "global", "auto_time", "0")
        moved = time.time()
        try:
            shell("date", f"@{int(moved) + 11 * 60}")
            launch()
            open_tab("history")
            wait_for(card, timeout=60)
            nodes = read_nodes()
            if find(nodes, kind) or not find(nodes, "Ở giữa"):
                problem("After 11 minutes the code is still there, or something else went")
            print("ok: gone after the time, the pinned one stays")
        finally:
            shell("date", f"@{int(time.time())}")
            shell("settings", "put", "global", "auto_time", "1")
        open_tab("home")
        wait_for(t("sync.connected"), timeout=90)

    def a_file_for_reporting_a_fault(self):
        def open_report():
            open_tab("settings")
            if not find(read_nodes(), t("report.all")):
                tap_node(reveal(t("report.open")))
            wait_for(t("report.all"), timeout=40)

        open_report()
        report = next(n.text for n in read_nodes() if n.text.startswith("== "))
        print(report)
        for wanted in [t(f"report.part.{name}") for name in ("version", "system", "language", "settings", "connection", "errors", "permissions", "room", "log")]:
            if f"== {wanted}\n" not in report:
                problem(f"Not in the report: {wanted}")
        for secret in ("10.0.2.2", "admin", self.password, self.digits, "571", "604 218", "Ở giữa", shell("getprop", "ro.product.model").strip()):
            if secret in report:
                problem(f"In the report: {secret}")
        if "FileSharing: Connected" not in report:
            problem("The log of the app is not in the report")
        print_screen()
        looks("report", open_report)
        tap_node(reveal(t("report.share")))
        wait_until(lambda nodes: not any(n.package == APP for n in nodes), "the share sheet")
        time.sleep(2)
        if any(n.text == "ClipCascade" for n in screen("report-share", layout=False)):
            problem("The app offers to take its own report")
        shell("input", "keyevent", "4")
        wait_for(t("report.save"))

        def save():
            tap_node(reveal(t("report.save")))
            wait_until(lambda nodes: not any(n.package == APP for n in nodes), "the file picker")
            time.sleep(3)
            nodes = screen("report-save", layout=False)
            finger_tap(next((n for n in nodes if n.id == "button1"), None) or fail("No button to save with"))
            wait_for(t("report.saved"))

        if self.picks_or_skips(save):
            saved = adb("exec-out", "cat /sdcard/Download/ClipCascade-report*").decode(errors="replace")
            if "== " not in saved or self.digits in saved or "10.0.2.2" in saved:
                problem(f"The saved file is not the report: {saved[:300]!r}")
        open_tab("settings")
        shell("input", "keyevent", "4")
        wait_gone(t("report.all"))
        open_tab("home")

    def the_licences_are_there(self):
        def open_licences():
            open_tab("settings")
            if not find(read_nodes(), t("licences.source")):
                tap_node(reveal(t("licences.title")))
            wait_for(t("licences.source"), timeout=20)

        open_licences()
        wait_until(lambda nodes: any(n.text.startswith("ClipCascade ") and ", app for Android" in n.text for n in nodes),
                   "the beginning of the licences", timeout=20)
        shown = "\n".join(n.text for n in read_nodes())
        for wanted in ("https://github.com/Sathvik-Rao/ClipCascade", "https://github.com/Juliolayme/ClipSync/tree/"):
            if wanted not in shown:
                problem(f"Not at the beginning of the licences: {wanted}")
        looks("licences", open_licences)
        for _ in range(12):
            scroll()
        later = "\n".join(n.text for n in read_nodes())
        print(later[:1500])
        if len(later) < 200 or "app for Android" in later:
            problem("The licences do not move, or are empty further down")
        screen("licences-further-down", layout=False)
        open_tab("settings")
        shell("input", "keyevent", "4")
        wait_gone(t("licences.source"))
        open_tab("home")

    def the_same_in_english(self):
        if SDK < 33:
            print("NOT TESTED on this Android version: it has no language for each app")
            return
        self.peer.send("4242 4242 4242 4242")
        self.peer.send("https://example.com/english")
        time.sleep(3)
        swipe_preview_away()
        set_language("en-US")
        time.sleep(3)
        try:
            for name, place, wanted in (("history", "history", "sensitive.kind.card"), ("settings", "sensitive", "sensitive.limits"), ("settings", "report", "report.open")):
                if not find(read_nodes(), text("en", f"tab.{name}")):
                    launch()
                # While Android opens the screens anew in the other language, a tap can go to the ones before.
                # And Android's preview of what has just arrived lies over the tabs for a while.
                for attempt in range(4):
                    swipe_preview_away()
                    tap(text("en", f"tab.{name}"), timeout=60)
                    time.sleep(2)
                    nodes = read_nodes()
                    if find(nodes, text("en", f"{name}.title")):
                        break
                    print("note: the tab did not open, tapping once more")
                    if not any(n.package == APP for n in nodes):
                        shell("input", "keyevent", "4")
                        launch()
                reveal(text("en", wanted))
                screen(f"{place}-en", "light")
                print_screen()
            tap_node(reveal(text("en", "report.open")))
            wait_for(text("en", "report.all"), timeout=40)
            screen("report-en", "light")
            shell("input", "keyevent", "4")
        finally:
            set_language("vi-VN")
            time.sleep(3)

    def times(self, what):
        return [int(n) for n in re.findall(re.escape(what) + r": (\d+) ms", adb("logcat", "-d", "-s", "ClipCascadeTime").decode(errors="replace"))]

    def a_full_history_is_quick(self):
        """500 items: most short, a fifth of 1,500 and a fifth of 8,000 letters, and five very long ones."""
        shell("setprop", "log.tag.ClipCascadeTime", "DEBUG")
        shell("logcat", "-G", "16M")
        open_tab("home")
        wait_for(t("sync.connected"), timeout=90)
        words = "Đường Nguyễn Huệ gặp ở quán cà phê bên sông lúc chiều tà rồi về nhà sớm nhé ".split()
        started = time.time()
        # Before Android 12 an emulator also hands the clipboard to the computer it runs on (HostClipboardMonitor),
        # and stops for good at a text of 40 kB. A phone has no such thing.
        longest = 200_000 if SDK >= 31 else 8000
        for number in range(505):
            size = longest if number % 101 == 50 else 8000 if number % 5 == 0 else 1500 if number % 5 == 1 else 60
            body = f"Mục số {number}. "
            while len(body) < size:
                body += words[(len(body) + number) % len(words)] + " "
            self.peer.send(body + ("kim cương" if number % 50 == 0 else "") + f" hết {number}")
            # The server ends a connection that takes more than 1 MiB to catch up, and nobody copies this fast.
            if number % 10 == 9 or size > 10_000:
                limit = time.time() + 60
                while len(self.times("add an item")) <= number:
                    if time.time() > limit:
                        fail(f"{len(self.times('add an item'))} of {number + 1} items were added")
                    time.sleep(0.3)
        end = time.time() + 180
        while not any(n.text.startswith("Mục số 504.") for n in read_nodes()):
            if time.time() > end:
                fail(f"{len(self.times('add an item'))} items were added, {len(shell('ls', self.folder + '/no_backup/history').split())} files")
            open_tab("history")
            time.sleep(3)
        print(f"505 items took {time.time() - started:.0f} s")
        added = self.times("add an item")
        print("adding an item, the last 50:", sorted(added[-50:]))
        for start in ("cold", "warm", "warm"):
            if start == "cold":
                shell("am", "force-stop", APP)
                launch()
                self.allow_log()
                wait_for(t("tab.history"), timeout=90)
                time.sleep(5)
            open_tab("home")
            time.sleep(1)
            before = len(self.times("open the history"))
            open_tab("history")
            wait_until(lambda nodes: any(n.text.startswith("Mục số 504.") for n in nodes), "the newest item")
            time.sleep(1)
            print(f"opening ({start}):", self.times("open the history")[before:])
        print(re.findall(r"open the history: .*", adb("logcat", "-d", "-s", "ClipCascadeTime").decode(errors="replace"))[-1:])
        time.sleep(6)
        for query, wanted in (("kim cuong", "Mục số 500."), ("het 77", "Mục số 77."), ("zzzz", None)):
            before = len(self.times("search")), len(self.times("look through long texts"))
            enter(t("history.search"), query)
            wait_until(lambda nodes: find(nodes, t("history.noMatchTitle")) if wanted is None
                       else any(n.text.startswith(wanted) for n in nodes), f"what was found for {query}")
            time.sleep(1)
            print(f"search {query!r}: letters {self.times('search')[before[0]:]}, long texts {self.times('look through long texts')[before[1]:]}")
        hide_keyboard()
        opened, searched, looked = (self.times(what) for what in ("open the history", "search", "look through long texts"))
        for what, values, limit in (("opening", opened, 300), ("a search", searched, 150), ("long texts", looked, 150)):
            if not values or sorted(values)[len(values) // 2] > limit:
                problem(f"Too slow or not measured, {what}: {values}, limit {limit} ms")

    # What each part of the walk does, in this order. The first step is needed
    # for all others.
    @staticmethod
    def in_both_languages(name, tab_name, key):
        """A picture of one state in English and Vietnamese. Android opens the screens anew for each."""
        for language, tag in (("en", "en-US"), ("vi", "vi-VN")):
            set_language(tag)
            time.sleep(3)
            tap(text(language, f"tab.{tab_name}"), timeout=60)
            reveal(text(language, key))
            screen(f"{name}-{language}", "light")

    def answers_about_versions_that_cannot_be_used(self):
        """With a stand-in for version.json, and an APK that asks there. See version_page.py."""
        from version_page import VersionPage

        self.page = VersionPage()
        open_tab("settings")
        for mode in ("html", "redirect", "large", "endless", "missing"):
            self.page.mode, asked = mode, self.page.asked
            tap_node(reveal(t("update.check")))
            wait_until(lambda nodes: self.page.asked > asked and find(nodes, t("update.failed")), f"an answer to {mode}", 40)
            print(f"{mode}: asked {self.page.asked - asked} times, {self.page.elsewhere} times elsewhere, {self.page.sent} bytes sent")
            if self.page.asked - asked != 1:
                problem(f"One tap asked {self.page.asked - asked} times ({mode})")
            time.sleep(1)
            if self.page.sent > 20 << 20:
                problem(f"The app went on taking an answer that is too large ({mode}): {self.page.sent} bytes")
        self.in_both_languages("update-failed", "settings", "update.failed")

    def start_again(self):
        """A new start of the app, which asks once."""
        asked = self.page.asked
        shell("am", "force-stop", APP)
        launch()
        wait_until(lambda nodes: self.page.asked > asked and find(nodes, t("tab.settings")), "the question after the start", 90)
        open_tab("home")
        time.sleep(3)
        return bool(find(read_nodes(), t("update.skip")))

    def a_newer_version(self):
        self.page.says("9.9.9", notes={"vi": "Gửi cả thư mục. Mạng đứt thì tự gửi tiếp từ chỗ dừng.", "en": "Send whole folders."})
        open_tab("settings")
        tap_node(reveal(t("update.check")))
        reveal(t("update.title", version="9.9.9"))
        self.in_both_languages("update-new-settings", "settings", "update.check")
        open_tab("home")
        reveal(t("update.skip"))
        nodes = screen("update-home-vi-light", "light")
        for wanted in (t("update.title", version="9.9.9"), t("update.open"), t("update.later"), "Gửi cả thư mục. Mạng đứt thì tự gửi tiếp từ chỗ dừng."):
            if not find(nodes, wanted):
                problem(f"Not on the first tab: {wanted}")
        dark(True)
        screen("update-home-vi-dark", "dark")
        dark(False)
        self.in_both_languages("update-new-home", "home", "update.skip")
        tap_node(reveal(t("update.open")))
        time.sleep(4)
        focus = re.search(r"mCurrentFocus=.*", shell("dumpsys", "window"))
        print("after opening the page:", focus and focus.group(0))
        if focus and APP in focus.group(0) and not find(read_nodes(), t("update.openFailed")):
            problem("Nothing opened, and the app does not say so")
        launch()

    def later_and_skipping_are_kept_over_a_restart(self):
        open_tab("home")
        tap_node(reveal(t("update.later")))
        wait_gone(t("update.skip"))
        if self.start_again():
            problem("The notice came back right after \"later\"")
        self.page.says("9.9.10")
        if not self.start_again():
            fail("No notice of the next version")
        tap_node(reveal(t("update.skip")))
        wait_gone(t("update.skip"))
        if self.start_again():
            problem("A skipped version came back after a restart")
        self.page.says("1.0.0")
        open_tab("settings")
        tap_node(reveal(t("update.check")))
        reveal(t("update.latest"))
        self.in_both_languages("update-latest", "settings", "update.latest")

    def turned_off_nothing_is_asked(self):
        open_tab("settings")
        tap_node(reveal(t("settings.notifyUpdates")))
        time.sleep(2)
        asked = self.page.asked
        shell("am", "force-stop", APP)
        launch()
        wait_for(t("tab.settings"), timeout=90)
        time.sleep(8)
        if self.page.asked != asked:
            problem("The app asked with the setting off")

    # An account with a key of its own (docs/v1/KEYS.md). `name` moves; "admin" stays as it is.

    name = "lan"
    passwords = {"before": "matkhau-cu-9173", "moved": "cau-tra-va-gio-4826",
                 "elsewhere": "Mưa rơi ở Đà Lạt 27", "replaced": "bay-con-vit-qua-duong-5"}

    def at(self, port=None):
        return f"10.0.2.2:{port or self.port}"

    def sign_in_as(self, name, password, *expected, port=None, timeout=90):
        """Until sync is on again."""
        if not find(read_nodes(), t("login.title")):
            launch()
        wait_for(t("login.title"), timeout=60)
        wanted, wrong = expected or (t("sync.start"), t("sync.connected")), t("login.error.credentials")
        shown = sign_in(self.at(port), password, *wanted, wrong, name=name, timeout=timeout)
        if shown.text == wrong and password in self.passwords.values():  # those are written above anyway
            # A slow emulator can mix up letters, which nobody sees in a password. Shown, they are all compared.
            print("note: the server refused what was typed, typing it once more where it can be read")
            tap_node(reveal(t("login.show")))
            shown = sign_in(self.at(port), password, *wanted, name=name, timeout=timeout)
        if not expected:
            if shown.text == t("sync.start") or shown.label == t("sync.start"):
                tap(t("sync.start"))
            self.is_connected()

    def is_connected(self, timeout=90):
        """The first time Android asks whether the app may send notifications."""
        if wait_for("Allow", t("sync.connected"), timeout=timeout).text == "Allow":
            tap("Allow")
            wait_for(t("sync.connected"), timeout=60)

    def key_device(self, password):
        from key_peer import KeyPeer

        device = KeyPeer(f"http://localhost:{self.port}", self.name, self.passwords[password])
        self.not_to_be_found.update(device.secrets())
        return device

    def both_ways(self, device, there, back):
        open_tab("history")
        device.send(there)
        wait_for(there)
        copy_elsewhere(back)
        open_tab("home")
        tap_node(reveal(t("send.action")))
        wait_for(t("send.result.sent"))
        expect_peer(device, back, "from the phone")

    def saved_key_name(self):
        """The name of the key is kept encrypted, but the notes have it too."""
        note = json.loads(self.saved("accountNotes")).get(self.name) if self.saved("accountKeyId") else None
        return note and list(note["keys"].values())[-1]

    def one_look(self, name, again):
        """Older versions have no dark mode to switch on, and the tools here cannot measure there."""
        if SDK >= 30:
            looks(name, again)
        else:
            screen(name)

    def server_database(self, *, keep=None, bring_back=None):
        """The files of the server while it is stopped, as a backup would take them."""
        folder = Path(SERVER).parent
        stop_server()
        if keep:
            shutil.copytree(folder / "database", folder / keep)
        if bring_back:
            shutil.rmtree(folder / "database")
            shutil.copytree(folder / bring_back, folder / "database")
        start_server()

    def signed_out_by_the_server(self):
        open_tab("home")
        wait_for(t("sync.detail.signInExpired"), t("sync.detail.accountChanged"), timeout=120)
        tap_node(reveal(t("sync.signInAgain")))
        wait_for(t("login.title"), timeout=40)

    def an_account_from_before_syncs_as_before(self):
        from key_peer import Account, keys
        from peer import Peer

        self.not_to_be_found = {keys.fast_form(password) for password in self.passwords.values()} | {*self.passwords.values(), self.password}
        admin = Account(f"http://localhost:{self.port}")
        admin.sign_in("admin", keys.fast_form(self.password))
        admin.add_user(self.name, self.passwords["before"])
        if admin.parameters(self.name) != {"v": 1}:
            fail("The new account is not one of the older kind")
        self.peer = Peer(f"http://localhost:{self.port}", self.name, self.passwords["before"])
        self.peer.connect()
        if SDK < 29:
            self.may_save()
        send_sign_in(self.at(), self.passwords["before"], t("login.olderWayTitle"), name=self.name)
        screen("keys-older-way-question", layout=False)
        tap_dialog(t("common.cancel"))
        wait_gone(t("login.olderWayTitle"))
        wait_for(t("login.title"))
        self.sign_in_as(self.name, self.passwords["before"])
        self.both_ways(self.peer, "Theo cách cũ, từ máy tính", "The older way, from the phone")
        self.peer.send("Dạng cũ nhất", legacy=True)
        open_tab("history")
        wait_for("Dạng cũ nhất")
        open_tab("home")
        reveal(t("account.line"))
        screen("keys-line-vi-light", "light")
        open_tab("settings")
        reveal(t("account.older"))
        as_root()
        if not self.saved("hashed_password") or self.saved("accountKey") or self.saved("accountKeyId"):
            problem("The older login is not kept as before")

    def open_form(self):
        if find(read_nodes(), t("newKey.title")):  # because the step before did not get to its end
            tap_node(reveal(t("newKey.later")))
        open_tab("home")
        tap_node(reveal(t("account.line")))
        wait_for(t("newKey.title"))

    def the_form_for_the_new_key(self):
        self.open_form()
        self.one_look("keys-form", self.open_form_again)
        if SDK >= 33:
            set_language("en-US")  # The form stays open.
            wait_for(text("en", "newKey.title"), timeout=60)
            screen("keys-form-en", "light")
            set_language("vi-VN")
            wait_for(t("newKey.title"), timeout=60)
        tap_node(reveal(t("newKey.make")))
        wait_for(t("newKey.made"))
        # Nothing here prints the password that is on the screen now.
        boxes = [n.text for n in read_nodes() if n.kind == "EditText" and re.fullmatch("[a-hjkmnp-z2-9]{16}", n.text)]
        if not boxes or len(set(boxes)) != 1:
            problem("The password that the app has made is not on the screen to write down")
        tap_node(reveal(t("login.hide")))
        reveal(t("newKey.made"))
        screen("keys-form-made", "light")
        tap_node(reveal(t("newKey.later")))
        wait_for(t("account.line"))

    def open_form_again(self):
        if not find(read_nodes(), t("newKey.title")):
            self.open_form()

    def fill_form(self, *values):
        for label, value in zip(("newKey.current", "newKey.next", "newKey.repeated"), values):
            if value is not None:
                enter(t(label), value)
        hide_keyboard()
        tap_node(reveal(t("newKey.action")))

    def the_form_says_what_is_wrong(self):
        from key_peer import keys

        common = next(word for word in keys.COMMON_PASSWORDS.read_text(encoding="utf-8").split("\n") if len(word) > 9 and word.isalnum())
        before, moved = self.passwords["before"], self.passwords["moved"]
        self.open_form()
        for values, wrong in (((None, moved, moved), "missing"), ((before, "ngan-qua", "ngan-qua"), "short"), ((None, common, common), "common"),
                              ((None, before, before), "same"), ((None, moved, moved + "x"), "different"),
                              ((before + "x", None, moved), "wrong")):
            self.fill_form(*values)
            error = t(f"newKey.error.{wrong}")
            if wrong == "wrong" and wait_for(t("newKey.making"), error, timeout=90).text == t("newKey.making"):
                screen("keys-making", layout=False)
            wait_for(error, timeout=90)
            print("ok:", t(f"newKey.error.{wrong}"))
            if wrong in ("different", "wrong"):
                screen(f"keys-form-{wrong}", "light")
        if self.peer.account_answers() != {"v": 1, "keyId": None}:
            problem("A form that was refused has changed the account")
        tap_node(reveal(t("newKey.later")))

    def the_account_changes_to_the_new_key(self):
        self.server_database(keep="before-the-change")
        open_tab("home")
        self.is_connected(timeout=120)
        self.open_form()
        started = time.time()
        self.fill_form(self.passwords["before"], self.passwords["moved"], self.passwords["moved"])
        wait_for(t("newKey.done"), timeout=90)  # there for some seconds only
        print(f"done {time.time() - started:.0f} s after filling the form began")
        self.is_connected()
        screen("keys-done-vi-light", "light", layout=False)  # the notice lies over the page for a moment
        if find(read_nodes(), t("account.line")):
            problem("The line is still there after the change")
        as_root()
        if self.saved("hashed_password") or not self.saved("accountKeyId") or not str(self.saved("accountKey")).startswith("keystore:v1:"):
            problem("The new login is not kept as it should be")
        print("notes:", self.saved("accountNotes"))
        if self.peer.account_answers():
            problem("The other device is still signed in after the change")
        self.peer = self.key_device("moved")
        if keys_name(self.peer) != self.saved_key_name():
            problem("The phone and the second device have different keys")

    def both_ways_with_a_second_device_of_the_new_kind(self):
        self.peer.connect()
        self.both_ways(self.peer, "Khóa mới: Đường Nguyễn Huệ", "With the new key, from the phone")
        # Files wait only until something newer is copied, so they come before the image.
        self.peer.send({"ghi chú.txt": b"hello"}, "files")
        wait_for(t("files.available.one"))
        open_tab("history")
        self.peer.send(gradient_png(320, 200), "image")
        size = t("history.imageSize", width=320, height=200)
        wait_for(size)
        tap(size)
        if not self.peer.wait_for_image():
            problem("The image from the history did not reach the other device")
        time.sleep(2)  # until Android shows its preview, which open_tab swipes away
        if self.peer.dropped:
            problem(f"The second device could not take everything: {self.peer.dropped}")

    @staticmethod
    def left_out():
        """What the app says it has left out on its connections, without content: {why: how often}"""
        found = {}
        for why in re.findall(r"A packet was left out \((\w+), ", adb("logcat", "-d", "-s", "ReactNativeJS").decode(errors="replace")):
            found[why] = found.get(why, 0) + 1
        return found

    def recorded_packets_are_dropped(self):
        older_text, newer_text = "Chữ cũ hơn", "Chữ mới hơn"
        before = self.left_out()
        self.peer.send(older_text)
        older = self.peer.last_packet
        open_tab("history")
        wait_for(older_text)
        self.peer.send(newer_text)
        wait_for(newer_text)
        self.peer.last_packet = older
        self.peer.send_again()
        self.peer.send_readable("Ai cũng đọc được")
        kind, size, packet, receivers = older
        self.peer.last_packet = kind, size, packet[:25] + bytes([packet[25] ^ 1]) + packet[26:], receivers  # as if by another sender
        self.peer.send_again()
        time.sleep(4)
        nodes = read_nodes()
        after = self.left_out()
        new = {why: count - before.get(why, 0) for why, count in after.items() if count != before.get(why, 0)}
        print("left out:", new)
        if new != {"old": 1, "changed": 1}:
            problem(f"The phone left out {new}")
        if find(nodes, "Ai cũng đọc được"):
            problem("The phone took something readable")
        if find(nodes, older_text).box[1] < find(nodes, newer_text).box[1]:
            print_nodes(nodes)
            problem("A recorded packet is on top of a newer text")
        if (there := clipboard()) != newer_text:
            problem(f"On the clipboard is not the newer text but {there!r}")

    def what_nobody_should_take_is_dropped(self):
        self.recorded_packets_are_dropped()
        open_tab("home")
        if find(read_nodes(), t("account.otherKey")):
            problem("The app speaks of another key too early")
        self.peer.send("Bằng khóa khác", with_key=os.urandom(32))
        reveal(t("account.otherKey"))
        screen("keys-other-key", "light")
        self.both_ways(self.peer, "Vẫn đồng bộ tiếp", "Still in sync")

    def files_with_sealed_messages(self):
        """The server's part for files is a stand-in here, everything else the real one."""
        from key_peer import KeyComputer

        self.sign_out()
        port = int(self.port) + 2
        computer = KeyComputer(port, int(self.port), self.peer.key)
        self.sign_in_as(self.name, self.passwords["moved"], port=port)
        for relay in (False, True):
            result = computer.send([("ảnh khóa mới.png", gradient_png(320, 200)), ("lời nhắn.txt", b"one")], relay=relay)
            if result != "saved":
                fail(f"The phone did not take the files: {result}")
        reveal(t("files.saved.other", count=2, folder=t("share.downloads")))
        print("ok: files with sealed messages, directly and through the server")
        self.sign_out()
        self.sign_in_as(self.name, self.passwords["moved"])

    def files_that_the_server_keeps(self):
        """For this phone, and for a computer that is off (docs/v1/HELD.md)."""
        from held_peer import HeldComputer

        login = self.key_device("moved")
        away = HeldComputer(self.port, login.config, login.key, "Máy tính đang tắt")
        parcel = away.send({"từ máy chủ.txt": b"kept"}, away.phone()["id"], "từ máy chủ.txt")
        wait_until(lambda nodes: away.state(parcel) == "saved", "the file to arrive", 60)
        if adb("exec-out", f"cat '{self.downloads}/từ máy chủ.txt'") != b"kept":
            problem("The file is not what was sent")
        self.open_saved("từ máy chủ.txt")
        wait_for(t("share.offTitle"), timeout=60)
        tap_node(reveal(t("share.sendTo", device=f"{away.name} (Linux)")))
        wait_for(t("share.phase.held", device=away.name, hours=24), timeout=60)
        taken = away.take()
        # Before Android 10 the address this walk shares a file by says nothing about its name.
        if [files for _, files in taken] != [{"từ máy chủ.txt" if SDK >= 29 else taken[0][0]["name"]: b"kept"}]:
            fail(f"The computer got something else: {taken}")
        wait_for(t("share.heldTaken", device=away.name))
        open_tab("home")

    def the_login_survives_the_end_of_the_app(self):
        shell("input", "keyevent", "3")
        shell("am", "force-stop", APP)
        time.sleep(2)
        launch()
        self.is_connected()
        self.both_ways(self.peer, "Sau khi mở lại", "After opening it again")
        if find(read_nodes(), t("account.otherKey")):
            problem("The word about another key is still there on a new connection")

    def the_login_survives_an_update_or_a_new_start_of_the_phone(self):
        if SDK >= 30:
            self.sync_goes_on_after_an_update()
            self.both_ways(self.peer, "Sau khi cập nhật", "After the update")
            return
        self.start_the_phone_again()
        time.sleep(40)
        if "Not allowed to start after BOOT_COMPLETED" in adb("logcat", "-d", "-s", "BootReceiver").decode(errors="replace"):
            # Android 8 to 11 can say no to any app here, also with the older login. This is what would have started.
            print("note: Android did not let the app start by itself, starting the same thing by hand")
            as_root()
            print(shell("am", "startservice", "-n", f"{APP}/.HeadlessTaskService", "--es", "event", "BOOT_COMPLETED").strip())
        try:
            print("a connection with a name after the start:", len(self.peer.wait_receivers(120)))
        except RuntimeError:
            self.what_the_app_did()
            raise
        self.peer.send("Sau khi khởi động lại")
        for key in ("224", "82"):  # wake up, unlock
            shell("input", "keyevent", key)
        time.sleep(3)
        if not self.waits_on_the_clipboard("Sau khi khởi động lại"):
            problem("What was sent after the start of the phone is not on its clipboard")
        launch()
        self.is_connected()
        self.both_ways(self.peer, "Đã mở app sau khi khởi động", "After the start of the phone")

    starts_with_the_phone = False

    def start_the_phone_again(self):
        """Nobody opens the app afterwards."""
        if not self.starts_with_the_phone:
            open_tab("settings")
            tap_node(reveal(t("settings.advanced")))
            tap_node(reveal(t("settings.boot")))
            # Without this Android lets no app start by itself then, whatever kind of login it has.
            print(shell("dumpsys", "deviceidle", "whitelist", f"+{APP}").strip())
            time.sleep(10)  # Android writes this down a while later.
            self.starts_with_the_phone = True
        shell("cmd", "appops", "write-settings")
        adb("reboot")
        time.sleep(15)
        adb("wait-for-device", timeout=180)
        end = time.time() + 240
        while shell("getprop", "sys.boot_completed").strip() != "1":
            if time.time() > end:
                fail("The phone did not start again")
            time.sleep(3)

    def what_the_app_did(self):
        services()
        print("processes:", shell("pidof", APP).strip())
        lines = adb("logcat", "-d").decode(errors="replace").splitlines()
        print("\n".join([line[:250] for line in lines if re.search(r"clipcascade|ReactNative|BootReceiver|AndroidRuntime|AccountKey|FileSharing|HomeServer|HeadlessJs", line)][-120:]))

    @staticmethod
    def waits_on_the_clipboard(value, timeout=20):
        end = time.time() + timeout
        while clipboard() != value:
            if time.time() > end:
                return False
            time.sleep(1)
        return True

    def the_key_is_another_one_all_of_a_sudden(self):
        """As when the app ends after the server has changed the key and before the phone has written it down."""
        as_root()
        rewrite_saved("accountKeyId", "AAAAAAAAAAA")
        launch()
        wait_for(t("sync.detail.accountChanged"), timeout=90)
        self.one_look("keys-sign-in-again", lambda: (open_tab("home"), wait_for(t("sync.detail.accountChanged"), timeout=90)))
        self.peer.received.clear()
        copy_elsewhere("Must stay here")
        open_tab("home")
        time.sleep(3)
        if self.peer.has("Must stay here") or self.peer.receivers():
            problem("The phone is connected although the key is another one")
        self.signed_out_by_the_server()
        self.sign_in_as(self.name, self.passwords["moved"])
        self.both_ways(self.peer, "Đăng nhập lại rồi", "Signed in again")

    def the_password_is_changed_on_another_device(self):
        self.server_database(keep="with-the-first-key")
        self.peer.disconnect()
        first_key = self.peer.key
        self.peer.change_password(self.passwords["elsewhere"])
        self.signed_out_by_the_server()
        if self.saved("accountKey"):
            problem("The key is still kept after the login has ended")
        # Letters with accents, so this also compares how Android and the reference work out the key.
        self.sign_in_as(self.name, self.passwords["elsewhere"])
        self.peer = self.key_device("elsewhere")
        if self.peer.key == first_key or keys_name(self.peer) != self.saved_key_name():
            problem("The new password did not bring a new key for both")
        self.peer.connect()
        self.both_ways(self.peer, "Mật khẩu mới, khóa mới", "New password, new key")

    def a_code_brings_the_new_key(self):
        self.sign_out()
        code = self.peer.new_code(f"http://{self.at()}")
        self.not_to_be_found.add(code.rsplit(",", 1)[1])
        if SDK >= 30:
            shell("pm", "grant", APP, "android.permission.CAMERA")
            show_to_camera(code_png(self.peer.code))
            tap_node(reveal(t("scan.action")))
        else:  # The camera of the emulator ends the whole phone there.
            self.open_link(code)
        wait_for(t("link.title"), timeout=60)
        time.sleep(1)
        tap(t("login.submit"))
        view = self.peer.link_state("claimed")
        wait_for(view["number"])
        self.peer.approve(view)
        self.is_connected()
        screen("keys-signed-in-with-a-code", "light")
        if keys_name(self.peer) != self.saved_key_name() or self.saved("hashed_password"):
            problem("The code did not bring the key")
        self.both_ways(self.peer, "Đi cùng mã QR", "With the key from the code")

    def the_server_goes_back_to_an_older_key(self):
        self.peer.disconnect()
        self.server_database(bring_back="with-the-first-key")
        self.signed_out_by_the_server()
        # With a code there is no password to change, so the phone only says it.
        other = self.key_device("moved")
        self.open_link(other.new_code(f"http://{self.at()}"))
        wait_for(t("link.title"), timeout=60)
        time.sleep(1)
        tap(t("login.submit"))
        other.approve(other.link_state("claimed"))
        wait_for(t("link.error.replacedKey"), timeout=60)
        screen("keys-code-with-an-older-key", "light")
        tap(t("common.close"))
        self.sign_in_as(self.name, self.passwords["moved"], t("newKey.replacedTitle"))
        screen("keys-older-key", "light")
        for label in ("newKey.next", "newKey.repeated"):
            enter(t(label), self.passwords["replaced"])
        hide_keyboard()
        tap_node(reveal(t("newKey.replacedAction")))
        if wait_for(t("sync.start"), t("sync.connected"), timeout=120).text != t("sync.connected"):
            tap(t("sync.start"))
        self.is_connected()
        self.peer = self.key_device("replaced")
        self.peer.connect()
        self.both_ways(self.peer, "Khóa cũ đã bị thay", "The older key is gone")

    def the_server_goes_back_to_before_the_change(self):
        from link_computer import LinkComputer
        from peer import Peer

        self.peer.disconnect()
        self.server_database(bring_back="before-the-change")
        self.signed_out_by_the_server()
        # A code of the older kind is no way round the question.
        computer = LinkComputer(int(self.port) + 3, int(self.port), self.name, self.passwords["before"])
        self.open_link(computer.new_code())
        wait_for(t("link.title"), timeout=60)
        time.sleep(1)
        tap(t("login.submit"))
        computer.wait_claimed()
        wait_for(computer.number)
        computer.state = "approved"
        wait_for(t("link.error.olderCode"), timeout=60)
        screen("keys-older-code", "light")
        tap(t("common.close"))
        for answer in ("common.cancel", "login.anyway"):  # asked each time
            send_sign_in(self.at(), self.passwords["before"], t("login.olderWayTitle"), name=self.name)
            if not any(n.text == t("login.olderWayText") for n in read_nodes()):
                problem("The question does not say that this phone has used the new key")
            screen("keys-older-way-again", layout=False)
            tap_dialog(t(answer))
            wait_gone(t("login.olderWayTitle"))
        if wait_for(t("sync.start"), t("sync.connected"), timeout=90).text != t("sync.connected"):
            tap(t("sync.start"))
        self.is_connected()
        self.peer = Peer(f"http://localhost:{self.port}", self.name, self.passwords["before"])
        self.peer.connect()
        self.both_ways(self.peer, "Lại theo cách cũ", "The older way once more")
        reveal(t("account.line"))

    def an_account_that_never_changed_is_as_before(self):
        from peer import Peer

        self.peer.disconnect()
        self.sign_out()
        self.sign_in_as("admin", self.password)
        self.peer = Peer(f"http://localhost:{self.port}", "admin", self.password)
        self.peer.connect()
        self.both_ways(self.peer, "Tài khoản không đổi", "Never changed")
        self.peer.send("Dạng cũ nhất của admin", legacy=True)
        open_tab("history")
        wait_for("Dạng cũ nhất của admin")
        self.sign_out()
        if send_sign_in(self.at(), self.password, t("login.olderWayTitle"), t("sync.start"), t("sync.connected"), name="admin",
                        timeout=90).text == t("login.olderWayTitle"):
            problem("The question about the older way came a second time")

    def directly_with_the_new_key(self):
        """A second server that only introduces the devices, and an account that somebody else has changed."""
        from key_peer import Account, KeyDirectPeer, keys, move

        self.peer.disconnect()
        if not find(read_nodes(), t("login.title")):
            self.sign_out()
        subprocess.run([SERVER, "start", "direct"], check=True)
        server, name, password = f"http://localhost:{int(self.port) + 1}", "mai", self.passwords["moved"]
        admin, person = Account(server), Account(server)
        admin.sign_in("admin", keys.fast_form(self.password))
        admin.add_user(name, self.passwords["before"])
        person.sign_in(name, keys.fast_form(self.passwords["before"]))
        move(person, self.passwords["before"], password)
        sign_in(self.at(int(self.port) + 1), password, t("sync.start"), t("sync.connected"), name=name, timeout=90)
        computer = KeyDirectPeer(server, name, password)
        self.not_to_be_found.update(computer.secrets())
        computer.connect()
        try:
            if find(read_nodes(), t("sync.start")):
                tap(t("sync.start"))
            wait_for(t("sync.directPeers.one"), timeout=90)
            self.both_ways(computer, "Thẳng, với khóa mới", "Straight, with the new key")
            open_tab("history")
            computer.send(gradient_png(640, 400), "image")
            wait_for(t("history.imageSize", width=640, height=400))
            time.sleep(2)
            # A changed password ends the direct connection too, although the server has no part in it.
            open_tab("home")
            computer.change_password(self.passwords["replaced"])
            changed = time.time()
            while any(channel.readyState == "open" for channel in computer.client.data_channels.copy().values()):
                if time.time() - changed > 60:
                    fail("The direct connection goes on after the login has ended")
                time.sleep(0.2)
            print(f"the direct connection ended {time.time() - changed:.1f} s after the password was changed")
            open_tab("home")
            wait_for(t("sync.detail.signInExpired"), t("sync.detail.accountChanged"), timeout=60)
            if computer.dropped:
                problem(f"The other device could not take everything: {computer.dropped}")
        finally:
            computer.disconnect()
            subprocess.run([SERVER, "stop", "direct"], check=True)

    # The text on pictures, docs/v1/OCR_PLAN.md. The pictures are those of docs/v1/ocr_trial, made up like their texts.

    def a_picture_arrives(self, kind, name, change=None):
        """One of the trial, as a PNG or as `change` makes it, which the server passes on up to 1 MiB. Returns what it says on it and its name in the history."""
        import io
        from PIL import Image

        self.leave_the_text()
        sys.path.insert(0, str(SOURCES.parents[1] / "docs/v1/ocr_trial"))
        import pictures

        picture, says = next((one, says) for some, called, one, says in pictures.pictures() if (some, called) == (kind, name))
        with io.BytesIO() as file:
            if change:
                change(picture, file)
            else:
                picture.save(file, "PNG")
            self.peer.send(file.getvalue(), "image")
            width, height = Image.open(file).size
        open_tab("history")
        called = t("history.imageSize", width=width, height=height)
        wait_for(called, timeout=40)
        return says, called

    @staticmethod
    def leave_the_text():
        hide_keyboard()
        if find(read_nodes(), t("read.title")):
            shell("input", "keyevent", "4")
            wait_gone(t("read.title"))

    def choose_for_the_picture(self, called, choice):
        self.close_the_sheet()
        open_tab("history")
        self.more_of(called)
        tap_node(reveal(t(choice)))

    def ask_for_the_text(self, called):
        self.choose_for_the_picture(called, "history.readPicture")
        wait_for(t("read.title"))

    def text_read(self, timeout=40):
        """What is in the box that can be corrected."""
        wait_for(t("read.copy"), timeout=timeout)
        return next(n.text for n in read_nodes() if n.kind == "EditText")

    @staticmethod
    def mistakes(read, says):
        """In percent, as the trial counts them."""
        from read_trial import corrections, in_one_line

        wanted = in_one_line(says)
        return 100 * corrections(in_one_line(read), wanted) / len(wanted)

    @staticmethod
    def readers():
        """The processes that read pictures. They belong to nobody and have names of their own."""
        return re.findall(r"^\S+\s+(\d+).*" + re.escape(APP) + r":reading\S*$", shell("ps", "-A"), re.M)

    def the_text_on_a_picture_is_read(self):
        says, called = self.a_picture_arrives("screens", "phone ticket")
        self.read_before = {called: says}
        self.more_of(called)
        reveal(t("history.readPicture"))
        screen("read-more", "light")
        if self.readers():
            problem("A picture is read although nobody asked")
        self.close_the_sheet()
        started = time.time()
        self.ask_for_the_text(called)
        read = self.text_read()
        print(f"read after at most {time.time() - started:.1f} s, {self.mistakes(read, says):.1f} % wrong:\n{read}")
        if self.mistakes(read, says) > 3:
            problem("Too many mistakes on a clear screenshot")
        time.sleep(1)
        if self.readers():
            problem("The process that reads goes on afterwards")
        looks("read-picture", lambda: (open_tab("history"), self.ask_for_the_text(called), self.text_read()))
        check_names("read-picture")
        self.peer.forget()
        tap_node(reveal(t("read.found"), "EditText"))
        shell("input", "text", "Sua42")
        time.sleep(1)
        check_keyboard()
        hide_keyboard()
        corrected = self.text_read()
        if "Sua42" not in corrected or len(corrected) != len(read) + 5:
            problem(f"Could not write into the text: {corrected!r}")
        tap_node(reveal(t("read.copy")))
        expect_peer(self.peer, corrected, "the corrected text of a picture")
        if clipboard() != corrected:
            problem("The corrected text is not in the clipboard")

    def a_search_finds_the_picture(self):
        called, says = next(iter(self.read_before.items()))
        self.peer.send("Something else")
        open_tab("history")
        wait_for("Something else")
        from read_trial import without_marks

        word = max((word for word in without_marks(says).split() if word.isalpha()), key=len).lower()
        enter(t("history.search"), word)
        hide_keyboard()
        wait_until(lambda nodes: find(nodes, called) and not find(nodes, "Something else"), f"only what has {word!r} on it")
        screen("read-found-by-search", "light")
        tap(t("history.clearSearch"))
        hide_keyboard()

    def other_kinds_of_pictures(self):
        """Light letters on dark, a page of a book as a photo that lies on its side, and letters on nothing."""
        from PIL import Image

        def lying(picture, file):
            exif = Image.Exif()
            exif[0x0112] = 6
            picture.resize((picture.width // 2, picture.height // 2), Image.Resampling.LANCZOS) \
                .transpose(Image.Transpose.ROTATE_90).save(file, "JPEG", quality=70, exif=exif)

        def on_nothing(picture, file):
            grey = picture.convert("L")
            letters = Image.new("RGBA", picture.size, "white")
            letters.putalpha(grey.point([255 - level for level in range(256)]))
            letters.save(file, "PNG")

        def newer(picture, file):  # Like the HEIC of many phones it is unpacked by a service of Android.
            picture.save(file, "AVIF", quality=90)

        cases = [("chats", "chat trip", None, 3), ("pages", "letter", lying, 5), ("screens", "article", on_nothing, 5)]
        if SDK >= 31:
            cases.append(("chats", "chat family", newer, 5))
        for kind, name, change, most in cases:
            says, called = self.a_picture_arrives(kind, name, change)
            started = time.time()
            self.ask_for_the_text(called)
            read = self.text_read()
            wrong = self.mistakes(read, says)
            print(f"{name}: read after at most {time.time() - started:.1f} s, {wrong:.1f} % wrong")
            if wrong > most:
                problem(f"{name}: {wrong:.1f} % wrong:\n{read}")
            shell("input", "keyevent", "4")
            wait_gone(t("read.title"))

    def nothing_on_it_and_too_large(self):
        self.leave_the_text()
        open_tab("history")
        self.peer.send(gradient_png(300, 210), "image")
        called = t("history.imageSize", width=300, height=210)
        wait_for(called)
        self.ask_for_the_text(called)
        wait_for(t("read.nothing"), timeout=40)
        screen("read-nothing", "light")
        shell("input", "keyevent", "4")
        wait_gone(t("read.title"))
        # More points than a phone could hold at once.
        self.peer.send(huge_png(9000, 7000), "image")
        called = t("history.imageSize", width=9000, height=7000)
        wait_for(called, timeout=60)
        self.ask_for_the_text(called)
        wait_for(t("read.nothing"), timeout=40)
        shell("input", "keyevent", "4")
        wait_gone(t("read.title"))

    def a_reader_that_dies_or_is_stopped_harms_nobody(self):
        """A page that takes a while. Its reader is held for a moment, so that there is time to get in between."""
        from PIL import Image

        def many(picture, file):
            sheet = Image.new("RGB", (picture.width * 3, picture.height * 6), "white")
            for place in range(18):
                sheet.paste(picture, (place % 3 * picture.width, place // 3 * picture.height))
            sheet.save(file, "PNG")

        as_root()
        services_before = shell("pidof", APP).split()
        _, called = self.a_picture_arrives("screens", "article", many)
        self.ask_for_the_text(called)
        wait_until(lambda _: self.readers(), "the process that reads", timeout=20)
        time.sleep(0.5)  # It loads its library first.
        shell("kill", "-STOP", *self.readers())
        owner = shell("ps", "-o", "USER", "-p", self.readers()[0]).split()[-1]
        print("the process that reads belongs to", owner)
        if not re.fullmatch(r"u0_i\d+", owner):
            problem(f"The pictures are not read apart from the app: {owner}")
        screen("read-working", layout=False)
        readers = self.readers()
        shell("kill", "-SEGV", *readers)
        shell("kill", "-CONT", *readers)
        wait_for(t("read.failed"), timeout=20)
        screen("read-failed", "light")
        if "Fatal signal" in shell("logcat", "-d", "-b", "main,system,crash"):
            problem("Android wrote down what was in the memory of the process that reads")
        shell("input", "keyevent", "4")
        wait_gone(t("read.title"))
        self.ask_for_the_text(called)
        wait_until(lambda _: self.readers(), "the process that reads", timeout=20)
        readers = self.readers()
        shell("kill", "-STOP", *readers)
        tap(t("read.stop"))
        wait_gone(t("read.title"))
        shell("kill", "-CONT", *readers)
        time.sleep(1)
        if self.readers():
            problem("Reading goes on after it was stopped")
        if shell("pidof", APP).split() != services_before:
            problem("The app itself was started again")
        self.ask_for_the_text(called)
        print("a full page after all:", len(self.text_read(timeout=60)), "letters")
        shell("input", "keyevent", "4")
        self.peer.send("Still connected")
        wait_for("Still connected")

    def what_was_read_is_kept_and_not_readable(self):
        as_root()
        called, says = next(iter(self.read_before.items()))
        line = max(says.splitlines(), key=len)
        for needle in (line, "Sua42"):
            if (found := shell("grep", "-rlF", needle, self.folder).strip()):
                problem(f"Readable text of a picture on disk: {found}")
            if needle in (log := check_log()):
                lines = [line.replace(needle, "***")[:400] for line in log.splitlines() if needle in line]
                problem(f"The text of a picture is in the log, {len(lines)} times: " + " / ".join(lines[:3]))
        shell("am", "force-stop", APP)
        launch()
        open_tab("history")
        wait_for(t("history.more"), timeout=60)
        self.ask_for_the_text(called)
        self.text_read(timeout=8)
        if self.readers():
            problem("What was read before is read again")
        shell("input", "keyevent", "4")

    def a_sheet_arrives(self, lines, size):
        """A white picture with these lines. Returns its name in the history."""
        import io

        import pictures
        from PIL import Image, ImageDraw

        self.leave_the_text()
        sheet = Image.new("RGB", (900, 100 + len(lines) * size * 3 // 2), "white")
        for number, line in enumerate(lines):
            ImageDraw.Draw(sheet).text((50, 50 + number * size * 3 // 2), line, font=pictures.font("ui", size), fill="black")
        with io.BytesIO() as file:
            sheet.save(file, "PNG")
            self.peer.send(file.getvalue(), "image")
        open_tab("home")
        open_tab("history")  # From its beginning, where the new one stands.
        called = t("history.imageSize", width=sheet.width, height=sheet.height)
        wait_for(called, timeout=40)
        return called

    def a_code_on_a_picture_is_shown_and_not_kept(self):
        as_root()
        before = {name for name in self.history_files() if name.endswith(".txt")}
        called = self.a_sheet_arrives([f"Mã OTP của bạn là {self.digits}.", "Không chia sẻ cho ai."], 56)
        self.ask_for_the_text(called)
        if self.digits not in (read := self.text_read()):
            fail(f"The code was not read: {read!r}")
        # Android's own picture of the app, for the list of recent apps, is to be empty then.
        shell("input", "keyevent", "3")
        time.sleep(3)
        shell("input", "keyevent", "187")
        time.sleep(3)
        print_screen()
        self.says_nothing(read_nodes(), "the recent apps")
        shell("input", "keyevent", "3")
        time.sleep(1)
        launch()
        if self.digits not in self.text_read():
            problem("The text of the picture is gone after a look at another app")
        self.leave_the_text()
        self.says_nothing(read_nodes(), "the list, with the picture")
        enter(t("history.search"), self.digits)
        hide_keyboard()
        wait_for(t("history.noMatchTitle"))
        tap_node(reveal(t("history.clearSearch")))
        hide_keyboard()
        if {name for name in self.history_files() if name.endswith(".txt")} != before:
            problem("There is a new file with a text")
        # What is copied from there is hidden like any other copy.
        self.ask_for_the_text(called)
        self.text_read()
        tap_node(reveal(t("read.copy")))
        wait_for(t("sensitive.kind.otp"))
        if not is_marked_for_android():
            problem("Android was not told that the text of the picture is sensitive")
        self.says_nothing(read_nodes(), "the copy of the text")
        launch()

    def a_picture_goes_with_its_text(self):
        """Filter and search together, then deleted, brought back, and deleted for good."""
        as_root()
        before = set(self.history_files())
        # More letters than the list itself holds.
        called = self.a_sheet_arrives([f"Dòng số {number}: gạo, nước mắm và đường trắng" for number in range(1, 41)], 32)
        self.ask_for_the_text(called)
        read = self.text_read(timeout=60)
        self.leave_the_text()
        its_files = set(self.history_files()) - before
        print(len(read), "letters,", len(its_files), "files")
        if sorted(name.rsplit(".", 1)[1] for name in its_files) != ["img", "thumb", "txt"]:
            problem(f"Not a picture, its preview and its text: {its_files}")
        tap_node(reveal(t("filter.image")))
        enter(t("history.search"), "dong so 39")  # Only the file holds that.
        hide_keyboard()
        reveal(called)
        tap_node(reveal(t("history.clearSearch")))
        hide_keyboard()
        shell("settings", "put", "secure", "accessibility_interactive_ui_timeout_ms", "30000")
        try:
            for name in ("home", "history"):  # The time is asked for when the list opens.
                open_tab(name)
            self.choose_for_the_picture(called, "history.delete")
            tap_node(wait_for(t("history.undo")))
            reveal(called)
            self.ask_for_the_text(called)
            if self.text_read(timeout=8) != read or self.readers():
                problem("A picture that was brought back has lost its text")
            self.leave_the_text()
            self.choose_for_the_picture(called, "history.delete")
            wait_for(t("history.undo"))
            shell("input", "keyevent", "3")  # Leaving the app ends the time for it.
            time.sleep(4)
            if left := its_files & set(self.history_files()):
                problem(f"Files of a deleted picture are left: {left}")
        finally:
            shell("settings", "put", "secure", "accessibility_interactive_ui_timeout_ms", "8000")
        launch()
        open_tab("history")
        if find(read_nodes(), called) or find(read_nodes(), t("history.undo")):
            problem("A deleted picture is still in the list")
        tap_node(reveal(t("filter.all")))

    def the_pictures_of_the_trial(self):
        """All 40 with the code and the library of the installed app, outside of it: judged like the desktop app's."""
        trial, texts = OUT / "trial", OUT / "trial-read-by-the-phone"
        script = SOURCES.parents[1] / "docs/v1/ocr_trial/read_trial.py"
        desktop = subprocess.run([sys.executable, script, trial], capture_output=True, encoding="utf-8")
        print("The desktop app:\n" + "\n".join(line for line in desktop.stdout.splitlines() if re.match(r"\S.* \(\d+\) ", line)))
        package = shell("pm", "path", APP).split(":", 1)[1].split()[0]
        with tempfile.TemporaryDirectory() as work:
            subprocess.run([Path(__file__).parent / "reading-trial/build.sh", f"{work}/trial.jar"], check=True)
            adb("pull", package, f"{work}/app.apk", check=True, timeout=120)
            with zipfile.ZipFile(f"{work}/app.apk") as apk:
                kind = shell("getprop", "ro.product.cpu.abi").strip()
                Path(work, "libreading.so").write_bytes(apk.read(f"lib/{kind}/libreading.so"))
                Path(work, "vie.traineddata").write_bytes(apk.read("assets/reading/vie.traineddata"))
            there = f"{UI_FOLDER}/trial"
            shell("rm", "-rf", there)
            shell("mkdir", "-p", f"{there}/pictures", f"{there}/texts")
            for name in ("trial.jar", "libreading.so", "vie.traineddata"):
                adb("push", f"{work}/{name}", f"{there}/{name}", check=True)
        for picture in trial.glob("*.png"):
            adb("push", str(picture), f"{there}/pictures/{picture.name}", check=True)
        print(adb("shell", f"cd {there}; CLASSPATH={there}/trial.jar:{package} app_process {there} com.clipcascade.trial.ReadPictures "
                           f"{there} 2>&1", timeout=600).decode(errors="replace")[-1500:])
        shutil.rmtree(texts, ignore_errors=True)
        adb("pull", f"{there}/texts", str(texts), check=True)
        phone = subprocess.run([sys.executable, script, "--read-by-phone", trial, texts], capture_output=True, encoding="utf-8")
        print("This phone:\n" + phone.stdout + phone.stderr)
        if phone.returncode:
            problem("The pictures of the trial are read worse than they have to be")

    # The app and the whole desktop app (whole_computer.py) over the real server, with nothing standing in for either:
    # one account before, while and after it gets a key of its own.

    def whole_computer(self, port, name):
        """A new account of the older way, and the computer that is signed in to it."""
        from key_peer import Account, keys
        from whole_computer import WholeComputer

        server = f"http://localhost:{port}"
        admin = Account(server)
        admin.sign_in("admin", keys.fast_form(self.password))
        admin.add_user(name, self.passwords["before"])
        self.pc = WholeComputer(server, "Máy tính thật", ADB)
        self.pc.sign_in(name, self.passwords["before"])
        self.pc.connected()

    def comes_in_with_a_code(self):
        self.open_link(self.pc.new_code())
        wait_for(t("link.title"), timeout=60)
        time.sleep(1)
        tap(t("login.submit"))
        number = self.pc.code_is("claimed", 60)["number"]
        wait_for(number)
        self.pc.lets_in(number)
        self.is_connected()
        self.pc.connected()
        self.pc.phone()
        if (own := self.pc.config.data["accountKeyId"]):
            self.not_to_be_found.add(self.pc.config.data["accountKey"])
        if self.saved_key_name() != own or bool(self.saved("hashed_password")) == bool(own):
            problem("The phone does not have the same kind of login as the computer")

    def texts_and_a_picture_both_ways(self, mark, width):
        there, back, between = f"Từ máy tính, {mark}", f"Từ điện thoại, {mark}", f"Ở giữa, {mark}"
        open_tab("history")
        self.pc.copy(there)
        wait_for(there)
        copy_elsewhere(back)
        open_tab("home")
        tap_node(reveal(t("send.action")))
        wait_for(t("send.result.sent"))
        self.pc.has(back)
        open_tab("history")
        self.pc.copy(gradient_png(width, 200))
        size = t("history.imageSize", width=width, height=200)
        wait_for(size)
        self.pc.copy(between)  # Or the computer would take the picture for the one that it has.
        wait_for(between)
        tap(size)
        self.pc.has((width, 200))
        time.sleep(2)  # until Android shows its preview, which open_tab swipes away
        print("left out by the phone:", self.left_out(), "by the computer:", self.pc.dropped())
        if any(why in ("form", "kind", "changed", "otherKey") for found in (self.left_out(), *self.pc.dropped()) for why in found):
            problem(f"One of the two did not understand the other ({mark})")

    def a_file_and_pins_both_ways(self, mark):
        self.one_file_each_way(self.pc, "relay", f"Tệp {mark}.bin", os.urandom(2_000_000))
        shell("input", "keyevent", "4")  # Away from the screen for sending, which would stay over the first tab.

        def pinned(text, wanted):
            end = time.time() + 40
            while (text in self.pc.pinned()) != wanted:
                if time.time() > end:
                    fail(f"On the computer {text!r} is {'not ' if wanted else 'still '}pinned: {self.pc.pinned()}")
                time.sleep(0.3)

        self.pc.pin(f"Ghim, {mark}")
        launch()
        open_tab("history")
        wait_for(f"Ghim, {mark}", timeout=40)
        tap_node(self.pin_button(f"Ở giữa, {mark}", "history.pin"))
        pinned(f"Ở giữa, {mark}", True)
        tap_node(self.pin_button(f"Ghim, {mark}", "history.unpin"))
        pinned(f"Ghim, {mark}", False)

    def with_the_whole_computer_before_the_change(self):
        from key_peer import keys

        self.not_to_be_found = {keys.fast_form(password) for password in self.passwords.values()} | set(self.passwords.values())
        as_root()
        self.whole_computer(self.port, self.name)
        self.comes_in_with_a_code()
        self.texts_and_a_picture_both_ways("cách cũ", 310)
        self.a_file_and_pins_both_ways("cách cũ")

    def the_computer_changes_the_account(self):
        self.pc.move(self.passwords["before"], self.passwords["moved"])
        self.pc.connected()
        self.signed_out_by_the_server()
        self.comes_in_with_a_code()
        screen("pair-moved", "light")
        self.texts_and_a_picture_both_ways("khóa mới", 320)
        self.a_file_and_pins_both_ways("khóa mới")
        if "Ở giữa, cách cũ" not in self.pc.pinned():
            problem("What was pinned before the change is not pinned any more")

    def the_computer_signs_the_phone_out(self):
        self.pc.signs_out()
        open_tab("home")
        wait_for(t("sync.detail.signInExpired"), timeout=60)
        self.pc.copy("Sau khi đăng xuất")
        time.sleep(5)
        open_tab("history")
        wait_for("Ở giữa, khóa mới")
        if find(read_nodes(), "Sau khi đăng xuất"):
            problem("A phone that is signed out still gets something")
        self.signed_out_by_the_server()
        if self.saved("accountKey"):
            problem("A phone that is signed out keeps the key")
        self.sign_in_as(self.name, self.passwords["moved"])
        self.texts_and_a_picture_both_ways("vào lại", 330)

    def a_new_password_for_both(self):
        from key_peer import KeyPeer

        before = self.pc.config.data["accountKeyId"]
        # As the web page does it.
        KeyPeer(self.pc.server, self.name, self.passwords["moved"]).change_password(self.passwords["elsewhere"])
        self.pc.says("signed_out")
        self.signed_out_by_the_server()
        self.pc.open_again()
        self.pc.sign_in(self.name, self.passwords["elsewhere"])
        self.pc.connected()
        if self.pc.config.data["accountKeyId"] == before or before not in self.pc.config.data["accountNotes"][self.name]["replaced"]:
            problem("The new password did not bring a new key")
        self.comes_in_with_a_code()
        self.texts_and_a_picture_both_ways("mật khẩu mới", 340)
        self.a_file_and_pins_both_ways("mật khẩu mới")

    def directly_with_the_whole_computer(self):
        """A second server that only introduces them."""
        self.pc.stop()
        self.sign_out()
        subprocess.run([SERVER, "start", "direct"], check=True)
        try:
            # Under the first name this phone would refuse the code of an account of the older way.
            self.name = "mai"
            self.whole_computer(int(self.port) + 1, self.name)
            self.comes_in_with_a_code()
            self.pc.connected(90, peers=1)
            self.texts_and_a_picture_both_ways("thẳng, cách cũ", 350)
            self.pc.move(self.passwords["before"], self.passwords["moved"])
            self.pc.connected()
            self.signed_out_by_the_server()
            self.comes_in_with_a_code()
            self.pc.connected(90, peers=1)
            self.texts_and_a_picture_both_ways("thẳng, khóa mới", 360)
            self.pc.signs_out()
            started = time.time()
            self.pc.connected(60, peers=0)
            print(f"the direct connection ended {time.time() - started:.1f} s after the phone was signed out")
            open_tab("home")
            wait_for(t("sync.detail.signInExpired"), timeout=60)
        finally:
            self.pc.stop()
            subprocess.run([SERVER, "stop", "direct"], check=True)

    def no_key_and_no_password_on_disk_or_in_a_log(self):
        as_root()
        log = check_log()
        for line in log.splitlines():
            if "A key from a password took" in line:
                print("time:", line.split("AccountKey", 1)[-1])
        server = (OUT / "server.log").read_text(errors="replace")
        print(len(self.not_to_be_found), "values to look for")
        for number, value in enumerate(sorted(self.not_to_be_found)):
            for place, content in (("the log of the phone", log), ("the log of the server", server)):
                if value in content:
                    problem(f"Secret {number} is in {place}")
            if shell("grep", "-rlF", "-e", value, self.folder).strip():
                problem(f"Secret {number} is readable on the phone")

    PARTS = {
        "updates": [
            sign_in_and_start_sync,
            answers_about_versions_that_cannot_be_used,
            a_newer_version,
            later_and_skipping_are_kept_over_a_restart,
            turned_off_nothing_is_asked,
        ],
        "use": [
            sign_in_and_start_sync,
            history_starts_empty_and_explains_itself,
            texts_and_an_image_arrive_from_another_device,
            tap_copies_again_marks_it_and_sends_it_on,
            image_from_the_history,
            pin_search_without_accents_unpin,
            search_reaches_the_end_of_a_long_text,
            send_with_the_button,
            send_with_the_quick_settings_tile_from_another_app,
            private_content_asked_once_never_kept,
            no_other_device,
            files_wait_until_the_person_saves_them,
            receiving_while_the_screen_is_closed,
            switched_off_sending_is_named,
            nothing_readable_on_disk_or_in_the_log,
            history_survives_a_restart_the_tile_explains_stopped_sync,
            the_tile_answers_at_once_before_the_first_connection,
            sync_goes_on_after_an_update,
            clear_all_sign_out,
        ],
        "screens": [
            sign_in_and_start_sync,
            texts_and_an_image_arrive_from_another_device,
            settings_in_both_themes_languages_and_with_large_text,
            history_can_be_turned_off,
            the_server_goes_away_and_comes_back,
            a_sign_in_that_cannot_be_decrypted_can_be_repeated,
        ],
        "short": [
            sign_in_and_start_sync,
            share_switched_off_is_explained,
            texts_and_an_image_arrive_from_another_device,
            tap_copies_again_marks_it_and_sends_it_on,
            send_with_the_button,
            send_with_the_quick_settings_tile_from_another_app,
            private_content_asked_once_never_kept,
            receiving_while_the_screen_is_closed,
            settings_in_both_themes_languages_and_with_large_text,
            an_older_server_cannot_pass_files_on,
            nothing_readable_on_disk_or_in_the_log,
            history_survives_a_restart_the_tile_explains_stopped_sync,
            sync_goes_on_after_an_update,
            clear_all_sign_out,
            a_code_from_the_computer_is_asked_about_first,
            a_no_on_the_computer_is_explained,
            the_scanner_asks_for_the_camera,
            the_camera_is_open_only_while_scanning,
            a_code_is_scanned,
            the_phone_signs_in_with_a_code_and_syncs,
            a_code_of_the_real_computer_at_the_real_server,
            files_arrive_straight_from_a_computer,
            a_shared_file_goes_to_one_device,
            a_picked_file_goes_to_one_device,
            a_transfer_through_the_server_can_be_cancelled,
            name_and_switch_for_files_then_sign_out,
            files_with_the_real_server_and_the_real_computer,
            signed_out_on_another_device,
        ],
    }
    PARTS["share"] = [
        sign_in_only,
        the_share_tab_shows_a_code,
        a_browser_opens_the_link,
        texts_and_links_go_both_ways,
        files_go_both_ways_directly,
        a_picture_and_50_mb_are_saved_both_ways_by_a_real_press,
        a_large_file_goes_both_ways_directly,
        files_go_on_after_airplane_mode,
        a_folder_goes_to_the_browser_as_a_zip_file,
        news_in_the_background_and_the_end,
        typed_digits_through_the_server,
        a_large_file_goes_both_ways_through_the_server,
        a_folder_goes_both_ways_and_the_network_drops,
        stopping_leaves_nothing_behind,
        codes_are_scanned_on_the_share_tab,
        somebody_comes_while_the_app_is_away,
        a_code_outlives_a_broken_line,
        something_from_another_app_waits_for_somebody,
        the_share_tab_with_sync_on,
        no_code_in_the_log_then_sign_out,
    ]
    PARTS["share-folders"] = [sign_in_only, typed_digits_through_the_server, a_folder_goes_wherever_this_phone_saves]
    PARTS["files"] = [
        sync_with_the_computer,
        a_large_file_arrives_although_the_network_goes,
        a_large_file_is_sent_although_the_network_goes,
        from_wifi_to_mobile_data_in_the_background,
        a_break_on_the_way_through_the_server,
        cancelled_while_it_waits,
        a_folder_arrives_from_the_computer,
        names_that_mean_something_to_a_computer,
        a_crash_in_the_middle_of_a_folder_leaves_nothing_half_done,
        the_folder_goes_back_to_the_computer,
        a_folder_goes_into_the_chosen_place,
    ]
    PARTS["find"] = [a_server_in_the_network_is_offered, the_server_moves_and_is_found_again]
    PARTS["computer"] = [
        the_real_computer_is_there,
        pinned_items_are_the_same_on_both,
        breaks_on_the_way_from_the_real_computer,
        breaks_on_the_way_to_the_real_computer,
        cancelled_while_the_real_computer_waits,
        a_folder_goes_both_ways_with_the_real_computer,
        files_wait_for_a_computer_that_is_off,
        files_from_the_time_when_the_phone_was_off,
        no_links_from_an_http_address,
        files_come_through_a_receive_link,
        a_no_after_the_notice,
        a_link_for_somebody_without_the_app,
    ]
    # Only what has to do with links, for work on them.
    PARTS["links"] = [files_come_through_a_receive_link, a_no_after_the_notice, a_link_for_somebody_without_the_app]
    # An account with a key of its own, docs/v1/KEYS.md.
    PARTS["keys"] = [
        an_account_from_before_syncs_as_before,
        the_form_for_the_new_key,
        the_form_says_what_is_wrong,
        the_account_changes_to_the_new_key,
        both_ways_with_a_second_device_of_the_new_kind,
        what_nobody_should_take_is_dropped,
        files_with_sealed_messages,
        files_that_the_server_keeps,
        the_login_survives_the_end_of_the_app,
        the_login_survives_an_update_or_a_new_start_of_the_phone,
        the_key_is_another_one_all_of_a_sudden,
        the_password_is_changed_on_another_device,
        a_code_brings_the_new_key,
        the_server_goes_back_to_an_older_key,
        the_server_goes_back_to_before_the_change,
        an_account_that_never_changed_is_as_before,
        directly_with_the_new_key,
        no_key_and_no_password_on_disk_or_in_a_log,
    ]
    PARTS["pair"] = [
        with_the_whole_computer_before_the_change,
        the_computer_changes_the_account,
        the_computer_signs_the_phone_out,
        a_new_password_for_both,
        directly_with_the_whole_computer,
        no_key_and_no_password_on_disk_or_in_a_log,
    ]
    PARTS["pause"] = [
        sign_in_and_start_sync,
        paused_nothing_is_read_or_sent,
        what_arrives_waits_in_the_history,
        a_tap_still_sends,
        the_pause_outlives_the_app_and_the_phone,
        the_notification_ends_it,
        a_pause_in_direct_mode,
    ]
    PARTS["snippets"] = [
        sign_in_and_start_sync,
        sending_by_itself,
        a_link_is_cleaned,
        snippets_are_written_and_copied,
        a_pause_of_five_minutes_begins,
        snippets_are_found_moved_and_changed,
        the_pause_runs_out_by_itself,
        snippets_survive_everything,
    ]
    # For work on the look only.
    # The look, in two parts because of the time a job may take.
    PARTS["look"] = [
        sign_in_and_start_sync,
        fewer_effects_come_by_themselves_and_go,
        texts_and_an_image_arrive_from_another_device,
        the_first_tab_in_the_new_look,
        every_tap_on_a_tab_arrives,
        nothing_is_drawn_while_nothing_moves,
        sheets_close_in_every_way,
        the_history_in_the_new_look,
        every_tab_on_a_small_phone,
        the_sign_in_in_the_new_look,
    ]
    PARTS["look-large"] = [
        sign_in_and_start_sync,
        glass_whatever_the_phone_can_do,
        texts_and_an_image_arrive_from_another_device,
        the_first_tab_in_the_new_look,
        every_tab_at_twice_the_size,
        the_other_pages_at_twice_the_size,
        the_glass_makes_room_for_the_battery,
        words_on_glass_over_any_picture,
        the_glass_survives_all_that_android_does,
    ]
    PARTS["smooth"] = [sign_in_and_start_sync, scrolling_is_compared_with_the_app_before]
    PARTS["ideas"] = [sign_in_and_start_sync, every_idea_is_measured]
    PARTS["tile"] = PARTS["pause"][:4]  # Only as far as the tile, for work on it.
    PARTS["more"] = [
        sign_in_and_start_sync,
        only_some_of_the_history,
        deleting_can_be_taken_back,
        what_may_be_sensitive_is_hidden,
        nothing_sensitive_is_sent_or_kept,
        it_leaves_after_ten_minutes_also_while_the_app_is_closed,
        a_file_for_reporting_a_fault,
        the_licences_are_there,
        the_same_in_english,
    ]
    PARTS["reading"] = [
        sign_in_and_start_sync,
        the_text_on_a_picture_is_read,
        a_search_finds_the_picture,
        other_kinds_of_pictures,
        nothing_on_it_and_too_large,
        a_reader_that_dies_or_is_stopped_harms_nobody,
        what_was_read_is_kept_and_not_readable,
        a_code_on_a_picture_is_shown_and_not_kept,
        a_picture_goes_with_its_text,
        the_pictures_of_the_trial,
    ]
    PARTS["licences"] = [sign_in_and_start_sync, the_licences_are_there]
    PARTS["full-history"] = [sign_in_and_start_sync, a_full_history_is_quick]
    # Only what has to do with codes, for work on them.
    PARTS["scan"] = PARTS["short"][:1] + [a_code_from_the_computer_is_asked_about_first,
                                          the_scanner_asks_for_the_camera, the_camera_is_open_only_while_scanning,
                                          a_code_is_scanned, the_phone_signs_in_with_a_code_and_syncs]
    PARTS["short-direct"] = PARTS["short"] + [direct_mode]

    def run(self, part):
        self.expects_photo = part == "use"
        for number, action in enumerate(self.PARTS[part]):
            run_step(action.__name__.replace("_", " "), lambda: action(self), needed=number == 0)


SDK = int(shell("getprop", "ro.build.version.sdk"))
print("Android API", SDK)
density = int(re.findall(r"\d+", shell("wm", "density"))[-1])
print("density", density, "size", shell("wm", "size").strip())
# Messages stay on long enough for the slow screen reader of the emulator.
for kind in ("interactive", "non_interactive"):
    shell("settings", "put", "secure", f"accessibility_{kind}_ui_timeout_ms", "8000")
for setting in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
    shell("settings", "put", "global", setting, "0")
# Google's own apps ask for the Play services that are switched off here. Such a notification can slide in right
# below a tap. The notifications of the app are read from the list, where they still are.
shell("settings", "put", "global", "heads_up_notifications_enabled", "0")
# Right after the start Android may not have drawn its own bars yet.
for _ in range(30):
    if {"status", "navigation"} <= set(system_areas()):
        break
    time.sleep(2)
print("system bars:", system_areas())
part = sys.argv[3] if len(sys.argv) > 3 else "screens"
run_step("sign-in screens", signed_out_screens if part == "screens" else signed_out_screen)
if len(sys.argv) > 3:
    server_port, admin_password, helper, SERVER = sys.argv[4:8]
    adb("install", "-r", helper, check=True, timeout=120)
    if part == "screens":
        launch()
        run_step("sign-in errors are told apart", lambda: sign_in_errors(server_port, admin_password))
        launch()
        run_step("an unprotected address is questioned", unprotected_address_is_questioned)
        launch()
        run_step("too many attempts", lambda: too_many_attempts(server_port))
    if part == "more":
        launch()
        run_step("a fault report without a sign-in", a_fault_report_without_a_sign_in)
    launch()
    Walk(server_port, admin_password).run(part)
print("\n##### end", flush=True)
check_log()
if problems:
    print("\nProblems found:\n" + "\n".join(f"- {item}" for item in problems))
    raise SystemExit(1)
print("\nThe whole walk passed.")
