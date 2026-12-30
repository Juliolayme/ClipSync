"""Which program put something on the clipboard, and what the user decided about it.

Windows knows the window that owns the clipboard, X11 the connection. Neither always tells: a program can
leave no owner, or close before it is asked. Then there is no name, and nothing pretends otherwise.
"""
import logging
import os
import sys

from core import constants
from core.constants import LINUX, PLATFORM, WINDOWS

MAX_RULES = 100
HERE = "here"  # Keep it in the history of this device, do not send it.
NOTHING = "nothing"  # Neither send nor keep it; it is not even read.


def supported():
    if PLATFORM == WINDOWS:
        return True
    if not PLATFORM.startswith(LINUX):
        return False
    # Under Wayland the owner that X11 names is only the bridge between the two.
    return bool(constants.XMODE and not constants.LINUX_USE_CLI_UI and not os.environ.get("WAYLAND_DISPLAY"))


def tidy(name):
    """What was typed or found, as a bare program name; "" if nothing is left."""
    return " ".join(str(name).replace("/", "\\").rsplit("\\", 1)[-1].strip(' "').split())[:100]


def _key(name):
    name = tidy(name).casefold()
    return name[:-4] if name.endswith(".exe") else name


def same_program(first, second):
    return _key(first) == _key(second)


class ProgramRules:
    """The user's list, in the settings as [{"name", "keep"}]."""

    FIELD = "program_rules"

    def __init__(self, config):
        self.config = config
        self.on_change = None

    def list(self):
        rules = self.config.data.get(self.FIELD)
        return [{"name": tidy(rule["name"]), "keep": bool(rule.get("keep", True))}
                for rule in rules if isinstance(rule, dict) and tidy(rule.get("name", ""))] if isinstance(rules, list) else []

    def rule_for(self, name):
        """HERE, NOTHING, or None for an ordinary program and for one without a name."""
        if not name:
            return None
        for rule in self.list():
            if same_program(rule["name"], name):
                return HERE if rule["keep"] else NOTHING
        return None

    def set(self, name, keep):
        """Add a program, or change what is done for it. Returns False if that could not be saved."""
        name = tidy(name)
        rules = self.list()
        found = next((rule for rule in rules if same_program(rule["name"], name)), None)
        if found is None:
            if not name or len(rules) >= MAX_RULES:
                return False
            rules.append({"name": name, "keep": keep})
        else:
            found["keep"] = keep
        return self._save(rules)

    def remove(self, name):
        return self._save([rule for rule in self.list() if not same_program(rule["name"], name)])

    def _save(self, rules):
        if not self.config.save_preferences({self.FIELD: rules}):
            return False
        if self.on_change is not None:
            self.on_change()
        return True


def clipboard_owner():
    """The name of the program that owns the clipboard now, or None."""
    try:
        return _windows_owner() if PLATFORM == WINDOWS else _x11_owner() if supported() else None
    except Exception as error:
        logging.info("Could not see which program owns the clipboard (%s)", type(error).__name__)
        return None


def running():
    """[{name, title}] of the programs with a window, for choosing one. Never this app itself."""
    try:
        found = _windows_running() if PLATFORM == WINDOWS else _x11_running() if supported() else {}
    except Exception as error:
        logging.info("Could not list the running programs (%s)", type(error).__name__)
        return []
    return sorted(({"name": name, "title": title} for name, title in found.items()),
                  key=lambda program: (program["title"] or program["name"]).casefold())


# Windows ------------------------------------------------------------------------

# These stand between the user and the program whose window it is.
_FRAME = "applicationframehost.exe"
_BROKERS = ("runtimebroker.exe", "svchost.exe")
_WEB_VIEW = "msedgewebview2.exe"


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _WindowVisitor = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    for _library, _name, _result, _arguments in (
        (_user32, "GetClipboardOwner", wintypes.HWND, ()),
        (_user32, "GetForegroundWindow", wintypes.HWND, ()),
        (_user32, "GetWindowThreadProcessId", wintypes.DWORD, (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))),
        (_user32, "EnumWindows", wintypes.BOOL, (_WindowVisitor, wintypes.LPARAM)),
        (_user32, "EnumChildWindows", wintypes.BOOL, (wintypes.HWND, _WindowVisitor, wintypes.LPARAM)),
        (_user32, "IsWindowVisible", wintypes.BOOL, (wintypes.HWND,)),
        (_user32, "GetWindowTextLengthW", ctypes.c_int, (wintypes.HWND,)),
        (_user32, "GetWindow", wintypes.HWND, (wintypes.HWND, wintypes.UINT)),
        (_kernel32, "OpenProcess", wintypes.HANDLE, (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)),
        (_kernel32, "CloseHandle", wintypes.BOOL, (wintypes.HANDLE,)),
        (_kernel32, "QueryFullProcessImageNameW", wintypes.BOOL,
         (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))),
        (_kernel32, "CreateToolhelp32Snapshot", wintypes.HANDLE, (wintypes.DWORD, wintypes.DWORD)),
    ):
        _function = getattr(_library, _name)
        _function.restype, _function.argtypes = _result, _arguments

    class _ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    for _name in ("Process32FirstW", "Process32NextW"):
        _function = getattr(_kernel32, _name)
        _function.restype, _function.argtypes = wintypes.BOOL, (wintypes.HANDLE, ctypes.POINTER(_ProcessEntry))


def _process_of(window):
    number = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(window, ctypes.byref(number))
    return number.value


def _path_of(process):
    handle = _kernel32.OpenProcess(0x1000, False, process)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        size = wintypes.DWORD(1024)
        path = ctypes.create_unicode_buffer(size.value)
        if _kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
            return path.value
        return None
    finally:
        _kernel32.CloseHandle(handle)


def _all_processes():
    """{process: (parent, name)}; also of programs that run as administrator."""
    snapshot = _kernel32.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    found, entry = {}, _ProcessEntry(dwSize=ctypes.sizeof(_ProcessEntry))
    try:
        more = _kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            found[entry.th32ProcessID] = (entry.th32ParentProcessID, entry.szExeFile)
            more = _kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        _kernel32.CloseHandle(snapshot)
    return found


def _name_of(process):
    """The program behind a process. A web view is only a part of the program that started it."""
    if not process:
        return None
    path = _path_of(process)
    name = tidy(path) if path else _all_processes().get(process, (0, ""))[1]
    if name.casefold() == _WEB_VIEW:
        processes = _all_processes()
        for _ in range(8):
            process, name = processes.get(process, (0, ""))
            if name.casefold() != _WEB_VIEW:
                break
            name = processes.get(process, (0, ""))[1] or name
            if name.casefold() != _WEB_VIEW:
                break
    return name or None


def _program_of(window):
    """The program of a window. The frame around a Store app belongs to Windows; the app is inside."""
    process = _process_of(window)
    name = _name_of(process)
    if not name or name.casefold() != _FRAME:
        return name
    inside = []

    def visit(child, _):
        other = _process_of(child)
        if other != process:
            inside.append(other)
            return False
        return True

    _user32.EnumChildWindows(window, _WindowVisitor(visit), 0)
    return _name_of(inside[0]) if inside else None


def _windows_owner():
    window = _user32.GetClipboardOwner()
    if not window or _process_of(window) == os.getpid():
        return None
    name = _program_of(window)
    if name and name.casefold() in _BROKERS:
        # Windows copies on behalf of some Store apps. The app in front is then the best guess there is.
        front = _user32.GetForegroundWindow()
        name = _program_of(front) if front and _process_of(front) != os.getpid() else None
    return name


def _windows_running():
    found, own = {}, os.getpid()

    def visit(window, _):
        # Without a title or with an owner it is a part of another window.
        if (_user32.IsWindowVisible(window) and _user32.GetWindowTextLengthW(window)
                and not _user32.GetWindow(window, 4) and _process_of(window) != own):  # GW_OWNER
            name = _program_of(window)
            if name and name not in found:
                found[name] = _description(_process_of(window), name)
        return True

    _user32.EnumWindows(_WindowVisitor(visit), 0)
    return found


def _description(process, name):
    """What the program calls itself, like "Google Chrome"; "" if that is not known."""
    path = _path_of(process)
    if not path or tidy(path).casefold() != name.casefold():
        return ""  # Inside a frame or a web view: that name would be the one of Windows.
    try:
        import win32api
        language, page = win32api.GetFileVersionInfo(path, r"\VarFileInfo\Translation")[0]
        text = win32api.GetFileVersionInfo(path, rf"\StringFileInfo\{language:04x}{page:04x}\FileDescription")
        return " ".join((text or "").split())[:80]
    except Exception:  # pywin32 has an error class of its own, and many programs say nothing.
        return ""


# X11 ----------------------------------------------------------------------------

def _x11(work):
    from Xlib import display
    connection = display.Display()
    try:
        return work(connection)
    finally:
        connection.close()


def _x11_process(connection, window):
    """X11 knows the process behind any window, also behind a hidden one that says nothing about itself."""
    from Xlib.ext import res
    answer = connection.res_query_client_ids([{"client": window.id, "mask": res.LocalClientPIDMask}])
    return next((entry.value[0] for entry in answer.ids if entry.value), None)


def _linux_name(process):
    if not process or process == os.getpid():
        return None
    try:
        path = os.readlink(f"/proc/{process}/exe")
        return tidy(path.removesuffix(" (deleted)")) or None
    except OSError:
        pass
    try:  # Password managers hide that from others, but not their short name.
        with open(f"/proc/{process}/comm", encoding="utf-8", errors="replace") as source:
            return tidy(source.read()) or None
    except OSError:
        return None


def _x11_owner():
    def ask(connection):
        window = connection.get_selection_owner(connection.get_atom("CLIPBOARD"))
        return _linux_name(_x11_process(connection, window)) if window else None
    return _x11(ask)


def _x11_running():
    def ask(connection):
        found = {}
        listed = connection.screen().root.get_full_property(connection.get_atom("_NET_CLIENT_LIST"), 0)
        for number in listed.value if listed else ():
            window = connection.create_resource_object("window", number)
            try:
                name = _linux_name(_x11_process(connection, window))
                kind = window.get_wm_class()
            except Exception:  # Closed meanwhile.
                continue
            if name and name not in found:
                found[name] = kind[1] if kind and kind[1].casefold() != name.casefold() else ""
        return found
    return _x11(ask)
