"""Measures the packed prototypes from the outside, all in the same way: what is on the screen, and what Windows says.

    python measure.py <folder with the .exe files> <folder for results> [name ...]
"""
import contextlib
import ctypes
import json
import os
import pathlib
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from ctypes import wintypes

from PIL import Image, ImageChops, ImageGrab

import win

user32, gdi32, kernel32 = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32
for function in (user32.GetDC, gdi32.CreateCompatibleDC, gdi32.CreateDIBSection, gdi32.SelectObject):
    function.restype = wintypes.HANDLE
gdi32.CreateCompatibleDC.argtypes = (wintypes.HDC,)
gdi32.CreateDIBSection.argtypes = (wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, wintypes.HANDLE, wintypes.DWORD)
gdi32.SelectObject.argtypes = (wintypes.HDC, wintypes.HANDLE)
gdi32.StretchBlt.argtypes = (wintypes.HDC, *[ctypes.c_int] * 4, wintypes.HDC, *[ctypes.c_int] * 4, wintypes.DWORD)
gdi32.SetStretchBltMode.argtypes = (wintypes.HDC, ctypes.c_int)
kernel32.SetEvent.argtypes = (wintypes.HANDLE,)
HERE = pathlib.Path(__file__).parent
NAMES = ("now", "tk", "web", "qt")


class Eye:
    """Looks at one part of the screen many times a second."""

    def __init__(self, box, shrink=1):
        self.box = box
        self.size = ((box[2] - box[0]) // shrink, (box[3] - box[1]) // shrink)
        self.screen = user32.GetDC(None)
        self.memory = gdi32.CreateCompatibleDC(self.screen)
        header = (ctypes.c_int32 * 10)(40, self.size[0], -self.size[1], 1 | 32 << 16)
        bits = ctypes.c_void_p()
        self.bitmap = gdi32.CreateDIBSection(self.screen, header, 0, ctypes.byref(bits), None, 0)
        gdi32.SelectObject(self.memory, self.bitmap)
        gdi32.SetStretchBltMode(self.memory, 3)
        self.bits = bits

    def look(self):
        left, top, right, bottom = self.box
        gdi32.StretchBlt(self.memory, 0, 0, *self.size, self.screen, left, top, right - left, bottom - top, 0x00CC0020)
        gdi32.GdiFlush()
        return ctypes.string_at(self.bits, self.size[0] * self.size[1] * 4)

    def picture(self, data):
        return Image.frombuffer("RGB", self.size, data, "raw", "BGRX", 0, 1)


def until_still(eye, since, calm=1.2, limit=60, before=None, alive=lambda: True):
    """Seconds until the last picture was on the screen, and until the first change."""
    seen, last = [], before or eye.look()

    def changed(one, other):
        """The share of the points that differ. A blinking cursor stays below the limits."""
        difference = ImageChops.difference(eye.picture(one).convert("L"), eye.picture(other).convert("L"))
        return difference.point(lambda value: 255 * (value > 24)).histogram()[255] / (eye.size[0] * eye.size[1])
    settled = time.perf_counter()
    while time.perf_counter() - since < limit:
        data = eye.look()
        now = time.perf_counter()
        if data != last:
            if changed(data, last) > .0015:
                settled = now
                seen.append((now, data))
            last = data
        elif seen and now - settled > calm:
            break
        elif not seen:
            if not alive():
                break
            time.sleep(.001)
    if not seen:
        return None, None
    done = len(seen) - 1
    while done > 0 and changed(seen[done - 1][1], last) > .004:
        done -= 1
    return seen[done][0] - since, seen[0][0] - since


def frames(eye, seconds):
    """How often what is on the screen changed."""
    times, looks, last = [], 0, eye.look()
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        data = eye.look()
        looks += 1
        if data != last:
            times.append(time.perf_counter())
            last = data
    return times, looks / seconds


def empty_cache():
    """Forget files that Windows keeps in memory, so that the next start reads the disk."""
    class Privileges(ctypes.Structure):
        _fields_ = [("count", wintypes.DWORD), ("luid", ctypes.c_int64), ("attributes", wintypes.DWORD)]
        _pack_ = 4
    advapi, token = ctypes.windll.advapi32, wintypes.HANDLE()
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    advapi.OpenProcessToken.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p)
    advapi.OpenProcessToken(kernel32.GetCurrentProcess(), 0x28, ctypes.byref(token))
    answers = []
    for name in ("SeProfileSingleProcessPrivilege", "SeIncreaseQuotaPrivilege"):
        new = Privileges(1, 0, 2)
        luid = ctypes.c_int64()
        advapi.LookupPrivilegeValueW(None, name, ctypes.byref(luid))
        new.luid = luid.value
        advapi.AdjustTokenPrivileges(token, False, ctypes.byref(new), 0, None, None)
    for command in (2, 4):  # Empty the working sets, then drop the standby list.
        value = ctypes.c_int(command)
        answers.append(hex(ctypes.windll.ntdll.NtSetSystemInformation(80, ctypes.byref(value), 4) & 0xFFFFFFFF))
    return answers


def window(title):
    found = []

    def visit(handle, _):
        name = ctypes.create_unicode_buffer(100)
        user32.GetWindowTextW(wintypes.HWND(handle), name, 100)
        if name.value == title and user32.IsWindowVisible(wintypes.HWND(handle)):
            found.append(handle)
        return True
    user32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(visit), 0)
    return found[0] if found else None


def inside(handle):
    area, corner = wintypes.RECT(), wintypes.POINT()
    user32.GetClientRect(wintypes.HWND(handle), ctypes.byref(area))
    user32.ClientToScreen(wintypes.HWND(handle), ctypes.byref(corner))
    return corner.x, corner.y, corner.x + area.right, corner.y + area.bottom


def outside(handle):
    area = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(handle), ctypes.byref(area))
    return area.left, area.top, area.right, area.bottom


def memory(pid):
    """What only these processes use, in MB: the program and everything that it started."""
    ask = ("Get-CimInstance Win32_PerfRawData_PerfProc_Process | Select-Object IDProcess,CreatingProcessID,Name,"
           "WorkingSetPrivate,PrivateBytes,WorkingSet | ConvertTo-Json -Compress")
    answer = subprocess.run(["powershell", "-NoProfile", "-Command", ask], capture_output=True, text=True, timeout=90,
                            creationflags=0x08000000).stdout
    processes = {entry["IDProcess"]: entry for entry in json.loads(answer) if entry["IDProcess"]}
    family, grown = {pid}, True
    while grown:
        more = {number for number, entry in processes.items() if entry["CreatingProcessID"] in family} - family
        grown = bool(more)
        family |= more
    mine = [processes[number] for number in family if number in processes]
    total = {key: round(sum(int(entry[key]) for entry in mine) / 2 ** 20, 1) for key in ("WorkingSetPrivate", "PrivateBytes", "WorkingSet")}
    ports = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-NetTCPConnection | ForEach-Object { \"$($_.OwningProcess) $($_.State) $($_.LocalAddress):$($_.LocalPort) $($_.RemoteAddress):$($_.RemotePort)\" }"],
                           capture_output=True, text=True, timeout=90, creationflags=0x08000000).stdout.splitlines()
    return {**total, "network": [line for line in ports if line.split(" ")[0] in {str(number) for number in family}], "processes": sorted(f"{entry['Name'].split('#')[0]} {int(entry['WorkingSetPrivate']) >> 20}" for entry in mine)}


class Program:
    def __init__(self, executable, log, *arguments, **environment):
        self.log = open(log, "ab")
        self.log.write(f"\n--- {' '.join(arguments)} {environment}\n".encode())
        self.log.flush()
        self.since = time.perf_counter()
        self.process = subprocess.Popen(
            [executable, *arguments], stdout=self.log, stderr=subprocess.STDOUT, creationflags=0x08000000,
            env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1", **environment})

    def __enter__(self):
        return self

    def __exit__(self, *_):
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.process.pid)], capture_output=True)
        self.process.wait(20)
        self.log.close()
        time.sleep(1)

    def wait_for(self, title, limit=60):
        while window(title) is None:
            if self.process.poll() is not None or time.perf_counter() - self.since > limit:
                raise RuntimeError(f"no window {title!r}, code {self.process.poll()}")
            time.sleep(.002)
        return window(title)


def signal(name):
    handle = win.kernel32.CreateEventW(None, False, False, f"Local\\ccstudy-{name}")
    user32.AllowSetForegroundWindow(-1)
    at = time.perf_counter()
    kernel32.SetEvent(handle)
    return at


def key(code):
    user32.keybd_event(code, 0, 0, 0)
    user32.keybd_event(code, 0, 2, 0)


def click(x, y):
    user32.SetCursorPos(x, y)
    user32.mouse_event(2, 0, 0, 0, 0)
    user32.mouse_event(4, 0, 0, 0, 0)


def motion(times, looks, started, ended):
    times = [at for at in times if started <= at <= ended]
    gaps = [b - a for a, b in zip(times, times[1:])] or [9]
    gaps.sort()
    return {"changes a second": round(len(times) / (ended - started), 1), "usual gap ms": round(1000 * statistics.median(gaps), 1),
            "95% gap ms": round(1000 * gaps[int(len(gaps) * .95)], 1), "longest gap ms": round(1000 * gaps[-1], 1), "looks a second": round(looks)}


def scrolling(handle, name):
    left, top, right, bottom = inside(handle)
    x = left + (300 if name != "now" else 200)
    user32.SetCursorPos(x, top + 400)
    time.sleep(.5)
    eye = Eye((x - 60, top + 200, x - 52, bottom - 40))
    stop = threading.Event()

    def turn():
        while not stop.wait(.012):
            user32.mouse_event(0x0800, 0, 0, ctypes.c_ulong(-30 & 0xFFFFFFFF), 0)  # A quarter of a notch, like a touch pad.
    thread = threading.Thread(target=turn)
    thread.start()
    time.sleep(.3)
    started = time.perf_counter()
    times, looks = frames(eye, 3)
    stop.set()
    thread.join()
    time.sleep(1)
    return motion(times, looks, started, started + 3)


def sliding(handle):
    left, top, _, _ = inside(handle)
    eye, found = Eye((left + 13, top + 66, left + 19, top + 304)), []
    for number in (4, 0, 3, 1, 4, 0, 4, 1):
        threading.Timer(.03, click, (left + 120, top + 70 + 46 * number + 23)).start()
        times, looks = frames(eye, .75)
        if times:
            started = times[0]
            found.append(motion(times, looks, started, started + .4))
        time.sleep(.3)
    user32.SetCursorPos(left + 600, top + 30)
    if not found:
        return None
    return {key: round(statistics.median(entry[key] for entry in found), 1) for key in found[0]}


def typing(handle, name):
    """From the key being pressed until the rows on the screen are the right ones."""
    left, top, right, bottom = inside(handle)
    found = []
    click(left + (640 if name != "now" else 150), top + (93 if name != "now" else 65))
    time.sleep(1)
    eye = Eye((left + (218 if name != "now" else 0), top + (140 if name != "now" else 110), left + (612 if name != "now" else 460), bottom - 50), 2)
    for code in (0x48, 0x4F, 0x50, 0x08, 0x08, 0x08) * 2:  # h, o, p, and back.
        before = eye.look()
        since = time.perf_counter()
        key(code)
        done, first = until_still(eye, since, calm=.7, limit=4, before=before)
        found.append((done, first))
        time.sleep(.2)
    done = [1000 * a for a, _ in found if a is not None]
    first = [1000 * b for _, b in found if b is not None]
    return {"finished ms": round(statistics.median(done)) if done else None, "worst ms": round(max(done)) if done else None,
            "first change ms": round(statistics.median(first)) if first else None, "seen": len(done)}


def read_aloud(handle, out):
    """What a screen reader is told."""
    answer = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(HERE / "spoken.ps1"), str(handle)],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    lines = [line for line in answer.stdout.splitlines() if line.strip()]
    out.write_text(answer.stdout + answer.stderr, encoding="utf-8")
    named = [line for line in lines if line.split("|")[-1].strip()]
    return {"parts": len(lines), "with a name": len(named), "sample": named[:14]}


def text_size(percent):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Accessibility") as settings:
        winreg.SetValueEx(settings, "TextScaleFactor", 0, winreg.REG_DWORD, percent)


def shoot(title, file, margin=0):
    box = outside(window(title))
    ImageGrab.grab((max(0, box[0] - margin), max(0, box[1] - margin), box[2] + margin, box[3] + margin)).save(file)


def measure(name, executable, out):
    result, log = {"MB": round(executable.stat().st_size / 2 ** 20, 1)}, out / f"{name}.log"
    screen = (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
    web_folder = pathlib.Path(tempfile.gettempdir()) / "ccstudy-webview"
    starts = []

    @contextlib.contextmanager
    def part(what):
        try:
            yield
        except Exception:
            result.setdefault("failed", {})[what] = traceback.format_exc().splitlines()[-1]
            traceback.print_exc()

    eye = Eye((win.PLACE[0], win.PLACE[1], min(screen[2], win.PLACE[0] + win.WIDTH), screen[3] - 60), 4)
    for run in range(6):
        with part(f"start {run}"):
            if run == 0:
                shutil.rmtree(web_folder, ignore_errors=True)
                result["cache emptied"] = empty_cache()
                time.sleep(2)
            before = eye.look()
            with Program(executable, log) as program:
                there = []
                threading.Thread(target=lambda: there.append((program.wait_for(win.TITLE), time.perf_counter())), daemon=True).start()
                drawn, _ = until_still(
                    eye, program.since, before=before, alive=lambda: program.process.poll() is None)
                starts.append({"window": round(there[0][1] - program.since, 2), "drawn": round(drawn, 2)})
                if run < 5:
                    continue
                handle = window(win.TITLE)
                result["in front"] = user32.GetForegroundWindow() == handle
                time.sleep(4)
                with part("memory"):
                    result["memory open"] = memory(program.process.pid)
                shoot(win.TITLE, out / f"{name}-light.png")
                with part("typing"):
                    result["typing"] = typing(handle, name)
                with part("scrolling"):
                    result["scrolling"] = scrolling(handle, name)
                shoot(win.TITLE, out / f"{name}-scrolled.png")
                if name != "now":
                    with part("sliding"):
                        result["drop"] = sliding(handle)
                with part("spoken"):
                    result["spoken"] = read_aloud(handle, out / f"{name}-spoken.txt")
                with part("memory"):
                    result["memory used"] = memory(program.process.pid)
    result["starts"] = starts
    warm = [entry["drawn"] for entry in starts[1:]]
    result["cold s"], result["warm s"] = starts[0]["drawn"] if starts else None, round(statistics.median(warm), 2) if warm else None

    with part("dark"), Program(executable, log, "--dark"):
        time.sleep(7)
        shoot(win.TITLE, out / f"{name}-dark.png")
    with part("large text"):
        text_size(150)
        try:
            with Program(executable, log):
                time.sleep(7)
                shoot(win.TITLE, out / f"{name}-text150.png")
        finally:
            text_size(100)

    for kind, dark in (("still", False), ("still", True), ("acrylic", False), ("acrylic", True)):
        if name == "now" and (kind != "still" or dark):
            continue
        with part(f"hidden {kind} {dark}"), Program(executable, log, "--hidden", "--tray", kind, *(["--dark"] if dark else [])) as program:
            time.sleep(8)
            if kind == "still" and not dark:
                result["memory hidden"] = memory(program.process.pid)
                shown = []
                for _ in range(1 if name == "now" else 5):
                    before = eye.look()
                    drawn, first = until_still(eye, signal("show"), before=before, limit=15)
                    shown.append((round(1000 * first), round(1000 * drawn)))
                    result["in front after hiding"] = user32.GetForegroundWindow() == window(win.TITLE)
                    if name != "now":
                        signal("hide")
                        time.sleep(1.5)
                result["show ms (first change, drawn)"] = shown
            if name == "now":
                continue
            x, y = win.tray_place()
            corner = Eye((x, y, x + win.TRAY[0], y + win.TRAY[1]), 2)
            shown = []
            for _ in range(5):
                before = corner.look()
                drawn, first = until_still(corner, signal("tray"), before=before, limit=15)
                shown.append((round(1000 * first), round(1000 * drawn)))
                if len(shown) < 5:
                    signal("hide")
                    time.sleep(1.5)
            result[f"panel {kind}{' dark' if dark else ''} ms"] = shown
            shoot(win.TRAY_TITLE, out / f"{name}-tray-{kind}-{'dark' if dark else 'light'}.png", 24)
            if kind == "still" and not dark:
                with part("panel spoken"):
                    result["panel spoken"] = read_aloud(window(win.TRAY_TITLE), out / f"{name}-tray-spoken.txt")
    if name == "web":
        with part("rest"), Program(executable, log, "--hidden", "--rest") as program:
            time.sleep(14)
            result["memory hidden, resting"] = memory(program.process.pid)
            shown = []
            for _ in range(5):
                before = eye.look()
                drawn, first = until_still(eye, signal("show"), before=before, limit=15)
                shown.append((round(1000 * first), round(1000 * drawn)))
                signal("hide")
                time.sleep(5)
            result["show from rest ms"] = shown
            result["memory hidden again, resting"] = memory(program.process.pid)
        for arguments in ("--renderer-process-limit=1", "--renderer-process-limit=1 --in-process-gpu"):
            with part(arguments), Program(executable, log, "--hidden", "--rest", WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=arguments) as program:
                time.sleep(14)
                for _ in range(2):
                    signal("show")
                    time.sleep(2)
                    signal("hide")
                    time.sleep(6)
                result[f"memory hidden {arguments}"] = memory(program.process.pid)
        quiet = "--disable-background-networking --disable-component-update --no-pings"
        for arguments in ("", quiet):
            with part(f"network {arguments}"), Program(executable, log, "--hidden", WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=arguments) as program:
                seen = set()
                for _ in range(9):
                    time.sleep(4)
                    seen.update(line.split(" ", 1)[1] for line in memory(program.process.pid)["network"] if "Bound" not in line)
                result[f"network in a minute {arguments}"] = sorted(seen)
        with part("attack"), Program(executable, log, "--probe"):
            time.sleep(9)
        with part("without WebView2"), Program(executable, log, WEBVIEW2_BROWSER_EXECUTABLE_FOLDER="C:\\none"):
            time.sleep(8)
            ImageGrab.grab().save(out / "web-no-runtime.png")
    words = log.read_text(encoding="utf-8", errors="replace")
    result["own count"] = [line[7:] for line in words.splitlines() if line.startswith("FRAMES")]
    print("--- log of", name, "---", flush=True)
    print(words[-3500:], flush=True)
    return result


def main():
    folder, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    ctypes.windll.winmm.timeBeginPeriod(1)
    print("screen", user32.GetSystemMetrics(0), user32.GetSystemMetrics(1), "Windows", sys.getwindowsversion(), flush=True)
    # Windows Server has animations off, and the web page obeys that.
    user32.SystemParametersInfoW(0x1043, 0, ctypes.c_void_p(1), 3)
    desktop = subprocess.Popen([sys.executable, str(HERE / "desktop.py")])
    time.sleep(3)
    results = {}
    try:
        for name in sys.argv[3:] or NAMES:
            executable = folder / f"study-{name}.exe"
            if executable.exists():
                results[name] = measure(name, executable, out)
                print(f"RESULT {name} {json.dumps(results[name], ensure_ascii=False)}", flush=True)
    finally:
        desktop.kill()
        (out / "results.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
