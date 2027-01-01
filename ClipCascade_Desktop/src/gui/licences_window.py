"""Shows what is inside the app and the licences of it. Runs in its own process; see utils/licences_panel.py."""
import tkinter as tk
import webbrowser
from tkinter import ttk

from core.constants import GITHUB_URL, PROJECT_URL
from gui import child_window
from i18n import t

WIDTH, HEIGHT = 720, 640
MIN_WIDTH, MIN_HEIGHT = 480, 420


class LicencesWindow(child_window.ChildWindow):
    def __init__(self, connection, root=None):
        super().__init__(connection, t("licences_title"), root)
        self.source = PROJECT_URL
        theme, px = self.theme, self.theme.px
        page = ttk.Frame(self.root, padding=px(20))
        page.pack(fill="both", expand=True)
        ttk.Label(page, text=t("licences_title"), style="Title.TLabel").pack(anchor="w")
        about = ttk.Label(page, text=t("licences_text"), style="Muted.TLabel", justify="left")
        about.pack(fill="x", pady=(px(8), px(12)))
        about.bind("<Configure>", lambda event: about.configure(wraplength=event.width))

        buttons = ttk.Frame(page)
        buttons.pack(side="bottom", fill="x", pady=(px(12), 0))
        self.close_button = ttk.Button(buttons, text=t("close"), command=self.close)
        self.close_button.pack(side="right")
        self.source_button = ttk.Button(
            buttons, text=t("licences_source"), command=lambda: webbrowser.open(self.source))
        self.source_button.pack(side="left")
        self.original_button = ttk.Button(
            buttons, text=t("licences_original"), command=lambda: webbrowser.open(GITHUB_URL))
        self.original_button.pack(side="left", padx=(px(8), 0))

        frame, self.field = theme.text_area(page, 10)
        frame.pack(fill="both", expand=True)
        self.field.configure(state="disabled", font=theme.small, undo=False)
        for sequence, move in (("<Tab>", "tk_focusNext"), ("<Shift-Tab>", "tk_focusPrev"),
                               ("<ISO_Left_Tab>", "tk_focusPrev")):
            try:
                self.field.bind(sequence, lambda event, name=move: self._leave(name))
            except tk.TclError:  # Only X11 knows the last one.
                pass
        self.root.bind("<Escape>", lambda event: self.close())
        self._request("licences", self._show)
        self._place(WIDTH, HEIGHT, MIN_WIDTH, MIN_HEIGHT)
        self._poll()

    def _leave(self, move):
        getattr(self.field, move)().focus_set()
        return "break"

    def _show(self, found):
        text, self.source = found or (t("licences_missing"), self.source)
        self.field.configure(state="normal")
        self.field.insert("1.0", text)
        self.field.configure(state="disabled")
        self.focus_main()

    def focus_main(self):
        self.field.focus_set()  # The arrow keys and Page Down move through the text.


def run(connection, options):
    child_window.run(LicencesWindow, connection, options)
