"""The window that adds a phone with a QR code. Runs in its own process; see link/panel.py."""
import math
import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from PIL import Image

from files.present import KIND_NAMES
from gui import child_window
from history.present import fit_lines
from i18n import t

WIDTH, HEIGHT = 740, 420
MIN_WIDTH, MIN_HEIGHT = 680, 400
COLUMN_WIDTH = 440
CODE_WIDTH = 280  # At least, without the light border around it.
QUIET_MODULES = 4
TICK_MS = 250
CAN_START_AGAIN = {
    # Another code, or the same thing once more.
    **dict.fromkeys(("expired", "refused", "left", "not_finished"), "link_new_code"),
    **dict.fromkeys(("connection", "server", "busy", "no_network"), "retry"),
}


def draw_code(rows, width):
    """The QR code at least `width` pixels wide, dark on white in every theme, with its light border."""
    side = len(rows)
    picture = Image.new("L", (side + 2 * QUIET_MODULES,) * 2, 255)
    picture.paste(Image.frombytes(
        "L", (side, side), bytes(0 if module == "1" else 255 for row in rows for module in row)), (QUIET_MODULES,) * 2)
    zoom = math.ceil(width / side)  # Whole pixels, or the edges blur.
    return picture.resize((picture.width * zoom,) * 2, Image.NEAREST)


class LinkWindow(child_window.ChildWindow):
    def __init__(self, connection, root=None):
        super().__init__(connection, t("link_title"), root)
        self.view = {"phase": "starting"}
        self._until = None
        self._rows = None
        self._build()
        self._show(self.view)
        self._bind_keys()
        self._start()
        self._place(WIDTH, HEIGHT, MIN_WIDTH, MIN_HEIGHT)
        self._poll()
        self._tick()

    # Layout -----------------------------------------------------------------

    def _build(self):
        px = self.theme.px
        self.pages = [ttk.Frame(self.root, padding=px(20)) for _ in range(3)]
        self.scan_page, self.ask_page, self.end_page = self.pages
        self._build_scan_page(self.scan_page)
        self._build_ask_page(self.ask_page)
        self._build_end_page(self.end_page)

    def _middle(self, page):
        """A column in the middle of a page that has little to say."""
        column = ttk.Frame(page)
        column.place(relx=0.5, rely=0.47, anchor="center", width=self.theme.px(COLUMN_WIDTH))
        return column

    def _label(self, parent, style="TLabel", text="", above=0, side="left"):
        """A text that uses the whole width and wraps."""
        label = ttk.Label(parent, style=style, text=text, justify=side, anchor="w" if side == "left" else side)
        label.pack(fill="x", pady=(self.theme.px(above), 0))
        label.bind("<Configure>", lambda event: label.configure(wraplength=event.width))
        return label

    def _build_scan_page(self, page):
        theme, px = self.theme, self.theme.px
        # Text beside the code, not below it: the window has to fit on a small screen with large text.
        self.code_place = tk.Frame(page, background=theme.inset, width=px(340), height=px(340))
        self.code_place.pack(side="left", anchor="n")
        self.code_place.pack_propagate(False)  # Keeps its size while there is no code in it.
        self.code_label = tk.Label(self.code_place, borderwidth=0, background=theme.inset)
        self.code_label.pack(expand=True)

        text = ttk.Frame(page, padding=(px(24), px(4), 0, 0))
        text.pack(side="left", fill="both", expand=True)
        self.scan_title = self._label(text, "Title.TLabel", t("link_title"))
        for number in range(1, 4):
            step = ttk.Frame(text)
            step.pack(fill="x", pady=(px(16 if number == 1 else 12), 0))
            ttk.Label(step, text=f"{number}.", style="Heading.TLabel", width=2).pack(side="left", anchor="n")
            self._label(step, text=t(f"link_step.{number}"))
        self.home_label = self._label(text, "Muted.TLabel", t("link_same_wifi"), above=16)
        self.time_label = self._label(text, "Heading.TLabel", above=16)

    def _build_ask_page(self, page):
        theme, px = self.theme, self.theme.px
        column = self._middle(page)
        self._label(column, "Title.TLabel", t("link_claimed_title"), side="center")
        self.phone_label = self._label(column, above=6, side="center")
        self.phone_label.bind("<Configure>", lambda event: self._show_phone(), add="+")
        self._number_font = tkfont.Font(
            root=self.root, family=theme.body.actual("family"), size=-px(64), weight="bold")
        self.number_label = ttk.Label(column, font=self._number_font, foreground=theme.link)
        self.number_label.pack(pady=(px(16), px(12)))
        self._label(column, "Heading.TLabel", t("link_question"), side="center")
        self._label(column, "Muted.TLabel", t("link_what_it_gets"), above=6, side="center")
        buttons = ttk.Frame(column)
        buttons.pack(pady=(px(24), 0))
        self.refuse_button = ttk.Button(
            buttons, text=t("link_not_mine"), command=lambda: self._request("refuse"))
        self.refuse_button.pack(side="left", padx=(0, px(12)))
        self.approve_button = ttk.Button(
            buttons, text=t("link_let_in"), style="Accent.TButton", command=self._approve)
        self.approve_button.pack(side="left")

    def _build_end_page(self, page):
        column = self._middle(page)
        self.end_title = self._label(column, "Title.TLabel", side="center")
        self.end_text = self._label(column, above=10, side="center")
        buttons = ttk.Frame(column)
        buttons.pack(pady=(self.theme.px(24), 0))
        self.close_button = ttk.Button(buttons, text=t("close"), command=self.close)
        self.close_button.pack(side="left")
        self.again_button = ttk.Button(buttons, style="Accent.TButton", command=self._start_again)

    def _bind_keys(self):
        self.root.bind("<Escape>", lambda event: self.close())
        for sequence in ("<Return>", "<KP_Enter>"):
            self.root.bind(sequence, self._on_return)

    def _on_return(self, _event):
        focused = self.root.focus_get()
        # Enter never lets anybody in, not even here: people press it without reading.
        # The space bar works on every button, as usual.
        if isinstance(focused, ttk.Button) and focused is not self.approve_button:
            focused.invoke()

    def focus_main(self):
        if self.view["phase"] in ("done", "failed"):
            (self.again_button if self.again_button.winfo_manager() else self.close_button).focus_set()
        else:
            self.root.focus_set()  # On no button.

    # What the app says ------------------------------------------------------

    def _start(self):
        self._request("new", lambda _: self.refresh())

    def _start_again(self):
        self._show({"phase": "starting"})
        self._start()

    def refresh(self):
        self._request("state", self._show)

    def _show(self, view):
        if view is None:
            return
        before, self.view = self.view, view
        phase = view["phase"]
        left = view.get("left")
        self._until = None if left is None else time.monotonic() + left
        if phase in ("starting", "waiting"):
            page = self.scan_page
            self._show_code(view.get("rows"))
            self.scan_title.configure(text=t("link_cancelled" if view.get("cancelled") else "link_title"))
            if view.get("home"):
                self.home_label.pack(fill="x", pady=(self.theme.px(16), 0), before=self.time_label)
            else:
                self.home_label.pack_forget()
            self._show_time()
        elif phase == "claimed":
            page = self.ask_page
            self.number_label.configure(text=view["number"])
            self._show_phone()
        else:
            page = self.end_page
            self._show_end()
        if not page.winfo_manager():
            for other in self.pages:
                other.pack_forget()
            page.pack(fill="both", expand=True)
        if (phase, view.get("reason")) != (before["phase"], before.get("reason")):
            self.focus_main()
            if phase == "claimed":
                self._come_up()

    def _come_up(self):
        """Show the question, but leave the keyboard with the program that has it."""
        self.root.deiconify()
        self.root.attributes("-topmost", True)
        self.root.lift()
        self._after(300, lambda: self.root.attributes("-topmost", False))

    def _show_code(self, rows):
        if rows == self._rows:
            return
        self._rows = rows
        if rows is None:
            self._code = None
            self.code_label.configure(image="")
            return
        picture = draw_code(rows, self.theme.px(CODE_WIDTH))
        self._code = self.theme.photo(picture)
        self.code_label.configure(image=self._code)
        self.code_place.configure(width=picture.width, height=picture.height)

    def _show_time(self):
        if self.view["phase"] == "starting":
            text = t("link_starting")
        elif self.view["phase"] == "waiting":
            left = math.ceil(max(0, (self._until or 0) - time.monotonic()))
            text = t("link_time_left", time=f"{left // 60}:{left % 60:02}") if left else t("link_renewing")
        else:
            return
        if text != self.time_label.cget("text"):
            self.time_label.configure(text=text)

    def _tick(self):
        self._show_time()
        self._after(TICK_MS, self._tick)

    def _phone(self, width, font):
        """The phone's own name for itself, as much of it as fits."""
        return fit_lines(self.view.get("name") or t("link_unnamed"), width, font.measure, 1)

    def _show_phone(self):
        width = self.phone_label.winfo_width()
        if self.view["phase"] == "claimed" and width > 1:
            kind = KIND_NAMES.get(self.view.get("kind"), "")
            room = width - self.theme.body.measure(f" ({kind})")
            self.phone_label.configure(
                text=self._phone(room, self.theme.body) + (f" ({kind})" if kind else ""))

    def _show_end(self):
        phase, again = self.view["phase"], None
        if phase == "failed":
            reason = self.view["reason"]
            again = CAN_START_AGAIN.get(reason)
            if reason == "sign_in":
                title, text = t("files_sign_in_title"), t("files_sign_in_text", menu=t("tray_sign_in_again"))
            else:
                title, text = t(f"link_end_title.{reason}"), t(f"link_end_text.{reason}")
        else:
            title = t(f"link_{phase}_title")
            text = t(f"link_{phase}_text", name=self._phone(self.theme.px(COLUMN_WIDTH), self.theme.body))
        self.end_title.configure(text=title)
        self.end_text.configure(text=text)
        if again:
            self.again_button.configure(text=t(again))
            self.again_button.pack(side="left", padx=(self.theme.px(8), 0))
        else:
            self.again_button.pack_forget()
        # Closing now would take back what was just agreed to.
        if phase == "approved":
            self.close_button.pack_forget()
        else:
            self.close_button.pack(side="left", before=self.again_button if again else None)

    def _approve(self):
        def answered(let_in):
            if not let_in:
                self.refresh()  # Too late, and the app says why.

        self._request("approve", answered, number=self.view["number"])


def run(connection, options):
    child_window.run(LinkWindow, connection, options)
