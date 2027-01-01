"""The clipboard history window. Runs in its own process; see history/panel.py."""
import sys
import time
import tkinter as tk
from tkinter import ttk

from gui import child_window
from gui.history_parts import HistoryParts
from gui.image_text_page import ImageTextPage
from gui.item_list import ItemList
from gui.snippet_pages import SnippetPages
from history.present import pause_text
from i18n import t, tn
from utils import paste
from utils.pause import MINUTES

WIDTH, HEIGHT = 480, 600
MIN_WIDTH, MIN_HEIGHT = 400, 360
SEARCH_DELAY_MS = 40  # Letters typed quickly are one search.
TABS = ("history", "snippets")
FOCUS_DELAY_MS = 100  # Between two parts of this window nobody has the keyboard for a moment.
CLOSE_DELAY_MS = 550  # Long enough to read "Copied".
READ_DELAY_MS = 2200  # Long enough to read why it was not pasted.


class HistoryWindow(HistoryParts, SnippetPages, ImageTextPage, child_window.ChildWindow):
    def __init__(self, connection, root=None):
        super().__init__(connection, t("history_title"), root)
        self._latest_list = None
        self._shown_query = ""
        self._waiting = []  # Keys pressed before the list for the typed search, or without a deleted item, has arrived.
        self._deletion = None  # The number of the latest request to delete one.
        self._loading = set()
        self._revealed = {}  # Item: the text of one that may be sensitive, after the user asked to see it.
        self._message = None  # What the list says when the search finds nothing.
        self._search_timer = self._status_timer = None
        self._total = None
        self._can_clear = False
        self.enabled = self.persistent = True
        self.reads_images = False
        self.pastes = False  # Whether Enter pastes into the window that was in front before.
        self._pasting = False  # From that Enter until the window closes or says why not.
        self.tab = "history"
        self.pause = None  # What the app said about it, and when it is over by the clock of this process.
        self._pause_ends = None
        self._edited = None  # What the page for writing a snippet began with.
        self._page_action = self._page_enter = self._leave_page = None
        self._back_tab = "<ISO_Left_Tab>" if self.root.tk.call("tk", "windowingsystem") == "x11" else "<Shift-Tab>"

        self._build()
        self._bind_keys()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close_button)
        self.root.bind("<FocusOut>", self._on_focus_out, add="+")
        self.refresh()
        self._place(WIDTH, HEIGHT, MIN_WIDTH, MIN_HEIGHT)
        self._poll()
        self._tick()

    # Layout -----------------------------------------------------------------

    def _build(self):
        theme, px = self.theme, self.theme.px
        header = ttk.Frame(self.root, padding=(px(12), px(8), px(12), px(10)))
        header.pack(side="top", fill="x")
        tabs = ttk.Frame(header)
        tabs.pack(fill="x", pady=(0, px(8)))
        self.tab_buttons, self._tab_lines = {}, {}
        for tab in TABS:
            place = ttk.Frame(tabs)
            place.pack(side="left", padx=(0, px(8)))
            self.tab_buttons[tab] = ttk.Button(
                place, text=t(f"tab_{tab}"), style="Tab.TButton", takefocus=False,
                command=lambda chosen=tab: self._show_tab(chosen))
            self.tab_buttons[tab].pack(fill="x")
            # The button asks for the room of its usual font, and the chosen one is bold, which is wider.
            self._tab_lines[tab] = tk.Frame(
                place, height=px(2), background=theme.surface,
                width=theme.bold.measure(t(f"tab_{tab}")) + 2 * px(8) + px(4))
            self._tab_lines[tab].pack(fill="x")
        self.pause_button = ttk.Button(
            tabs, text=t("tray_pause"), style="SmallLink.TButton", takefocus=False, command=self._show_pause_menu)

        row = ttk.Frame(header)
        row.pack(fill="x")
        self.enabled_var = tk.BooleanVar(master=self.root, value=True)
        self.enabled_box = ttk.Checkbutton(
            row, text=t("history_keep"), variable=self.enabled_var, command=self._toggle_enabled, takefocus=False)
        self.new_button = ttk.Button(
            row, text=t("snippets_new"), style="Small.TButton", takefocus=False, command=self._edit_snippet)
        self.search_var = tk.StringVar(master=self.root)
        self.search_entry = ttk.Entry(row, textvariable=self.search_var, font=theme.body, width=10)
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

        self.pause_bar = tk.Frame(self.root, background=theme.inset)
        self.resume_button = ttk.Button(
            self.pause_bar, text=t("pause_resume"), style="FieldLink.TButton", takefocus=False,
            command=lambda: self._request("resume"))
        self.resume_button.pack(side="right", padx=(px(12), px(6)), pady=px(6))
        self.pause_label = tk.Label(
            self.pause_bar, background=theme.inset, foreground=theme.text, font=theme.small, justify="left",
            anchor="w", padx=0, pady=0, borderwidth=0)
        self.pause_label.pack(side="left", fill="x", expand=True, padx=(px(12), 0), pady=px(8))
        self.pause_label.bind("<Configure>", lambda event: self.pause_label.configure(wraplength=event.width))
        tk.Frame(self.pause_bar, height=1, background=theme.border).place(relx=0, rely=1, relwidth=1, anchor="sw")

        body = self._body = ttk.Frame(self.root)
        body.pack(fill="both", expand=True)
        self.list = ItemList(body, theme, self._describe, self._act_on, self._load_thumbnail)
        self.list.pack(fill="both", expand=True)
        self._build_filter(header)
        self._build_undo()
        # For snippets that cannot be opened: what to do about it, below the words in the list.
        self.state_buttons = ttk.Frame(self.list)
        self.again_button = ttk.Button(
            self.state_buttons, text=t("retry"), command=lambda: self._load_snippets(again=True))
        self.start_again_button = ttk.Button(
            self.state_buttons, text=t("snippets_start_again"), command=self._start_snippets_again)
        self._show_search_label()
        self._show_tab_parts()

    def _bind_keys(self):
        root = self.root
        command = "Command" if sys.platform == "darwin" else "Control"
        anywhere = {"<Escape>": self._on_escape, "<Return>": self._on_return, "<KP_Enter>": self._on_return,
                    f"<{command}-Return>": self._on_page_action}
        on_the_list = {
            "<Up>": lambda: self._on_current_list(lambda: self.list.move_selection(-1)),
            "<Down>": lambda: self._on_current_list(lambda: self.list.move_selection(1)),
            "<Prior>": lambda: self._on_current_list(lambda: self.list.move_selection(-self.list.page_rows)),
            "<Next>": lambda: self._on_current_list(lambda: self.list.move_selection(self.list.page_rows)),
            f"<{command}-f>": self.focus_main,
            f"<{command}-F>": self.focus_main,
            f"<{command}-Key-1>": lambda: self._show_tab("history"),
            f"<{command}-Key-2>": lambda: self._show_tab("snippets"),
            f"<{command}-n>": self._new_snippet,
            f"<{command}-e>": lambda: self._on_current_list(self._edit_selected),
            f"<{command}-p>": self._pause_or_resume,
            "<Alt-Left>": lambda: self._step_filter(-1),
            "<Alt-Right>": lambda: self._step_filter(1),
            f"<{command}-z>": self._undo,
            f"<{command}-Z>": self._undo,
            "<F6>": self._next_button,
            "<Shift-F6>": lambda: self._next_button(backwards=True),
            "<Shift-F10>": self._menu_for_selected,
            "<Alt-Up>": lambda: self._on_current_list(lambda: self._move_selected(-1)),
            "<Alt-Down>": lambda: self._on_current_list(lambda: self._move_selected(1)),
        }
        windowing = root.tk.call("tk", "windowingsystem")
        if windowing != "aqua":
            on_the_list["<App>" if windowing == "win32" else "<Menu>"] = self._menu_for_selected
        for sequence, action in anywhere.items():
            root.bind(sequence, lambda event, run=action: self._on_key(run))
        for sequence, action in on_the_list.items():
            # On a page these keys belong to its fields.
            root.bind(sequence, lambda event, run=action: None if self.prompt is not None else self._on_key(run))
        for sequence, backwards in (("<Tab>", False), (self._back_tab, True)):
            root.bind(sequence, lambda event, back=backwards: self._on_key(
                self._other_tab if self.prompt is None else lambda: self._tab_in_prompt(back)))
        # The Delete key still edits the search text while the cursor is inside it.
        self.search_entry.bind("<Delete>", self._on_delete_key)
        if sys.platform.startswith("linux"):
            root.bind("<Button-4>", lambda event: self._on_wheel(event, -1))
            root.bind("<Button-5>", lambda event: self._on_wheel(event, 1))
        else:
            step = 1 if sys.platform == "darwin" else 120
            root.bind("<MouseWheel>", lambda event: self._on_wheel(event, -event.delta / step))

    def _on_wheel(self, _event, rows):
        if self.prompt is None:
            self.list.scroll_rows(rows)

    def _on_key(self, run):
        run()
        return "break"

    def _on_escape(self):
        if self.prompt is not None:
            if self._may_leave_page():
                self._close_prompt()
        else:
            self.close()

    def _on_return(self):
        focused = self.root.focus_get()
        if self.prompt is None:
            if isinstance(focused, (ttk.Button, ttk.Checkbutton)):
                focused.invoke()
            else:
                self._on_current_list(lambda: self._with_selected(self._copy_and_paste))
        elif isinstance(focused, ttk.Button):
            focused.invoke()
        elif isinstance(focused, ttk.Entry):
            following = self._next_in_prompt(focused)
            if isinstance(following, ttk.Entry):
                following.focus_set()
            elif self._edited is not None:
                self.text_field.focus_set()
            elif self._page_enter is not None:
                self._page_enter()
            else:
                self._on_page_action()

    def _on_page_action(self):
        """Ctrl+Enter: what a page is for, and in the list a copy and no more."""
        if self.prompt is None:
            self._on_current_list(lambda: self._with_selected(self._copy))
        elif self._page_action is not None:
            self._page_action()

    def _close_prompt(self):
        super()._close_prompt()
        then, self._leave_page = self._leave_page, None
        self._edited = self._page_action = self._page_enter = None
        if then is not None:
            then()

    def _on_close_button(self):
        if self._may_leave_page():
            self.close()

    def _on_delete_key(self, _event):
        entry = self.search_entry
        if entry.selection_present() or entry.index("insert") < entry.index("end"):
            return None
        if self.prompt is None:
            self._on_current_list(lambda: self._with_selected(
                self._delete if self.tab == "history" else self._ask_delete_snippet))
        return "break"

    def _with_selected(self, action):
        if self.list.selected_item and self.prompt is None:
            action(self.list.selected_item)

    def _on_current_list(self, action):
        """Act on the list for what is typed now, not on the one still shown from before."""
        if self._search_timer is not None:
            self._cancel(self._search_timer)
            self._search()
        if self._latest_list in self._callbacks or self._deletion in self._callbacks:
            self._waiting.append(action)
        else:
            action()

    def focus_main(self):
        self.search_entry.focus_set()
        self.search_entry.selection_range(0, "end")

    def _next_button(self, backwards=False):
        """F6 goes round everything outside the list; Tab changes over between the history and the snippets."""
        stops = [widget for widget in (
            self.search_entry, self.enabled_box, self.new_button, self.filter_buttons[self.filter],
            self.filter_off_button, self.pause_button, self.resume_button, self.again_button, self.start_again_button,
            self.undo_button, self.clear_button)
            if widget.winfo_viewable() and widget.instate(["!disabled"])]
        focused = self.root.focus_get()
        place = stops.index(focused) if focused in stops else 0
        stops[(place + (-1 if backwards else 1)) % len(stops)].focus_set()

    # Tabs -------------------------------------------------------------------

    def _show_tab(self, tab):
        if tab != self.tab:
            self.tab = tab
            self._total = None
            self._waiting.clear()
            self._shown_query = None  # The rows are other ones, so begin at the first.
            self._show_tab_parts()
            if self._status_timer is None:
                self.status_label.configure(text="")
        self.refresh()
        self.focus_main()

    def _other_tab(self):
        self._show_tab(TABS[1 - TABS.index(self.tab)])

    def _show_tab_parts(self):
        """The parts that only one of the two has."""
        px = self.theme.px
        for tab, button in self.tab_buttons.items():
            button.state(["selected" if tab == self.tab else "!selected"])
            self._tab_lines[tab].configure(background=self.theme.accent if tab == self.tab else self.theme.surface)
        of_history = self.tab == "history"
        for widget, wanted in ((self.enabled_box, of_history), (self.new_button, not of_history)):
            widget.pack(side="right", padx=(px(12), 0), before=self.search_entry) if wanted else widget.pack_forget()
        if of_history:
            self.filter_row.pack(fill="x", pady=(px(8), 0))
        else:
            self.filter_row.pack_forget()
            self._place_below_message(self.filter_off_button, False)
            self._show_deleted(None)
        self.state_buttons.place_forget()

    # What the app wants to be seen first ----------------------------------------

    def focus(self):
        super().focus()
        if self.list.winfo_ismapped():  # Not the first time, when it is still being built.
            self.refresh()

    def _show_view(self, view):
        """Comes with the next list after the app opened the window for something."""
        if not view or not self._may_leave_page():
            return
        if view.get("tab") not in (None, self.tab):
            self._show_tab(view["tab"])
        if view.get("link"):
            # Opened only for this, so it goes away with it.
            self._show_link(view["link"], then=self.close)

    # Pausing ----------------------------------------------------------------------

    def _show_pause(self, pause):
        self.pause = pause
        paused = bool(pause and pause["active"])
        if pause is None or paused:
            self.pause_button.pack_forget()
        else:
            self.pause_button.pack(side="right")
        if paused:
            self._pause_ends = None if pause["left"] is None else time.monotonic() + pause["left"]
            self._write_pause()
            self.pause_bar.pack(side="top", fill="x", before=self._body)
        else:
            self.pause_bar.pack_forget()
        if self.root.focus_get() is (self.pause_button if paused else self.resume_button):
            self.search_entry.focus_set()  # That button is gone.

    def _write_pause(self):
        pause = dict(self.pause)
        if self._pause_ends is not None:
            pause["left"] = max(0, self._pause_ends - time.monotonic())
        text = pause_text(pause)
        if self.pause_label.cget("text") != text:
            self.pause_label.configure(text=text)

    def _pause_or_resume(self):
        if self.pause and self.pause["active"]:
            self._request("resume")
        else:
            self._show_pause_menu()

    def _show_pause_menu(self):
        if self.pause is None or self.pause["active"]:
            return
        menu = self.theme.menu(self.root)
        for minutes in (*MINUTES, None):
            menu.add_command(
                label=t("pause_open_end") if minutes is None else t("pause_minutes", count=minutes),
                command=lambda chosen=minutes: self._begin_pause(chosen))
        button = self.pause_button
        self._pop_up(menu, button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())

    def _begin_pause(self, minutes):
        def begun(saved):
            if not saved:
                self._flash(t("pause_not_saved"), self.theme.warn)

        self._request("pause", begun, minutes=minutes)

    # The list ---------------------------------------------------------------

    @staticmethod
    def _is_snippet(item):
        # Asked of the row itself: just after changing over, those of the other tab are still shown.
        return "title" in item

    def _describe(self, item):
        theme, more = self.theme, ("more", t("item_more"), self.theme.link)
        if self._is_snippet(item):
            return {
                "title": item["title"], "text": item["text"],
                "details": t("snippet_asks", names=", ".join(item["asks"])) if item["asks"] else "",
                "actions": (("delete", t("history_delete"), theme.danger),
                            ("edit", t("snippet_edit"), theme.link), more)}
        return {
            **self._words_of(item),
            "actions": (("delete", t("history_delete"), theme.danger),
                        ("pin", t("history_unpin" if item["pinned"] else "history_pin"), theme.link), more)}

    def _act_on(self, name, item, place=None):
        if name == "more":
            self._show_item_menu(item, *place)
        elif self._is_snippet(item):
            {"copy": self._use_snippet, "edit": self._edit_item, "delete": self._ask_delete_snippet}[name](item)
        else:
            {"copy": self._copy, "pin": self._pin, "delete": self._delete}[name](item)

    def refresh(self):
        if self.tab == "snippets":
            self._load_snippets()
            return
        query = self.search_var.get()
        sequence = self._latest_list = self._request(
            "list", lambda value: self._show_list(sequence, query, value), query=query)

    def _show_list(self, sequence, query, value):
        if sequence != self._latest_list:
            return  # A newer search is on its way.
        waiting, self._waiting = self._waiting, []
        if value is None:
            return
        self._show_pause(value.get("pause"))
        self.enabled, self.persistent = value["enabled"], value["persistent"]
        self.reads_images = value.get("reads_images", False)
        self.pastes = value.get("pastes", False)
        self.enabled_var.set(self.enabled)
        items = self._found = value["items"]
        if query.strip():
            message = (t("history_no_match_title"), t("history_no_match_text"))
        elif not self.enabled:
            message = (t("history_off_title"), t("history_off_text"))
        else:
            message = (t("history_empty_title"), t("history_empty_text"))
        self._message = message
        # Saved items that cannot be shown now, for example while the password store is locked.
        self._can_clear = bool(items or query.strip() or value.get("saved"))
        self.clear_button.state(["!disabled" if self._can_clear else "disabled"])
        from_start, self._shown_query = query != self._shown_query, query
        self._show_deleted(value.get("deleted"))
        self._show_found(from_start)
        if self._status_timer is None:
            self._show_status()
        for action in waiting:
            self._on_current_list(action)  # One of them may have deleted an item, and the next waits again.
        self._show_view(value.get("view"))

    def _load_snippets(self, again=False):
        query = self.search_var.get()
        sequence = self._latest_list = self._request(
            "snippets", lambda value: self._show_snippets(sequence, query, value), query=query, again=again)

    def _show_snippets(self, sequence, query, value):
        if sequence != self._latest_list:
            return
        waiting, self._waiting = self._waiting, []
        if value is None:
            return
        self._show_pause(value.get("pause"))
        self.pastes = value.get("pastes", False)
        state = value["state"]
        if state != "ready":
            message = (t(f"snippets_state_title.{state}"), t(f"snippets_state_text.{state}"))
        elif value["total"]:
            message = (t("history_no_match_title"), t("history_no_match_text"))
        else:
            message = (t("snippets_empty_title"), t("snippets_empty_text"))
        self._total = value["total"]
        self.new_button.state(["!disabled" if state == "ready" else "disabled"])
        self.clear_button.state(["!disabled" if value["saved"] else "disabled"])
        self.list.show(value["items"], message, from_start=query != self._shown_query)
        self._shown_query = query
        self._show_state_buttons(state)
        if self._status_timer is None:
            self._show_status()
        for action in waiting:
            self._on_current_list(action)  # One of them may have deleted an item, and the next waits again.
        self._show_view(value.get("view"))

    def _show_state_buttons(self, state):
        self.again_button.pack_forget()
        self.start_again_button.pack_forget()
        if state in ("ready", "newer"):
            self.state_buttons.place_forget()
            return
        self.again_button.pack(side="left")
        if state in ("key_lost", "damaged"):
            self.start_again_button.pack(side="left", padx=(self.theme.px(8), 0))
        self._place_below_message(self.state_buttons)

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
        self._ticks = getattr(self, "_ticks", -1) + 1
        self._after(5_000, self._tick)
        if self._ticks:  # Not just while it opens. A window that never came to the front hears nothing of leaving it.
            self._look_where_one_is()
        if self.pause and self.pause["active"]:
            self._write_pause()
        if self._ticks % 6 == 0 and self.tab == "history":
            self.list.redraw()

    # Status line ------------------------------------------------------------

    def _show_status(self):
        self._status_timer = None
        if self.tab == "snippets":
            hint = t("snippets_hint_paste" if self.pastes else "snippets_hint")
            text = " · ".join((tn("snippets_count", self._total), hint)) if self._total else ""
        elif not self.persistent:
            text = " ".join(filter(None, (
                t("history_memory_only"), t("history_hint_paste") + "." if self.pastes and self._total else "")))
        elif self._total:
            text = tn("history_count", self._total) + " · " + t("history_hint_paste" if self.pastes else "history_hint")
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

    def _copied(self, done):
        if isinstance(done, dict):
            self._paste(done)
            return
        self._pasting = False
        if done:
            self._flash(t("history_copied"), self.theme.ok)
            self._after(CLOSE_DELAY_MS, self.close)
        else:
            self._flash(t("history_copy_failed"), self.theme.danger)

    def _copy(self, item, paste_it=False):
        if self._is_snippet(item):
            self._use_snippet(item, paste_it)
        else:
            self._request_copy("copy", paste_it, id=item["id"])

    def _copy_and_paste(self, item):
        """What Enter does. Without a window to paste into it is a copy."""
        self._copy(item, paste_it=True)

    def _copy_text(self, text, image=None, paste_it=False):
        """`image` is the item that the text was read from."""
        about = {"id": image["id"], "here": bool(image.get("here"))} if image else {}
        self._request_copy("copy_text", paste_it, text=text, **about)

    def _request_copy(self, operation, paste_it, **values):
        if self._pasting:
            return  # The key is still down and repeats itself.
        if paste_it and self.pastes:
            self._pasting = values["paste"] = True
        self._request(operation, self._copied, **values)

    def _on_focus_out(self, _event):
        if self.pastes and not self._closing:
            self._after(FOCUS_DELAY_MS, self._look_where_one_is)

    def _look_where_one_is(self):
        """After using another program meanwhile, nobody would expect it in the one from before."""
        if self.pastes and not self._pasting and paste.another_is_in_front():
            self.pastes = False
            self._request("paste_forget", lambda _: self.refresh())

    def _paste(self, order):
        """It is on the clipboard. Go on once Enter and the keys of the shortcut are up."""
        deadline = time.monotonic() + paste.LET_GO_SEC
        self._pastes_into = order["into"]

        def go_on():
            if paste.keys_held() and time.monotonic() < deadline:
                self._after(15, go_on)
            else:
                self._paste_ended(order["problem"] or paste.paste_into(order["into"], order["position"]))

        go_on()

    def _paste_ended(self, result):
        self._request("paste_ended", result=result)
        if result == paste.PASTED:
            self.close()
            return
        changed = result == "changed"  # Something else is on the clipboard now, so Ctrl+V is no way out.
        self._pasting = not changed
        self.root.attributes("-topmost", True)  # Above the other window, which gets the keyboard where it can.
        if result == "lines":
            paste.bring_back(self._pastes_into)
        self._flash(t("paste_not.changed" if changed else "paste_not.lines" if result == "lines" else "paste_not.by_hand"),
                    self.theme.warn)
        if not changed:
            self._after(READ_DELAY_MS * (2 if result == "lines" else 1), self.close)

    # The menu of an item ------------------------------------------------------------

    def _menu_for_selected(self):
        if self.list.selected_item:
            self._show_item_menu(self.list.selected_item, *self.list.place_of_selected())

    def _show_item_menu(self, item, x, y):
        menu = self.theme.menu(self.root)
        for label, key, action in (self._snippet_menu if self._is_snippet(item) else self._history_menu)(item):
            if action is None:
                menu.add_separator()
            else:
                menu.add_command(label=label, accelerator=key, command=lambda run=action: run(item))
        self._pop_up(menu, x, y)

    def _copy_entries(self):
        if self.pastes:
            yield t("item_paste"), "Enter", self._copy_and_paste
        yield t("item_copy"), "Ctrl+Enter" if self.pastes else "Enter", self._copy

    def _history_menu(self, item):
        yield from self._copy_entries()
        if item.get("here"):
            yield t("item_send"), "", self._send_item
        hidden = item.get("secret") and item["id"] not in self._revealed
        if item["kind"] == "text":
            if hidden:
                yield t("item_show"), "", self._reveal
            elif item.get("secret"):
                yield t("item_hide"), "", self._hide_again
            if item["link"]:
                yield t("item_clean_link"), "", self._clean_item
            if not hidden:
                yield t("item_to_snippet"), "", self._item_to_snippet
        elif self.reads_images:
            yield t("item_read_image"), "", self._read_image
        yield "", "", None
        if item.get("secret"):
            yield t("item_not_sensitive"), "", self._not_sensitive
        yield t("history_unpin" if item["pinned"] else "history_pin"), "", self._pin
        yield t("history_delete"), "Delete", self._delete

    def _snippet_menu(self, item):
        yield from self._copy_entries()
        yield t("snippet_edit"), "Ctrl+E", self._edit_item
        if not self._shown_query.strip():  # Among the results of a search the next one can be far away.
            yield t("snippet_up"), "Alt+↑", lambda chosen: self._move(chosen, -1)
            yield t("snippet_down"), "Alt+↓", lambda chosen: self._move(chosen, 1)
        yield "", "", None
        yield t("history_delete"), "Delete", self._ask_delete_snippet

    def _pop_up(self, menu, x, y):
        self._menu = menu  # Tk forgets a menu once Python does.
        try:
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def _send_item(self, item):
        def sent(done):
            self._flash(t("item_sent" if done else "item_not_sent"), self.theme.ok if done else self.theme.danger)

        self._request("send", sent, id=item["id"])

    def _clean_item(self, item):
        def cleaned(link):
            if link is None:
                self._flash(t("history_copy_failed"), self.theme.danger)
            elif link["new"] is None:
                self._flash(t("link_nothing"), self.theme.muted)
            else:
                self._show_link(link)

        self._request("link", cleaned, id=item["id"])

    # Snippets -------------------------------------------------------------------------

    def _new_snippet(self):
        self._show_tab("snippets")
        self._on_current_list(lambda: self.new_button.instate(["!disabled"]) and self._edit_snippet())

    def _edit_selected(self):
        if self.tab == "snippets":
            self._with_selected(self._edit_item)

    def _edit_item(self, item):
        def loaded(snippet):
            if snippet is None:
                self._flash(t("snippet_error.gone"), self.theme.danger)
            else:
                self._edit_snippet(item["id"], snippet["title"], snippet["text"])

        self._request("snippet", loaded, id=item["id"])

    def _move_selected(self, step):
        if self.tab == "snippets" and not self._shown_query.strip():
            self._with_selected(lambda item: self._move(item, step))

    def _move(self, item, step):
        self._request("snippet_move", id=item["id"], step=step)

    def _ask_delete_snippet(self, item):
        name = item["title"] or item["text"]
        self._ask(
            t("snippet_delete_title"), t("snippet_delete_text", name=name if len(name) <= 60 else name[:59] + "…"),
            keep=t("cancel"), confirm=t("history_delete"),
            action=lambda: self._request("snippet_delete", id=item["id"]))

    def _start_snippets_again(self):
        self._request("snippets_start_again", lambda done: self._load_snippets(again=True))

    def _pin(self, item):
        def pinned(answer):
            if answer is not None:
                self._flash(t("history_pin_too_many" if answer == "too_many" else "history_pin_too_large"), self.theme.warn)

        self._request("pin", pinned, id=item["id"], pinned=not item["pinned"])

    def _delete(self, item):
        def deleted(done):
            if done is None:
                self._flash(t("history_clear_failed"), self.theme.danger)
            if not done:  # Otherwise the app has told of the change already.
                self.refresh()

        self._deletion = self._request("delete", deleted, id=item["id"])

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
        title, text, action = (
            (t("history_clear_title"), t("history_clear_text"), self._clear) if self.tab == "history" else
            (t("snippets_clear_title"), t("snippets_clear_text"), self._clear_snippets))
        self._ask(title, text, keep=t("cancel"), confirm=t("history_clear_all"), action=action)

    def _clear(self):
        self._request("clear", self._cleared)

    def _clear_snippets(self):
        self._request("snippets_clear", self._cleared)

    def _cleared(self, done):
        if not done:
            self._flash(t("history_clear_failed"), self.theme.danger)

    def _ask(self, title, text, keep, confirm, action):
        """Ask inside the window; the safe answer has the focus."""
        _, buttons = self._open_prompt(title, text)
        keep_button = ttk.Button(buttons, text=keep, command=self._close_prompt)
        keep_button.pack(side="left", padx=(0, self.theme.px(8)))

        def accept():
            self._close_prompt()
            action()

        ttk.Button(buttons, text=confirm, style="Danger.TButton", command=accept).pack(side="left")
        self._show_prompt(keep_button)


def run(connection, options):
    child_window.run(HistoryWindow, connection, options)
