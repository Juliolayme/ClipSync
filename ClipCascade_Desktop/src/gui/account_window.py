"""The window "Change to the new key?" (docs/v1/KEYS.md, section 8). Runs in its own process; see account/panel.py."""
import tkinter as tk
from tkinter import ttk

from gui import child_window
from gui.new_password import NewPasswordFields
from i18n import t

WIDTH = 520
INSIDE = WIDTH - 48
SAY_WAITING_AFTER_MS = 1000


class AccountWindow(child_window.ChildWindow):
    def __init__(self, connection, root=None):
        super().__init__(connection, "ClipCascade", root)
        self.busy = False
        self.state = ""  # Of the last answer.
        self._waiting_timer = None
        self._build()
        self.root.resizable(False, False)
        self.root.bind("<Escape>", lambda event: self.close())
        for sequence in ("<Return>", "<KP_Enter>"):
            self.root.bind(sequence, self._on_return)
        self._center()
        self.focus()
        self._poll()

    # Layout -----------------------------------------------------------------

    def _build(self):
        px = self.theme.px
        self.page = page = ttk.Frame(self.root, padding=px(24))
        page.pack(fill="both", expand=True)
        ttk.Frame(page, width=px(INSIDE)).pack()  # Sets the width of the window.
        self.title_label = ttk.Label(
            page, text=t("account_move_title"), style="Title.TLabel", wraplength=px(INSIDE), justify="left")
        self.title_label.pack(anchor="w")
        self.old_label = ttk.Label(page, text=t("account_old_protection"), style="Muted.TLabel")
        self.old_label.pack(anchor="w", pady=(px(4), 0))
        self.text_label = ttk.Label(page, text=t("account_move_text"), wraplength=px(INSIDE), justify="left")
        self.text_label.pack(anchor="w", pady=(px(12), px(16)))
        self.fields = NewPasswordFields(page, self.theme, INSIDE)
        self.fields.on_resize = self._fit
        self.fields.pack(fill="x")
        self.message = ttk.Label(page, wraplength=px(INSIDE), justify="left")
        self.buttons = ttk.Frame(page)
        self.buttons.pack(fill="x", pady=(px(20), 0))
        self.main_button = ttk.Button(
            self.buttons, text=t("account_move_now"), style="Accent.TButton", command=self._move)
        self.main_button.pack(side="right")
        self.later_button = ttk.Button(self.buttons, text=t("update_later"), command=self.close)
        self.later_button.pack(side="right", padx=(0, px(8)))

    def _center(self):
        root = self.root
        root.update_idletasks()
        width, height = root.winfo_reqwidth(), root.winfo_reqheight()
        root.geometry(f"+{(root.winfo_screenwidth() - width) // 2}+{max(0, (root.winfo_screenheight() - height) // 3)}")

    def _fit(self):
        self.root.update_idletasks()
        self.root.geometry("")

    def _on_return(self, _event):
        focused = self.root.focus_get()
        if isinstance(focused, ttk.Button):
            focused.invoke()
        else:
            self.main_button.invoke()

    def focus_main(self):
        if self.fields.winfo_manager():
            self.fields.focus_first()
        else:
            self.main_button.focus_set()

    def _say(self, text, color=None):
        self.message.configure(text=text, foreground=color or self.theme.text)
        if text:
            self.message.pack(anchor="w", pady=(self.theme.px(16), 0), before=self.buttons)
        else:
            self.message.pack_forget()
        self._fit()

    # Moving -----------------------------------------------------------------

    def _move(self):
        values = None if self.busy else self.fields.take()
        if values is not None:
            self._ask("move", current=values["current"], new=values["new"])

    def _ask(self, operation, **values):
        if self.busy:
            return
        self._set_busy(True)
        self._say("")
        self._waiting_timer = self._after(SAY_WAITING_AFTER_MS, lambda: self._say(t("account_making_key"), self.theme.muted))
        self._request(operation, self._answered, **values)

    def _set_busy(self, busy):
        self.busy = busy
        self.fields.set_busy(busy)
        self.main_button.state(["disabled" if busy else "!disabled"])
        self.root.configure(cursor="watch" if busy else "")
        if self._waiting_timer is not None:
            self._cancel(self._waiting_timer)
            self._waiting_timer = None

    def _answered(self, result):
        self._set_busy(False)
        self._say("")
        result = result or {"state": "failed", "text": t("login_error.unknown")}
        state = self.state = result["state"]
        if state == "field":
            self.fields.refuse(result["field"], t(f"account_field.{result['error']}"))
        elif state == "failed":
            if not self.fields.winfo_manager():  # After "unknown": it did not work, so everything is as before.
                self.page.destroy()
                self._build()
            self._say(result["text"], self.theme.danger)
        elif state == "unknown":
            self._show_only(t("account_move_unknown"), t("retry"), lambda: self._ask("ask_again"), t("close"))
        elif state == "elsewhere":
            self._show_only(t("account_moved_elsewhere"), t("sign_in"), self._sign_in, t("close"))
        elif state == "done":
            self._show_only(t("account_moved_earlier" if result.get("earlier") else "account_moved"), t("close"), self.close)
        if state in ("failed", "unknown", "elsewhere", "done"):
            self.main_button.focus_set()

    def _show_only(self, text, action, command, other=None):
        """One sentence in place of the fields. What was typed is not needed any more."""
        self.fields.forget()
        for widget in (self.title_label, self.old_label, self.fields):
            widget.pack_forget()
        self.text_label.configure(text=text)
        self.main_button.configure(text=action, command=command)
        if other is None:
            self.later_button.pack_forget()
        else:
            self.later_button.configure(text=other)
        self._fit()

    def _sign_in(self):
        self._request("sign_in")
        self.close()


def run(connection, options):
    child_window.run(AccountWindow, connection, options)
