"""The programs whose copies stay on this computer. Runs in its own process; see utils/programs_panel.py."""
import tkinter as tk
from tkinter import ttk

from gui import child_window
from i18n import t
from utils.programs import MAX_RULES, same_program

WIDTH, HEIGHT = 480, 500
MIN_WIDTH, MIN_HEIGHT = 440, 400


class ProgramsWindow(child_window.ChildWindow):
    def __init__(self, connection, root=None):
        super().__init__(connection, t("programs_title"), root)
        self.rules = None
        self.rows = []  # (name, variable, checkbox, remove button) of what is shown.
        self._running = {}  # What the drop-down shows -> the program's name.
        self._build()
        for sequence, action in (("<Escape>", self.close), ("<Return>", self._on_return),
                                 ("<KP_Enter>", self._on_return)):
            self.root.bind(sequence, lambda event, run=action: run())
        self.refresh()
        self._ask_running()
        self._place(WIDTH, HEIGHT, MIN_WIDTH, MIN_HEIGHT)
        self._poll()

    def _build(self):
        theme, px = self.theme, self.theme.px
        page = ttk.Frame(self.root, padding=px(20))
        page.pack(fill="both", expand=True)

        def label(style, text, **options):
            widget = ttk.Label(page, style=style, text=text, justify="left")
            widget.pack(fill="x", **options)
            widget.bind("<Configure>", lambda event: widget.configure(wraplength=event.width))
            return widget

        label("Title.TLabel", t("programs_title"))
        label("Muted.TLabel", t("programs_text"), pady=(px(8), px(12)))

        adding = ttk.Frame(page)
        adding.pack(side="bottom", fill="x", pady=(px(4), 0))
        self.add_button = ttk.Button(adding, text=t("programs_add"), style="Accent.TButton", command=self._add)
        self.add_button.pack(side="right", padx=(px(8), 0))
        self.name_var = tk.StringVar(master=self.root)
        self.name_box = ttk.Combobox(
            adding, textvariable=self.name_var, font=theme.body, width=10, postcommand=self._ask_running)
        self.name_box.pack(side="left", fill="x", expand=True)
        label("Small.TLabel", t("programs_type"), side="bottom", pady=(px(12), px(0)))
        self.note = ttk.Label(page, style="Error.TLabel", justify="left")

        outside = tk.Frame(page, background=theme.border)
        outside.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(outside, background=theme.surface, highlightthickness=0, borderwidth=0, takefocus=False)
        self.bar = ttk.Scrollbar(outside, orient="vertical", command=self.canvas.yview, takefocus=False)
        self.canvas.pack(side="left", fill="both", expand=True, padx=1, pady=1)
        self.canvas.configure(yscrollcommand=self._scrolled)
        self.list = ttk.Frame(self.canvas)
        inside = self.canvas.create_window((0, 0), window=self.list, anchor="nw")
        self.canvas.bind("<Configure>", lambda event: self.canvas.itemconfigure(inside, width=event.width))
        self.list.bind("<Configure>", lambda event: self.canvas.configure(
            scrollregion=(0, 0, 0, max(self.list.winfo_reqheight(), 1))))
        for sequence, step in (("<Button-4>", -1), ("<Button-5>", 1)):
            self.root.bind(sequence, lambda event, units=step: self._scroll(units))
        self.root.bind("<MouseWheel>", lambda event: self._scroll(-1 if event.delta > 0 else 1))

    def _scrolled(self, first, last):
        self.bar.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            self.bar.pack_forget()
        elif not self.bar.winfo_manager():
            self.bar.pack(side="right", fill="y", before=self.canvas, pady=1)

    def _scroll(self, units):
        if self.bar.winfo_manager():
            self.canvas.yview_scroll(units, "units")

    # The list -----------------------------------------------------------------

    def refresh(self):
        self._request("rules", self._show)

    def _show(self, rules):
        if rules is None or rules == self.rules:
            return
        self.rules = rules
        theme, px = self.theme, self.theme.px
        focused = self.root.focus_get()
        focused = next(((name, index) for name, _, *widgets in self.rows
                        for index, widget in enumerate(widgets) if widget is focused), None)
        for child in self.list.winfo_children():
            child.destroy()
        self.rows = []
        if not rules:
            ttk.Label(self.list, text=t("programs_empty"), style="Muted.TLabel").pack(anchor="w", padx=px(12), pady=px(12))
        for rule in rules:
            row = ttk.Frame(self.list, padding=(px(12), px(8), px(6), px(8)))
            row.pack(fill="x")
            remove = ttk.Button(row, text=t("programs_remove"), style="DangerLink.TButton",
                                command=lambda name=rule["name"]: self._remove(name))
            remove.pack(side="right", anchor="n")
            name = rule["name"] if len(rule["name"]) <= 40 else rule["name"][:39] + "…"
            ttk.Label(row, text=name, style="Heading.TLabel").pack(anchor="w")
            keep = tk.BooleanVar(master=self.root, value=rule["keep"])
            box = ttk.Checkbutton(row, text=t("programs_keep"), variable=keep,
                                  command=lambda name=rule["name"], value=keep: self._set(name, value.get()))
            box.pack(anchor="w", pady=(px(2), 0))
            tk.Frame(self.list, height=1, background=theme.border).pack(fill="x", padx=px(12))
            for widget in (box, remove):
                widget.bind("<FocusIn>", lambda event, shown=row: self._into_view(shown), add="+")
            self.rows.append((rule["name"], keep, box, remove))
        if focused:  # The keyboard stays where it was, also when the row itself is a new one.
            name, index = focused
            again = next((row for row in self.rows if row[0] == name), None)
            (again[2 + index] if again else self.name_box).focus_set()

    def _into_view(self, row):
        self.list.update_idletasks()
        total, height = max(1, self.list.winfo_reqheight()), self.canvas.winfo_height()
        top, bottom = row.winfo_y(), row.winfo_y() + row.winfo_height()
        if top < self.canvas.canvasy(0):
            self.canvas.yview_moveto(top / total)
        elif bottom > self.canvas.canvasy(0) + height:
            self.canvas.yview_moveto((bottom - height) / total)

    def _say(self, text):
        self.note.configure(text=text, wraplength=self.root.winfo_width() - self.theme.px(40))
        if text:
            self.note.pack(side="bottom", fill="x", pady=(self.theme.px(8), 0), before=self.canvas.master)
        else:
            self.note.pack_forget()

    def _saved(self, done):
        self._say("" if done else t("programs_full" if len(self.rules or ()) >= MAX_RULES else "preferences_not_saved"))
        self.rules = None if not done else self.rules  # Shows again what is really saved.
        self.refresh()

    def _set(self, name, keep):
        self._request("set", self._saved, name=name, keep=keep)

    def _remove(self, name):
        self._request("remove", self._saved, name=name)

    # Adding --------------------------------------------------------------------

    def _ask_running(self):
        def show(programs):
            chosen = [rule["name"] for rule in self.rules or ()]
            self._running = {
                f"{program['title']} ({program['name']})" if program["title"] else program["name"]: program["name"]
                for program in programs or () if not any(same_program(program["name"], name) for name in chosen)}
            self.name_box.configure(values=list(self._running))

        self._request("running", show)

    def _add(self):
        text = self.name_var.get().strip()
        name = self._running.get(text, text)
        if not name:
            self.name_box.focus_set()
            return
        self.name_var.set("")
        self._set(name, True)
        self._ask_running()

    def _on_return(self):
        focused = self.root.focus_get()
        if isinstance(focused, ttk.Combobox):
            self._add()
        elif isinstance(focused, (ttk.Button, ttk.Checkbutton)):
            focused.invoke()

    def focus_main(self):
        self.name_box.focus_set()


def run(connection, options):
    child_window.run(ProgramsWindow, connection, options)
