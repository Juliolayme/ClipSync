"""A virtual X11 display with a user in front of it: keyboard, xclip, and eyes on the clipboard."""
import os
import subprocess
import threading
import time

from PIL import Image
from Xlib import X, XK, display, error
from Xlib.ext import xfixes, xtest

from harness import wait


class Screen:
    def __init__(self):
        read_end, write_end = os.pipe()
        self.server = subprocess.Popen(
            ["Xvfb", "-displayfd", str(write_end), "-screen", "0", "1280x900x24", "-nolisten", "tcp"],
            pass_fds=(write_end,), stderr=subprocess.DEVNULL)
        os.close(write_end)
        with os.fdopen(read_end) as number:
            self.name = ":" + number.readline().strip()
        self.display = display.Display(self.name)
        self.env = {**os.environ, "DISPLAY": self.name}
        self.changes = []  # When something was put on this clipboard, by anyone.
        threading.Thread(target=self._watch, daemon=True).start()
        wait(lambda: hasattr(self, "_watching"), "watching the clipboard", 5)

    def close(self):
        self.server.terminate()

    def _watch(self):
        own = display.Display(self.name)
        own.query_extension("XFIXES")
        own.xfixes_query_version()
        own.xfixes_select_selection_input(
            own.screen().root, own.intern_atom("CLIPBOARD"), xfixes.XFixesSetSelectionOwnerNotifyMask)
        own.sync()
        self._watching = True
        try:
            while True:
                event = own.next_event()
                if getattr(event, "owner", None):
                    self.changes.append(time.monotonic())
        except (error.ConnectionClosedError, OSError):
            pass

    # Clipboard, through xclip like any other program ------------------------

    def _put(self, content, *options):
        subprocess.run(["xclip", "-selection", "clipboard", *options], input=content, env=self.env,
                       check=True, timeout=20, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def copy(self, text):
        self._put(text.encode("utf-8"))

    def copy_image(self, png):
        self._put(png, "-t", "image/png")

    def copy_files(self, *paths):
        self._put("".join(path.as_uri() + "\r\n" for path in paths).encode(), "-t", "text/uri-list")

    def _take(self, *options):
        try:
            done = subprocess.run(["xclip", "-selection", "clipboard", "-o", *options], env=self.env,
                                  capture_output=True, timeout=5)
        except subprocess.TimeoutExpired:
            return None  # xclip waits forever when a large content is replaced while it reads.
        return done.stdout if done.returncode == 0 else None

    def text(self):
        content = self._take("-t", "UTF8_STRING")
        return None if content is None else content.decode("utf-8", errors="replace")

    def image(self):
        # xclip hands out a copied text under any name it is asked for.
        content = self._take("-t", "image/png")
        return content if content and content.startswith(b"\x89PNG") else None

    # Windows and keyboard ---------------------------------------------------

    def window(self, title):
        """The visible window with this title, or None."""
        for window in self.display.screen().root.query_tree().children:
            try:
                name = window.get_full_text_property(self.display.intern_atom("_NET_WM_NAME")) or window.get_wm_name()
                if name == title and window.get_attributes().map_state == X.IsViewable:
                    return window
                # Tk puts the titled window inside a wrapper it owns.
                for child in window.query_tree().children:
                    name = child.get_wm_name()
                    if name == title and child.get_attributes().map_state == X.IsViewable:
                        return window
            except error.XError:
                continue  # It closed meanwhile.
        return None

    def colors(self, window, left, top, width, height):
        """How many different colors a part of a window shows; an empty area has one or two."""
        try:
            data = window.get_image(left, top, width, height, X.ZPixmap, 0xFFFFFFFF).data
        except error.XError:
            return 0
        return len({data[index:index + 3] for index in range(0, len(data), 4)})

    def picture(self, window):
        size = window.get_geometry()
        raw = window.get_image(0, 0, size.width, size.height, X.ZPixmap, 0xFFFFFFFF).data
        return Image.frombytes("RGB", (size.width, size.height), raw, "raw", "BGRX")

    def key(self, name, shift=False, control=False):
        keysym = XK.string_to_keysym(name) if len(name) > 1 else ord(name)
        code = self.display.keysym_to_keycode(keysym)
        shift = shift or (len(name) == 1 and self.display.keycode_to_keysym(code, 0) != keysym)
        held = [self.display.keysym_to_keycode(modifier) for modifier, wanted in (
            (XK.XK_Shift_L, shift), (XK.XK_Control_L, control)) if wanted]
        for modifier in held:
            xtest.fake_input(self.display, X.KeyPress, modifier)
        xtest.fake_input(self.display, X.KeyPress, code)
        xtest.fake_input(self.display, X.KeyRelease, code)
        for modifier in held:
            xtest.fake_input(self.display, X.KeyRelease, modifier)
        self.display.sync()
        time.sleep(0.01)

    def type(self, text):
        for character in text:
            self.key(character)


def sign_in(app, password, server_url=None, username=None):
    """Fill in the sign-in window with the keyboard.

    The cursor starts in the first empty field: the user name on a new computer,
    the password once the app knows the account.
    """
    screen = app.screen
    wait(lambda: screen.window("ClipCascade"), f"{app.name}'s sign-in window", 30, 0.1)
    time.sleep(0.6)
    if username is not None:
        screen.key("Tab", shift=True)
        screen.type(server_url)
        screen.key("Tab")
        screen.type(username)
        screen.key("Tab")
    screen.type(password)
    screen.key("Return")
