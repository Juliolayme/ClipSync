"""The small window about a newer version. Runs in its own process; see utils/update_panel.py."""
import tkinter as tk
from tkinter import ttk

import i18n
from gui import child_window
from i18n import t

WIDTH = 460


class UpdateWindow(child_window.ChildWindow):
    def __init__(self, connection, root=None):
        super().__init__(connection, t("update_window_title"), root)
        self.view = {}
        self._build()
        self.root.resizable(False, False)
        self.root.bind("<Escape>", lambda event: self.close())
        for sequence in ("<Return>", "<KP_Enter>"):
            self.root.bind(sequence, self._on_return)
        self.refresh()
        self._poll()

    def _build(self):
        px = self.theme.px
        page = ttk.Frame(self.root, padding=px(24))
        page.pack(fill="both", expand=True)
        ttk.Frame(page, width=px(WIDTH - 48)).pack()  # Sets the width of the window.

        def label(style="TLabel", above=0):
            widget = ttk.Label(page, style=style, wraplength=px(WIDTH - 48), justify="left")
            widget.pack(anchor="w", pady=(px(above), 0))
            return widget

        self.title_label = label("Title.TLabel")
        self.text_label = label(above=8)
        self.note_title = label("Heading.TLabel", above=16)
        self.note_title.configure(text=t("update_notes_title"))
        self.note_label = label(above=4)
        self.buttons = ttk.Frame(page)
        self.buttons.pack(fill="x", pady=(px(24), 0))

        def button(text, command, style="TButton"):
            return ttk.Button(self.buttons, text=t(text), command=command, style=style)

        self.skip_button = button("update_skip", lambda: self._say("skip"), "SmallLink.TButton")
        self.later_button = button("update_later", lambda: self._say("later"))
        self.open_button = button("update_open", self._open_page, "Accent.TButton")
        self.close_button = button("close", self.close)
        self.check_button = button("update_check", lambda: self._request("check"), "Accent.TButton")

        tk.Frame(page, height=1, background=self.theme.border).pack(fill="x", pady=(px(20), px(12)))
        self.enabled_var = tk.BooleanVar(master=self.root, value=True)
        self.enabled_box = ttk.Checkbutton(
            page, text=t("notify_update"), variable=self.enabled_var, command=self._switch)
        self.enabled_box.pack(anchor="w")
        self.enabled_help = label("Muted.TLabel", above=2)
        self.enabled_help.configure(text=t("help_notify_update"))

    def refresh(self):
        self._request("state", self._show)

    def _show(self, view):
        if view is None:
            return
        first, before, self.view = not self.view, self.view.get("shown"), view
        # What was found earlier still counts when the network is gone now.
        shown = view["shown"] = "new" if view["newer"] and view["result"] != "checking" else view["result"] or "idle"
        self.enabled_var.set(view["enabled"])
        self.title_label.configure(text=t(f"update_title.{shown}", latest=view["latest"]))
        self.text_label.configure(text=t(f"update_text.{shown}", current=view["current"]))
        notes = view["notes"]
        note = notes.get(i18n.current_language()) or next(iter(notes.values()), "")
        for widget in (self.note_title, self.note_label):
            widget.pack_forget()
        if shown == "new" and note:
            self.note_label.configure(text=note)
            self.note_title.pack(anchor="w", pady=(self.theme.px(16), 0), before=self.buttons)
            self.note_label.pack(anchor="w", pady=(self.theme.px(4), 0), before=self.buttons)
        self._show_buttons(shown)
        if first:
            self._fit()
            self.focus()
        else:
            self.root.geometry("")
            if shown != before:
                self.focus_main()

    def _show_buttons(self, shown):
        gap = self.theme.px(8)
        for widget in self.buttons.winfo_children():
            widget.pack_forget()
        if shown == "new":
            self.skip_button.pack(side="left")
            self.open_button.pack(side="right")
            self.later_button.pack(side="right", padx=(0, gap))
        else:
            self.check_button.configure(text=t("retry" if shown == "failed" else "update_check"))
            self.check_button.state(["disabled" if shown == "checking" else "!disabled"])
            self.check_button.pack(side="right")
            self.close_button.pack(side="right", padx=(0, gap))

    def _fit(self):
        root = self.root
        root.update_idletasks()
        width, height = root.winfo_reqwidth(), root.winfo_reqheight()
        root.geometry(f"+{(root.winfo_screenwidth() - width) // 2}+{max(0, (root.winfo_screenheight() - height) // 3)}")

    def focus_main(self):
        shown = self.view.get("shown")
        button = {"new": self.open_button, "failed": self.check_button}.get(shown, self.close_button)
        button.focus_set()

    def _on_return(self, _event):
        focused = self.root.focus_get()
        if isinstance(focused, ttk.Button):
            focused.invoke()

    def _say(self, answer):
        # Close only once the app has it: closing first could cut the pipe.
        self._request(answer, lambda _: self.close())

    def _open_page(self):
        def answered(opened):
            if opened:
                self.close()
            else:
                self.text_label.configure(text=t("browser_failed", url=self.view.get("page", "")))
                self.root.geometry("")

        self._request("download", answered)

    def _switch(self):
        def answered(saved):
            if not saved:
                self.text_label.configure(text=t("preferences_not_saved"))
                self.root.geometry("")

        self._request("enable", answered, enabled=self.enabled_var.get())


def run(connection, options):
    child_window.run(UpdateWindow, connection, options)
