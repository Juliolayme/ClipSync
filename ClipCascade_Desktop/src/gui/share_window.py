"""Why the Share page cannot be opened, and what to do. Runs in its own process; see utils/share_page.py."""
from tkinter import ttk

from gui import child_window
from i18n import t

WIDTH = 480
PATIENCE_MS = 1000


class ShareWindow(child_window.ChildWindow):
    def __init__(self, connection, root=None):
        super().__init__(connection, t("share_window_title"), root)
        self.state = None  # Nothing is on the screen before there is something to say.
        self._build()
        self.root.resizable(False, False)
        self.root.bind("<Escape>", lambda event: self.close())
        for sequence in ("<Return>", "<KP_Enter>"):
            self.root.bind(sequence, self._on_return)
        self._check()
        self._after(PATIENCE_MS, lambda: self.state is None and self._say("checking"))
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

        self.title_label, self.text_label = label("Title.TLabel"), label(above=8)
        buttons = ttk.Frame(page)
        buttons.pack(fill="x", pady=(px(24), 0))
        self.check_button = ttk.Button(buttons, text=t("share_check"), command=self._check, style="Accent.TButton")
        self.check_button.pack(side="right")
        self.close_button = ttk.Button(buttons, text=t("close"), command=self.close)
        self.close_button.pack(side="right", padx=(0, px(8)))

    def _check(self):
        self.check_button.state(["disabled"])
        self._request("check", self._show)

    def _show(self, state):
        if state == "on":
            self._request("open", self._opened)
        else:
            self._say(state or "unknown")

    def _opened(self, failed):
        """`failed` is the address that no browser opened."""
        if failed:
            self._say("no_browser", url=failed)
        else:
            self.close()

    def _say(self, state, **values):
        first, self.state = self.state is None, state
        self.title_label.configure(text=t(f"share_title.{state}"))
        self.text_label.configure(text=t(f"share_text.{state}", **values))
        self.check_button.state(["disabled" if state == "checking" else "!disabled"])
        self.root.geometry("")
        if first:
            root = self.root
            root.update_idletasks()
            width, height = root.winfo_reqwidth(), root.winfo_reqheight()
            root.geometry(f"+{(root.winfo_screenwidth() - width) // 2}+{max(0, (root.winfo_screenheight() - height) // 3)}")
            self.focus()
        elif self.root.focus_get() is None or self.root.focus_get() is self.check_button:
            self.focus_main()

    def focus_main(self):
        (self.close_button if self.check_button.instate(["disabled"]) else self.check_button).focus_set()

    def _on_return(self, _event):
        focused = self.root.focus_get()
        if isinstance(focused, ttk.Button):
            focused.invoke()


def run(connection, options):
    child_window.run(ShareWindow, connection, options)
