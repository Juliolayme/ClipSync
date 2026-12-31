"""The window for sending files. Runs in its own process; see files/panel.py."""
import os
import sys
import threading
import tkinter as tk
import unicodedata
from tkinter import filedialog, ttk

from files import folders, present
from files.devices import find_again, is_only_one
from files.errors import TransferError
from gui import child_window
from history.present import fit_lines
from i18n import t

WIDTH, HEIGHT = 480, 620
MIN_WIDTH, MIN_HEIGHT = 420, 440
REFRESH_MS = 1000  # While something moves: speed and time left also change without news.
LOOK_MS = 10_000  # Who is off, and what the server keeps for them.
OFF_SHOWN_AT_FIRST = 5
COUNT_MS = 100
MAX_NAME_LENGTH = 64


def _alphabetical(name):
    return unicodedata.normalize("NFD", name.casefold().replace("đ", "d"))


class Scroller(ttk.Frame):
    """A column that scrolls when it does not fit."""

    def __init__(self, parent, theme):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, background=theme.surface, highlightthickness=0, borderwidth=0, takefocus=False)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview, takefocus=False)
        self.canvas.configure(yscrollcommand=self._show_position)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = ttk.Frame(self.canvas, padding=(theme.px(20), theme.px(16)))
        self._window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda event: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda event: self.canvas.itemconfigure(self._window, width=event.width))

    def _show_position(self, first, last):
        # Laid over the margin, so that the text does not wrap anew when it appears.
        if float(first) <= 0 and float(last) >= 1:
            self.scrollbar.place_forget()
        else:
            self.scrollbar.set(first, last)
            self.scrollbar.place(relx=1, rely=0, relheight=1, anchor="ne")

    def scroll(self, units):
        if self.scrollbar.winfo_ismapped():
            self.canvas.yview_scroll(units, "units")

    def reveal(self, widget):
        """Keep what was reached with the Tab key in view."""
        if self.canvas.winfo_height() <= widget.winfo_height():
            return  # Not laid out yet.
        top = widget.winfo_rooty() - self.body.winfo_rooty()
        bottom, total = top + widget.winfo_height(), max(1, self.body.winfo_height())
        if top < self.canvas.canvasy(0):
            self.canvas.yview_moveto(top / total)
        elif bottom > self.canvas.canvasy(0) + self.canvas.winfo_height():
            self.canvas.yview_moveto((bottom - self.canvas.winfo_height()) / total)


class _Count:
    """Looks through a chosen folder on a thread of its own, because that can take seconds."""

    def __init__(self, paths):
        self.so_far = 0
        self.result = None  # A folders.Selection, or the reason why it cannot be sent.
        self._stopped = False
        threading.Thread(target=self._run, args=(paths,), name="FilesCount", daemon=True).start()

    def stop(self):
        self._stopped = True

    def _run(self, paths):
        try:
            # Without opening them. That happens when they are sent.
            self.result = folders.collect(paths, self._counted, open_each=False)
        except TransferError as error:
            self.result = error
        except InterruptedError:
            pass

    def _counted(self, number):
        self.so_far = number
        if self._stopped:
            raise InterruptedError


class TransferRow(ttk.Frame):
    """One transfer in the list. Stays the same widget while it changes, so the keyboard focus stays too."""

    def __init__(self, parent, theme, on_cancel, on_open):
        super().__init__(parent)
        self.theme = theme
        self.on_cancel, self.on_open = on_cancel, on_open
        self.transfer = None
        px = theme.px
        tk.Frame(self, height=1, background=theme.border).pack(fill="x", pady=(0, px(10)))
        top = ttk.Frame(self)
        top.pack(fill="x")
        self.button = ttk.Button(top, style="SmallLink.TButton", command=self._press)
        self.title = ttk.Label(top)
        self.title.pack(side="left", fill="x", expand=True)
        self.bar = tk.Frame(self, height=px(6), background=theme.border)
        self.bar_done = tk.Frame(self.bar, background=theme.accent)
        self.status = ttk.Label(self, style="Muted.TLabel", justify="left")
        self.status.pack(fill="x", pady=(px(4), px(10)))
        self.title.bind("<Configure>", lambda event: self._fit_title())
        self.status.bind("<Configure>", lambda event: self.status.configure(wraplength=event.width))

    @property
    def can_cancel(self):
        return self.transfer["reason"] is None

    @property
    def waits_on_server(self):
        return self.transfer["phase"] in ("held", "cancelling")

    def show(self, transfer):
        self.transfer = transfer
        self._fit_title()
        self.status.configure(
            text=present.status_text(transfer),
            foreground=self.theme.danger if present.is_problem(transfer)
            else self.theme.ok if transfer["reason"] == "done"
            else self.theme.warn if transfer["phase"] == "paused" and self.can_cancel else self.theme.muted)
        if self.can_cancel and not self.waits_on_server:
            self.bar_done.configure(background=self.theme.warn if transfer["phase"] == "paused" else self.theme.accent)
            done = present.percent(transfer)
            if done:  # Tk would draw at least one pixel.
                self.bar_done.place(relwidth=done / 100, relheight=1)
            self.bar.pack(fill="x", pady=(self.theme.px(8), 0), before=self.status)
        else:
            self.bar.pack_forget()
        if self.can_cancel or transfer["direction"] == "receive" and transfer["finished"]:
            self.button.configure(text=t("files_open_folder") if not self.can_cancel else t(
                "files_held_cancel" if self.waits_on_server else "cancel"))
            self.button.pack(side="right", padx=(self.theme.px(8), 0), before=self.title)
        else:
            self.button.pack_forget()

    def _fit_title(self):
        width = self.title.winfo_width()
        if self.transfer is not None and width > 1:
            self.title.configure(text=fit_lines(
                present.title_text(self.transfer), width, self.theme.body.measure, 1))

    def _press(self):
        (self.on_cancel if self.can_cancel else self.on_open)(self.transfer["id"])


class FilesWindow(child_window.ChildWindow):
    def __init__(self, connection, root=None):
        super().__init__(connection, t("files_title"), root)
        self.state = None
        self.paths = []
        self.choice = None  # What is in them, as text. None while it is being counted, or when it cannot be sent.
        self._count = None
        self.rows = {}
        self._chosen = None  # The device to send to.
        self._remembered = None  # The last one chosen, also while it is away.
        self._known_by_name = False  # No other device looked like that one when it was chosen.
        self._shown_devices = None
        self._shows_all_off = False
        self._refresh_timer = None
        self._build()
        self._bind_keys()
        self._look()
        self._place(WIDTH, HEIGHT, MIN_WIDTH, MIN_HEIGHT)
        self._poll()

    # Layout -----------------------------------------------------------------

    def _build(self):
        theme, px = self.theme, self.theme.px
        footer = ttk.Frame(self.root, padding=(px(20), px(10), px(14), px(10)))
        footer.pack(side="bottom", fill="x")
        tk.Frame(self.root, height=1, background=theme.border).pack(side="bottom", fill="x")
        self.receive_var = tk.BooleanVar(master=self.root, value=True)
        self.receive_box = ttk.Checkbutton(
            footer, text=t("files_receive"), variable=self.receive_var, command=self._toggle_receiving)
        self.receive_box.pack(anchor="w")
        name_row = ttk.Frame(footer)
        name_row.pack(fill="x")
        self.rename_button = ttk.Button(
            name_row, text=t("files_rename"), style="SmallLink.TButton", command=self._ask_name)
        self.rename_button.pack(side="right", padx=(px(8), 0))
        self.name_label = ttk.Label(name_row, style="Muted.TLabel")
        self.name_label.pack(side="left", fill="x", expand=True)
        self.name_label.bind("<Configure>", lambda event: self._show_name())

        self.scroller = Scroller(self.root, theme)
        self.scroller.pack(fill="both", expand=True)
        body = self.scroller.body

        top = ttk.Frame(body)
        top.pack(fill="x")
        # Instead of the devices, while there is nobody to send to.
        self.notice = ttk.Frame(top)
        self.notice_title = ttk.Label(self.notice, style="Heading.TLabel", justify="left")
        self.notice_title.pack(anchor="w", fill="x")
        self.notice_text = ttk.Label(self.notice, justify="left")
        self.notice_text.pack(anchor="w", fill="x", pady=(px(6), 0))
        self.notice_more = ttk.Button(self.notice, style="SmallLink.TButton", command=self._show_all_off)

        self.sending = ttk.Frame(top)
        ttk.Label(self.sending, text=t("files_to"), style="Heading.TLabel").pack(anchor="w")
        self.device_var = tk.StringVar(master=self.root)
        self.device_list = ttk.Frame(self.sending)
        # Below them those that are off, and what is different about sending to them.
        self.off = ttk.Frame(self.sending)
        self.off_title = ttk.Label(self.off, style="Small.TLabel", justify="left")
        self.off_title.pack(anchor="w", fill="x")
        self.off_refusal = ttk.Label(self.off, style="Muted.TLabel", justify="left")
        self.off_list = ttk.Frame(self.off)
        self.off_list.pack(fill="x")
        self.off_more = ttk.Button(self.off, style="SmallLink.TButton", command=self._show_all_off)
        self.off_how = ttk.Label(self.off, style="Muted.TLabel", justify="left")
        self.device_var.trace_add("write", lambda *_: self._show_choice())
        self.buttons = buttons = ttk.Frame(self.sending)
        buttons.pack(fill="x", pady=(px(12), 0))
        self.choose_button = ttk.Button(buttons, text=t("files_choose"), command=self._choose_files)
        self.choose_button.pack(side="left")
        self.folder_button = ttk.Button(buttons, text=t("files_choose_folder"), command=self._choose_folder)
        self.folder_button.pack(side="left", padx=(px(8), 0))
        self.send_button = ttk.Button(buttons, text=t("files_send"), style="Accent.TButton", command=self._send)
        self.send_button.pack(side="left", padx=(px(8), 0))
        self.choice_label = ttk.Label(self.sending, style="Small.TLabel", justify="left")
        self.choice_label.pack(anchor="w", fill="x", pady=(px(10), 0))
        self.error_label = ttk.Label(body, style="Error.TLabel", justify="left")

        self.history = ttk.Frame(body)
        self.history.pack(fill="x", pady=(px(24), 0))
        heading = ttk.Frame(self.history)
        heading.pack(fill="x", pady=(0, px(8)))
        ttk.Label(heading, text=t("files_transfers"), style="Heading.TLabel").pack(side="left")
        self.clear_button = ttk.Button(
            heading, text=t("files_clear"), style="SmallLink.TButton", command=lambda: self._request("clear"))
        self.empty_label = ttk.Label(self.history, text=t("files_no_transfers"), style="Muted.TLabel", justify="left")

        for label in (self.notice_title, self.notice_text, self.off_title, self.off_refusal, self.off_how,
                      self.choice_label, self.error_label, self.empty_label):
            label.bind("<Configure>", lambda event: event.widget.configure(wraplength=event.width))

    def _bind_keys(self):
        root = self.root
        command = "Command" if sys.platform == "darwin" else "Control"
        root.bind("<Escape>", lambda event: self._on_escape())
        for sequence in ("<Return>", "<KP_Enter>"):
            root.bind(sequence, self._on_return)
        # With Shift, or Caps Lock, the letter is a capital one.
        for sequence in (f"<{command}-o>", f"<{command}-O>"):
            root.bind(sequence, lambda event: self._choose_folder() if event.state & 1 else self._choose_files())
        root.bind("<FocusIn>", self._on_focus)
        if sys.platform.startswith("linux"):
            root.bind("<Button-4>", lambda event: self.scroller.scroll(-2))
            root.bind("<Button-5>", lambda event: self.scroller.scroll(2))
        else:
            step = 1 if sys.platform == "darwin" else 60
            root.bind("<MouseWheel>", lambda event: self.scroller.scroll(int(-event.delta / step)))

    def _on_escape(self):
        if self.prompt is not None:
            self._close_prompt()
        else:
            self.close()

    def _on_return(self, _event):
        focused = self.root.focus_get()
        if isinstance(focused, (ttk.Button, ttk.Radiobutton, ttk.Checkbutton)):
            focused.invoke()

    def _on_focus(self, event):
        if str(event.widget).startswith(str(self.scroller.body)):
            self.scroller.reveal(event.widget)

    def focus_main(self):
        self.choose_button.focus_set()

    # What the app says ------------------------------------------------------

    def refresh(self):
        if self._refresh_timer is not None:
            self._cancel(self._refresh_timer)
            self._refresh_timer = None
        self._request("state", self._show)

    def _show(self, state):
        if state is None:
            return
        self.state = state
        self.receive_var.set(state["receive"])
        self._show_name()
        self._show_devices()
        self._show_transfers()
        if self._refresh_timer is None and any(
                transfer["reason"] is None and transfer["phase"] != "held" for transfer in state["transfers"]):
            self._refresh_timer = self._after(REFRESH_MS, self._refresh_again)

    def _refresh_again(self):
        self._refresh_timer = None
        self.refresh()

    def _look(self):
        self._after(LOOK_MS, self._look)
        self._request("look")
        self.refresh()  # The hours left.

    def _show_name(self):
        width = self.name_label.winfo_width()
        if self.state is not None and width > 1:
            self.name_label.configure(text=fit_lines(
                t("files_this_device", name=self.state["name"]), width, self.theme.small.measure, 1))

    def _show_devices(self):
        state, devices, off = self.state["state"], self.state["devices"], self._off()
        shown = (state, devices, off, self._shows_all_off)
        if shown == self._shown_devices:
            return
        self._shown_devices = shown
        if not devices and not self._off_shown(off["devices"]):
            name = "no_devices" if state == "ready" else state
            self.notice_title.configure(text=t(f"files_{name}_title"))
            self.notice_text.configure(
                text=t(f"files_{name}_text", **({"menu": t("tray_sign_in_again")} if name == "sign_in" else {})))
            self._offer_all(self.notice_more, off["devices"])
            self.sending.pack_forget()
            self.notice.pack(fill="x")
            return
        self.notice.pack_forget()
        self.sending.pack(fill="x")
        focused = getattr(self.root.focus_get(), "device_id", None)
        for child in self.device_list.winfo_children() + self.off_list.winfo_children():
            child.destroy()
        for device in sorted(devices, key=lambda device: _alphabetical(device["name"])):
            self._add_device(self.device_list, device, focused)
        if devices:
            self.device_list.pack(fill="x", pady=(self.theme.px(4), 0), before=self.buttons)
        else:
            self.device_list.pack_forget()  # Empty, it would keep the height of what was in it.
        self._show_off(off, focused)
        if self._remembered is None:
            chosen = devices[0] if len(devices) == 1 else None
        else:
            # Nobody else takes the place of one that is away: the files would go to the wrong device.
            # One that was off and has come on is the same one. The other way round the person has to say so.
            chosen = next((device for device in self._off_shown(off["devices"]) if self._is_remembered(device)
                           and device["held"]), None) or find_again(self._remembered, devices, self._known_by_name)
        self.device_var.set(chosen["id"] if chosen else "")

    def _off(self):
        """The devices that are off, while there is a connection to the server that could keep something for them."""
        return self.state["off"] if self.state["state"] == "ready" else {"refusal": None, "devices": []}

    def _is_remembered(self, device):
        return self._remembered is not None and device["id"] == self._remembered["id"]

    def _off_shown(self, devices):
        """Not the old logins of a machine that has signed in again, and not too many, until the person asks for all."""
        if self._shows_all_off:
            return devices
        likely = [device for device in devices if not device["old"]]
        return [device for number, device in enumerate(likely) if number < OFF_SHOWN_AT_FIRST or self._is_remembered(device)]

    def _show_off(self, off, focused):
        devices, px = off["devices"], self.theme.px
        if not devices:
            self.off.pack_forget()
            return
        self.off.pack(fill="x", pady=(px(8), 0), before=self.buttons)
        self.off_title.configure(text=t("files_off" if off["refusal"] else "files_off_held"))
        if off["refusal"]:
            self.off_refusal.configure(text=present.reason_text(off["refusal"]))
            self.off_refusal.pack(fill="x", pady=(px(2), 0), after=self.off_title)
        else:
            self.off_refusal.pack_forget()
        shown = self._off_shown(devices)
        for device in shown:
            self._add_device(self.off_list, device, focused, can_take=device["held"])
            if device["held"] or off["refusal"]:
                text = t("devices_last_used", time=present.time_of(device["used"])) if device["used"] else ""
            else:
                text = present.reason_text("held_cannot_take", device=device["name"])
            if text:
                label = ttk.Label(self.off_list, text=text, style="Muted.TLabel", justify="left")
                label.pack(fill="x", padx=(px(28), 0), pady=(0, px(4)))
                label.bind("<Configure>", lambda event: event.widget.configure(wraplength=event.width))
        self._offer_all(self.off_more, devices if len(shown) < len(devices) else [], after=self.off_list)

    @staticmethod
    def _offer_all(button, devices, **place):
        if devices:
            button.configure(text=t("files_off_all", count=len(devices)))
            button.pack(anchor="w", **place)
        else:
            button.pack_forget()

    def _show_all_off(self):
        self._shows_all_off = True
        self._show_devices()
        self.choose_button.focus_set()

    def _add_device(self, parent, device, focused, can_take=True):
        px = self.theme.px
        row = ttk.Frame(parent)
        row.pack(fill="x")
        kind = ttk.Label(row, text=present.KIND_NAMES.get(device["kind"], ""), style="Muted.TLabel")
        kind.pack(side="right", padx=(px(12), 0))
        button = ttk.Radiobutton(row, value=device["id"], variable=self.device_var)
        button.device_id = device["id"]
        button.pack(side="left", fill="x", expand=True)
        button.bind("<Configure>", lambda event: button.configure(text=fit_lines(
            device["name"], event.width - px(34), self.theme.body.measure, 1)))
        if not can_take:
            button.state(["disabled"])
        kind.bind("<Button-1>", lambda event: button.invoke())
        if focused == device["id"]:
            button.focus_set()

    def _show_transfers(self):
        transfers = self.state["transfers"]
        for transfer_id in self.rows.keys() - {transfer["id"] for transfer in transfers}:
            self.rows.pop(transfer_id).destroy()
        above = None
        for transfer in transfers:
            row = self.rows.get(transfer["id"])
            if row is None:
                row = self.rows[transfer["id"]] = TransferRow(
                    self.history, self.theme, lambda found: self._request("cancel", id=found), self._open_folder)
                following = [found for found in self.history.pack_slaves() if isinstance(found, TransferRow)]
                place = {"after": above} if above is not None else {"before": following[0]} if following else {}
                row.pack(fill="x", **place)
            row.show(transfer)
            above = row
        if transfers:
            self.empty_label.pack_forget()
        else:
            self.empty_label.pack(anchor="w", fill="x")
        if any(transfer["reason"] is not None for transfer in transfers):
            self.clear_button.pack(side="right")
        else:
            self.clear_button.pack_forget()

    # Choosing and sending ---------------------------------------------------

    def _choose_files(self):
        chosen = self._pick(filedialog.askopenfilenames, title=t("files_choose_title"))
        if chosen:
            self._take(list(self.root.tk.splitlist(chosen)), self.choose_button)

    def _choose_folder(self):
        chosen = self._pick(filedialog.askdirectory, title=t("files_choose_folder_title"), mustexist=True)
        if chosen:
            self._take([os.path.normpath(chosen)], self.folder_button)

    def _pick(self, ask, **options):
        """What was chosen in a window of the system, if anything."""
        if self.prompt is not None or not self.sending.winfo_ismapped():
            return None
        try:
            chosen = ask(parent=self.root, **options)
        except (tk.TclError, RuntimeError, OSError) as error:
            self._show_error(t("files_picker_failed", error=error))
            return None
        return None if self._closing else chosen

    def _take(self, paths, button):
        """These are to be sent, in place of what was chosen before."""
        self._stop_counting()
        self.paths = paths
        self._show_error("")
        if any(map(os.path.isdir, paths)):
            self.choice = None
            self._count = _Count(paths)
            self._look_at_count(button)
        else:
            size = 0
            for path in paths:
                try:
                    size += os.path.getsize(path)
                except OSError:
                    pass  # Sending says what is wrong with it.
            self.choice = present.choice_text([os.path.basename(path) for path in paths], 0, len(paths), size, 0)
        self._show_choice()
        self._focus_send(button)

    def _focus_send(self, button):
        (self.send_button if self.send_button.instate(["!disabled"]) else button).focus_set()

    def _stop_counting(self):
        if self._count is not None:
            self._count.stop()
            self._count = None

    def _look_at_count(self, button, count=None):
        count = count or self._count
        if count is not self._count:
            return  # Something else has been chosen since.
        found = count.result
        if found is None:
            self._after(COUNT_MS, lambda: self._look_at_count(button, count))
        else:
            self._count = None
            if isinstance(found, TransferError):
                self.paths = []
                self._show_error(present.reason_text(found.reason, file=found.file))
            else:
                self.choice = present.choice_text(
                    found.names or [found.files[0][0]], len(found.names), len(found.files), found.total, found.skipped)
        self._show_choice()
        if found is not None and self.root.focus_get() is button:
            self._focus_send(button)

    def _show_choice(self):
        devices = off = []
        if self.state is not None:
            devices, off = self.state["devices"], self._off()["devices"]
        self._chosen = next((device for device in devices + off if device["id"] == self.device_var.get()), None)
        if self._chosen and (self._remembered is None or self._chosen["id"] != self._remembered["id"]):
            self._remembered = self._chosen
            alike = [device for device in off if not device["old"] or device is self._chosen]
            self._known_by_name = is_only_one(self._chosen, devices + alike if self._chosen in off else devices)
        if self._chosen in off:
            self.off_how.configure(text=t("files_off_how", device=self._chosen["name"]))
            self.off_how.pack(fill="x", pady=(self.theme.px(4), 0))
        else:
            self.off_how.pack_forget()
        if self._count is not None:
            text = present.counting_text(self._count.so_far)
        else:
            text = self.choice if self.paths else t("files_none_chosen")
        self.choice_label.configure(text=text)
        ready = self.paths and self._chosen and self._count is None
        self.send_button.state(["!disabled" if ready else "disabled"])

    def _show_error(self, message):
        self.error_label.configure(text=message)
        if message:
            self.error_label.pack(fill="x", pady=(self.theme.px(8), 0), before=self.history)
        else:
            self.error_label.pack_forget()

    def _send(self):
        device, paths, choice = self._chosen, self.paths, self.choice
        self.paths = []  # A second press must not send them twice.
        self._show_error("")
        self._show_choice()
        self.choose_button.focus_set()

        def queued(reason):
            if reason != "":
                if not self.paths:
                    self.paths, self.choice = paths, choice
                self._show_choice()
                missing = next((path for path in paths if not os.path.exists(path)), paths[0])
                self._show_error(present.reason_text(
                    reason or "connection", device=device["name"], file=os.path.basename(missing)))

        self._request("send", queued, device=device["id"], paths=paths)

    def _open_folder(self, transfer_id):
        def opened(done):
            if not done:
                self._show_error(t("files_folder_failed"))

        self._request("open", opened, id=transfer_id)

    # Settings ---------------------------------------------------------------

    def _toggle_receiving(self):
        self._request("receive", self._saved, enabled=self.receive_var.get())

    def _saved(self, done):
        if not done:
            self._show_error(t("preferences_not_saved"))
            self.refresh()

    def _ask_name(self):
        if self.state is None:
            return
        card, buttons = self._open_prompt(t("files_rename_title"), t("files_rename_text"))
        name_var = tk.StringVar(master=self.root, value=self.state["name"])
        entry = ttk.Entry(card, textvariable=name_var, font=self.theme.body)
        entry.pack(fill="x", pady=(0, self.theme.px(16)))
        name_var.trace_add("write", lambda *_: len(name_var.get()) > MAX_NAME_LENGTH and name_var.set(
            name_var.get()[:MAX_NAME_LENGTH]))

        def save(_event=None):
            name = name_var.get()
            self._close_prompt()
            self._request("rename", self._saved, name=name)
            return "break"

        ttk.Button(buttons, text=t("cancel"), command=self._close_prompt).pack(side="left", padx=(0, self.theme.px(8)))
        ttk.Button(buttons, text=t("save"), command=save).pack(side="left")
        entry.bind("<Return>", save)
        entry.bind("<KP_Enter>", save)
        self._show_prompt(entry)
        entry.selection_range(0, "end")


def run(connection, options):
    child_window.run(FilesWindow, connection, options)
