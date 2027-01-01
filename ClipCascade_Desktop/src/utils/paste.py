"""Paste what was chosen in the history into the window that was in front before. Windows only.

The app notes that window when the shortcut is pressed (Paster). The history window, which has the keyboard by
then and so may hand it on, brings the other window back and presses Ctrl+V there (paste_into). Nothing is
read from any window, and no key is looked at but those that have to be let go first.
"""
import logging
import multiprocessing
import os
import sys
import time

LET_GO_SEC = 1.0  # How long keys may stay down before it remains a copy.
FRONT_SEC = 0.5
FOCUS_SEC = 0.3
PASTED = "pasted"

_CONSOLE = "ConsoleWindowClass"
# The desktop and the taskbar have no place for text. In the others Ctrl+V means something else.
_NOT_FOR_PASTING = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "mintty", "PuTTY", "KiTTY", "Vim", "Emacs"}
_VK_RETURN, _VK_SHIFT, _VK_CONTROL, _VK_MENU, _VK_LWIN, _VK_RWIN, _VK_V = 0x0D, 0x10, 0x11, 0x12, 0x5B, 0x5C, 0x56
_KEYS_IN_THE_WAY = (_VK_RETURN, _VK_SHIFT, _VK_CONTROL, _VK_MENU, _VK_LWIN, _VK_RWIN)
_KEY_UP = 0x0002
_PROCESS_QUERY_LIMITED_INFORMATION, _TOKEN_QUERY, _TOKEN_INTEGRITY_LEVEL = 0x1000, 0x0008, 25

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    class _KeyboardInput(ctypes.Structure):
        _fields_ = [("key", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]

    class _AnyInput(ctypes.Union):
        _fields_ = [("keyboard", _KeyboardInput), ("room", ctypes.c_byte * (32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 24))]

    class _Input(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("any", _AnyInput)]

    class _ThreadInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("flags", wintypes.DWORD)] + [
            (name, wintypes.HWND) for name in ("active", "focus", "capture", "menu", "moving", "caret")
        ] + [("caret_place", wintypes.RECT)]

    _user32.GetForegroundWindow.restype = wintypes.HWND
    for _name in ("IsWindow", "IsWindowVisible", "IsWindowEnabled", "IsIconic", "IsHungAppWindow", "SetForegroundWindow"):
        getattr(_user32, _name).argtypes = (wintypes.HWND,)
    _user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int)
    _user32.GetGUIThreadInfo.argtypes = (wintypes.DWORD, ctypes.POINTER(_ThreadInfo))
    _kernel32.OpenProcess.restype = _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _advapi32.OpenProcessToken.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
    _advapi32.GetTokenInformation.argtypes = (
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
    _advapi32.GetSidSubAuthorityCount.argtypes = _advapi32.GetSidSubAuthority.argtypes = None
    _advapi32.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
    _advapi32.GetSidSubAuthority.restype = ctypes.POINTER(wintypes.DWORD)


# Seen from the app ----------------------------------------------------------------

def window_in_front():
    """{"window", "thread", "process", "class"} of the window that has the keyboard, or None."""
    if sys.platform != "win32":
        return None
    window = _user32.GetForegroundWindow()
    return _about(window) if window else None


def _about(window):
    process, name = wintypes.DWORD(), ctypes.create_unicode_buffer(64)
    thread = _user32.GetWindowThreadProcessId(window, ctypes.byref(process))
    _user32.GetClassNameW(window, name, len(name))
    return {"window": window, "thread": thread, "process": process.value, "class": name.value} if thread else None


def _own_processes():
    return {os.getpid(), *(child.pid for child in multiprocessing.active_children())}


class Paster:
    """The window to paste into, kept from the moment the shortcut was pressed until the history is opened otherwise."""

    def __init__(self, config, find_copied, front=window_in_front, own=_own_processes):
        """`find_copied(copied)` is the number of the clipboard's present change if it holds just that, else None."""
        self.config = config
        self._find_copied, self._front, self._own = find_copied, front, own
        self.target = None

    def remember(self):
        """Call it at once when the shortcut arrives: a moment later our own window is in front."""
        front = self._front()
        if front is not None and front["process"] in self._own():
            return  # The history is there already, and so is what it knows, if anything.
        self.target = front if front is not None and front["class"] not in _NOT_FOR_PASTING else None

    def forget(self):
        self.target = None

    @property
    def ready(self):
        return self.target is not None and bool(self.config.data.get("paste_on_enter", True))

    def order(self, kind, copied):
        """What the history window needs to paste what was just put on the clipboard. True if it is to stay a copy."""
        target = self.target
        if target is None:
            return True
        position = self._find_copied(copied)
        problem = "" if position is not None else "changed"
        if not problem and kind == "text" and target["class"] == _CONSOLE and "\n" in copied[1].replace("\r", "\n"):
            problem = "lines"  # A console runs each of them at once. Newer terminals ask by themselves.
        return {"into": target, "position": position, "problem": problem}

    @staticmethod
    def ended(result):
        if result != PASTED:
            logging.info("Copied without pasting (%s)", result)


# Seen from the history window -------------------------------------------------------

def another_is_in_front():
    """Whether a window of another program has the keyboard now."""
    front = window_in_front()
    return front is not None and front["process"] != os.getpid()


def keys_held():
    """Whether a key is down that would turn Ctrl+V into something else, or go on typing in the other window."""
    return any(_user32.GetAsyncKeyState(key) & 0x8000 for key in _KEYS_IN_THE_WAY)


def integrity_level(process_id=None):
    """How much a program may do, as Windows counts it, or None when it does not say. Own one without an id."""
    process = _kernel32.GetCurrentProcess() if process_id is None else _kernel32.OpenProcess(
        _PROCESS_QUERY_LIMITED_INFORMATION, False, process_id)
    token = wintypes.HANDLE()
    try:
        if not process or not _advapi32.OpenProcessToken(process, _TOKEN_QUERY, ctypes.byref(token)):
            return None
        label, size = (ctypes.c_void_p * 32)(), wintypes.DWORD()
        if not _advapi32.GetTokenInformation(
                token, _TOKEN_INTEGRITY_LEVEL, label, ctypes.sizeof(label), ctypes.byref(size)):
            return None
        sid = ctypes.c_void_p(label[0])
        return _advapi32.GetSidSubAuthority(sid, _advapi32.GetSidSubAuthorityCount(sid)[0] - 1)[0]
    finally:
        if token:
            _kernel32.CloseHandle(token)
        if process and process_id is not None:
            _kernel32.CloseHandle(process)


def refuses_keys(process_id):
    """Windows drops keys sent to a program with more rights, and tells the sender that all went well."""
    own, other = integrity_level(), integrity_level(process_id)
    return other is None or own is None or other > own


def press_paste():
    """Press Ctrl+V. Returns whether Windows took the keys, which does not say that they arrive."""
    keys = (_Input * 4)()
    for event, (key, flags) in zip(keys, ((_VK_CONTROL, 0), (_VK_V, 0), (_VK_V, _KEY_UP), (_VK_CONTROL, _KEY_UP))):
        event.type = 1
        event.any.keyboard = _KeyboardInput(key, _user32.MapVirtualKeyW(key, 0), flags, 0, 0)
    taken = _user32.SendInput(len(keys), keys, ctypes.sizeof(_Input))
    if 0 < taken < len(keys):  # Nothing may stay down. To let a key go that is up changes nothing.
        _user32.SendInput(2, ctypes.cast(ctypes.byref(keys, 2 * ctypes.sizeof(_Input)), ctypes.POINTER(_Input)),
                          ctypes.sizeof(_Input))
    return taken == len(keys)


def _bring_to_front(target):
    """Only a window that has the keyboard may do this, and nobody else's is taken away."""
    window, front = target["window"], window_in_front()
    if front is not None and front["window"] != window and front["process"] != os.getpid():
        return False  # The person has gone on to another program meanwhile.
    _user32.SetForegroundWindow(window)
    deadline = time.monotonic() + FRONT_SEC
    while _user32.GetForegroundWindow() != window:
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    # Some programs put the cursor back only after they have been told.
    info = _ThreadInfo(size=ctypes.sizeof(_ThreadInfo))
    deadline = time.monotonic() + FOCUS_SEC
    while time.monotonic() < deadline and not (
            _user32.GetGUIThreadInfo(target["thread"], ctypes.byref(info)) and info.focus):
        time.sleep(0.01)
    time.sleep(0.03)
    return _user32.GetForegroundWindow() == window


def _is_there(target):
    """The same window and not another one that got its number, and able to take a key."""
    window = target["window"]
    return bool(
        _user32.IsWindow(window) and _about(window) == target and _user32.IsWindowVisible(window)
        and _user32.IsWindowEnabled(window) and not _user32.IsIconic(window) and not _user32.IsHungAppWindow(window))


def bring_back(target):
    """For the person to paste there by hand."""
    if _is_there(target) and not keys_held():
        _user32.SetForegroundWindow(target["window"])


def paste_into(target, position):
    """Returns "pasted", or why it stayed a copy: gone, elevated, held, changed, front or blocked."""
    if not _is_there(target):
        return "gone"
    if refuses_keys(target["process"]):
        bring_back(target)
        return "elevated"
    if keys_held():
        return "held"
    if _user32.GetClipboardSequenceNumber() != position:
        return "changed"
    if not _bring_to_front(target):
        return "front"
    if keys_held():
        return "held"
    if _user32.GetClipboardSequenceNumber() != position:
        return "changed"
    return PASTED if press_paste() else "blocked"
