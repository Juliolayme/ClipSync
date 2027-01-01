"""One system-wide keyboard shortcut on Windows."""
import logging
import sys
import threading

MODIFIERS = {"alt": 0x0001, "ctrl": 0x0002, "shift": 0x0004, "win": 0x0008}
_NO_REPEAT = 0x4000
_WM_HOTKEY = 0x0312
_WM_QUIT = 0x0012


def parse_hotkey(text):
    """Turn "Ctrl+Alt+H" into (modifiers, virtual key), or raise ValueError.

    The last part is a letter, a digit or F1 to F24. At least one of Ctrl, Alt
    and Win is required, or typing would trigger the shortcut.
    """
    *names, key = [part.strip().lower() for part in text.split("+")]
    modifiers = 0
    for name in names:
        if name not in MODIFIERS:
            raise ValueError(f"Unknown modifier key in shortcut: {name!r}")
        modifiers |= MODIFIERS[name]
    if not modifiers & ~MODIFIERS["shift"]:
        raise ValueError("A shortcut needs Ctrl, Alt or Win")
    if len(key) == 1 and key.isascii() and key.isalnum():
        return modifiers, ord(key.upper())
    if key[:1] == "f" and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        return modifiers, 0x70 + int(key[1:]) - 1
    raise ValueError(f"Unsupported key in shortcut: {key!r}")


def hotkey_text(modifiers, key):
    """The way this app writes a shortcut, the opposite of parse_hotkey."""
    names = [name for name, bit in (("Ctrl", 2), ("Alt", 1), ("Shift", 4), ("Win", 8)) if modifiers & bit]
    return "+".join((*names, chr(key) if key < 0x70 else f"F{key - 0x70 + 1}"))


class GlobalHotkey:
    """Calls back on its own thread. Does nothing when the shortcut is off or taken."""

    def __init__(self, text, callback, what="the history"):
        self.text = text
        self._what = what  # For the log.
        self._callback = callback
        self._thread = None
        self._thread_id = None
        self._ready = threading.Event()
        self.registered = False

    def start(self):
        """Register the shortcut and return whether it works."""
        if sys.platform != "win32" or not self.text:
            return False
        try:
            modifiers, key = parse_hotkey(str(self.text))
        except ValueError as error:
            logging.warning("The shortcut for %s is not usable: %s", self._what, error)
            return False
        self._thread = threading.Thread(
            target=self._run, args=(modifiers, key), name="GlobalHotkey", daemon=True)
        self._thread.start()
        self._ready.wait(5)
        return self.registered

    def _run(self, modifiers, key):
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        # Windows ties the shortcut and its messages to the registering thread.
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        self.registered = bool(user32.RegisterHotKey(None, 1, modifiers | _NO_REPEAT, key))
        if not self.registered:
            logging.warning(
                "The shortcut %s for %s is used by another program (error %d); use the tray menu instead",
                self.text, self._what, ctypes.get_last_error())
        self._ready.set()
        if not self.registered:
            return
        message = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                if message.message == _WM_HOTKEY:
                    try:
                        self._callback()
                    except Exception:
                        logging.exception("The shortcut for %s failed", self._what)
        finally:
            user32.UnregisterHotKey(None, 1)

    def stop(self):
        if self.registered and self._thread_id is not None:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
            self._thread.join(timeout=2)
            self.registered = False
