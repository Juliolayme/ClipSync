"""The shortcuts a person can choose, and what speaks against a choice. Windows only."""
import logging
import sys
import threading

from utils.global_hotkey import MODIFIERS, GlobalHotkey, hotkey_text, parse_hotkey

FIELDS = {"history": "history_hotkey", "plain_text": "plain_text_hotkey"}
DEFAULTS = {"history": "Ctrl+Alt+H", "plain_text": "Ctrl+Alt+P"}
_VK_SHIFT, _VK_CONTROL, _VK_MENU = 0x10, 0x11, 0x12
_LEAVE_KEYBOARD_ALONE = 4  # For ToUnicodeEx: a dead key must not change what is typed next.


def problem_with(modifiers, key):
    """Why these keys are no shortcut for every program: "key", "modifier", "common", or "".

    Only for a new choice. What is in the settings already goes on working.
    """
    if key is None:
        return "key"
    strong = [bit for bit in (MODIFIERS["ctrl"], MODIFIERS["alt"], MODIFIERS["win"]) if modifiers & bit]
    if not strong:
        return "modifier"
    alone = len(strong) == 1 and not modifiers & MODIFIERS["shift"]
    if alone and (key < 0x70 or key == 0x73 or modifiers & MODIFIERS["win"]):
        return "common"  # Ctrl+C would stop working everywhere. 0x73 is F4, which closes windows.
    return ""


def character_typed_by(modifiers, key, layouts=None):
    """What one of the person's keyboard layouts types with these keys, or "".

    AltGr is Ctrl and Alt for Windows, so a shortcut with both can take a character away.
    """
    if sys.platform != "win32" or modifiers & 0b1011 != MODIFIERS["ctrl"] | MODIFIERS["alt"]:
        return ""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    user32.GetKeyboardLayoutList.argtypes = (ctypes.c_int, ctypes.c_void_p)
    user32.MapVirtualKeyExW.argtypes = (wintypes.UINT, wintypes.UINT, ctypes.c_void_p)
    user32.ToUnicodeEx.argtypes = (
        wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.LPWSTR, ctypes.c_int, wintypes.UINT, ctypes.c_void_p)
    if layouts is None:
        found = (ctypes.c_void_p * 64)()
        layouts = found[:user32.GetKeyboardLayoutList(len(found), found)]

    def typed(layout, *held):
        down, text = (ctypes.c_ubyte * 256)(), ctypes.create_unicode_buffer(9)
        for one in held:
            down[one] = 0x80
        count = user32.ToUnicodeEx(
            key, user32.MapVirtualKeyExW(key, 0, layout), down, text, 8, _LEAVE_KEYBOARD_ALONE, layout)
        text = text.value[:abs(count)]
        return text if text.strip() and text.isprintable() else ""

    shift = (_VK_SHIFT,) if modifiers & MODIFIERS["shift"] else ()
    for layout in layouts:
        text = typed(layout, _VK_CONTROL, _VK_MENU, *shift)
        # The Vietnamese layout types the letter itself, and nobody needs AltGr for that.
        if text and text.lower() != typed(layout).lower():
            return text
    return ""


class Hotkeys:
    """Both shortcuts of the app. A new one counts at once, and an old one stays until the new one works."""

    def __init__(self, config, hotkey=GlobalHotkey):
        self.config = config
        self._hotkey = hotkey
        self._callbacks = None  # {name: callback} once the app listens.
        self._active = {}  # name -> GlobalHotkey that works.
        self._waiting = False  # A field waits for keys. Registered ones would never reach it.
        self._lock = threading.RLock()
        self.on_change = None

    def text(self, name):
        return str(self.config.data.get(FIELDS[name]) or "")

    def working(self, name):
        """The shortcut as the tray shows it: empty when it is off or taken."""
        with self._lock:
            return self._active[name].text if name in self._active else ""

    def snapshot(self):
        with self._lock:
            listens = self._callbacks is not None and not self._waiting
            return {name: {"text": self.text(name), "default": DEFAULTS[name],
                           "taken": bool(listens and self.text(name) and name not in self._active)}
                    for name in FIELDS}

    def start(self, callbacks):
        with self._lock:
            self._callbacks = callbacks
            self._register_all()
        self._changed()

    def stop(self):
        with self._lock:
            self._callbacks = None
            self._let_go()

    def _let_go(self):
        for hotkey in self._active.values():
            hotkey.stop()
        self._active = {}

    def _try(self, name, text):
        hotkey = self._hotkey(text, (self._callbacks or {}).get(name, lambda: None), what=name.replace("_", " "))
        return hotkey if hotkey.start() else None

    def _register_all(self):
        for name in FIELDS:
            if name not in self._active and self.text(name):
                hotkey = self._try(name, self.text(name))
                if hotkey is not None:
                    self._active[name] = hotkey

    def _changed(self):
        if self.on_change is not None:
            self.on_change()

    def wait_for_keys(self, waiting):
        """While a field waits, pressing the present shortcut must reach it and not open anything."""
        with self._lock:
            if waiting == self._waiting:
                return
            self._waiting = waiting
            if self._callbacks is None:
                return
            if waiting:
                self._let_go()
            else:
                self._register_all()
        if not waiting:
            self._changed()

    def set(self, name, text):
        """Returns {"problem": "" or why not, "types": a character that can no longer be typed}."""
        with self._lock:
            result = self._set(name, text)
        if not result["problem"]:
            self._changed()
        return result

    def _set(self, name, text):
        new, types = None, ""
        if text:
            try:
                modifiers, key = parse_hotkey(text)
            except ValueError:
                return {"problem": "key", "types": ""}
            problem, text = problem_with(modifiers, key), hotkey_text(modifiers, key)
            if problem:
                return {"problem": problem, "types": ""}
            if any(other != name and self._means(other) == (modifiers, key) for other in FIELDS):
                return {"problem": "same", "types": ""}
            working = self._active.get(name)
            if working is not None and self._means(name) == (modifiers, key):
                new = working
            else:
                new = self._try(name, text)
                if new is None:
                    return {"problem": "taken", "types": ""}
            types = character_typed_by(modifiers, key)
        old = self._active.pop(name, None)
        saved = self.config.save_preferences({FIELDS[name]: text})
        keep, drop = (new, old) if saved else (old, new)
        if drop is not None and drop is not keep:
            drop.stop()
        if keep is not None:
            if self._callbacks is None or self._waiting:
                keep.stop()  # It was only tried.
            else:
                self._active[name] = keep
        if not saved:
            logging.error("A shortcut could not be saved")
            return {"problem": "not_saved", "types": ""}
        return {"problem": "", "types": types}

    def _means(self, name):
        try:
            return parse_hotkey(self.text(name))
        except ValueError:
            return None
