"""Fields for a new password, typed twice, with a button that makes one. In the window that moves an account and in
the sign-in window. What is wrong stands below its field; the rules are those of account/keys.py."""
import tkinter as tk
from tkinter import ttk

from account import keys
from account.moving import check_fields
from i18n import t

CURRENT, NEW, AGAIN = "current", "new", "again"
_LABELS = {CURRENT: "account_current_password", NEW: "account_new_password", AGAIN: "account_new_password_again"}


class NewPasswordFields(ttk.Frame):
    def __init__(self, parent, theme, width, ask_current=True):
        """`width` is that of the text in pixels at 100 %."""
        super().__init__(parent)
        self.theme, self.width = theme, width
        self.variables, self.entries, self.errors, self._toggles, self._shown = {}, {}, {}, {}, {}
        for name in ((CURRENT,) if ask_current else ()) + (NEW, AGAIN):
            self._add(name)
        px = theme.px
        row = ttk.Frame(self)
        row.pack(fill="x", pady=(px(2), 0))
        self.make_button = ttk.Button(row, text=t("account_make_password"), style="Small.TButton", command=self.make)
        self.make_button.pack(side="left")
        self.note = ttk.Label(self, style="Muted.TLabel", wraplength=px(width), justify="left")
        self.on_resize = lambda: None  # The window has to follow when a line comes or goes.

    def _add(self, name):
        px = self.theme.px
        box = ttk.Frame(self)
        box.pack(fill="x", pady=(0, px(12)))
        ttk.Label(box, text=t(_LABELS[name]), style="Small.TLabel").pack(anchor="w", pady=(0, px(4)))
        variable = self.variables[name] = tk.StringVar(master=self)
        entry = self.entries[name] = ttk.Entry(box, textvariable=variable, font=self.theme.body)
        entry.pack(fill="x")
        toggle = self._toggles[name] = ttk.Button(
            entry, style="FieldLink.TButton", takefocus=False, cursor="hand2",
            command=lambda: self._show(name, not self._shown[name]))
        toggle.place(relx=1.0, rely=0.5, x=-px(6), anchor="e")
        self._show(name, False)
        self.errors[name] = ttk.Label(box, style="Error.TLabel", wraplength=px(self.width), justify="left")
        variable.trace_add("write", lambda *_: self._typed(name))

    def _show(self, name, shown):
        """Typed text must not run underneath the button."""
        px = self.theme.px
        self._shown[name] = shown
        self._toggles[name].configure(text=t("hide" if shown else "show"))
        style = f"{name.capitalize()}Password.TEntry"
        self.theme.style.configure(
            style, padding=(px(12), px(9), self._toggles[name].winfo_reqwidth() + px(10), px(9)))
        self.entries[name].configure(show="" if shown else "•", style=style)

    def _typed(self, name):
        if name == NEW:
            password = self.variables[NEW].get()
            # Said while there is still time, and only about a password that would be taken.
            self._say(t("account_easy_to_mistype") if password and keys.refuse_new_password(password) is None
                      and keys.is_easy_to_mistype(password) else "")
        self.clear_error(name)

    def _say(self, text):
        if text == str(self.note.cget("text")):
            return
        self.note.configure(text=text)
        if text:
            self.note.pack(anchor="w", pady=(self.theme.px(8), 0))
        else:
            self.note.pack_forget()
        self.on_resize()

    def make(self):
        password = keys.generate_password()
        for name in (NEW, AGAIN):
            self.variables[name].set(password)
            self._show(name, True)
        self._say(t("account_password_made"))

    # What is wrong --------------------------------------------------------------------

    def clear_error(self, name):
        if self.errors[name].winfo_manager():
            self.errors[name].pack_forget()
            self.entries[name].state(["!invalid"])
            self.on_resize()

    def refuse(self, name, text):
        self.errors[name].configure(text=text)
        self.errors[name].pack(anchor="w", pady=(self.theme.px(4), 0))
        entry = self.entries[name]
        entry.state(["invalid"])
        entry.focus_set()
        entry.selection_range(0, "end")
        self.on_resize()

    def take(self, current=None):
        """The typed values by name, or None after showing what has to be corrected."""
        for name in self.errors:
            self.clear_error(name)
        values = {name: variable.get() for name, variable in self.variables.items()}
        wrong = check_fields(values.get(CURRENT, current), values[NEW], values[AGAIN])
        if wrong:
            self.refuse(wrong[0], t(f"account_field.{wrong[1]}"))
            return None
        return values

    def set_busy(self, busy):
        for widget in (*self.entries.values(), *self._toggles.values(), self.make_button):
            widget.state(["disabled" if busy else "!disabled"])

    def focus_first(self):
        next((entry for entry in self.entries.values() if not entry.get()), self.entries[NEW]).focus_set()

    def forget(self):
        for variable in self.variables.values():
            variable.set("")
