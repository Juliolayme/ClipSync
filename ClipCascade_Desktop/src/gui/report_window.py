"""Shows the file for reporting a fault before it is saved. Runs in its own process; see utils/report_panel.py."""
import os
import time
import tkinter as tk
from tkinter import filedialog, ttk

from core.constants import get_downloads_folder
from gui import child_window
from i18n import t

WIDTH, HEIGHT = 620, 600
MIN_WIDTH, MIN_HEIGHT = 440, 420


class ReportWindow(child_window.ChildWindow):
    def __init__(self, connection, root=None):
        super().__init__(connection, t("report_title"), root)
        self.report = None
        theme, px = self.theme, self.theme.px
        page = ttk.Frame(self.root, padding=px(20))
        page.pack(fill="both", expand=True)
        ttk.Label(page, text=t("report_title"), style="Title.TLabel").pack(anchor="w")
        about = ttk.Label(page, text=t("report_text"), style="Muted.TLabel", justify="left")
        about.pack(fill="x", pady=(px(8), px(12)))
        about.bind("<Configure>", lambda event: about.configure(wraplength=event.width))

        buttons = ttk.Frame(page)
        buttons.pack(side="bottom", fill="x", pady=(px(12), 0))
        self.save_button = ttk.Button(buttons, text=t("report_save"), style="Accent.TButton", command=self._save)
        self.save_button.pack(side="right")
        self.save_button.state(["disabled"])
        self.close_button = ttk.Button(buttons, text=t("close"), command=self.close)
        self.close_button.pack(side="right", padx=(0, px(8)))
        self.note = ttk.Label(buttons, text=t("report_waiting"), style="Muted.TLabel", justify="left")
        self.note.pack(side="left", fill="x", expand=True, padx=(0, px(12)))
        self.note.bind("<Configure>", lambda event: self.note.configure(wraplength=event.width))

        frame, self.field = theme.text_area(page, 10)
        frame.pack(fill="both", expand=True)
        self.field.configure(state="disabled", font=theme.small)
        for sequence, backwards in (("<Tab>", False), ("<Shift-Tab>", True), ("<ISO_Left_Tab>", True)):
            try:
                self.field.bind(sequence, lambda event, back=backwards: self._leave(back))
            except tk.TclError:  # Only X11 knows the last one.
                pass
        for sequence, action in (("<Escape>", self.close), ("<Return>", self._on_return),
                                 ("<KP_Enter>", self._on_return)):
            self.root.bind(sequence, lambda event, run=action: run())
        self._request("report", self._show)
        self._place(WIDTH, HEIGHT, MIN_WIDTH, MIN_HEIGHT)
        self._poll()

    def _leave(self, backwards):
        (self.field.tk_focusPrev() if backwards else self.field.tk_focusNext()).focus_set()
        return "break"

    def _say(self, text, color):
        self.note.configure(text=text, foreground=color)

    def _show(self, report):
        if not report:
            self._say(t("report_failed"), self.theme.danger)
            return
        self.report = report
        self.field.configure(state="normal")
        self.field.insert("1.0", report)
        self.field.configure(state="disabled")
        self._say("", self.theme.muted)
        self.save_button.state(["!disabled"])
        self.focus_main()

    def _on_return(self):
        focused = self.root.focus_get()
        if isinstance(focused, ttk.Button):
            focused.invoke()

    def focus_main(self):
        (self.close_button if self.report is None else self.save_button).focus_set()

    def _save(self):
        folder = get_downloads_folder()
        path = filedialog.asksaveasfilename(
            parent=self.root, title=t("report_title"), defaultextension=".txt",
            initialdir=folder if os.path.isdir(folder) else os.path.expanduser("~"),
            initialfile=f"{t('report_file_name')}-{time.strftime('%Y%m%d-%H%M')}.txt",
            filetypes=((t("text_files"), "*.txt"), (t("all_files"), "*")))
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as target:
                target.write(self.report)  # Just what is shown.
        except OSError:
            self._say(t("report_not_saved"), self.theme.danger)
        else:
            self._say(t("report_saved"), self.theme.ok)


def run(connection, options):
    child_window.run(ReportWindow, connection, options)
