"""The pages about links over the window for files: make one, look at one with its QR code, and all of them."""
import time
import tkinter as tk
from tkinter import ttk

from files import present
from gui.link_window import draw_code
from gui.scroller import Scroller
from history.present import fit_lines
from i18n import t, tn
from link import qr

LINK = "link"  # In place of the id of a device.
TIMES = (3_600, 86_400, 604_800)
DOWNLOADS = (1, 5, 20, 0)  # 0: no limit.
INBOX_BYTES = (100 << 20, 1 << 30)  # And all of the room of the account.
CODE_WIDTH = 190  # At least, without the light border around it.
COPIED_MS = 2000


class LinkRow(ttk.Frame):
    """One of the links. Stays the same widget while it changes, so the keyboard focus stays too."""

    def __init__(self, parent, theme, on_copy, on_show, on_delete):
        super().__init__(parent)
        self.theme, self.row = theme, None
        px = theme.px
        tk.Frame(self, height=1, background=theme.border).pack(fill="x", pady=(0, px(10)))
        top = ttk.Frame(self)
        top.pack(fill="x")
        buttons = self.buttons = ttk.Frame(top)
        self.copy_button = ttk.Button(
            buttons, text=t("item_copy"), style="SmallLink.TButton", command=lambda: on_copy(self.row, self.copy_button))
        self.code_button = ttk.Button(
            buttons, text=t("links_code"), style="SmallLink.TButton", command=lambda: on_show(self.row))
        self.delete_button = ttk.Button(
            buttons, text=t("links_delete"), style="DangerLink.TButton", command=lambda: on_delete(self.row))
        self.title = ttk.Label(top)
        self.title.pack(side="left", fill="x", expand=True)
        self.status = ttk.Label(self, style="Muted.TLabel", justify="left")
        self.status.pack(fill="x", pady=(px(4), px(10)))
        self.title.bind("<Configure>", lambda event: self._fit_title())
        self.status.bind("<Configure>", lambda event: self.status.configure(wraplength=event.width))

    def show(self, row):
        self.row = row
        self._fit_title()
        self.status.configure(text=present.link_status(row))
        for button, is_there in ((self.copy_button, row["own"]), (self.code_button, row["own"]), (self.delete_button, True)):
            if is_there:
                button.pack(side="left")
            else:
                button.pack_forget()
        if row["state"] == "ready":
            self.buttons.pack(side="right", padx=(self.theme.px(8), 0), before=self.title)
        else:
            self.buttons.pack_forget()

    def _fit_title(self):
        width = self.title.winfo_width()
        if self.row is not None and width > 1:
            self.title.configure(text=fit_lines(present.link_title(self.row), width, self.theme.body.measure, 1))


class LinkPages:
    """Part of the window for files; uses its theme, pipe, questions and what the app has said last."""

    page_scroller = None
    _link_rows = None  # {id: LinkRow} while the page with all of them is open.
    _back = None  # Where to go from the present page.

    def _open_link_page(self, title, back=None):
        """Like _open_page, but what is on it scrolls."""
        body, buttons = self._open_page(title)
        self._back = back
        self.page_scroller = Scroller(body, self.theme, margin=(0, 0, 12, 0))
        self.page_scroller.pack(fill="both", expand=True)
        return self.page_scroller.body, buttons

    def _close_prompt(self):
        if self._link_rows is not None:
            self._say_seen()
        self._link_rows = self.page_scroller = self._back = None
        super()._close_prompt()

    def _leave_page(self):
        back = self._back
        self._close_prompt()
        if back is not None:
            back()

    def _wrapped(self, parent, style="TLabel", text=""):
        label = ttk.Label(parent, style=style, text=text, justify="left")
        label.bind("<Configure>", lambda event: label.configure(wraplength=event.width))
        return label

    def _choices(self, parent, title, choices, chosen):
        """Buttons beside each other, of which one is on. `choices` as (value, text). Returns the variable."""
        px = self.theme.px
        ttk.Label(parent, text=title, style="Heading.TLabel").pack(anchor="w", pady=(px(16), px(2)))
        row = ttk.Frame(parent)
        row.pack(fill="x")
        variable = tk.StringVar(master=self.root, value=str(chosen))
        for value, text in choices:
            ttk.Radiobutton(row, text=text, value=str(value), variable=variable).pack(side="left", padx=(0, px(20)))
        return variable

    def _choose_time(self, parent):
        return self._choices(parent, t("links_time_label"), [(time, t(f"links_time.{time}")) for time in TIMES], 86_400)

    def _page_error(self, body):
        """Shown once it has something to say."""
        label = self._wrapped(body, "Error.TLabel")

        def show(message):
            label.configure(text=message)
            label.pack(fill="x", pady=(self.theme.px(16), 0))

        return show

    def _reason(self, reason):
        return present.reason_text(reason or "connection", limit=self.state["links"]["most"])

    # Making one ---------------------------------------------------------------------

    def _ask_link(self, choice, make):
        """How long and how often. make(seconds, downloads)."""
        px = self.theme.px
        body, buttons = self._open_link_page(t("links_make_title"))
        self._wrapped(body, text=choice).pack(fill="x")
        self.time_var = self._choose_time(body)
        self.downloads_var = self._choices(
            body, t("links_downloads_label"),
            [(number, str(number) if number else t("links_no_limit")) for number in DOWNLOADS], 0)
        self._wrapped(body, "Muted.TLabel", t("links_anybody")).pack(fill="x", pady=(px(16), 0))

        def begin():
            seconds, downloads = int(self.time_var.get()), int(self.downloads_var.get())
            self._close_prompt()
            make(seconds, downloads)

        self.make_button = ttk.Button(buttons, text=t("links_make_now"), style="Accent.TButton", command=begin)
        self.make_button.pack(side="right")
        ttk.Button(buttons, text=t("cancel"), command=self._leave_page).pack(side="right", padx=(0, px(8)))
        self._show_page(self.make_button)

    def _ask_inbox(self):
        px, most = self.theme.px, self.state["links"]["most"]
        body, buttons = self._open_link_page(t("links_receive_title"), back=self._open_links)
        self._wrapped(body, text=t("links_receive_how")).pack(fill="x")
        self.time_var = self._choose_time(body)
        sizes = [size for size in INBOX_BYTES if size < most]
        self.most_var = self._choices(
            body, t("links_most_label"),
            [(size, present.size_text(size)) for size in sizes] + [(most, t("links_all_room", size=present.size_text(most)))],
            sizes[1] if len(sizes) > 1 else most)
        self._wrapped(body, "Muted.TLabel", t("links_anybody_sends")).pack(fill="x", pady=(px(16), 0))
        show_error, page = self._page_error(body), self.prompt

        def made(answer):
            if self.prompt is not page:
                return
            if answer is not None and answer["id"] is not None:
                self._show_link(answer["id"], back=self._open_links)
                return
            show_error(self._reason(answer and answer["reason"]))
            self.make_button.configure(text=t("links_make_now"))
            self.make_button.state(["!disabled"])

        def begin():
            self.make_button.configure(text=t("links_receive_working"))
            self.make_button.state(["disabled"])
            self._request("link_inbox", made, seconds=int(self.time_var.get()), bytes=int(self.most_var.get()))

        self.make_button = ttk.Button(buttons, text=t("links_make_now"), style="Accent.TButton", command=begin)
        self.make_button.pack(side="right")
        ttk.Button(buttons, text=t("cancel"), command=self._leave_page).pack(side="right", padx=(0, px(8)))
        self._show_page(self.make_button)

    # Looking at one -------------------------------------------------------------------

    def _show_link(self, link_id, back=None):
        """The link itself. Without `back` it was asked for in the window, which then says that it is over."""
        page = self.prompt

        def found(link):
            if self.prompt is not page:
                return  # The person has gone on meanwhile.
            if link is not None:
                self._link_page(link, back)
            elif back is None:
                self._show_error(present.reason_text("link_over"))
            else:
                back()

        self._request("link_shown", found, id=link_id)

    def _link_page(self, link, back):
        px, is_inbox = self.theme.px, link["kind"] == "inbox"
        body, buttons = self._open_link_page(t("links_inbox" if is_inbox else "links_download"), back)
        rows = ["".join("01"[dark] for dark in row) for row in qr.encode(link["text"].encode())]
        self._code = self.theme.photo(draw_code(rows, px(CODE_WIDTH)))
        tk.Label(body, image=self._code, borderwidth=0).pack()
        frame, self.link_field = self.theme.text_area(body, 4 if is_inbox else 3)
        self.link_field.insert("1.0", link["text"])
        self.link_field.configure(wrap="char", state="disabled")
        frame.pack(fill="x", pady=(px(12), 0))
        until = time.localtime(link["until"])
        self._wrapped(body, text=t(
            "links_until", clock=time.strftime("%H:%M", until), day=time.strftime("%d/%m/%Y", until))).pack(
                fill="x", pady=(px(12), 0))
        for text, style, is_so in (
                ("links_not_kept", "Error.TLabel", not link["is_kept"]), ("links_here_only", "Muted.TLabel", link["here_only"]),
                ("links_anybody_sends" if is_inbox else "links_anybody", "Muted.TLabel", True)):
            if is_so:
                self._wrapped(body, style, t(text)).pack(fill="x", pady=(px(6), 0))
        self.copy_button = ttk.Button(
            buttons, text=t("links_copy"), style="Accent.TButton", command=lambda: self._copy_link(link, self.copy_button))
        self.copy_button.pack(side="right")
        ttk.Button(buttons, text=t("close"), command=self._leave_page).pack(side="right", padx=(0, px(8)))
        self._show_page(self.copy_button)

    def _copy_link(self, link, button):
        text = button.cget("text")

        def back_again():
            if button.winfo_exists():
                button.configure(text=text)

        def copied(done):
            if done and button.winfo_exists() and text != t("links_copied"):
                button.configure(text=t("links_copied"))
                self._after(COPIED_MS, back_again)

        self._request("link_copy", copied, id=link["id"])

    # All of them ------------------------------------------------------------------------

    def _open_links(self):
        px = self.theme.px
        self._request("links")
        body, buttons = self._open_link_page(t("links_mine"))
        self.receive_button = ttk.Button(body, text=t("links_receive"), command=self._ask_inbox)
        self.receive_button.pack(anchor="w")
        self.receive_note = self._wrapped(body, "Muted.TLabel")
        self.receive_note.pack(fill="x", pady=(px(8), 0))
        self.book_note = self._wrapped(body, "Error.TLabel", t("links_book_closed"))
        self.traffic_note = self._wrapped(body, "Error.TLabel")
        self.link_list = ttk.Frame(body)
        self.link_list.pack(fill="x", pady=(px(20), 0))
        self.no_links = self._wrapped(self.link_list, "Muted.TLabel")
        self._link_rows = {}
        self.delete_all_button = ttk.Button(
            buttons, text=t("links_delete_all"), style="DangerLink.TButton", command=self._ask_delete_all)
        close = ttk.Button(buttons, text=t("close"), command=self._leave_page)
        close.pack(side="right")
        self._show_links()
        self._show_page(self.receive_button if self.receive_button.instate(["!disabled"]) else close)

    def _show_links(self):
        """What the app has said last, on the open page."""
        is_ready, links = self.state["state"] == "ready", self.state["links"]
        self.receive_button.state(["!disabled" if is_ready and links["refusal"] is None else "disabled"])
        self.receive_note.configure(text=t("links_receive_how") if links["refusal"] is None or not is_ready
                                    else present.reason_text(links["refusal"]))
        if links["used_up"]:
            self.traffic_note.configure(text=present.reason_text(f"held_used_up_{links['used_up']}"))
        for note, is_so in ((self.book_note, not links["is_kept"]), (self.traffic_note, links["used_up"])):
            if is_so:
                note.pack(fill="x", pady=(self.theme.px(12), 0), before=self.link_list)
            else:
                note.pack_forget()
        rows = links["rows"]
        for link_id in self._link_rows.keys() - {row["id"] for row in rows}:
            self._link_rows.pop(link_id).destroy()
        for row in rows:
            widget = self._link_rows.get(row["id"])
            if widget is None:
                widget = self._link_rows[row["id"]] = LinkRow(
                    self.link_list, self.theme, self._copy_link,
                    lambda found: self._show_link(found["id"], back=self._open_links), self._delete_link)
                widget.pack(fill="x")
            widget.show(row)
        if rows:
            self.no_links.pack_forget()
        else:
            self.no_links.configure(text=t("links_none" if is_ready else f"files_{self.state['state']}_title"))
            self.no_links.pack(fill="x")
        if any(row["state"] == "ready" for row in rows):
            self.delete_all_button.pack(side="left")
        else:
            self.delete_all_button.pack_forget()

    def _say_seen(self):
        """How some have ended was on the page, so it does not have to be said again."""
        over = [link_id for link_id, widget in self._link_rows.items() if widget.row["state"] not in ("ready", "deleting")]
        if over:
            self._request("links_seen", ids=over)

    def _delete_link(self, row):
        waiting = row.get("waiting")
        if waiting:
            self._ask_delete(t("links_delete_title"), tn("links_delete_text", waiting), t("links_delete"),
                             "link_delete", id=row["id"])
        else:
            self._request("link_delete", id=row["id"])

    def _ask_delete_all(self):
        self._ask_delete(
            t("links_delete_all_title"), t("links_delete_all_text"), t("links_delete_all"), "links_delete")

    def _ask_delete(self, title, text, label, operation, **values):
        _, buttons = self._open_prompt(title, text)
        self._back = self._open_links

        def delete():
            self._request(operation, **values)
            self._leave_page()

        cancel = ttk.Button(buttons, text=t("cancel"), command=self._leave_page)
        cancel.pack(side="left", padx=(0, self.theme.px(8)))
        ttk.Button(buttons, text=label, style="Danger.TButton", command=delete).pack(side="left")
        self._show_prompt(cancel)
