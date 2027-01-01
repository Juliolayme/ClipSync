"""A column of widgets that is longer than its window."""
import tkinter as tk
from tkinter import ttk


class Scroller(ttk.Frame):
    """A column that scrolls when it does not fit."""

    def __init__(self, parent, theme, margin=(20, 16)):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, background=theme.surface, highlightthickness=0, borderwidth=0, takefocus=False)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview, takefocus=False)
        self.canvas.configure(yscrollcommand=self._show_position)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = ttk.Frame(self.canvas, padding=tuple(map(theme.px, margin)))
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
