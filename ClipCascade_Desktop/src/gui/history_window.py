"""The clipboard history window. Runs in its own process; see history/panel.py."""
import io
import sys
import tkinter as tk
from tkinter import ttk

from PIL import Image

import i18n
from gui.theme import Theme, enable_dpi_awareness
from history.present import fit_lines, item_details, item_title
from i18n import t, tn

WIDTH, HEIGHT = 480, 600
MIN_WIDTH, MIN_HEIGHT = 400, 360
THUMBNAIL = (72, 48)
SEARCH_DELAY_MS = 120
CLOSE_DELAY_MS = 550  # Long enough to read "Copied".


class ItemList(tk.Canvas):
    """Rows drawn on a canvas. Only the visible ones exist, so length does not matter."""

    def __init__(self, parent, theme, on_copy, on_pin, on_delete, load_thumbnail):
        super().__init__(parent, background=theme.surface, highlightthickness=0, borderwidth=0, takefocus=False)
        self.theme = theme
        self.on_copy, self.on_pin, self.on_delete = on_copy, on_pin, on_delete
        self.load_thumbnail = load_thumbnail
        self.items = []
        self.selected = 0
        self.hovered = None
        self.offset = 0
        self.message = None  # (title, text) shown instead of rows.
        self.shown = []  # What is on screen: (text, left, top, allotted width, canvas item).
        self._actions = []  # Clickable words: (row, name, left, right, top, bottom).
        self._fitted = {}
        self._photos = {}
        self._pointer = None

        px = theme.px
        self.pad = px(12)
        self.line = theme.body.metrics("linespace")
        self.small_line = theme.small.metrics("linespace")
        self.row_height = 2 * self.line + self.small_line + 2 * px(10) + px(4)
        self.scrollbar = ttk.Scrollbar(parent, orient="vertical", command=self._on_scrollbar)

        self.bind("<Configure>", self._on_resize)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_click)

    # Contents ---------------------------------------------------------------

    def show(self, items, message=None, from_start=False):
        """Replace the rows. `from_start` is for the answer to another search."""
        if from_start:
            self.selected = self.offset = 0
        selected_id = self.selected_item["id"] if self.selected_item and not from_start else None
        self.items, self.message = items, message
        ids = {item["id"] for item in items}
        self._fitted = {key: value for key, value in self._fitted.items() if key[0] in ids}
        self._photos = {key: value for key, value in self._photos.items() if key in ids}
        # Follow the selected item when it moved; otherwise stay at the same row.
        self.selected = next(
            (index for index, item in enumerate(items) if item["id"] == selected_id),
            min(self.selected, max(0, len(items) - 1)))
        self._scroll_to(self.offset)

    @property
    def selected_item(self):
        return self.items[self.selected] if self.selected < len(self.items) else None

    def set_thumbnail(self, item_id, data):
        try:
            picture = Image.open(io.BytesIO(data))
            picture.thumbnail([self.theme.px(side) for side in THUMBNAIL])
            self._photos[item_id] = self.theme.photo(picture)
        except (OSError, tk.TclError):
            return
        self.redraw()

    # Scrolling and selection ------------------------------------------------

    def _scroll_to(self, offset):
        limit = max(0, len(self.items) * self.row_height - self.winfo_height())
        self.offset = max(0, min(limit, round(offset)))
        self.redraw()

    def scroll_rows(self, rows):
        self._scroll_to(self.offset + rows * self.row_height)

    def _on_scrollbar(self, action, value, unit=None):
        if action == "moveto":
            self._scroll_to(float(value) * len(self.items) * self.row_height)
        else:
            page = self.winfo_height() // self.row_height if unit == "pages" else 1
            self.scroll_rows(int(value) * page)

    def move_selection(self, step):
        if not self.items:
            return
        self.selected = max(0, min(len(self.items) - 1, self.selected + step))
        top = self.selected * self.row_height
        self._scroll_to(min(max(self.offset, top + self.row_height - self.winfo_height()), top))

    @property
    def page_rows(self):
        return max(1, self.winfo_height() // self.row_height - 1)

    # Pointer ----------------------------------------------------------------

    def _row_at(self, y):
        row = int((y + self.offset) // self.row_height)
        return row if 0 <= row < len(self.items) else None

    def _on_motion(self, event):
        self._pointer = event.y
        row = self._row_at(event.y)
        self.configure(cursor="" if row is None else "hand2")
        if row != self.hovered:
            self.redraw()

    def _on_leave(self, _event):
        self._pointer = None
        self.redraw()

    def _on_click(self, event):
        row = self._row_at(event.y)
        if row is None or not 0 <= event.x < self.winfo_width():
            return
        self.selected = row
        item = self.items[row]
        for action_row, name, left, right, top, bottom in self._actions:
            if action_row == row and left <= event.x <= right and top <= event.y <= bottom:
                (self.on_pin if name == "pin" else self.on_delete)(item)
                return
        self.redraw()
        self.on_copy(item)

    def _on_resize(self, _event):
        self._fitted.clear()
        self._scroll_to(self.offset)

    # Drawing ----------------------------------------------------------------

    def redraw(self):
        self.delete("all")
        self.shown, self._actions = [], []
        width, height = self.winfo_width(), self.winfo_height()
        total = len(self.items) * self.row_height
        if total > height:
            self.scrollbar.set(self.offset / total, (self.offset + height) / total)
            self.scrollbar.place(relx=1, rely=0, relheight=1, anchor="ne")
        else:
            self.scrollbar.place_forget()
        if not self.items:
            self.hovered = None
            if self.message:
                self._draw_message(width, height)
            return
        self.hovered = None if self._pointer is None else self._row_at(self._pointer)
        right = width - self.pad - (self.scrollbar.winfo_reqwidth() if total > height else 0)
        first = self.offset // self.row_height
        last = min(len(self.items), (self.offset + height) // self.row_height + 1)
        for row in range(first, last):
            self._draw_row(row, row * self.row_height - self.offset, width, right)

    def _text(self, x, y, text, font, color, allotted, anchor="nw", **options):
        item = self.create_text(x, y, text=text, font=font, fill=color, anchor=anchor, **options)
        self.shown.append((text, x, y, allotted, item))
        return item

    def _fit(self, item_id, name, text, width, font, lines):
        key = (item_id, name, text, width)
        if key not in self._fitted:
            self._fitted[key] = fit_lines(text, width, font.measure, lines)
        return self._fitted[key]

    def _draw_row(self, row, top, width, right):
        theme, px, item = self.theme, self.theme.px, self.items[row]
        active = row in (self.selected, self.hovered)
        if active:
            self.create_rectangle(0, top, width, top + self.row_height, fill=theme.hover, width=0)
        if row == self.selected:
            self.create_rectangle(0, top, px(3), top + self.row_height, fill=theme.accent, width=0)
        self.create_line(
            self.pad, top + self.row_height - 1, width - self.pad, top + self.row_height - 1, fill=theme.border)

        left = self.pad
        if item["kind"] == "image":
            box_width, box_height = (px(side) for side in THUMBNAIL)
            middle = top + self.row_height // 2
            photo = self._photos.get(item["id"])
            if photo is not None:
                self.create_image(left + box_width // 2, middle, image=photo)
            else:
                self.create_rectangle(
                    left, middle - box_height // 2, left + box_width, middle + box_height // 2,
                    fill=theme.inset, outline=theme.border)
                if item["has_thumbnail"]:
                    self.load_thumbnail(item["id"])
            left += box_width + self.pad

        text_top = top + px(10)
        details_top = text_top + 2 * self.line + px(4)
        details_right = right
        if active:
            gap = px(16)
            for name, label, color in (
                ("delete", t("history_delete"), theme.danger),
                ("pin", t("history_unpin" if item["pinned"] else "history_pin"), theme.link),
            ):
                action_width = theme.small.measure(label)
                self._text(details_right, details_top, label, theme.small, color, action_width, anchor="ne")
                margin = px(6)
                self._actions.append((
                    row, name, details_right - action_width - margin, details_right + margin,
                    details_top - margin, details_top + self.small_line + margin))
                details_right -= action_width + gap
        title_width, details_width = right - left, details_right - left
        self._text(
            left, text_top, self._fit(item["id"], "title", item_title(item), title_width, theme.body, 2),
            theme.body, theme.text, title_width)
        self._text(
            left, details_top,
            self._fit(item["id"], "details", item_details(item), details_width, theme.small, 1),
            theme.small, theme.muted, details_width)

    def _draw_message(self, width, height):
        theme, px = self.theme, self.theme.px
        title, text = self.message
        allotted = min(px(320), width - 2 * self.pad)
        middle = height * 2 // 5
        self._text(width // 2, middle, title, theme.bold, theme.text, allotted, anchor="s", width=allotted)
        self._text(width // 2, middle + px(8), text, theme.body, theme.muted, allotted,
                   anchor="n", width=allotted, justify="center")


class HistoryWindow:
    def __init__(self, connection, root=None):
        self.connection = connection
        self.root = root or tk.Tk()
        self.root.withdraw()
        self.theme = theme = Theme.current(self.root)
        self._sequence = 0
        self._callbacks = {}
        self._latest_list = None
        self._shown_query = ""
        self._waiting = []  # Keys pressed before the list for the typed search has arrived.
        self._loading = set()
        self._timers = set()
        self._search_timer = self._status_timer = None
        self._closing = False
        self._total = None
        self._can_clear = False
        self.enabled = self.persistent = True
        self.prompt = None

        self.root.title(t("history_title"))
        theme.apply(self.root)
        self._build()
        self._bind_keys()
        self.refresh()
        self._place()
        self._poll()
        self._tick()

    def _after(self, delay, action):
        def run():
            self._timers.discard(timer)
            action()

        timer = self.root.after(delay, run)
        self._timers.add(timer)
        return timer

    def _cancel(self, timer):
        self._timers.discard(timer)
        self.root.after_cancel(timer)

    # Layout -----------------------------------------------------------------

    def _build(self):
        theme, px = self.theme, self.theme.px
        header = ttk.Frame(self.root, padding=(px(12), px(12), px(12), px(10)))
        header.pack(side="top", fill="x")
        self.enabled_var = tk.BooleanVar(master=self.root, value=True)
        self.enabled_box = ttk.Checkbutton(
            header, text=t("history_keep"), variable=self.enabled_var, command=self._toggle_enabled, takefocus=False)
        self.enabled_box.pack(side="right", padx=(px(12), 0))
        self.search_var = tk.StringVar(master=self.root)
        self.search_entry = ttk.Entry(header, textvariable=self.search_var, font=theme.body, width=10)
        self.search_entry.pack(side="left", fill="x", expand=True)
        self.search_label = tk.Label(
            self.search_entry, text=t("history_search"), font=theme.body, background=theme.inset,
            foreground=theme.muted, cursor="xterm", padx=0, pady=0, borderwidth=0)
        self.search_label.bind("<Button-1>", lambda event: self.search_entry.focus_set())
        self.search_var.trace_add("write", self._on_search)

        footer = ttk.Frame(self.root, padding=(px(12), px(8), px(6), px(8)))
        footer.pack(side="bottom", fill="x")
        self.clear_button = ttk.Button(
            footer, text=t("history_clear_all"), style="DangerLink.TButton", command=self._ask_clear, takefocus=False)
        self.clear_button.pack(side="right", padx=(px(12), 0))
        self.status_label = ttk.Label(footer, style="Muted.TLabel", justify="left")
        self.status_label.pack(side="left", fill="x", expand=True)
        self.status_label.bind("<Configure>", lambda event: self.status_label.configure(wraplength=event.width))
        for side in ("top", "bottom"):
            tk.Frame(self.root, height=1, background=theme.border).pack(side=side, fill="x")

        body = ttk.Frame(self.root)
        body.pack(fill="both", expand=True)
        self.list = ItemList(body, theme, self._copy, self._pin, self._delete, self._load_thumbnail)
        self.list.pack(fill="both", expand=True)
        self._show_search_label()

    def _place(self):
        px, root = self.theme.px, self.root
        width = min(px(WIDTH), root.winfo_screenwidth())
        height = min(px(HEIGHT), root.winfo_screenheight() - px(80))
        x, y = (root.winfo_screenwidth() - width) // 2, (root.winfo_screenheight() - height) // 3
        root.minsize(px(MIN_WIDTH), px(MIN_HEIGHT))
        root.geometry(f"{width}x{height}+{x}+{y}")
        self.focus()

    def focus(self):
        """Come to the front with the cursor in the search box."""
        root = self.root
        if sys.platform == "darwin":
            try:
                from AppKit import NSApplication
                NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            except ImportError:
                pass
        root.deiconify()
        root.attributes("-topmost", True)
        root.lift()
        root.focus_force()
        self.search_entry.focus_set()
        self.search_entry.selection_range(0, "end")
        self._after(300, lambda: root.attributes("-topmost", False))

    def _bind_keys(self):
        root = self.root
        root.protocol("WM_DELETE_WINDOW", self.close)
        command = "Command" if sys.platform == "darwin" else "Control"
        for sequence, action in {
            "<Escape>": self._on_escape,
            "<Return>": self._on_return,
            "<KP_Enter>": self._on_return,
            "<Up>": lambda: self._on_current_list(lambda: self.list.move_selection(-1)),
            "<Down>": lambda: self._on_current_list(lambda: self.list.move_selection(1)),
            "<Prior>": lambda: self._on_current_list(lambda: self.list.move_selection(-self.list.page_rows)),
            "<Next>": lambda: self._on_current_list(lambda: self.list.move_selection(self.list.page_rows)),
            f"<{command}-f>": self._focus_search,
            f"<{command}-F>": self._focus_search,
        }.items():
            root.bind(sequence, lambda event, run=action: self._on_key(run))
        # The Delete key still edits the search text while the cursor is inside it.
        self.search_entry.bind("<Delete>", self._on_delete_key)
        if sys.platform.startswith("linux"):
            root.bind("<Button-4>", lambda event: self.list.scroll_rows(-1))
            root.bind("<Button-5>", lambda event: self.list.scroll_rows(1))
        else:
            step = 1 if sys.platform == "darwin" else 120
            root.bind("<MouseWheel>", lambda event: self.list.scroll_rows(-event.delta / step))

    def _on_key(self, run):
        run()
        return "break"

    def _on_escape(self):
        if self.prompt is not None:
            self._close_prompt()
        else:
            self.close()

    def _on_return(self):
        focused = self.root.focus_get()
        if self.prompt is not None:
            if isinstance(focused, ttk.Button):
                focused.invoke()
        else:
            self._on_current_list(lambda: self._with_selected(self._copy))

    def _on_delete_key(self, _event):
        entry = self.search_entry
        if entry.selection_present() or entry.index("insert") < entry.index("end"):
            return None
        if self.prompt is None:
            self._on_current_list(lambda: self._with_selected(self._delete))
        return "break"

    def _with_selected(self, action):
        if self.list.selected_item and self.prompt is None:
            action(self.list.selected_item)

    def _on_current_list(self, action):
        """Act on the list for what is typed now, not on the one still shown from before."""
        if self._search_timer is not None:
            self._cancel(self._search_timer)
            self._search()
        if self._latest_list in self._callbacks:
            self._waiting.append(action)
        else:
            action()

    def _focus_search(self):
        self.search_entry.focus_set()
        self.search_entry.selection_range(0, "end")

    # Talking to the app -----------------------------------------------------

    def _request(self, operation, callback=None, **values):
        self._sequence += 1
        if callback:
            self._callbacks[self._sequence] = callback
        try:
            self.connection.send({"op": operation, "seq": self._sequence, **values})
        except (OSError, ValueError):
            self.close()
        return self._sequence

    def _poll(self):
        try:
            while not self._closing and self.connection.poll():
                self._on_message(self.connection.recv())
        except (EOFError, OSError):  # The app has quit.
            self.close()
        if not self._closing:
            self._after(15, self._poll)

    def _on_message(self, message):
        event = message.get("event")
        if event == "changed":
            self.refresh()
        elif event == "focus":
            self.focus()
        elif event == "close":
            self.close()
        else:
            callback = self._callbacks.pop(message.get("reply"), None)
            if callback:
                callback(message["value"])

    def refresh(self):
        query = self.search_var.get()
        sequence = self._latest_list = self._request(
            "list", lambda value: self._show_list(sequence, query, value), query=query)

    def _show_list(self, sequence, query, value):
        if sequence != self._latest_list:
            return  # A newer search is on its way.
        waiting, self._waiting = self._waiting, []
        if value is None:
            return
        self.enabled, self.persistent = value["enabled"], value["persistent"]
        self.enabled_var.set(self.enabled)
        items = value["items"]
        if query.strip():
            message = (t("history_no_match_title"), t("history_no_match_text"))
        elif not self.enabled:
            message = (t("history_off_title"), t("history_off_text"))
        else:
            message = (t("history_empty_title"), t("history_empty_text"))
        self._total = len(items)
        # Saved items that cannot be shown now, for example while the password store is locked.
        self._can_clear = bool(items or query.strip() or value.get("saved"))
        self.clear_button.state(["!disabled" if self._can_clear else "disabled"])
        self.list.show(items, message, from_start=query != self._shown_query)
        self._shown_query = query
        if self._status_timer is None:
            self._show_status()
        for action in waiting:
            action()

    def _load_thumbnail(self, item_id):
        if item_id in self._loading:
            return
        self._loading.add(item_id)

        def loaded(data):
            self._loading.discard(item_id)
            if data:
                self.list.set_thumbnail(item_id, data)

        self._request("thumbnail", loaded, id=item_id)

    def _tick(self):
        """Keep "2 minutes ago" true while the window stays open."""
        self._after(30_000, self._tick)
        self.list.redraw()

    # Status line ------------------------------------------------------------

    def _show_status(self):
        self._status_timer = None
        if not self.persistent:
            text = t("history_memory_only")
        elif self._total:
            text = tn("history_count", self._total) + " · " + t("history_hint")
        else:
            text = ""
        self.status_label.configure(text=text, foreground=self.theme.muted)

    def _flash(self, text, color):
        if self._status_timer is not None:
            self._cancel(self._status_timer)
        self.status_label.configure(text=text, foreground=color)
        self._status_timer = self._after(4000, self._show_status)

    # Actions ----------------------------------------------------------------

    def _on_search(self, *_):
        self._show_search_label()
        self._waiting.clear()  # Those keys were meant for the previous search.
        if self._search_timer is not None:
            self._cancel(self._search_timer)
        self._search_timer = self._after(SEARCH_DELAY_MS, self._search)

    def _show_search_label(self):
        if self.search_var.get():
            self.search_label.place_forget()
        else:
            self.search_label.place(x=self.theme.px(13), rely=0.5, anchor="w")

    def _search(self):
        self._search_timer = None
        self.refresh()

    def _copy(self, item):
        def copied(done):
            if done:
                self._flash(t("history_copied"), self.theme.ok)
                self._after(CLOSE_DELAY_MS, self.close)
            else:
                self._flash(t("history_copy_failed"), self.theme.danger)

        self._request("copy", copied, id=item["id"])

    def _pin(self, item):
        self._request("pin", id=item["id"], pinned=not item["pinned"])

    def _delete(self, item):
        self._request("delete", id=item["id"])

    def _toggle_enabled(self):
        enabled = self.enabled_var.get()

        def saved(done):
            if not done:
                self._flash(t("preferences_not_saved"), self.theme.danger)
                self.refresh()
            elif not enabled and self._can_clear:
                self._ask(
                    t("history_off_confirm_title"), t("history_off_confirm_text"),
                    keep=t("history_off_keep"), confirm=t("history_off_delete"),
                    action=self._clear)

        self._request("enable", saved, enabled=enabled)

    def _ask_clear(self):
        self._ask(
            t("history_clear_title"), t("history_clear_text"),
            keep=t("cancel"), confirm=t("history_clear_all"), action=self._clear)

    def _clear(self):
        def cleared(done):
            if not done:
                self._flash(t("history_clear_failed"), self.theme.danger)

        self._request("clear", cleared)

    def _ask(self, title, text, keep, confirm, action):
        """Ask inside the window; the safe answer has the focus."""
        self._close_prompt()
        theme, px = self.theme, self.theme.px
        self.prompt = tk.Frame(self.root, background=theme.border)
        card = ttk.Frame(self.prompt, padding=px(20))
        card.pack(padx=1, pady=1)
        ttk.Label(card, text=title, style="Heading.TLabel", wraplength=px(320)).pack(anchor="w")
        ttk.Label(card, text=text, wraplength=px(320), justify="left").pack(anchor="w", pady=(px(8), px(16)))
        buttons = ttk.Frame(card)
        buttons.pack(anchor="e")
        keep_button = ttk.Button(buttons, text=keep, command=self._close_prompt)
        keep_button.pack(side="left", padx=(0, px(8)))

        def accept():
            self._close_prompt()
            action()

        ttk.Button(buttons, text=confirm, style="Danger.TButton", command=accept).pack(side="left")
        self.prompt.place(relx=0.5, rely=0.45, anchor="center")
        self.prompt.grab_set()  # Nothing behind the question reacts to clicks.
        keep_button.focus_set()

    def _close_prompt(self):
        if self.prompt is not None:
            prompt, self.prompt = self.prompt, None
            prompt.grab_release()
            prompt.destroy()
            self.search_entry.focus_set()

    def close(self):
        if self._closing:
            return
        self._closing = True
        try:
            self.connection.close()
        except OSError:
            pass
        for timer in tuple(self._timers):
            self._cancel(timer)
        self.root.destroy()


def run(connection, options):
    enable_dpi_awareness()
    i18n.set_language(options["language"])
    window = HistoryWindow(connection)
    window.root.mainloop()
