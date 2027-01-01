"""What Windows itself is asked for. The same for every prototype."""
import argparse
import ctypes
import threading
import time
from ctypes import wintypes

user32, kernel32, dwmapi = ctypes.windll.user32, ctypes.windll.kernel32, ctypes.windll.dwmapi
kernel32.CreateEventW.restype = wintypes.HANDLE
kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT)

TITLE, TRAY_TITLE = "ClipCascade study", "ClipCascade study tray"
WIDTH, HEIGHT = 972, 648  # Inside the frame, as in the mock-up.
TRAY = (360, 354)
PLACE = (16, 16)
DARK_TITLE, CORNERS, BORDER, CAPTION, CAPTION_TEXT, BACKDROP = 20, 33, 34, 35, 36, 38
MICA, ACRYLIC = 2, 3
LOOK = {
    False: {"walls": ("#dfeefc", "#8fd0ff", "#7fe3dc", "#a9b9ff", "#fff3dc"), "ink": "#0e1c33", "muted": "#43536b",
            "accent": "#0b5fd6", "accent2": "#1a86ee", "tint": "#0a56c2", "bad": "#b3261e", "ok": "#0c6b43",
            "tile": (255, 255, 255, 143), "tile2": (255, 255, 255, 199), "well": (20, 45, 90, 18),
            "pane": (255, 255, 255, 148), "rim": (242, 64, 178), "line": (20, 40, 80, 26), "shadow": (20, 40, 80, 15)},
    True: {"walls": ("#0a1426", "#12508f", "#0d6a74", "#37409a", "#14233f"), "ink": "#f2f6fc", "muted": "#c6d0e0",
           "accent": "#1863cf", "accent2": "#2f7fe6", "tint": "#a9d0ff", "bad": "#ffa69e", "ok": "#6ee0ad",
           "tile": (255, 255, 255, 22), "tile2": (255, 255, 255, 38), "well": (0, 0, 0, 61),
           "pane": (34, 46, 70, 148), "rim": (128, 15, 61), "line": (255, 255, 255, 28), "shadow": (0, 0, 0, 51)},
}


def options():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dark", action="store_true")
    parser.add_argument("--hidden", action="store_true", help="wait for the event before showing anything")
    parser.add_argument("--tray", choices=("acrylic", "still"), default="still",
                        help="what is behind the panel: Windows' own acrylic, or a still picture of the screen, blurred")
    parser.add_argument("--rest", action="store_true", help="web only: a hidden window gives back memory")
    parser.add_argument("--probe", action="store_true", help="web only: try what an attack would")
    parser.add_argument("--both", action="store_true", help="web only: open the panel too")
    return parser.parse_args()


def rgb(color):
    return tuple(bytes.fromhex(color[1:]))


def over(top, bottom):
    """A see-through colour on a solid one."""
    share = top[3] / 255
    return tuple(round(a * share + b * (1 - share)) for a, b in zip(top, bottom))


def attribute(handle, number, value):
    value = ctypes.c_int(value)
    return dwmapi.DwmSetWindowAttribute(wintypes.HWND(handle), number, ctypes.byref(value), 4) & 0xFFFFFFFF


def dress(handle, dark, caption=None, backdrop=None):
    """Title bar, corners and backdrop. Says what Windows answered (0 is yes)."""
    answers = {"dark title": attribute(handle, DARK_TITLE, int(dark)), "round corners": attribute(handle, CORNERS, 2)}
    if caption:
        red, green, blue = caption
        answers["caption colour"] = attribute(handle, CAPTION, red | green << 8 | blue << 16)
    if backdrop:
        class Margins(ctypes.Structure):
            _fields_ = [(name, ctypes.c_int) for name in ("left", "right", "top", "bottom")]
        answers["whole window is frame"] = dwmapi.DwmExtendFrameIntoClientArea(
            wintypes.HWND(handle), ctypes.byref(Margins(-1, -1, -1, -1))) & 0xFFFFFFFF
        answers["backdrop"] = attribute(handle, BACKDROP, backdrop)
    print("DWM", answers, flush=True)
    return answers


def on_event(name, action):
    """`action` runs, in a thread of its own, every time the measuring side sets this event."""
    handle = kernel32.CreateEventW(None, False, False, f"Local\\ccstudy-{name}")

    def wait():
        while kernel32.WaitForSingleObject(handle, 0xFFFFFFFF) == 0:
            action()
    threading.Thread(target=wait, daemon=True).start()


class Frames:
    """Counts what was drawn in one go, and says so once nothing has moved for a while."""

    def __init__(self, name):
        self.name, self.times = name, []

    def tick(self):
        self.times.append(time.perf_counter())
        if len(self.times) == 1:
            threading.Thread(target=self._tell, daemon=True).start()

    def _tell(self):
        while time.perf_counter() - self.times[-1] < .3:
            time.sleep(.05)
        times, self.times = self.times, []
        tell_frames(self.name, len(times), times[-1] - times[0], *self._longest(times))

    @staticmethod
    def _longest(times):
        gaps = [b - a for a, b in zip(times, times[1:])] or [0]
        return max(gaps), f" after frame {gaps.index(max(gaps)) + 1}"


def tell_frames(name, count, seconds, longest, where=""):
    if count > 4:
        print(f"FRAMES {name} {count} in {seconds:.2f} s: {(count - 1) / seconds:.0f} a second, longest gap {1000 * longest:.0f} ms{where}", flush=True)


def tray_place():
    area = wintypes.RECT()
    user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(area), 0)  # The screen without the taskbar.
    return area.right - TRAY[0] - 12, area.bottom - TRAY[1] - 12


def behind_tray():
    """A blurred picture of what the panel is going to cover. It never leaves the memory."""
    from PIL import ImageFilter, ImageGrab
    x, y = tray_place()
    picture = ImageGrab.grab((x, y, x + TRAY[0], y + TRAY[1]))
    small = picture.resize((TRAY[0] // 4, TRAY[1] // 4)).filter(ImageFilter.GaussianBlur(26 / 4))
    return small.resize(TRAY)


def fit(handle, x, y, width, height, flags=0x0014):  # Neither the order of the windows nor the focus changes.
    """Place a window so that its inside has this size."""
    outside, inside = wintypes.RECT(), wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(handle), ctypes.byref(outside))
    user32.GetClientRect(wintypes.HWND(handle), ctypes.byref(inside))
    user32.SetWindowPos(handle, None, x, y, width + outside.right - outside.left - inside.right,
                        height + outside.bottom - outside.top - inside.bottom, flags)


def tool_window(handle):
    """Not in the taskbar and not in Alt+Tab, like other panels of the tray."""
    style = user32.GetWindowLongW(wintypes.HWND(handle), -20)
    user32.SetWindowLongW(wintypes.HWND(handle), -20, style | 0x80 & ~0x40000)


def to_front(handle):
    user32.SetForegroundWindow(wintypes.HWND(handle))
