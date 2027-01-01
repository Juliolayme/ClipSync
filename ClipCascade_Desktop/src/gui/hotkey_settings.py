"""The fields for the shortcuts: in the sign-in window, and in a window of their own (gui/hotkeys_window.py)."""
import sys
import tkinter as tk
from tkinter import ttk

from gui.theme import Tooltip
from i18n import t
from utils.global_hotkey import MODIFIERS, hotkey_text
from utils.hotkeys import problem_with

_MODIFIER_KEYS = {
    "Control_L": "ctrl", "Control_R": "ctrl", "Alt_L": "alt", "Alt_R": "alt", "Shift_L": "shift", "Shift_R": "shift",
    "Win_L": "win", "Win_R": "win", "Super_L": "win", "Super_R": "win", "ISO_Level3_Shift": "alt", "Meta_L": "alt"}
_VIRTUAL_KEYS = {"ctrl": (0x11,), "alt": (0x12,), "shift": (0x10,), "win": (0x5B, 0x5C)}


def keys_of(event):
    """(modifiers, key) of a key press as RegisterHotKey wants them. The key is None for one that cannot be used."""
    windows = sys.platform == "win32"
    held = {name for name, bit in (("shift", 0x1), ("ctrl", 0x4), ("alt", 0x20000 if windows else 0x8))
            if event.state & bit}
    if windows:
        import ctypes
        # Tk says nothing about the Windows key, and AltGr has to count as Ctrl and Alt, as it does for Windows.
        held |= {name for name, keys in _VIRTUAL_KEYS.items()
                 if any(ctypes.windll.user32.GetKeyState(key) & 0x8000 for key in keys)}
        key = event.keycode  # The same key whatever the layout writes with it.
    else:
        name = event.keysym
        key = ord(name.upper()) if len(name) == 1 and name.isascii() else \
            0x6F + int(name[1:]) if name[:1] == "F" and name[1:].isdigit() else 0
    usable = 0x30 <= key <= 0x39 or 0x41 <= key <= 0x5A or 0x70 <= key <= 0x87
    return sum(MODIFIERS[name] for name in held), key if usable else None


class HotkeyField(ttk.Frame):
    """Shows one shortcut. Pressing keys in it chooses another one; it can be used with the keyboard alone."""

    def __init__(self, parent, theme, name, label, ask, width):
        super().__init__(parent)
        self.theme, self.name, self._ask = theme, name, ask
        self._default = ""
        self._shown = None  # What is set now, as text; None before the app has said so.
        px = theme.px
        ttk.Label(self, text=label, style="Small.TLabel").pack(anchor="w", pady=(0, px(4)))
        row = ttk.Frame(self)
        row.pack(fill="x")
        self.value = tk.StringVar(master=self)
        self.entry = ttk.Entry(row, textvariable=self.value, font=theme.body, width=10, state="readonly")
        self.entry.pack(side="left", fill="x", expand=True)
        self.button = ttk.Button(row, style="Small.TButton", command=self._press_button)
        self.button.pack(side="left", fill="y", padx=(px(6), 0))
        self.note = ttk.Label(self, style="Muted.TLabel", wraplength=px(width), justify="left")
        self.note.pack(anchor="w", fill="x", pady=(px(4), 0))
        for sequence, action in (("<KeyPress>", self._on_press), ("<KeyRelease>", self._on_release),
                                 ("<FocusIn>", self._on_focus), ("<FocusOut>", self._on_leave),
                                 ("<Destroy>", self._on_destroy)):
            self.entry.bind(sequence, action)

    def show(self, state):
        if state is None:
            return
        self._shown, self._default = state["text"], state["default"]
        self._show_value()
        if state["taken"] and not self._has_focus():
            self._say(t("hotkey_not_working", hotkey=self._shown), self.theme.warn)

    def _has_focus(self):
        return self.focus_get() is self.entry

    def _show_value(self):
        self.value.set(self._shown or t("hotkey_off"))
        self.button.configure(
            text=t("hotkey_turn_off") if self._shown else t("hotkey_use", hotkey=self._default))

    def _say(self, text, color=None):
        self.note.configure(text=text, foreground=color or self.theme.muted)

    # Keys ---------------------------------------------------------------------

    def _on_focus(self, _event):
        self._ask("wait_for_keys", waiting=True)
        if self._shown is not None:
            self._say(t("hotkey_press"))

    def _on_leave(self, _event):
        self._ask("wait_for_keys", waiting=False)
        if self._shown is None:
            return
        self._show_value()
        if self.note.cget("text") == t("hotkey_press"):
            self._say("")

    def _on_destroy(self, _event):
        """The window can close with the keyboard in this field, and nobody says then that it has left."""
        self._ask("wait_for_keys", waiting=False)

    def _on_press(self, event):
        modifiers, key = keys_of(event)
        plain = not modifiers & ~MODIFIERS["shift"]
        if plain and event.keysym in ("Tab", "ISO_Left_Tab"):
            return None  # Goes on to the next field.
        if self._shown is None:
            return "break"
        if event.keysym in _MODIFIER_KEYS:
            held = hotkey_text(modifiers | MODIFIERS[_MODIFIER_KEYS[event.keysym]], 0x30)[:-1]
            self.value.set(held + "…")
        elif plain and event.keysym == "Escape":
            self._show_value()
            self._say("")
            self.button.focus_set()  # The next Escape closes the window, as anywhere else.
        elif plain and event.keysym in ("BackSpace", "Delete"):
            self._choose("")
        elif not (plain and event.keysym in ("Return", "KP_Enter", "space")):
            problem = problem_with(modifiers, key)
            if problem:
                self._refuse(problem, modifiers, key)
            else:
                self._choose(hotkey_text(modifiers, key))
        return "break"

    def _on_release(self, event):
        if event.keysym in _MODIFIER_KEYS and self._shown is not None:
            self._show_value()

    def _refuse(self, problem, modifiers=0, key=None, text=""):
        self._show_value()
        letter = chr(key) if key is not None and key < 0x70 else "H"
        self._say(t(f"hotkey_problem.{problem}", hotkey=text or hotkey_text(modifiers, key or 0x30), letter=letter),
                  self.theme.danger)

    # Choosing -----------------------------------------------------------------

    def _press_button(self):
        self._choose("" if self._shown else self._default)

    def _choose(self, text):
        def answered(result):
            if result is None or not self.winfo_exists():
                return
            if result["problem"]:
                self._refuse(result["problem"], text=text)
                return
            self._shown = text
            self._show_value()
            if result["types"]:
                self._say(t("hotkey_types", hotkey=text, character=result["types"]), self.theme.warn)
            else:
                self._say(t("hotkey_saved", hotkey=text) if text else t("hotkey_saved_off"), self.theme.ok)

        self._ask("set", answered, name=self.name, text=text)


class HotkeySettings(ttk.Frame):
    """`ask(operation, callback=None, **values)` reaches utils/hotkeys_panel.py."""

    def __init__(self, parent, theme, ask, width):
        super().__init__(parent)
        self._ask = ask
        px = theme.px
        self.history = HotkeyField(self, theme, "history", t("hotkey_history"), ask, width)
        self.history.pack(fill="x")
        self.paste_var = tk.BooleanVar(master=self, value=True)
        self.paste_box = ttk.Checkbutton(
            self, text=t("paste_on_enter"), variable=self.paste_var, style="Setting.TCheckbutton",
            command=self._set_paste)
        self.paste_box.pack(fill="x", pady=(px(8), 0))
        Tooltip(theme, [self.paste_box], t("help_paste_on_enter"))
        self.plain_text = HotkeyField(self, theme, "plain_text", t("hotkey_plain"), ask, width)
        self.plain_text.pack(fill="x", pady=(px(12), 0))
        self.refresh()

    def refresh(self):
        def show(answer):
            if answer is not None and self.winfo_exists():
                self.history.show(answer["hotkeys"]["history"])
                self.plain_text.show(answer["hotkeys"]["plain_text"])
                self.paste_var.set(answer["paste"])

        self._ask("hotkeys", show)

    def _set_paste(self):
        def saved(done):
            if not done:
                self.refresh()
                self.history._say(t("preferences_not_saved"), self.history.theme.danger)

        self._ask("paste", saved, enabled=self.paste_var.get())
