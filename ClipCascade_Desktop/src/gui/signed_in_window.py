"""The window with the devices that are signed in. Runs in its own process; see utils/signed_in.py."""
import sys
import time
import tkinter as tk
from tkinter import ttk

import i18n
from gui import child_window
from gui.files_window import Scroller
from i18n import t

WIDTH, HEIGHT = 500, 560
MIN_WIDTH, MIN_HEIGHT = 420, 360
SHOWN_AT_FIRST = 20
REFRESH_MS = 10_000  # Also shows who connects and who goes.

# Names of their own, the same in both languages.
SYSTEMS = {
    "windows": "Windows", "mac": "Mac", "linux": "Linux", "android": "Android", "iphone": "iPhone", "ipad": "iPad",
    "chromeos": "ChromeOS",
}
KINDS = ("windows", "mac", "linux", "android", "computer")


def name_of(device):
    """What a person would call it."""
    name, kind = device["name"], device["kind"]
    if kind == "browser":
        browser = name or t("devices_browser")
        system = SYSTEMS.get(device["system"])
        return t("devices_browser_on", browser=browser, system=system) if system else browser
    if name:
        return name
    return t(f"devices_unnamed.{kind}" if kind in KINDS else "devices_unnamed.unknown")


def time_of(at, now=None):
    then, today = time.localtime(at), time.localtime(now)
    clock = time.strftime("%H:%M", then)
    midnight = time.mktime((today.tm_year, today.tm_mon, today.tm_mday, 0, 0, 0, 0, 0, -1))
    yesterday = time.mktime((today.tm_year, today.tm_mon, today.tm_mday - 1, 0, 0, 0, 0, 0, -1))
    if at >= midnight:
        return t("devices_today", time=clock)
    if at >= yesterday:
        return t("devices_yesterday", time=clock)
    return t("devices_on_day", time=clock, day=time.strftime("%d/%m/%Y", then))


def details_of(device, now=None):
    kind = t(f"devices_kind.{device['kind']}") if device["kind"] in KINDS and device["name"] else ""
    used = ""
    if not device["current"]:
        used = t("devices_connected") if device["connected"] else (
            t("devices_last_used", time=time_of(device["lastUsedAt"], now)) if device["lastUsedAt"] else "")
    signed_in = t("devices_signed_in", time=time_of(device["signedInAt"], now)) if device["signedInAt"] else ""
    first = " · ".join(filter(None, (kind, used)))
    return "\n".join(filter(None, (first, signed_in)))


class SignedInWindow(child_window.ChildWindow):
    def __init__(self, connection, root=None):
        super().__init__(connection, t("devices_title"), root)
        self.view = None
        self.rows = {}  # The button of each device, by its id.
        self._shows_all = False
        self._timer = None
        self._shown = None
        self._build()
        self._bind_keys()
        self.refresh()
        self._place(WIDTH, HEIGHT, MIN_WIDTH, MIN_HEIGHT)
        self._poll()

    # Layout -----------------------------------------------------------------

    def _build(self):
        theme, px = self.theme, self.theme.px
        footer = ttk.Frame(self.root, padding=(px(20), px(12)))
        footer.pack(side="bottom", fill="x")
        tk.Frame(self.root, height=1, background=theme.border).pack(side="bottom", fill="x")
        self.close_button = ttk.Button(footer, text=t("close"), command=self.close)
        self.close_button.pack(side="right")
        self.others_button = ttk.Button(
            footer, text=t("devices_sign_out_others"), style="DangerLink.TButton", command=self._ask_others)

        self.scroller = Scroller(self.root, theme)
        self.scroller.pack(fill="both", expand=True)
        body = self.scroller.body

        def label(parent, style="TLabel"):
            widget = ttk.Label(parent, style=style, justify="left")
            widget.bind("<Configure>", lambda event: event.widget.configure(wraplength=event.width))
            return widget

        self.intro = label(body)
        self.intro.configure(text=t("devices_intro"))
        self.intro.pack(fill="x")
        self.done = ttk.Frame(body)
        self.done_label = label(self.done)
        self.done_label.configure(foreground=theme.ok)
        self.done_label.pack(fill="x")
        self.lost_label = label(self.done, "Small.TLabel")
        self.lost_label.configure(text=t("devices_lost"))
        self.lost_label.pack(fill="x", pady=(px(4), 0))
        self.website_button = ttk.Button(
            self.done, text=t("devices_change_password"), style="SmallLink.TButton", command=self._open_website)
        self.website_button.pack(anchor="w", pady=(px(4), 0))
        self.message = label(body)
        self.message.configure(text=t("devices_loading"))
        self.message.pack(fill="x", pady=(px(16), 0))
        self.retry_button = ttk.Button(body, text=t("retry"), command=self._retry)
        self.list = ttk.Frame(body)
        self.list.pack(fill="x", pady=(px(12), 0))
        self.more_button = ttk.Button(body, style="SmallLink.TButton", command=self._show_more)

    def _bind_keys(self):
        root = self.root
        root.bind("<Escape>", lambda event: self._close_prompt() if self.prompt is not None else self.close())
        for sequence in ("<Return>", "<KP_Enter>"):
            root.bind(sequence, self._on_return)
        root.bind("<FocusIn>", self._on_focus)
        if sys.platform.startswith("linux"):
            root.bind("<Button-4>", lambda event: self.scroller.scroll(-2))
            root.bind("<Button-5>", lambda event: self.scroller.scroll(2))
        else:
            step = 1 if sys.platform == "darwin" else 60
            root.bind("<MouseWheel>", lambda event: self.scroller.scroll(int(-event.delta / step)))

    def _on_return(self, _event):
        focused = self.root.focus_get()
        if isinstance(focused, ttk.Button):
            focused.invoke()

    def _on_focus(self, event):
        if str(event.widget).startswith(str(self.scroller.body)):
            self.scroller.reveal(event.widget)

    def focus_main(self):
        self.close_button.focus_set()

    # The list ---------------------------------------------------------------

    def refresh(self):
        if self._timer is not None:
            self._cancel(self._timer)
        self._timer = self._after(REFRESH_MS, self.refresh)
        self._request("devices", self._show)

    def _retry(self):
        self.message.configure(text=t("devices_loading"), foreground=self.theme.text)
        self.retry_button.pack_forget()
        self.close_button.focus_set()
        self.refresh()

    def _show(self, view):
        if view is None:
            view = {"error": "server"}
        if view["error"] == "connection" and self.view is not None:
            return  # A short break. What is known stays on the screen.
        self.view = view if view["error"] is None else None
        self._show_message(view)
        devices = view.get("devices", [])
        shown = devices if self._shows_all else devices[:SHOWN_AT_FIRST]
        # Only when something is different: new rows take the keyboard's place away.
        words = [(device["id"], name_of(device), details_of(device), device["current"]) for device in shown]
        if words != self._shown:
            self._shown = words
            self._show_rows(shown, words)
        if len(devices) > len(shown):
            self.more_button.configure(text=t("devices_show_all", count=len(devices)))
            self.more_button.pack(anchor="w", pady=(self.theme.px(8), 0), after=self.list)
        else:
            self.more_button.pack_forget()
        if len(devices) > 1:
            self.others_button.pack(side="left")
        else:
            self.others_button.pack_forget()

    def _show_message(self, view):
        error = view["error"]
        text = t(f"devices_error.{error}", menu=t("tray_sign_in_again")) if error else (
            t("devices_alone") if len(view["devices"]) == 1 else "")
        if text:
            self.message.configure(text=text, foreground=self.theme.danger if error else self.theme.muted)
            self.message.pack(fill="x", pady=(self.theme.px(16), 0), before=self.list)
        else:
            self.message.pack_forget()
        if error in ("connection", "server"):
            self.retry_button.pack(anchor="w", pady=(self.theme.px(12), 0), before=self.list)
        else:
            self.retry_button.pack_forget()

    def _show_rows(self, devices, words):
        theme, px = self.theme, self.theme.px
        focused = next((key for key, button in self.rows.items() if button is self.root.focus_get()), None)
        for child in self.list.winfo_children():
            child.destroy()
        self.rows = {}
        for device, (key, name, details, current) in zip(devices, words):
            tk.Frame(self.list, height=1, background=theme.border).pack(fill="x")
            row = ttk.Frame(self.list, padding=(0, px(12)))
            row.pack(fill="x")
            if not current:
                button = self.rows[key] = ttk.Button(
                    row, text=t("devices_sign_out"), style="DangerLink.TButton",
                    command=lambda device=device: self._ask(device))
                button.pack(side="right", padx=(px(12), 0))
            texts = ttk.Frame(row)
            texts.pack(side="left", fill="x", expand=True)
            labels = [ttk.Label(texts, text=name, style="Heading.TLabel", justify="left")]
            if current:
                labels.append(ttk.Label(texts, text=t("devices_this"), style="Small.TLabel", foreground=theme.ok))
            labels.append(ttk.Label(texts, text=details, style="Muted.TLabel", justify="left"))
            for label in labels:
                label.pack(fill="x", pady=(0, px(2)))
                label.bind("<Configure>", lambda event: event.widget.configure(wraplength=event.width))
        if focused is not None and self.prompt is None:
            self.rows.get(focused, self.close_button).focus_set()

    def _show_more(self):
        self._shows_all = True
        self._show(self.view)
        self.close_button.focus_set()

    # Signing out ------------------------------------------------------------

    def _ask(self, device):
        name = name_of(device)
        self._question(t("devices_ask", name=name), t("devices_ask_text"), t("devices_sign_out"), device["id"],
                       t("devices_done", name=name))

    def _ask_others(self):
        self._question(t("devices_ask_others"), t("devices_ask_others_text"), t("devices_sign_out_others"), None,
                       t("devices_done_others"))

    def _question(self, title, text, action, device_id, done):
        _, buttons = self._open_prompt(title, text)

        def sign_out():
            self._close_prompt()
            self._request("sign_out", lambda answer: self._signed_out(answer, done), id=device_id)

        ttk.Button(buttons, text=action, style="Danger.TButton", command=sign_out).pack(side="right")
        cancel = ttk.Button(buttons, text=t("cancel"), command=self._close_prompt)
        cancel.pack(side="right", padx=(0, self.theme.px(8)))
        self._show_prompt(cancel)

    def _signed_out(self, answer, done):
        error = "server" if answer is None else answer["error"]
        self.done_label.configure(
            text=t(f"devices_error.{error}", menu=t("tray_sign_in_again")) if error else done,
            foreground=self.theme.danger if error else self.theme.ok)
        for widget in (self.lost_label, self.website_button):
            widget.pack_forget()
        if not error:
            self.lost_label.pack(fill="x", pady=(self.theme.px(4), 0))
            self.website_button.pack(anchor="w", pady=(self.theme.px(4), 0))
        self.done.pack(fill="x", pady=(self.theme.px(16), 0), after=self.intro)
        self.scroller.canvas.yview_moveto(0)
        self.refresh()

    def _open_website(self):
        def answered(opened):
            if not opened:
                self.lost_label.configure(text=t("devices_no_browser"))

        self._request("website", answered)


def run(connection, options):
    child_window.run(SignedInWindow, connection, options)
