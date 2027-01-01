"""Parts of the history window: the filter above the list, the line to undo a deletion, and what may be sensitive."""
import tkinter as tk
from tkinter import ttk

from gui.theme import Tooltip
from history.present import item_details, item_title
from i18n import t

FILTERS = {
    "all": lambda item: True,
    "text": lambda item: item["kind"] == "text" and not item["link"],
    "link": lambda item: item["link"],
    "image": lambda item: item["kind"] == "image",
    "pinned": lambda item: item["pinned"],
}
DOTS = "••••••••"
_SHOWN_CHARS = 300


class HistoryParts:
    """Used by the history window only; works with its theme, list and pipe."""

    filter = "all"
    _found = ()  # All that the search found, before the filter.
    _undo_timer = None
    _selects = None  # The item that the next list begins with.

    # The filter ------------------------------------------------------------------

    def _build_filter(self, header):
        theme, px = self.theme, self.theme.px
        self.filter_row = ttk.Frame(header)
        self.filter_buttons = {}
        for name in FILTERS:
            # Room for the bold letters of the chosen one, so that nothing moves.
            label = t(f"filter.{name}")
            place = ttk.Frame(self.filter_row, width=theme.small_bold.measure(label) + 2 * px(9),
                              height=theme.small.metrics("linespace") + 2 * px(5))
            place.pack_propagate(False)
            place.pack(side="left", padx=(0, px(4)))
            button = self.filter_buttons[name] = ttk.Button(
                place, text=label, style="Filter.TButton", takefocus=False,
                command=lambda chosen=name: self._set_filter(chosen))
            button.pack(fill="both", expand=True)
            for key, step in (("<Left>", -1), ("<Right>", 1)):
                button.bind(key, lambda event, by=step: self._on_key(lambda: self._step_filter(by, focus=True)))
        Tooltip(theme, self.filter_buttons.values(), t("filter_keys"))
        self.filter_buttons[self.filter].state(["selected"])
        # Below the words that say why the list is empty.
        self.filter_off_button = ttk.Button(self.list, text=t("filter_off"), command=lambda: self._set_filter("all"))
        self.list.bind("<Configure>", lambda event: self._after(1, self._move_below_message), add="+")

    def _move_below_message(self):
        """The words have moved with the size of the window."""
        for widget in (self.filter_off_button, self.state_buttons):
            if widget.winfo_manager():
                self._place_below_message(widget)

    def _set_filter(self, name):
        if name == self.filter:
            return
        had_focus = self.root.focus_get() in (*self.filter_buttons.values(), self.filter_off_button)
        self.filter_buttons[self.filter].state(["!selected"])
        self.filter_buttons[name].state(["selected"])
        self.filter = name
        self._show_found(from_start=True)
        if self._status_timer is None:
            self._show_status()
        if had_focus:
            self.search_entry.focus_set() if name == "all" else self.filter_buttons[name].focus_set()

    def _step_filter(self, step, focus=False):
        if self.tab == "history":
            names = list(FILTERS)
            self._set_filter(names[(names.index(self.filter) + step) % len(names)])
            if focus:
                self.filter_buttons[self.filter].focus_set()

    def _show_found(self, from_start=False):
        """The rows of the last answer that the filter lets through."""
        items = [item for item in self._found if FILTERS[self.filter](item)]
        message, filtered = self._message, self.filter != "all" and not items and (self._found or self._shown_query)
        if filtered:
            text = t("filter_none_text", filter=t(f"filter.{self.filter}"))
            # Without the filter there would be nothing either.
            message = t("history_no_match_title" if self._shown_query else "filter_none_title"), text if self._found else f"{text} {t('history_no_match_text')}"
        self._total = len(items)
        if not self._shown_query:
            there = {item["id"] for item in self._found}
            self._revealed = {item_id: text for item_id, text in self._revealed.items() if item_id in there}
        self.list.show(items, message, from_start=from_start)
        if self._selects is not None:
            self.list.select(self._selects)
            self._selects = None
        self._place_below_message(self.filter_off_button, filtered)

    def _place_below_message(self, widget, wanted=True):
        if not wanted:
            if widget.winfo_manager():
                widget.place_forget()
            return
        self.list.update_idletasks()
        bottom = max((self.list.bbox(shown[-1])[3] for shown in self.list.shown), default=0)
        widget.place(relx=0.5, y=bottom + self.theme.px(16), anchor="n")

    # Undo ------------------------------------------------------------------------

    def _build_undo(self):
        theme, px = self.theme, self.theme.px
        self.undo_bar = tk.Frame(self.root, background=theme.inset)
        tk.Frame(self.undo_bar, height=1, background=theme.border).pack(side="top", fill="x")
        tk.Label(self.undo_bar, text=t("deleted"), background=theme.inset, foreground=theme.text, font=theme.small,
                 borderwidth=0).pack(side="left", padx=(px(12), px(4)), pady=px(8))
        self.undo_button = ttk.Button(
            self.undo_bar, text=t("undo"), style="FieldLink.TButton", takefocus=False, command=self._undo)
        self.undo_button.pack(side="left", pady=px(4))
        Tooltip(theme, [self.undo_button], "Ctrl+Z")

    def _show_deleted(self, deleted):
        """`deleted` is {id, left} of what can still be brought back, or None."""
        if self._undo_timer is not None:
            self._cancel(self._undo_timer)
            self._undo_timer = None
        if deleted and self.tab == "history":
            self._undo_timer = self._after(max(1, round(deleted["left"] * 1000)), lambda: self._show_deleted(None))
            if not self.undo_bar.winfo_manager():
                self.undo_bar.pack(side="bottom", fill="x", before=self._body)
        elif self.undo_bar.winfo_manager():
            if self.root.focus_get() is self.undo_button:
                self.search_entry.focus_set()
            self.undo_bar.pack_forget()

    def _undo(self):
        if not self.undo_bar.winfo_manager():
            return

        def undone(item_id):
            if item_id is None:
                self._flash(t("undo_late"), self.theme.warn)
            else:
                self._selects = item_id
            self.refresh()

        self._request("undo", undone)

    # What may be sensitive ------------------------------------------------------------

    def _words_of(self, item):
        """How a row of the history reads. What may be sensitive only shows itself once it is asked to."""
        kind = item.get("secret")
        if not kind:
            return {"title": "", "text": item_title(item), "details": item_details(item)}
        if item["id"] not in self._revealed:
            return {"title": item_title(item), "text": DOTS, "details": item_details(item)}
        return {"title": "", "text": self._revealed[item["id"]], "details": f"{item_title(item)} · {item_details(item)}"}

    def _reveal(self, item):
        """Until this window closes."""
        def shown(text):
            if text is None:
                self._flash(t("history_copy_failed"), self.theme.danger)
            else:
                self._revealed[item["id"]] = " ".join(text[:_SHOWN_CHARS * 4].split())[:_SHOWN_CHARS]
                self.list.redraw()

        self._request("text", shown, id=item["id"])

    def _hide_again(self, item):
        self._revealed.pop(item["id"], None)
        self.list.redraw()

    def _not_sensitive(self, item):
        def done(saved):
            if saved:
                self._flash(t("item_is_ordinary"), self.theme.ok)

        self._revealed.pop(item["id"], None)
        self._request("not_sensitive", done, id=item["id"])
