"""A long list of items with their actions, for the history and the snippets."""
import io
import tkinter as tk
from tkinter import ttk

from PIL import Image

from history.present import fit_lines

THUMBNAIL = (72, 48)


class ItemList(tk.Canvas):
    """Rows drawn on a canvas. Only the visible ones exist, so length does not matter."""

    def __init__(self, parent, theme, describe, on_action, load_thumbnail):
        """describe(item) says how a row reads: {"title": one bold line or "", "text", "details", "actions"},
        the actions as (name, label, color) from the right. on_action(name, item) is also called for "copy",
        a click on the row, and for "more", which gets the place on the screen too."""
        super().__init__(parent, background=theme.surface, highlightthickness=0, borderwidth=0, takefocus=False)
        self.theme = theme
        self.describe, self.on_action = describe, on_action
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
        for button in (2, 3) if self.tk.call("tk", "windowingsystem") == "aqua" else (3,):
            self.bind(f"<ButtonRelease-{button}>", self._on_right_click)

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

    def select(self, item_id):
        """Choose this item, if it is there, and bring it into view."""
        for index, item in enumerate(self.items):
            if item["id"] == item_id:
                self.move_selection(index - self.selected)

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
                self._act(name, item, left, bottom)
                return
        self.redraw()
        self.on_action("copy", item)

    def _on_right_click(self, event):
        row = self._row_at(event.y)
        if row is not None:
            self.selected = row
            self.redraw()
            self._act("more", self.items[row], event.x, event.y)

    def _act(self, name, item, x, y):
        if name == "more":
            self.on_action(name, item, (self.winfo_rootx() + round(x), self.winfo_rooty() + round(y)))
        else:
            self.on_action(name, item)

    def place_of_selected(self):
        """Where on the screen a menu for the selected row belongs when no pointer is used."""
        top = self.selected * self.row_height - self.offset
        return self.winfo_rootx() + self.pad * 3, self.winfo_rooty() + top + self.row_height // 2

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
        words = self.describe(item)
        active = row in (self.selected, self.hovered)
        if active:
            self.create_rectangle(0, top, width, top + self.row_height, fill=theme.hover, width=0)
        if row == self.selected:
            self.create_rectangle(0, top, px(3), top + self.row_height, fill=theme.accent, width=0)
        self.create_line(
            self.pad, top + self.row_height - 1, width - self.pad, top + self.row_height - 1, fill=theme.border)

        left = self.pad
        if item.get("kind") == "image":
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
            for name, label, color in words["actions"]:
                action_width = theme.small.measure(label)
                self._text(details_right, details_top, label, theme.small, color, action_width, anchor="ne")
                margin = px(6)
                self._actions.append((
                    row, name, details_right - action_width - margin, details_right + margin,
                    details_top - margin, details_top + self.small_line + margin))
                details_right -= action_width + gap
        title_width, details_width = right - left, details_right - left
        lines = 2
        if words["title"]:
            lines = 1
            self._text(left, text_top, self._fit(item["id"], "title", words["title"], title_width, theme.bold, 1),
                       theme.bold, theme.text, title_width)
            text_top += self.line
        self._text(
            left, text_top, self._fit(item["id"], "text", words["text"], title_width, theme.body, lines),
            theme.body, theme.text, title_width)
        self._text(
            left, details_top,
            self._fit(item["id"], "details", words["details"], details_width, theme.small, 1),
            theme.small, theme.muted, details_width)

    def _draw_message(self, width, height):
        theme, px = self.theme, self.theme.px
        title, text = self.message
        allotted = min(px(320), width - 2 * self.pad)
        middle = height * 2 // 5
        self._text(width // 2, middle, title, theme.bold, theme.text, allotted, anchor="s", width=allotted)
        self._text(width // 2, middle + px(8), text, theme.body, theme.muted, allotted,
                   anchor="n", width=allotted, justify="center")
