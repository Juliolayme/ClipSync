"""The shortcuts, while the app is running. Runs in its own process; see utils/hotkeys_panel.py."""
from tkinter import ttk

from gui import child_window
from gui.hotkey_settings import HotkeySettings
from i18n import t

WIDTH, HEIGHT = 460, 440


class HotkeysWindow(child_window.ChildWindow):
    def __init__(self, connection, root=None):
        super().__init__(connection, t("hotkeys_title"), root)
        theme, px = self.theme, self.theme.px
        page = ttk.Frame(self.root, padding=px(20))
        page.pack(fill="both", expand=True)
        ttk.Label(page, text=t("hotkeys_title"), style="Title.TLabel").pack(anchor="w")
        ttk.Label(page, text=t("hotkeys_text"), style="Muted.TLabel", wraplength=px(WIDTH - 40), justify="left").pack(
            anchor="w", pady=(px(8), px(16)))
        self.close_button = ttk.Button(page, text=t("close"), command=self.close)
        self.close_button.pack(side="bottom", anchor="e", pady=(px(12), 0))
        self.settings = HotkeySettings(page, theme, self._request, WIDTH - 40)
        self.settings.pack(fill="x")
        for sequence, action in (("<Escape>", self.close), ("<Return>", self._on_return),
                                 ("<KP_Enter>", self._on_return)):
            self.root.bind(sequence, lambda event, run=action: run())
        self._place(WIDTH, HEIGHT, WIDTH, HEIGHT)
        self._poll()

    def _on_return(self):
        focused = self.root.focus_get()
        if isinstance(focused, (ttk.Button, ttk.Checkbutton)):
            focused.invoke()

    def focus_main(self):
        # Not a field for a shortcut: that one would wait for keys from the first moment.
        self.close_button.focus_set()


def run(connection, options):
    child_window.run(HotkeysWindow, connection, options)
