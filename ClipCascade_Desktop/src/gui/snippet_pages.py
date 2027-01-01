"""The pages over the history window: write a snippet, fill one in, clean a link."""
import tkinter as tk
from tkinter import ttk

from i18n import t
from snippets import fill
from snippets.store import MAX_TEXT_CHARS

_FIELDS_SHOWN = 3  # More than these are reached by scrolling.


class SnippetPages:
    """Part of the history window; uses its theme, pipe and questions."""

    # Writing ------------------------------------------------------------------

    def _edit_snippet(self, snippet_id=None, title="", text=""):
        px = self.theme.px
        body, buttons = self._open_page(t("snippets_new" if snippet_id is None else "snippet_edit_title"))
        ttk.Label(body, text=t("snippet_title_label"), style="Small.TLabel").pack(anchor="w", pady=(0, px(4)))
        self.title_var = tk.StringVar(master=self.root, value=title)
        self.title_entry = ttk.Entry(body, textvariable=self.title_var, font=self.theme.body)
        self.title_entry.pack(fill="x", pady=(0, px(12)))
        ttk.Label(body, text=t("snippet_text_label"), style="Small.TLabel").pack(anchor="w", pady=(0, px(4)))
        help_label = self._wrapped(body, "Muted.TLabel", t(
            "snippet_text_help", example="{" + t("snippet_example") + "}"))
        help_label.pack(side="bottom", fill="x", pady=(px(8), 0))
        frame, self.text_field = self.theme.text_area(body, 6)
        frame.pack(fill="both", expand=True)
        self.text_field.insert("1.0", text)
        self.text_field.edit_reset()
        self._leave_with_tab(self.text_field)
        command = "Command" if self.root.tk.call("tk", "windowingsystem") == "aqua" else "Control"
        # Here and not only in the window: the field would add a line break first.
        self.text_field.bind(f"<{command}-Return>", lambda event: self._save_snippet() or "break")

        self.page_note = self._wrapped(buttons, "Error.TLabel", "")
        ttk.Button(buttons, text=t("snippet_save"), style="Accent.TButton", command=self._save_snippet).pack(
            side="right")
        ttk.Button(buttons, text=t("cancel"), command=self._close_prompt).pack(side="right", padx=(0, px(8)))
        self._edited = {"id": snippet_id, "title": title, "text": text, "warned": False}
        self._page_action = self._save_snippet
        self._show_page(self.title_entry if text and not title else self.text_field)

    def _written(self):
        # Tk adds a line break of its own at the end.
        return self.title_var.get(), self.text_field.get("1.0", "end-1c")

    def _save_snippet(self):
        title, text = self._written()
        snippet_id, prompt = self._edited["id"], self.prompt

        def saved(problem):
            if self.prompt is not prompt:
                return
            if problem == "":
                self._edited = None
                self._close_prompt()
                self._show_tab("snippets")
                self._flash(t("snippet_saved"), self.theme.ok)
            elif problem in ("empty", "long", "full", "gone"):
                self._note(t(f"snippet_error.{problem}"))
            else:  # The window says more about it once this page is closed; what was typed stays here.
                self._note(t(f"snippets_state_title.{problem or 'busy'}"))

        self._request("snippet_save", saved, id=snippet_id, title=title, text=text)

    def _note(self, text):
        self.page_note.configure(text=text)
        self.page_note.pack(side="bottom", fill="x", pady=(0, self.theme.px(10)))
        for button in self.page_note.master.winfo_children():  # Above the buttons, whichever came first.
            if button is not self.page_note:
                button.pack_configure(before=self.page_note)

    def _may_leave_page(self):
        """Once before something typed would be lost."""
        edited = self._edited
        if edited is None or self.prompt is None or edited["warned"] \
                or self._written() == (edited["title"], edited["text"]):
            return True
        edited["warned"] = True
        self._note(t("snippet_unsaved"))
        return False

    def _wrapped(self, parent, style, text):
        label = ttk.Label(parent, style=style, text=text, justify="left")
        label.bind("<Configure>", lambda event: label.configure(wraplength=event.width))
        return label

    def _leave_with_tab(self, field):
        """In a field of several lines, too, Tab goes on to the next one."""
        field.bind("<Tab>", lambda event: self._tab_in_prompt() or "break")
        field.bind(self._back_tab, lambda event: self._tab_in_prompt(backwards=True) or "break")

    # Filling in ----------------------------------------------------------------

    def _use_snippet(self, item, paste_it=False):
        def loaded(snippet):
            if snippet is None:
                self._flash(t("snippet_error.gone"), self.theme.danger)
                self.refresh()
            elif fill.has_placeholders(snippet["text"]):
                self._fill_in(snippet, paste_it and self.pastes)
            else:
                self._copy_text(fill.fill(snippet["text"]), paste_it=paste_it)

        self._request("snippet", loaded, id=item["id"])

    def _fill_in(self, snippet, paste_it=False):
        px = self.theme.px
        body, buttons = self._open_page(t("snippet_fill_title"))
        names = fill.questions(snippet["text"])
        self.fields = {}
        if names:
            self._field_rows(body, names)
        ttk.Label(body, text=t("snippet_preview"), style="Small.TLabel").pack(anchor="w", pady=(0, px(4)))
        frame, self.preview = self.theme.text_area(body, 4)
        frame.pack(fill="both", expand=True)
        self._leave_with_tab(self.preview)

        def finished():
            return fill.fill(snippet["text"], {name: value.get() for name, value in self.fields.items()})

        def show(*_):
            self._put_text(self.preview, finished())

        def copy(then_paste=False):
            shown = finished()
            self._close_prompt()
            self._copy_text(shown, paste_it=then_paste)

        for variable in self.fields.values():
            variable.trace_add("write", show)
        show()
        copy_button = main_button = ttk.Button(
            buttons, text=t("item_copy"), style="TButton" if paste_it else "Accent.TButton", command=copy)
        if paste_it:
            self._page_enter = lambda: copy(then_paste=True)
            main_button = ttk.Button(buttons, text=t("item_paste"), style="Accent.TButton", command=self._page_enter)
            main_button.pack(side="right", padx=(px(8), 0))
        copy_button.pack(side="right")
        ttk.Button(buttons, text=t("cancel"), command=self._close_prompt).pack(side="right", padx=(0, px(8)))
        self._page_action = copy
        self._show_page(self.field_entries[0] if names else main_button)

    def _field_rows(self, body, names):
        """One entry for each word, in a part that scrolls when there are many."""
        theme, px = self.theme, self.theme.px
        self.field_entries = []
        outside = ttk.Frame(body)
        outside.pack(fill="x", pady=(0, px(12)))
        canvas = tk.Canvas(outside, background=theme.surface, highlightthickness=0, borderwidth=0, takefocus=False)
        canvas.pack(side="left", fill="x", expand=True)
        rows = ttk.Frame(canvas)
        window = canvas.create_window((0, 0), window=rows, anchor="nw")
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window, width=event.width))
        for name in names:
            row = ttk.Frame(rows)
            row.pack(fill="x", pady=(0, px(8)))
            self._wrapped(row, "Small.TLabel", name).pack(fill="x", pady=(0, px(4)))
            variable = self.fields[name] = tk.StringVar(master=self.root)
            entry = ttk.Entry(row, textvariable=variable, font=theme.body)
            entry.pack(fill="x")
            self.field_entries.append(entry)
        rows.update_idletasks()
        needed = rows.winfo_reqheight()
        row_height = needed / len(names)
        if len(names) > _FIELDS_SHOWN:
            bar = ttk.Scrollbar(outside, orient="vertical", command=canvas.yview, takefocus=False)
            bar.pack(side="right", fill="y", padx=(px(6), 0))
            canvas.configure(yscrollcommand=bar.set)

            def into_view(event):
                index = self.field_entries.index(event.widget)
                top, bottom = canvas.canvasy(0), canvas.canvasy(0) + canvas.winfo_height()
                if index * row_height < top or (index + 1) * row_height > bottom:
                    canvas.yview_moveto(max(0, index - _FIELDS_SHOWN + 1) / len(names))

            for entry in self.field_entries:
                entry.bind("<FocusIn>", into_view, add="+")
        # Half a row more shows that there is something below.
        canvas.configure(height=min(needed, round(row_height * (_FIELDS_SHOWN + 0.5))),
                         scrollregion=(0, 0, 0, needed))

    @staticmethod
    def _put_text(field, text):
        field.configure(state="normal")
        field.delete("1.0", "end")
        field.insert("1.0", text)
        field.configure(state="disabled")

    # Links ---------------------------------------------------------------------

    def _show_link(self, link, then=None):
        """`link` is what utils/link_cleaner.py says. `then` runs when the page is left without copying."""
        px = self.theme.px
        body, buttons = self._open_page(t("link_title_clean"))
        self.link_fields = []
        for label, address, height in (("link_old", link["old"], 4), ("link_new", link["new"], 3)):
            ttk.Label(body, text=t(label), style="Small.TLabel").pack(anchor="w", pady=(0, px(4)))
            frame, field = self.theme.text_area(body, height)
            field.configure(wrap="char")
            self._put_text(field, address)
            self._leave_with_tab(field)
            frame.pack(fill="x", pady=(0, px(12)))
            self.link_fields.append(field)
        self._wrapped(body, "Muted.TLabel", t("link_gone", names=", ".join(link["gone"])[:400])).pack(fill="x")

        def copy():
            self._leave_page = None
            self._close_prompt()
            self._copy_text(link["new"])

        copy_button = ttk.Button(buttons, text=t("link_copy_clean"), style="Accent.TButton", command=copy)
        copy_button.pack(side="right")
        ttk.Button(buttons, text=t("cancel"), command=self._close_prompt).pack(side="right", padx=(0, px(8)))
        self._page_action = copy
        self._leave_page = then
        self._show_page(copy_button)

    def _item_to_snippet(self, item):
        def loaded(text):
            if text is None:
                self._flash(t("history_copy_failed"), self.theme.danger)
            elif len(text) > MAX_TEXT_CHARS:
                self._flash(t("snippet_too_long"), self.theme.danger)
            else:
                # Two braces would come out as one. A {word} stays: it is seen here, and again when it is used.
                self._edit_snippet(text=text.replace("{{", "{{{{"))

        self._request("text", loaded, id=item["id"])
