import tkinter as tk
from tkinter import ttk
from tkinter import messagebox
import gc
import time

from utils.window_manager import center_window
from gui.theme import Theme
from gui.tk_owner import GuiWindow
from core.constants import *
from i18n import t


class CustomDialog(GuiWindow):
    TEXT_WIDTH = 400
    LONG_MESSAGE = 700  # Characters above which the message gets a scrollbar.

    def __init__(self, message, msg_type="info", timeout=None, on_dont_show_again=None, actions=None):
        super().__init__()
        self.withdraw()
        self.message = message
        self.msg_type = msg_type.lower()
        self.timeout = timeout
        self.after_id = None
        self.on_dont_show_again = on_dont_show_again
        self.actions = actions
        self.result = None
        self.dont_show_again = tk.BooleanVar(master=self, value=False)

        self.theme = Theme.current(self.master)
        self.theme.apply(self)

        self._show_dialog()
        self._configure_window()

        if self.timeout:
            self.after_id = self.after(self.timeout, self.close)

        # Allow closing with keyboard shortcuts
        self.bind("<Return>", self._on_return)
        self.bind("<Escape>", lambda e: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)

    def _configure_window(self):
        """Configure the dialog window properties."""
        self.title("ClipCascade")
        # The window takes the size its content asks for, so fonts and display
        # scaling cannot squeeze the buttons out of view.
        self.resizable(False, False)
        self.update_idletasks()
        self.deiconify()
        center_window(self)
        self.attributes("-topmost", True)
        self.focus_force()

        if PLATFORM == MACOS:
            self.after(100, self._macos_restore_focus)

    def _show_dialog(self):
        """Display the appropriate dialog based on the message type."""
        theme, px = self.theme, self.theme.px
        title, color = {
            "success": (t("success"), theme.ok),
            "error": (t("error"), theme.danger),
            "warning": (t("warning"), theme.warn),
        }.get(self.msg_type, (t("info"), theme.link))

        main_frame = ttk.Frame(self, padding=px(24))
        main_frame.pack(fill="both", expand=True)
        main_frame.columnconfigure(0, weight=1)
        main_frame.rowconfigure(1, weight=1)

        ttk.Label(main_frame, text=title, style="Heading.TLabel", foreground=color).grid(
            row=0, column=0, sticky="w")

        if len(self.message) > self.LONG_MESSAGE:
            self._add_scrolled_message(main_frame)
        else:
            ttk.Label(
                main_frame, text=self.message, wraplength=px(self.TEXT_WIDTH), justify="left",
            ).grid(row=1, column=0, sticky="nw", pady=(px(8), px(20)))

        if self.on_dont_show_again is not None:
            ttk.Checkbutton(
                main_frame, text=t("dont_show_again"), variable=self.dont_show_again,
                command=self._cancel_timeout,
            ).grid(row=2, column=0, sticky="w", pady=(0, px(16)))

        # Button frame
        button_frame = ttk.Frame(main_frame)
        button_frame.grid(row=3, column=0, sticky="e")

        for index, (label, value) in enumerate(self.actions or [(t("ok"), None)]):
            button = ttk.Button(
                button_frame, text=label, command=lambda choice=value: self._choose(choice),
                style="Accent.TButton" if index == 0 else "TButton",
            )
            button.pack(side="right", padx=(px(8), 0))
            if index == 0:
                button.focus_set()

    def _add_scrolled_message(self, main_frame):
        theme, px = self.theme, self.theme.px
        frame = ttk.Frame(main_frame)
        frame.grid(row=1, column=0, sticky="nsew", pady=(px(8), px(20)))
        text_widget = tk.Text(
            frame, wrap="word", font=theme.body, width=1, height=12, relief="flat", borderwidth=0,
            background=theme.surface, foreground=theme.text, highlightthickness=0,
        )
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=text_widget.yview)
        text_widget.configure(yscrollcommand=scrollbar.set)
        # The spacer sets the width; the text then fills it.
        ttk.Frame(frame, width=px(self.TEXT_WIDTH)).pack(side="top")
        scrollbar.pack(side="right", fill="y")
        text_widget.pack(side="left", fill="both", expand=True)
        text_widget.insert("1.0", self.message)
        text_widget.config(state="disabled")

    def _choose(self, value):
        self.result = value
        self.close()

    def _on_return(self, event):
        focused = self.focus_get()
        if isinstance(focused, ttk.Button):
            focused.invoke()
        elif self.actions:
            self._choose(self.actions[0][1])
        else:
            self.close()
        return "break"

    def _macos_restore_focus(self):
        """Force macOS to properly activate and focus the dialog."""
        try:
            from AppKit import NSApplication
            app = NSApplication.sharedApplication()
            app.activateIgnoringOtherApps_(True)
        except ImportError:
            pass
        self.lift()
        self.focus_force()

    def _cancel_timeout(self):
        if self.after_id:
            self.after_cancel(self.after_id)  # Cancel the after event if it exists
            self.after_id = None

    def close(self):
        self._cancel_timeout()
        if self.on_dont_show_again is not None and self.dont_show_again.get():
            if not self.on_dont_show_again():
                messagebox.showerror("ClipCascade", t("preferences_not_saved"), parent=self)
                return
        self.destroy()
        gc.collect()
        time.sleep(0.5)
