"""What every window in a process of its own needs: the pipe to the app, timers, focus and questions.

See utils/window_process.py for the other end of the pipe.
"""
import sys
import tkinter as tk
from tkinter import ttk

import i18n
from gui.theme import Theme, enable_dpi_awareness


class ChildWindow:
    def __init__(self, connection, title, root=None):
        self.connection = connection
        self.root = root or tk.Tk()
        self.root.withdraw()
        self.theme = Theme.current(self.root)
        self._sequence = 0
        self._callbacks = {}
        self._timers = set()
        self._closing = False
        self.prompt = None
        self.root.title(title)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.theme.apply(self.root)

    # For the window itself to fill in.

    def refresh(self):
        """The app has something new to show."""

    def focus_main(self):
        """Put the keyboard where the user will want it."""

    # Timers and place -------------------------------------------------------

    def _after(self, delay, action):
        def run():
            self._timers.discard(timer)
            action()

        timer = self.root.after(delay, run)
        self._timers.add(timer)
        return timer

    def _cancel(self, timer):
        self._timers.discard(timer)
        self.root.after_cancel(timer)

    def _place(self, width, height, min_width, min_height):
        px, root = self.theme.px, self.root
        width = min(px(width), root.winfo_screenwidth())
        height = min(px(height), root.winfo_screenheight() - px(80))
        x, y = (root.winfo_screenwidth() - width) // 2, (root.winfo_screenheight() - height) // 3
        root.minsize(px(min_width), px(min_height))
        root.geometry(f"{width}x{height}+{x}+{y}")
        self.focus()

    def focus(self):
        """Come to the front."""
        root = self.root
        if sys.platform == "darwin":
            try:
                from AppKit import NSApplication
                NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            except ImportError:
                pass
        root.deiconify()
        root.attributes("-topmost", True)
        root.lift()
        root.focus_force()
        self.focus_main()
        self._after(300, lambda: root.attributes("-topmost", False))

    # Talking to the app -----------------------------------------------------

    def _request(self, operation, callback=None, **values):
        self._sequence += 1
        if callback:
            self._callbacks[self._sequence] = callback
        try:
            self.connection.send({"op": operation, "seq": self._sequence, **values})
        except (OSError, ValueError):
            self.close()
        return self._sequence

    def _poll(self):
        try:
            while not self._closing and self.connection.poll():
                self._on_message(self.connection.recv())
        except (EOFError, OSError):  # The app has quit.
            self.close()
        if not self._closing:
            self._after(15, self._poll)

    def _on_message(self, message):
        event = message.get("event")
        if event == "changed":
            self.refresh()
        elif event == "focus":
            self.focus()
        elif event == "close":
            self.close()
        else:
            callback = self._callbacks.pop(message.get("reply"), None)
            if callback:
                callback(message["value"])

    # Questions --------------------------------------------------------------

    def _open_prompt(self, title, text):
        """A card over the window. Returns its body and its row of buttons, then call _show_prompt."""
        self._close_prompt()
        self._focus_before = self.root.focus_get()
        theme, px = self.theme, self.theme.px
        self.prompt = tk.Frame(self.root, background=theme.border)
        card = ttk.Frame(self.prompt, padding=px(20))
        card.pack(padx=1, pady=1)
        ttk.Label(card, text=title, style="Heading.TLabel", wraplength=px(320)).pack(anchor="w")
        ttk.Label(card, text=text, wraplength=px(320), justify="left").pack(anchor="w", pady=(px(8), px(16)))
        buttons = ttk.Frame(card)
        buttons.pack(side="bottom", anchor="e")
        return card, buttons

    def _open_page(self, title):
        """Like _open_prompt, but over the whole window. Returns its body and its row of buttons."""
        self._close_prompt()
        self._focus_before = self.root.focus_get()
        px = self.theme.px
        self.prompt = page = ttk.Frame(self.root, padding=px(20))
        ttk.Label(page, text=title, style="Title.TLabel").pack(anchor="w", pady=(0, px(12)))
        buttons = ttk.Frame(page)
        buttons.pack(side="bottom", fill="x", pady=(px(16), 0))
        body = ttk.Frame(page)
        body.pack(fill="both", expand=True)
        return body, buttons

    def _show_page(self, focused):
        self.prompt.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.prompt.grab_set()
        focused.focus_set()

    def _show_prompt(self, focused):
        self.prompt.place(relx=0.5, rely=0.45, anchor="center")
        self.prompt.grab_set()  # Nothing behind the question reacts to clicks.
        focused.focus_set()

    def _next_in_prompt(self, widget, backwards=False):
        """What the Tab key reaches next, without leaving the question for what is behind it."""
        for _ in range(500):
            widget = widget.tk_focusPrev() if backwards else widget.tk_focusNext()
            if str(widget).startswith(str(self.prompt) + "."):
                return widget
        return self.root.focus_get()

    def _tab_in_prompt(self, backwards=False):
        self._next_in_prompt(self.root.focus_get() or self.prompt, backwards).focus_set()

    def _close_prompt(self):
        if self.prompt is not None:
            prompt, self.prompt = self.prompt, None
            prompt.grab_release()
            prompt.destroy()
            # The window itself, when it opened with this page: a key would do nothing there.
            if self._focus_before not in (None, self.root) and self._focus_before.winfo_exists():
                self._focus_before.focus_set()
            else:
                self.focus_main()

    def close(self):
        if self._closing:
            return
        self._closing = True
        try:
            self.connection.close()
        except OSError:
            pass
        for timer in tuple(self._timers):
            self._cancel(timer)
        self.root.destroy()


def run(window_class, connection, options):
    enable_dpi_awareness()
    i18n.set_language(options["language"])
    window_class(connection).root.mainloop()
