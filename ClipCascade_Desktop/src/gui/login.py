import contextlib
import logging
import threading
import tkinter as tk
from tkinter import ttk, filedialog
import gc
import time
import os

import i18n
from account import notes
from account.sign_in import CANCELLED, FIRST_ON_HTTP, NEW_PASSWORD, OLDER_WAY, Question
from i18n import t
from utils import sensitive
from utils.window_manager import center_window
from utils.login_errors import normalize_server_url
from core.config import Config
from core.clipboard_limit import (
    LIMIT_UNITS, NO_LOCAL_LIMIT, format_clipboard_limit, parse_clipboard_limit,
)
from files.service import computer_name, name_to_save
from gui.hotkey_settings import HotkeySettings
from gui.info import CustomDialog
from gui.new_password import NewPasswordFields
from gui.theme import Theme, Tooltip
from gui.tk_owner import GuiWindow
from core.constants import *

LOOK_FOR_SERVERS_SEC = (0, 30, 60, 90, 120)  # After the window has opened.
MAX_FOUND_SERVERS = 4


class LoginForm(GuiWindow):
    CONTENT_WIDTH = 392
    ADVANCED_HEIGHT = 440
    # Saved as soon as they change, like before; the rest is saved by signing in.
    PREFERENCE_FLAGS = (
        "notification", "update_notifications", "download_notifications", "clipboard_notifications",
        "save_password", "use_keyring", "send_clipboard", "receive_clipboard",
        "enable_image_sharing", "enable_file_sharing", "history_enabled", "receive_files",
    )

    def watch_updates(self, checker, panel):
        """Show what is known about newer versions. Looked at on Tk's thread: the question runs on another."""
        self.update_checker, self.update_panel = checker, panel
        self.update_check_button.state(["!disabled"])

        def look():
            self._show_updates()
            self._update_poll_id = self.after(500, look)

        look()

    def watch_servers(self, servers_nearby):
        """Offer the servers in this network. `servers_nearby` yields them, on a thread of its own."""
        found, opened, times = [], time.monotonic(), list(LOOK_FOR_SERVERS_SEC)

        def ask():
            try:
                for server in servers_nearby(self.config.data["server_known"]):
                    found.append(server)
            except Exception as error:  # A sign-in without this is as good as before.
                logging.warning("Could not look for servers (%s)", type(error).__name__)

        def look():
            if times and time.monotonic() - opened >= times[0]:
                times.pop(0)
                threading.Thread(target=ask, name="FindServers", daemon=True).start()
            while found:
                server = found.pop(0)
                self.found_servers = {**self.found_servers, server["url"]: server}
            self._show_found_servers()
            self._servers_poll_id = self.after(200, look)

        look()

    def _servers_to_offer(self):
        """One that was used before comes first. The one that stands in the field already says so."""
        typed = normalize_server_url(self.server_url_var.get())
        servers = sorted(self.found_servers.values(), key=lambda server: not server["known"])
        return [{**server, "filled": server["url"] == typed} for place, server in enumerate(servers)
                if place < MAX_FOUND_SERVERS or server["url"] == typed]

    def _show_found_servers(self):
        servers = [] if self.busy else self._servers_to_offer()
        shown = [(server["url"], server["filled"]) for server in servers], i18n.current_language()
        if shown == self._shown_servers:
            return
        self._shown_servers = shown
        for child in self.found_box.winfo_children():
            child.destroy()
        self.found_box.pack_forget()
        if servers:
            px = self.theme.px
            ttk.Label(self.found_box, text=t("found_title"), style="Small.TLabel").pack(anchor="w", pady=(0, px(4)))
            for server in servers:
                self._found_server_row(server)
            ttk.Label(
                self.found_box, text=t("found_advice"), style="Muted.TLabel", wraplength=px(self.CONTENT_WIDTH),
                justify="left",
            ).pack(anchor="w", pady=(px(4), 0))
            self.found_box.pack(fill="x", pady=(0, px(16)), after=self.server_url_entry)
        self._fit_window()

    def _found_server_row(self, server):
        px = self.theme.px
        # What the app itself knows stands with the address. A stranger's server can call itself "Home (you used it before)".
        about = server["url"]
        if server["known"]:
            about = t("found_known", address=about)
        elif about.startswith("http://localhost:"):
            about = t("found_here", address=about)
        row = ttk.Frame(self.found_box)
        row.pack(fill="x", pady=(0, px(6)))
        if server["filled"]:
            about = t("found_filled", address=about)
        else:
            ttk.Button(
                row, text=t("found_use"), style="Small.TButton", command=lambda: self._use_server(server["url"]),
            ).pack(side="right", padx=(px(12), 0))
        width = self.CONTENT_WIDTH - (0 if server["filled"] else 90)
        for text, style in ((server["name"] or t("found_unnamed"), "TLabel"), (about, "Muted.TLabel")):
            ttk.Label(row, text=text, style=style, wraplength=px(width), justify="left").pack(anchor="w")

    def _use_server(self, url):
        self.server_url_var.set(url)
        self._show_found_servers()
        self._focus_first_empty()

    def offer_programs(self, panel):
        """Let the user choose the programs whose copies stay here. `panel` is None where the system names none."""
        self.programs_panel = panel
        self._show_programs_setting()

    def _show_programs_setting(self):
        if self.programs_panel is not None:
            self.programs_row.pack(fill="x", padx=(self.theme.px(28), 0), pady=(0, self.theme.px(4)),
                                   after=self.send_box)

    def offer_hotkeys(self, panel):
        """Let the user choose the shortcuts. `panel` is None where the system has none."""
        self.hotkeys_panel = panel
        self._show_hotkeys_setting()

    def _show_hotkeys_setting(self):
        if self.hotkeys_panel is None:
            return

        def ask(operation, callback=None, **values):
            # In this process, so there is no pipe in between.
            answer = self.hotkeys_panel.answer({"op": operation, **values})
            if callback is not None:
                callback(answer)

        self.hotkey_settings = HotkeySettings(self.hotkeys_place, self.theme, ask, self.CONTENT_WIDTH - 30)
        self.hotkey_settings.pack(fill="x", pady=(self.theme.px(8), 0))
        self._keep_in_view(self.hotkey_settings)

    def offer_report(self, panel):
        """Let the user save a file for reporting a fault."""
        self.report_panel = panel
        self._show_report_setting()

    def _show_report_setting(self):
        if self.report_panel is not None:
            self.report_button.pack(anchor="w", pady=(self.theme.px(12), self.theme.px(4)))

    def _show_updates(self):
        checker = self.update_checker
        if checker is None:
            return
        offer = checker.offer
        shown = (offer[1] if offer else "", checker.result, i18n.current_language())
        if shown == self._shown_update:
            return
        self._shown_update = shown
        version, result, _ = shown
        if version:
            self.update_label.configure(text=t("update_title.new", latest=version))
            self.update_row.pack(fill="x", pady=(0, self.theme.px(12)), before=self.main_footer)
            checker.claim_alert()  # This line is the notice.
        else:
            self.update_row.pack_forget()
        newer = checker.status is not None and checker.status[0]
        self.update_result_label.configure(text="" if result is None else t(
            f"update_title.{'new' if newer and result != 'checking' else result}",
            latest=checker.status[1] if checker.status else ""))
        self.update_see_button.pack_forget()
        if newer and result != "checking":
            self.update_see_button.pack(side="right")
        self.update_check_button.state(["disabled" if result == "checking" else "!disabled"])
        self._fit_window()

    def __init__(
        self,
        config: Config,
        on_submit=None,
        on_quit_callback=None,
        on_answer=None,
        is_making_key=lambda: False,
    ):
        """`on_submit` signs in on a worker thread and returns None, or the error to show.

        The window stays open, busy, until it returns, and closes on success. It can also return a Question
        (account/sign_in.py). `on_answer` then goes on with the answer in the same way.
        """
        super().__init__()
        self.config = config
        self.on_submit, self.on_answer = on_submit, on_answer
        self.is_making_key = is_making_key
        self.question_page = None
        self.on_quit_callback = on_quit_callback
        self.cancelled = False
        self.busy = False
        self.show_extra = False
        self.update_checker = self.update_panel = self.programs_panel = None
        self.hotkeys_panel = self.report_panel = None
        self._shown_update = None
        self.found_servers = {}  # By their address.
        self._shown_servers = [], i18n.current_language()
        self.explanation = None

        self.withdraw()  # Hide the window until it is laid out
        self.title("ClipCascade")
        self.theme = Theme.current(self.master)
        self.theme.apply(self)

        # Make the window appear on top and grab focus
        self.attributes("-topmost", True)

        self._create_variables()
        self._build()
        self._bind_mousewheel()

        # Handle window close
        self.protocol("WM_DELETE_WINDOW", self.on_quit)
        self.bind("<Return>", self._on_return)
        self.bind("<Escape>", self._on_escape)

        self.resizable(False, False)
        self.deiconify()  # Show window
        self.update_idletasks()
        center_window(self)
        self.focus_force()
        self._focus_first_empty()

        # Drop always-on-top after showing
        self.after(300, lambda: self.attributes("-topmost", False))

        if PLATFORM == MACOS:
            self.after(400, self._macos_restore_focus)

    # Values -----------------------------------------------------------------

    def _create_variables(self):
        """Values live outside the widgets, so changing the language keeps what was typed."""
        data = self.config.data

        def text(value):
            return tk.StringVar(master=self, value=value)

        self.server_url_var = text(data["server_url"])
        self.username_var = text(data["username"])
        self.password_var = text(data["password"])
        self.hash_rounds_var = text(str(data["hash_rounds"]))
        self.salt_var = text(data["salt"])
        self.ssl_ca_bundle_var = text(data.get("ssl_ca_bundle") or "")
        self.download_folder_var = text(data["default_file_download_location"])
        self.device_name_var = text(data["device_name"] or computer_name())
        self.cipher_var = tk.BooleanVar(master=self, value=data["cipher_enabled"])
        self.flags = {
            field: tk.BooleanVar(master=self, value=data[field]) for field in self.PREFERENCE_FLAGS
        }

        # Keep the saved preference in bytes while editing in readable units.
        amount, unit = format_clipboard_limit(
            data["max_clipboard_size_local_limit_bytes"], data["clipboard_limit_display"],
        )
        if not amount:
            unit = NO_LOCAL_LIMIT  # Blank means the same, but says so less clearly.
        self.clipboard_limit_amount_var = text(amount)
        self.clipboard_limit_unit = unit
        self.clipboard_limit_unit_var = text("")  # The translated name of the unit.
        self.clipboard_limit_error_var = text("")
        self.error_var = text("")
        self.password_shown = False

        self.username_var.trace_add("write", lambda *_: self._show_older_settings())
        # Bind after initialization so opening the form never writes defaults.
        for field, variable in self.flags.items():
            variable.trace_add(
                "write", lambda *_, key=field, var=variable: self._save_preference(key, var.get()))
        self.download_folder_var.trace_add("write", self._save_download_folder)
        self.device_name_var.trace_add("write", lambda *_: self._save_preference(
            "device_name", name_to_save(self.device_name_var.get())))
        self.clipboard_limit_amount_var.trace_add("write", self._save_clipboard_limit)

    # Layout -----------------------------------------------------------------

    def _build(self):
        px = self.theme.px
        self.main_page = ttk.Frame(self, padding=px(24))
        self.advanced_page = ttk.Frame(self, padding=px(24))
        self._build_main_page()
        self._build_advanced_page()
        (self.advanced_page if self.show_extra else self.main_page).pack(fill="both", expand=True)
        self._show_error(self.error_var.get())

    def _build_main_page(self):
        theme, px, page = self.theme, self.theme.px, self.main_page
        ttk.Frame(page, width=px(self.CONTENT_WIDTH)).pack()  # Sets the width of the window.

        header = ttk.Frame(page)
        header.pack(fill="x")
        ttk.Label(header, text=APP_NAME, style="Title.TLabel").pack(side="left")
        other = "en" if i18n.current_language() == "vi" else "vi"
        self.language_button = ttk.Button(
            header, text=i18n.LANGUAGES[other], style="SmallLink.TButton", takefocus=False,
            command=lambda: self._change_language(other),
        )
        self.language_button.pack(side="right")
        self.tagline = ttk.Label(page, text=t("app_tagline"), style="Muted.TLabel")
        self.tagline.pack(anchor="w", pady=(px(4), px(20)))
        self.explanation_label = ttk.Label(page, wraplength=px(self.CONTENT_WIDTH), justify="left")
        if self.explanation:
            self._show_explanation()

        self.server_url_entry = self._main_entry("server_address", self.server_url_var, "help_server")
        self.found_box = ttk.Frame(page)  # Shown once there is something in it.
        self.username_entry = self._main_entry("username", self.username_var, "help_username")
        self.waiting_label = ttk.Label(
            page, text=t("account_making_key"), style="Muted.TLabel", wraplength=px(self.CONTENT_WIDTH), justify="left")
        self.password_entry = self._main_entry("password", self.password_var, "help_password")
        self.password_button = ttk.Button(
            self.password_entry, style="FieldLink.TButton", takefocus=False, cursor="hand2",
            command=self._toggle_password,
        )
        self.password_button.place(relx=1.0, rely=0.5, x=-px(6), anchor="e")
        self._show_password_state()

        self.error_label = ttk.Label(
            page, textvariable=self.error_var, style="Error.TLabel",
            wraplength=px(self.CONTENT_WIDTH), justify="left",
        )
        self.login_button = ttk.Button(
            page, text=t("sign_in"), style="Accent.TButton", command=self.on_login)
        self.login_button.pack(fill="x", pady=(px(8), px(12)))

        # A newer version, once one is known.
        self.update_row = ttk.Frame(page)
        self.update_label = ttk.Label(self.update_row, style="Small.TLabel")
        self.update_label.pack(side="left")
        ttk.Button(
            self.update_row, text=t("update_see"), style="SmallLink.TButton", command=lambda: self.update_panel.open(),
        ).pack(side="right")

        footer = self.main_footer = ttk.Frame(page)
        footer.pack(fill="x")
        self.status_dot = tk.Canvas(
            footer, width=px(10), height=px(10), background=theme.surface, highlightthickness=0)
        self.status_dot.pack(side="left", padx=(0, px(8)))
        self.status_label = ttk.Label(footer, style="Muted.TLabel")
        self.status_label.pack(side="left")
        self.toggle_button = ttk.Button(
            footer, text=t("advanced_show"), style="SmallLink.TButton", command=self._toggle_extra_config)
        self.toggle_button.pack(side="right")

    def _main_entry(self, label, variable, help_key):
        px, page = self.theme.px, self.main_page
        label_widget = ttk.Label(page, text=t(label), style="Small.TLabel")
        label_widget.pack(anchor="w", pady=(0, px(4)))
        entry = ttk.Entry(page, textvariable=variable, font=self.theme.body)
        entry.pack(fill="x", pady=(0, px(12)))
        Tooltip(self.theme, [label_widget, entry], t(help_key))
        return entry

    def _build_advanced_page(self):
        theme, px, page = self.theme, self.theme.px, self.advanced_page
        ttk.Frame(page, width=px(self.CONTENT_WIDTH)).pack()  # As wide as the first view.
        header = ttk.Frame(page)
        header.pack(fill="x", pady=(0, px(12)))
        ttk.Label(header, text=t("advanced_show"), style="Title.TLabel").pack(side="left")

        # Pack the button first, so a short screen shrinks the list and not the button.
        self.back_button = ttk.Button(page, text=t("advanced_back"), command=self._toggle_extra_config)
        self.back_button.pack(side="bottom", fill="x", pady=(px(16), 0))
        self.advanced_error_label = ttk.Label(
            page, textvariable=self.error_var, style="Error.TLabel",
            wraplength=px(self.CONTENT_WIDTH), justify="left",
        )

        container = self.extra_frame_container = ttk.Frame(page)
        container.pack(fill="both", expand=True)
        height = min(px(self.ADVANCED_HEIGHT), self.winfo_screenheight() - px(280))
        self.extra_canvas = tk.Canvas(
            container, borderwidth=0, highlightthickness=0, background=theme.surface, takefocus=False,
            width=px(self.CONTENT_WIDTH - 14), height=height,
        )
        self.scrollbar = ttk.Scrollbar(
            container, orient="vertical", command=self.extra_canvas.yview, takefocus=False)
        self.scrollbar.pack(side="right", fill="y")
        self.extra_canvas.pack(side="left", fill="both", expand=True)
        self.extra_canvas.configure(yscrollcommand=self.scrollbar.set)
        self.extra_frame = self._settings_in = ttk.Frame(self.extra_canvas, padding=(0, 0, px(12), 0))
        self._older = []  # (place, content) of settings that only some accounts have.
        self.extra_frame_window = self.extra_canvas.create_window((0, 0), window=self.extra_frame, anchor="nw")
        self.extra_frame.bind("<Configure>", lambda event: self.extra_canvas.configure(
            scrollregion=self.extra_canvas.bbox("all")))
        # Use the actual viewport width, including on the first layout pass.
        self.extra_canvas.bind("<Configure>", lambda event: self.extra_canvas.itemconfigure(
            self.extra_frame_window, width=max(1, event.width)))

        self._group("group_history", first=True)
        self._flag("history_enabled", "history_enabled", "help_history")
        self.hotkeys_place = ttk.Frame(self.extra_frame)
        self.hotkeys_place.pack(fill="x")

        self._sensitive_setting()

        self._group("group_sharing")
        self.send_box = self._flag("send_clipboard", "send_clipboard", "help_send")
        self.programs_row = ttk.Frame(self.extra_frame)
        ttk.Button(self.programs_row, text=t("tray_programs"), style="Small.TButton",
                   command=lambda: self.programs_panel.open()).pack(side="left")
        self._show_programs_setting()
        self._flag("receive_clipboard", "receive_clipboard", "help_receive")
        self._flag("enable_image_sharing", "send_images", "help_images")
        self._flag("enable_file_sharing", "send_files", "help_files")
        self.default_file_download_location_entry = self._path_setting(
            "download_folder", self.download_folder_var, "help_download_folder", directory=True)
        self._size_limit_setting()

        self._group("files_title")
        self._flag("receive_files", "files_receive", "help_files_receive")
        self.device_name_entry = self._entry_setting("device_name", self.device_name_var, "help_device_name")

        self._group("group_notifications")
        self._flag("notification", "notify_connection")
        self._flag("clipboard_notifications", "notify_received", "help_notify_received")
        self._flag("download_notifications", "notify_download")
        self._flag("update_notifications", "notify_update", "help_notify_update")
        self._update_setting()

        self._group("group_security")
        with self._older_settings():
            self._check(self.cipher_var, t("enable_encryption"), "help_encryption")
        self._flag("use_keyring", "use_keyring", "help_keyring")
        with self._older_settings():
            self._flag("save_password", "save_password", "help_save_password")
            self.hash_rounds_entry = self._entry_setting("hash_rounds", self.hash_rounds_var, "help_hash_rounds")
            self.salt_entry = self._entry_setting("salt", self.salt_var, "help_salt")
        self._show_older_settings()
        self.ssl_ca_bundle_entry = self._path_setting("ca_bundle", self.ssl_ca_bundle_var, "help_ca_bundle")

        self._group("group_general")
        self._language_setting()
        self.report_button = ttk.Button(
            self.extra_frame, text=t("report_make"), style="Small.TButton", command=lambda: self.report_panel.open())
        self._show_report_setting()

        self._keep_in_view(self.extra_frame)
        self._show_hotkeys_setting()

    def _keep_in_view(self, parent):
        for widget in self._descendants(parent):
            widget.bind("<FocusIn>", self._scroll_to_focus, add="+")

    @contextlib.contextmanager
    def _older_settings(self):
        """What is made inside stays away for a name whose account has a key of its own: there it has no effect."""
        place = ttk.Frame(self.extra_frame)
        place.pack(fill="x")
        self._settings_in = ttk.Frame(place)
        self._older.append((place, self._settings_in))
        try:
            yield
        finally:
            self._settings_in = self.extra_frame

    def _show_older_settings(self):
        note = notes.of(self.config, self.username_var.get())
        for place, content in self._older:
            if note is None or note["v"] == 1:
                content.pack(fill="x")
            else:
                content.pack_forget()
                place.configure(height=1)  # An empty frame keeps its height otherwise.

    def _update_setting(self):
        """Ask now, and what came out."""
        px = self.theme.px
        row = ttk.Frame(self.extra_frame)
        row.pack(fill="x", padx=(px(28), 0), pady=(px(2), px(4)))
        self.update_check_button = ttk.Button(
            row, text=t("update_check"), style="Small.TButton", command=lambda: self.update_checker.check_now())
        self.update_check_button.pack(side="left")
        self.update_check_button.state(["disabled"])  # Until watch_updates.
        self.update_see_button = ttk.Button(
            row, text=t("update_see"), style="SmallLink.TButton", command=lambda: self.update_panel.open())
        self.update_result_label = ttk.Label(row, style="Muted.TLabel", wraplength=px(210))
        self.update_result_label.pack(side="left", padx=(px(10), 0))

    def _group(self, title, first=False):
        px = self.theme.px
        if not first:
            tk.Frame(self.extra_frame, height=1, background=self.theme.border).pack(fill="x", pady=(px(16), 0))
        ttk.Label(self.extra_frame, text=t(title), style="Heading.TLabel").pack(
            anchor="w", pady=(0 if first else px(16), px(6)))

    def _check(self, variable, label, help_key=None):
        checkbox = ttk.Checkbutton(self._settings_in, text=label, variable=variable, style="Setting.TCheckbutton")
        checkbox.pack(anchor="w", fill="x")
        if help_key:
            Tooltip(self.theme, [checkbox], t(help_key))
        return checkbox

    def _flag(self, field, label, help_key=None):
        return self._check(self.flags[field], t(label), help_key)

    def _setting_label(self, label):
        px = self.theme.px
        widget = ttk.Label(self._settings_in, text=t(label), style="Small.TLabel")
        widget.pack(anchor="w", pady=(px(10), px(4)))
        return widget

    def _entry_setting(self, label, variable, help_key):
        label_widget = self._setting_label(label)
        entry = ttk.Entry(self._settings_in, textvariable=variable, font=self.theme.body)
        entry.pack(fill="x")
        Tooltip(self.theme, [label_widget, entry], t(help_key))
        return entry

    def _path_setting(self, label, variable, help_key, directory=False):
        px = self.theme.px
        label_widget = self._setting_label(label)
        row = ttk.Frame(self.extra_frame)
        row.pack(fill="x")
        row.columnconfigure(0, weight=1)
        entry = ttk.Entry(row, textvariable=variable, font=self.theme.body, width=10)
        entry.grid(row=0, column=0, sticky="ew")
        ttk.Button(
            row, text=t("browse"), style="Small.TButton", command=lambda: self._browse_path(variable, entry, directory),
        ).grid(row=0, column=1, sticky="ns", padx=(px(6), 0))
        ttk.Button(
            row, text=t("clear"), style="SmallLink.TButton", command=lambda: self._clear_path(variable, entry),
        ).grid(row=0, column=2, sticky="ns", padx=(px(2), 0))
        Tooltip(self.theme, [label_widget, entry], t(help_key))
        return entry

    def _size_limit_setting(self):
        px = self.theme.px
        self._unit_names = {unit: unit for unit in LIMIT_UNITS}
        self._unit_names[NO_LOCAL_LIMIT] = t("no_limit")
        label_widget = self._setting_label("size_limit")
        row = ttk.Frame(self.extra_frame)
        row.pack(fill="x")
        row.columnconfigure(0, weight=1)
        self.local_clipboard_size_entry = ttk.Entry(
            row, textvariable=self.clipboard_limit_amount_var, font=self.theme.body, width=10)
        self.local_clipboard_size_entry.grid(row=0, column=0, sticky="ew")
        self.clipboard_limit_unit_var.set(self._unit_names[self.clipboard_limit_unit])
        unit_box = self.clipboard_limit_unit_box = ttk.Combobox(
            row, textvariable=self.clipboard_limit_unit_var, state="readonly", width=14, font=self.theme.body,
            values=[self._unit_names[unit] for unit in (NO_LOCAL_LIMIT, *LIMIT_UNITS)],
        )
        unit_box.grid(row=0, column=1, padx=(px(6), 0))
        unit_box.bind("<<ComboboxSelected>>", self._change_clipboard_limit_unit)
        self._keep_wheel_for_scrolling(unit_box)
        ttk.Label(
            self.extra_frame, textvariable=self.clipboard_limit_error_var, style="Error.TLabel",
            wraplength=px(self.CONTENT_WIDTH - 30),
        ).pack(anchor="w")
        self._show_limit_state()
        Tooltip(self.theme, [label_widget, self.local_clipboard_size_entry, unit_box], t("help_size_limit"))

    def _sensitive_setting(self):
        self._setting_label("sensitive_setting")
        box = self.sensitive_box = ttk.Combobox(
            self.extra_frame, state="readonly", font=self.theme.body,
            values=[t(f"sensitive_choice.{choice}") for choice in sensitive.CHOICES])
        box.current(sensitive.CHOICES.index(sensitive.choice(self.config)))
        box.pack(fill="x")
        box.bind("<<ComboboxSelected>>", lambda event: self._save_preference(
            sensitive.FIELD, sensitive.CHOICES[box.current()]))
        self._keep_wheel_for_scrolling(box)
        ttk.Label(
            self.extra_frame, text=t("sensitive_limits"), style="Muted.TLabel", justify="left",
            wraplength=self.theme.px(self.CONTENT_WIDTH - 30),
        ).pack(anchor="w", pady=(self.theme.px(4), 0))

    def _language_setting(self):
        self._setting_label("language")
        choices = {i18n.AUTO: t("language_auto"), **i18n.LANGUAGES}
        box = self.language_box = ttk.Combobox(
            self.extra_frame, state="readonly", values=list(choices.values()), font=self.theme.body)
        box.set(choices.get(self.config.data.get("language"), choices[i18n.AUTO]))
        box.pack(fill="x", pady=(0, self.theme.px(4)))
        box.bind("<<ComboboxSelected>>", lambda event: self._change_language(list(choices)[box.current()]))
        self._keep_wheel_for_scrolling(box)

    @classmethod
    def _descendants(cls, widget):
        for child in widget.winfo_children():
            yield child
            yield from cls._descendants(child)

    def _change_language(self, language):
        self._save_preference("language", language)
        i18n.set_language(language)
        self.error_var.set("")
        self.clipboard_limit_error_var.set("")
        self.main_page.destroy()
        self.advanced_page.destroy()
        self._build()
        self._shown_servers = [], i18n.current_language()
        self._show_found_servers()
        self._shown_update = None
        if self.update_checker is not None:
            self.update_check_button.state(["!disabled"])
            self._show_updates()
        self._fit_window()

    def _fit_window(self):
        """Resize to the visible page without moving the window."""
        self.update_idletasks()
        self.geometry("")

    # Status -----------------------------------------------------------------

    def _show_status(self, text, color):
        px = self.theme.px
        self.status_label.configure(text=text)
        self.status_dot.delete("all")
        self.status_dot.create_oval(1, 1, px(10) - 2, px(10) - 2, fill=color, outline=color)

    def explain(self, key):
        """Say why this window is here, when the user did not ask for it."""
        self.explanation = key
        self._show_explanation()
        self._fit_window()

    def _show_explanation(self):
        self.explanation_label.configure(text=t(self.explanation))
        self.explanation_label.pack(anchor="w", fill="x", pady=(0, self.theme.px(16)), after=self.tagline)

    def _show_error(self, message):
        self.error_var.set(message)
        if message:
            self.error_label.pack(fill="x", pady=(0, self.theme.px(8)), before=self.login_button)
            self.advanced_error_label.pack(
                side="bottom", fill="x", pady=(self.theme.px(8), 0), before=self.extra_frame_container)
            self._show_status(t("status_sign_in_failed"), self.theme.danger)
        else:
            self.error_label.pack_forget()
            self.advanced_error_label.pack_forget()
            self._show_status(t("status_not_signed_in"), self.theme.muted)
        self._fit_window()

    def _refuse(self, message, entry, advanced=False):
        """Point at the field that has to be corrected first."""
        if advanced != self.show_extra:
            self._toggle_extra_config()
        self._show_error(message)
        entry.focus_set()
        entry.state(["invalid"])
        entry.bind("<Key>", lambda event: entry.state(["!invalid"]), add="+")

    def _set_busy(self, busy):
        self.busy = busy
        widgets = [
            self.server_url_entry, self.username_entry, self.password_entry, self.password_button,
            self.login_button, self.toggle_button, self.language_button,
        ]
        for widget in widgets:
            widget.state(["disabled" if busy else "!disabled"])
        self.login_button.configure(text=t("status_signing_in") if busy else t("sign_in"))
        self.configure(cursor="watch" if busy else "")
        if busy:
            self._show_error("")
            self._show_status(t("status_signing_in"), self.theme.warn)

    def _focus_first_empty(self):
        for entry in (self.server_url_entry, self.username_entry, self.password_entry):
            if not entry.get():
                entry.focus_set()
                return
        self.password_entry.focus_set()

    # Small actions ----------------------------------------------------------

    def _on_return(self, event):
        focused = self.focus_get()
        if isinstance(focused, ttk.Button):
            focused.invoke()
        elif self.question_page is not None:
            self.yes_button.invoke()
        elif not isinstance(focused, ttk.Combobox):
            self.on_login()
        return "break"

    def _on_escape(self, event):
        if self.question_page is not None:
            self.no_button.invoke()
        elif self.show_extra:
            self._toggle_extra_config()
        else:
            self.on_quit()

    def _clear_path(self, variable, entry):
        # Clearing also updates the saved device preference.
        variable.set("")
        entry.focus_set()

    def _browse_path(self, variable, entry, directory=False):
        current_path = os.path.expanduser(variable.get().strip())
        initial_dir = current_path if directory else os.path.dirname(current_path)
        if not os.path.isdir(initial_dir):
            initial_dir = os.path.expanduser("~")
        options = {"parent": self, "initialdir": initial_dir}
        try:
            if directory:
                selected = filedialog.askdirectory(title=t("choose_download_folder"), mustexist=True, **options)
            else:
                selected = filedialog.askopenfilename(
                    title=t("choose_ca_file"),
                    filetypes=((t("pem_files"), "*.pem"), (t("crt_files"), "*.crt"), (t("all_files"), "*")),
                    **options,
                )
        except (tk.TclError, RuntimeError, OSError) as error:
            CustomDialog(t("picker_failed", error=error), msg_type="error").mainloop()
            return
        if selected:
            # Update once so download-folder preference saving never sees a
            # temporary empty path between deleting and inserting text.
            variable.set(selected)
            entry.focus_set()

    def _macos_restore_focus(self):
        """Force macOS to properly activate and focus the window.
        Needed after sequential tk.Tk() creation/destruction cycles."""
        try:
            from AppKit import NSApplication
            app = NSApplication.sharedApplication()
            app.activateIgnoringOtherApps_(True)
        except ImportError:
            pass
        self.lift()
        self.focus_force()
        self._focus_first_empty()

    def _toggle_password(self):
        self.password_shown = not self.password_shown
        self._show_password_state()

    def _show_password_state(self):
        self.password_entry.configure(show="" if self.password_shown else "•")
        self.password_button.configure(text=t("hide") if self.password_shown else t("show"))
        # Typed text must not run underneath the button.
        px = self.theme.px
        self.theme.style.configure(
            "Password.TEntry", padding=(px(12), px(9), self.password_button.winfo_reqwidth() + px(10), px(9)))
        self.password_entry.configure(style="Password.TEntry")

    def _toggle_extra_config(self, event=None):
        """Switch between the simple form and the advanced settings."""
        hidden, shown = self.main_page, self.advanced_page
        if self.show_extra:
            hidden, shown = shown, hidden
        self.show_extra = not self.show_extra
        hidden.pack_forget()
        shown.pack(fill="both", expand=True)
        (self.back_button if self.show_extra else self.login_button).focus_set()
        self._fit_window()

    # Scrolling --------------------------------------------------------------

    def _bind_mousewheel(self):
        """Scroll advanced settings without installing application-wide handlers."""
        if PLATFORM.startswith(LINUX):
            # Linux uses Button-4 and Button-5 for scroll up/down
            self.bind("<Button-4>", self._on_mousewheel)
            self.bind("<Button-5>", self._on_mousewheel)
        else:
            self.bind("<MouseWheel>", self._on_mousewheel)

    def _on_mousewheel(self, event):
        if not self.show_extra:
            return
        if PLATFORM.startswith(LINUX):
            units = -1 if event.num == 4 else 1
        elif PLATFORM == MACOS:
            units = int(-1 * event.delta)
        else:
            units = int(-1 * (event.delta / 120))
        self.extra_canvas.yview_scroll(units, "units")

    def _keep_wheel_for_scrolling(self, box):
        """Scroll the settings instead of changing a drop-down the pointer passes over."""
        def scroll(event):
            self._on_mousewheel(event)
            return "break"

        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            box.bind(sequence, scroll)

    def _scroll_to_focus(self, event):
        """Keep the setting reached with the Tab key in view."""
        canvas, widget = self.extra_canvas, event.widget
        total = max(1, self.extra_frame.winfo_height())
        top = widget.winfo_rooty() - self.extra_frame.winfo_rooty()
        bottom = top + widget.winfo_height()
        margin = self.theme.px(24)
        if top < canvas.canvasy(0):
            canvas.yview_moveto(max(0, top - margin) / total)
        elif bottom > canvas.canvasy(0) + canvas.winfo_height():
            canvas.yview_moveto((bottom + margin - canvas.winfo_height()) / total)

    # Saving -----------------------------------------------------------------

    def _save_preference(self, field, value):
        if getattr(self, "_restoring_storage_preference", False):
            return
        if not self.config.save_preferences({field: value}):
            if field == "use_keyring":
                self._restoring_storage_preference = True
                try:
                    self.flags["use_keyring"].set(self.config.data["use_keyring"])
                finally:
                    self._restoring_storage_preference = False
                CustomDialog(t("storage_choice_not_saved"), msg_type="error").mainloop()
                return
            CustomDialog(t("preferences_not_saved"), msg_type="error").mainloop()

    def _save_download_folder(self, *_):
        value = self.download_folder_var.get().strip()
        if not value or os.path.isdir(value):  # Incomplete paths are not saved.
            self._save_preference("default_file_download_location", value)

    def _show_limit_state(self):
        unlimited = self.clipboard_limit_unit == NO_LOCAL_LIMIT
        self.local_clipboard_size_entry.state(["disabled" if unlimited else "!disabled"])

    def _change_clipboard_limit_unit(self, _event=None):
        names = {name: unit for unit, name in self._unit_names.items()}
        self.clipboard_limit_unit = names[self.clipboard_limit_unit_var.get()]
        self._show_limit_state()
        if self.clipboard_limit_unit == NO_LOCAL_LIMIT and self.clipboard_limit_amount_var.get():
            self.clipboard_limit_amount_var.set("")  # Also saves, through the trace.
        else:
            self._save_clipboard_limit()

    def _clipboard_limit_preferences(self):
        amount, unit = self.clipboard_limit_amount_var.get().strip(), self.clipboard_limit_unit
        return {
            "max_clipboard_size_local_limit_bytes": parse_clipboard_limit(amount, unit),
            "clipboard_limit_display": {"amount": amount, "unit": unit},
        }

    def _save_clipboard_limit(self, *_):
        try:
            preferences = self._clipboard_limit_preferences()
        except ValueError as error:
            self.clipboard_limit_error_var.set(str(error))
            return  # Incomplete edits must not overwrite the last saved limit.
        self.clipboard_limit_error_var.set("")
        if not self.config.save_preferences(preferences):
            CustomDialog(t("preferences_not_saved"), msg_type="error").mainloop()

    @staticmethod
    def is_positive_integer(value):
        return value.isdigit() and int(value) > 0

    # Signing in -------------------------------------------------------------

    def _collect(self):
        """Move the form into the configuration, or point at the first problem."""
        data = self.config.data
        server_url = normalize_server_url(self.server_url_var.get())
        for value, message, entry in (
            (server_url, "server_missing", self.server_url_entry),
            (self.username_var.get(), "username_missing", self.username_entry),
            (self.password_var.get(), "password_missing", self.password_entry),
        ):
            if not value:
                self._refuse(t(message), entry)
                return False
        self.server_url_var.set(server_url)

        hash_rounds = self.hash_rounds_var.get().strip()
        if not self.is_positive_integer(hash_rounds):
            self._refuse(t("invalid_rounds"), self.hash_rounds_entry, advanced=True)
            return False
        try:
            limit = self._clipboard_limit_preferences()
        except ValueError as error:
            self._refuse(str(error), self.local_clipboard_size_entry, advanced=True)
            return False
        download_folder = self.download_folder_var.get().strip()
        if download_folder and not os.path.isdir(download_folder):
            self._refuse(
                t("invalid_download_folder"), self.default_file_download_location_entry, advanced=True)
            return False
        ssl_ca_bundle = self.ssl_ca_bundle_var.get().strip()
        if ssl_ca_bundle and not os.path.isfile(ssl_ca_bundle):
            self._refuse(t("invalid_ca_file"), self.ssl_ca_bundle_entry, advanced=True)
            return False

        data["server_url"] = server_url
        data["username"] = self.username_var.get()
        data["password"] = self.password_var.get()
        data["cipher_enabled"] = self.cipher_var.get()
        data["hash_rounds"] = int(hash_rounds)
        data["salt"] = self.salt_var.get()
        data["default_file_download_location"] = download_folder
        data["ssl_ca_bundle"] = ssl_ca_bundle
        data.update(limit)
        for field, variable in self.flags.items():
            data[field] = variable.get()
        return True

    def on_login(self):
        if self.busy or not self._collect():
            return
        if self.show_extra:
            self._toggle_extra_config()
        if self.on_submit is None:
            self.close()
            return

        self._work(self.on_submit)

    def _work(self, action):
        # The network must not freeze the window, and Tk must not be touched
        # from the worker: it only leaves its answer for the timer below.
        self._set_busy(True)
        answers = []

        def work():
            try:
                answers.append(action())
            except Exception as error:
                logging.exception("Sign-in failed unexpectedly")
                answers.append(t("unexpected_error", error=error))

        threading.Thread(target=work, name="SignIn", daemon=True).start()

        def poll():
            if not answers:
                self._show_waiting(self.is_making_key())
                self.after(50, poll)
                return
            error = answers[0]
            if error is None:
                self.close()
                return
            self._set_busy(False)
            self._show_waiting(False)
            # The server address can change to https:// while signing in.
            self.server_url_var.set(self.config.data["server_url"])
            if isinstance(error, Question):
                self._ask(error)
                return
            self._show_error("" if error == CANCELLED else error)
            self.password_entry.focus_set()
            self.password_entry.selection_range(0, "end")

        self.after(50, poll)

    def _show_waiting(self, waiting):
        if waiting == bool(self.waiting_label.winfo_manager()):
            return
        if waiting:
            self.waiting_label.pack(fill="x", pady=(0, self.theme.px(8)), before=self.login_button)
        else:
            self.waiting_label.pack_forget()
        self._fit_window()

    # Questions while signing in (docs/v1/KEYS.md, section 6) -------------------

    def _ask(self, question):
        """In place of the form, which comes back with the answer."""
        px, width = self.theme.px, self.CONTENT_WIDTH
        self.main_page.pack_forget()
        page = self.question_page = ttk.Frame(self, padding=px(24))
        page.kind = question.kind
        page.pack(fill="both", expand=True)
        ttk.Frame(page, width=px(width)).pack()
        ttk.Label(page, text=APP_NAME, style="Title.TLabel").pack(anchor="w")
        ttk.Label(page, text=t(f"account_ask.{question.kind}"), wraplength=px(width), justify="left").pack(
            anchor="w", pady=(px(12), px(16)))
        fields = self.question_fields = None
        if question.kind == NEW_PASSWORD:
            fields = self.question_fields = NewPasswordFields(page, self.theme, width, ask_current=False)
            fields.on_resize = self._fit_window
            fields.pack(fill="x")
        if question.failure:
            ttk.Label(page, text=question.failure, style="Error.TLabel", wraplength=px(width), justify="left").pack(
                anchor="w", pady=(px(12), 0))
        buttons = ttk.Frame(page)
        buttons.pack(fill="x", pady=(px(20), 0))
        # Where going on could give the password away, stopping is what a quick Enter does.
        careful = question.kind in (OLDER_WAY, FIRST_ON_HTTP)
        self.yes_button = ttk.Button(
            buttons, text=t(f"account_yes.{question.kind}"), style="TButton" if careful else "Accent.TButton",
            command=self._answer_yes)
        self.no_button = ttk.Button(
            buttons, text=t("cancel"), style="Accent.TButton" if careful else "TButton",
            command=lambda: self._answer(None))
        for button in (self.no_button, self.yes_button) if careful else (self.yes_button, self.no_button):
            button.pack(side="right", padx=(px(8), 0))
        self._fit_window()
        self.lift()
        if fields is None:
            (self.no_button if careful else self.yes_button).focus_set()
        elif question.error:
            fields.refuse("new", t(f"account_field.{question.error}"))
        else:
            fields.focus_first()

    def _answer_yes(self):
        if self.question_fields is None:
            self._answer(True)
            return
        values = self.question_fields.take(current=self.password_var.get())
        if values is not None:
            # If that works, it is what signing in once more would need.
            self._answer(values["new"])

    def _answer(self, value):
        self.question_page.destroy()
        self.question_page = self.question_fields = None
        self.main_page.pack(fill="both", expand=True)
        self._work(lambda: self.on_answer(value))

    def on_quit(self):
        self.cancelled = True
        self.close()
        if self.on_quit_callback:
            self.on_quit_callback()

    def close(self):
        if getattr(self, "_update_poll_id", None):
            self.after_cancel(self._update_poll_id)
            self._update_poll_id = None
        if getattr(self, "_servers_poll_id", None):
            self.after_cancel(self._servers_poll_id)
            self._servers_poll_id = None
        self.password_var.set("")
        self.destroy()
        gc.collect()
        time.sleep(0.5)
