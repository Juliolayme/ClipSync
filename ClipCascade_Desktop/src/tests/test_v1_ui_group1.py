"""The new parts of the history window, and the window for the programs: pictures, keyboard, and what they ask for."""
import multiprocessing
import os
import sys
import threading
import time
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

import v1_support

v1_support.ensure_crypto()

import i18n  # noqa: E402
from PIL import Image, ImageDraw, ImageGrab  # noqa: E402

from core.config import Config  # noqa: E402
from history import key as history_key  # noqa: E402
from history.panel import HistoryPanel  # noqa: E402
from history.service import HistoryService  # noqa: E402
from history.store import HERE, PAUSED, REMOTE, HistoryStore  # noqa: E402
from snippets.service import SnippetService  # noqa: E402
from snippets.store import MAX_TEXT_CHARS  # noqa: E402
from test_v1_ui import KEY, LOOKS, SCREENSHOTS, WindowCase, descendants, pump  # noqa: E402
from utils.pause import Pause  # noqa: E402
from utils.programs import ProgramRules  # noqa: E402
from utils.programs_panel import ProgramsPanel  # noqa: E402

LINK = ("https://www.example.com/san-pham/ao-khoac-gio-nam?id=20261230&utm_source=newsletter&utm_medium=email"
        "&utm_campaign=cuoi-nam&fbclid=IwAR0abcdefghijklmnopqrstuvwxyz#danh-gia")
LETTER = "Chào {tên khách},\n\nĐơn {mã đơn} đã được gửi ngày {ngày} lúc {giờ}.\nCảm ơn bạn nhé!"


class HistoryWindowCase(WindowCase):
    def setUp(self):
        super().setUp()
        self.keys = v1_support.FakeCredentialStore()
        patcher = mock.patch.object(history_key.secret_storage, "backend", lambda: self.keys)
        patcher.start()
        self.addCleanup(patcher.stop)

    def open(self, history=(), snippets=(), tab=None, link=None, send=True, prepare=None):
        """`history` has (text, source, marks), `snippets` (title, text)."""
        from gui.history_window import HistoryWindow

        self.config = Config(file_name=os.path.join(self.folder, "DATA"))
        self.service = HistoryService(
            self.config, os.path.join(self.folder, f"history-{time.monotonic_ns()}"),
            open_store=lambda path: (HistoryStore(path, KEY), True))
        self.addCleanup(self.service.close)
        for text, source, marks in history:
            self.service.store().add_text(text, source, marks)
        self.snippets = SnippetService(os.path.join(self.folder, "snippets"))
        self.addCleanup(self.snippets.close)
        for title, text in reversed(snippets):
            self.assertEqual(self.snippets.save(title, text), "")
        if prepare:
            prepare()
        self.pause = Pause(self.config)
        self.addCleanup(self.pause.end)
        self.copied, self.sent = [], []
        panel = self.panel = HistoryPanel(
            self.service, lambda kind, content, here=False: self.copied.append((content, here)),
            snippets=self.snippets, send=lambda kind, content: send and not self.sent.append(content),
            pause=self.pause)
        app_end, window_end = multiprocessing.Pipe()
        process = mock.Mock()
        panel._process, panel._connection = process, app_end
        panel._view = {"tab": tab, "link": link} if tab or link else {}
        threading.Thread(target=panel._serve, args=(process, app_end), daemon=True).start()
        root = tk.Tk()
        self.closed = []
        root.bind("<Destroy>", lambda event: self.closed.append(1) if event.widget is root else None)
        window = HistoryWindow(window_end, root)
        self.addCleanup(window.close)
        pump(root, lambda: window._total is not None and window.tab == (tab or "history"))
        self.menus = []
        window._pop_up = lambda menu, x, y: self.menus.append(menu)
        return window

    def key(self, window, sequence, widget=None):
        widget = widget or window.root.focus_get() or window.search_entry
        widget.focus_force()
        window.root.update()
        widget.event_generate(sequence)
        window.root.update()

    def titles(self, window):
        return [item.get("title") or item["text"] for item in window.list.items]

    def entries(self, menu):
        return [menu.entrycget(index, "label") for index in range(menu.index("end") + 1)
                if menu.type(index) == "command"]

    def choose(self, menu, label):
        menu.invoke(self.entries(menu).index(label) + sum(
            menu.type(index) == "separator" for index in range([
                menu.type(row) == "command" and menu.entrycget(row, "label") for row in range(menu.index("end") + 1)
            ].index(label))))


HISTORY = [
    ("https://example.com/san-pham?id=5&utm_source=facebook", "local", ()),
    ("Mật khẩu Wi-Fi quán: caphe2026", "local", (HERE,)),
    ("Mai 9 giờ họp ở phòng 302 nhé, nhớ mang theo bản in của hợp đồng và thẻ ra vào cho khách", REMOTE, (PAUSED,)),
    ("0912 345 678", REMOTE, (PAUSED,)),
]
SNIPPETS = [
    ("Địa chỉ nhận hàng", "Nguyễn Văn A, số 12 ngõ 34 phố Đê La Thành, phường Ô Chợ Dừa, quận Đống Đa, Hà Nội"),
    ("Báo đã gửi hàng", LETTER),
    ("", "Cảm ơn bạn đã liên hệ. Mình sẽ trả lời trong hôm nay, chậm nhất là sáng mai."),
]


class TestLooks(HistoryWindowCase):
    def test_paused(self):
        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open(HISTORY)
            self.pause.begin(15)
            self.pause.arrived()
            self.pause.arrived()
            pump(window.root, lambda: window.pause_bar.winfo_viewable() and "2" in window.pause_label.cget("text"))
            window.list.selected = 1
            window.list.redraw()
            self.inspect(window.root, f"paused-{name}", window.theme)
            for _ in range(3):
                self.pause.lost()
            self.pause.begin()
            pump(window.root, lambda: "3" in window.pause_label.cget("text"))
            self.inspect(window.root, f"paused-open-end-{name}", window.theme)
            window.close()

    def test_snippets(self):
        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open(snippets=SNIPPETS, tab="snippets")
            window.list.selected = 1
            window.list.redraw()
            self.inspect(window.root, f"snippets-{name}", window.theme)

            window._edit_selected()
            pump(window.root, lambda: window.prompt is not None)
            self.inspect(window.root, f"snippet-edit-{name}", window.theme)
            window.title_var.set("x" * 90)
            window._save_snippet()
            pump(window.root, lambda: window.page_note.winfo_viewable())
            self.inspect(window.root, f"snippet-edit-refused-{name}", window.theme)
            window._close_prompt()

            window._use_snippet(window.list.items[1])
            pump(window.root, lambda: window.prompt is not None)
            window.fields["tên khách"].set("chị Hoa")
            self.inspect(window.root, f"snippet-fill-{name}", window.theme)
            window._close_prompt()

            window._ask_delete_snippet(window.list.items[0])
            self.inspect(window.root, f"snippet-delete-{name}", window.theme)
            window._close_prompt()

            window.clear_button.invoke()
            self.inspect(window.root, f"snippets-clear-{name}", window.theme)
            window.close()

    def test_many_words_to_fill_in(self):
        self.look("vi", False)
        text = " ".join(f"{{chỗ điền {letter}}}" for letter in "abcdefgh")
        window = self.open(snippets=[("Nhiều chỗ", text)], tab="snippets")
        self.key(window, "<Return>", window.search_entry)
        pump(window.root, lambda: window.prompt is not None)
        self.inspect(window.root, "snippet-fill-many-vi", window.theme)
        for _ in range(7):
            self.key(window, "<Return>")  # On to the next one, which comes into view.
        last = window.field_entries[-1]
        self.assertIs(window.root.focus_get(), last)
        canvas = last.master.master.master
        self.assertLessEqual(last.winfo_rooty() + last.winfo_height(), canvas.winfo_rooty() + canvas.winfo_height() + 1)

    def test_no_snippets(self):
        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open(tab="snippets")
            self.inspect(window.root, f"snippets-empty-{name}", window.theme)
            window.close()
            self.keys.error = RuntimeError("locked")
            window = self.open(tab="snippets")
            self.assertTrue(window.again_button.winfo_viewable())
            self.inspect(window.root, f"snippets-no-store-{name}", window.theme)
            window.close()
            self.keys.error = None

            def lose_key():
                self.snippets.close()
                self.keys.entries.clear()
                self.snippets = SnippetService(self.snippets.path)

            window = self.open(snippets=SNIPPETS[:1], tab="snippets", prepare=lose_key)
            self.inspect(window.root, f"snippets-key-lost-{name}", window.theme)
            os.remove(self.snippets.path)
            window.close()

    def test_link(self):
        from utils.link_cleaner import clean

        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open(HISTORY, link=clean(LINK))
            pump(window.root, lambda: window.prompt is not None)
            self.inspect(window.root, f"link-{name}", window.theme)
            window.close()

    def photograph_menu(self, window, name):
        """Without lifting the window over its menu."""
        pump(window.root)
        root = window.root
        x, y = root.winfo_rootx(), root.winfo_rooty()
        picture = ImageGrab.grab((x, y, x + root.winfo_width(), y + root.winfo_height()),
                                 **({} if sys.platform in ("win32", "darwin") else {"xdisplay": ""})).convert("RGB")
        if SCREENSHOTS:
            picture.save(os.path.join(SCREENSHOTS, f"{name}.png"))
        self.assertTrue(window._menu.winfo_ismapped())

    @unittest.skipIf(sys.platform == "win32", "Windows keeps the thread while a menu is open")
    def test_menus(self):
        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open(HISTORY, SNIPPETS)
            del window._pop_up
            window.list.move_selection(2)
            window._menu_for_selected()
            self.photograph_menu(window, f"menu-item-{name}")
            window._menu.unpost()
            window._show_tab("snippets")
            pump(window.root, lambda: self.titles(window)[:1] == ["Địa chỉ nhận hàng"])
            window._menu_for_selected()
            self.photograph_menu(window, f"menu-snippet-{name}")
            window._menu.unpost()
            window._show_tab("history")
            pump(window.root, lambda: window.pause_button.winfo_viewable())
            window._show_pause_menu()
            self.photograph_menu(window, f"menu-pause-{name}")
            window._menu.unpost()
            window.close()


class FakeReader:
    """Stands in for ocr/service.py. It answers when told to."""

    def __init__(self, state="done", text="HÓA ĐƠN TIỀN ĐIỆN\n\nTiền điện chưa thuế 612.480\nThuế GTGT 8% 48.998"):
        self.answer = state, text
        self.go_on, self.stops = threading.Event(), 0

    def begin(self):
        return "job"

    def read(self, content, job):
        self.go_on.wait(20)
        return self.answer

    def stop(self):
        self.stops += 1


class TestTextFromAnImage(HistoryWindowCase):
    def open_with(self, reader, marks=()):
        image = Image.new("RGB", (900, 600), "white")
        ImageDraw.Draw(image).rectangle((80, 80, 700, 140), fill=(60, 60, 60))
        window = self.open(HISTORY[1:2], prepare=lambda: self.service.store().add_image(image, marks=marks))
        self.panel.reader = reader
        self.addCleanup(reader.go_on.set)
        window.refresh()
        pump(window.root, lambda: window.reads_images)
        return window

    def begin(self, window):
        window._read_image(next(item for item in window.list.items if item["kind"] == "image"))
        self.assertEqual(window.read_state.cget("text"), i18n.t("read_working"))

    def test_looks(self):
        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open_with(FakeReader())
            self.begin(window)
            self.inspect(window.root, f"read-working-{name}", window.theme)
            self.panel.reader.go_on.set()
            pump(window.root, lambda: window._reading is None)
            self.inspect(window.root, f"read-done-{name}", window.theme)
            window.root.geometry(f"{window.theme.px(400)}x{window.theme.px(360)}")
            self.inspect(window.root, f"read-done-small-{name}", window.theme)
            self.assertGreater(window.read_field.winfo_height(), 2 * window.theme.body.metrics("linespace"))
            window._close_prompt()
            self.inspect(window.root, f"read-list-{name}", window.theme)
            window.close()
            window = self.open_with(FakeReader("slow", ""))
            self.begin(window)
            self.panel.reader.go_on.set()
            pump(window.root, lambda: window._reading is None)
            self.inspect(window.root, f"read-slow-{name}", window.theme)
            window.close()

    def test_only_offered_for_images_and_where_it_works(self):
        window = self.open_with(FakeReader())
        label = i18n.t("item_read_image")
        image, text = window.list.items
        self.assertIn(label, [entry[0] for entry in window._history_menu(image)])
        self.assertNotIn(label, [entry[0] for entry in window._history_menu(text)])
        window.reads_images = False
        self.assertNotIn(label, [entry[0] for entry in window._history_menu(image)])

    def test_read_correct_and_copy_with_the_keyboard(self):
        window = self.open_with(FakeReader(), marks=(HERE,))
        window._menu_for_selected()
        self.choose(self.menus[-1], i18n.t("item_read_image"))
        self.assertEqual(self.copied, [])
        self.panel.reader.go_on.set()
        pump(window.root, lambda: window._reading is None)
        self.assertEqual(window.read_field.get("1.0", "end-1c"), self.panel.reader.answer[1])
        self.assertEqual(self.copied, [], "nothing is copied before the user says so")
        window.read_field.delete("1.0", "end")
        self.key(window, "<Control-Return>", window.read_field)
        self.assertIsNotNone(window.prompt, "there is nothing to copy")
        window.read_field.insert("1.0", "đã sửa\ndòng hai")
        self.key(window, "<Control-Return>", window.read_field)
        pump(window.root, lambda: self.copied)
        self.assertEqual(self.copied, [("đã sửa\ndòng hai", True)], "the image stays here, and so does its text")

    def test_found_by_its_text_afterwards(self):
        window = self.open_with(FakeReader())
        self.panel.reader.go_on.set()
        self.begin(window)
        pump(window.root, lambda: window._reading is None)
        window._close_prompt()
        window.search_var.set("hoa don tien")
        pump(window.root, lambda: [item["kind"] for item in window.list.items] == ["image"])
        window._read_image(window.list.items[0])  # Not read a second time.
        self.panel.reader = FakeReader("failed", "")
        pump(window.root, lambda: window._reading is None)
        self.assertTrue(window.read_field.get("1.0", "end").startswith("HÓA ĐƠN"))

    def test_stopping(self):
        window = self.open_with(FakeReader())
        reader = self.panel.reader
        self.begin(window)
        self.key(window, "<Escape>")
        self.assertIsNone(window.prompt)
        pump(window.root, lambda: reader.stops == 1)
        reader.go_on.set()  # An answer that comes all the same must not open anything.
        pump(window.root)
        self.assertIsNone(window.prompt)

    def test_what_it_says_when_there_is_no_text(self):
        for state, expected in (("done", "read_nothing"), ("slow", "read_slow"), ("failed", "read_failed"),
                                ("gone", "read_gone"), ("stopped", "read_failed")):
            window = self.open_with(FakeReader(state, ""))
            self.panel.reader.go_on.set()
            self.begin(window)
            pump(window.root, lambda: window._reading is None)
            self.assertEqual(window.read_state.cget("text"), i18n.t(expected))
            self.key(window, "<Return>")  # The button has the focus and closes the page.
            self.assertIsNone(window.prompt)
            window.close()


class TestSnippetsTab(HistoryWindowCase):
    def test_changing_over_with_the_keyboard(self):
        window = self.open([("trong lịch sử", "local", ())], SNIPPETS)
        window.search_var.set("dia chi")
        pump(window.root, lambda: not window.list.items)
        self.key(window, "<Tab>", window.search_entry)  # What was typed stays, so it is looked for here too.
        pump(window.root, lambda: self.titles(window) == ["Địa chỉ nhận hàng"])
        self.assertIs(window.root.focus_get(), window.search_entry)
        window.search_var.set("")
        pump(window.root, lambda: len(window.list.items) == 3)
        self.key(window, "<Control-Key-1>")
        pump(window.root, lambda: self.titles(window) == ["trong lịch sử"])
        self.key(window, "<Control-Key-2>")
        pump(window.root, lambda: len(window.list.items) == 3)
        self.assertFalse(window.enabled_box.winfo_viewable())

    def test_the_chosen_tab_has_room_for_its_bold_letters(self):
        for language in i18n.LANGUAGES:
            i18n.set_language(language)
            window = self.open()
            for button in window.tab_buttons.values():
                bold = window.theme.bold.measure(button.cget("text"))
                self.assertGreaterEqual(button.winfo_width(), bold + 2 * window.theme.px(8), msg=button.cget("text"))
            window.close()

    def test_writing_one(self):
        window = self.open()
        self.key(window, "<Control-n>", window.search_entry)
        pump(window.root, lambda: window.prompt is not None)
        self.assertEqual(self.keys.entries, {}, "a key for somebody who has saved nothing yet")
        self.assertIs(window.root.focus_get(), window.text_field)
        self.key(window, "<Control-Return>")
        pump(window.root, lambda: window.page_note.cget("text") == i18n.t("snippet_error.empty"))
        window.text_field.insert("1.0", "dòng một\n\tdòng hai  ")
        self.key(window, "<Shift-Tab>" if sys.platform == "win32" else "<ISO_Left_Tab>", window.text_field)
        self.assertIs(window.root.focus_get(), window.title_entry)
        window.title_var.set("Hai dòng")
        self.key(window, "<Return>")  # From the title to the text; Enter there is a new line.
        self.assertIs(window.root.focus_get(), window.text_field)
        self.key(window, "<Control-Return>")
        pump(window.root, lambda: self.titles(window) == ["Hai dòng"])
        saved = self.snippets.get(window.list.items[0]["id"])
        self.assertEqual(saved, {"title": "Hai dòng", "text": "dòng một\n\tdòng hai  "})
        self.assertIsNone(window.prompt)

    def test_tab_stays_on_the_page(self):
        window = self.open(tab="snippets")
        window._edit_snippet()
        reached = []
        for _ in range(8):
            self.key(window, "<Tab>")
            reached.append(window.root.focus_get())
        self.assertNotIn(window.search_entry, reached)
        self.assertEqual(len(set(reached)), 4, "the title, the text and two buttons")

    def test_what_was_typed_is_not_lost_with_one_key(self):
        window = self.open(tab="snippets")
        window._edit_snippet()
        window.text_field.insert("1.0", "viết dở")
        self.key(window, "<Escape>")
        self.assertIsNotNone(window.prompt)
        self.assertEqual(window.page_note.cget("text"), i18n.t("snippet_unsaved"))
        self.key(window, "<Escape>")
        self.assertIsNone(window.prompt)
        window._edit_snippet(text="không sửa gì")
        window._on_close_button()
        pump(window.root, lambda: False) if not self.closed else None

    def test_order_edit_and_delete(self):
        window = self.open(snippets=SNIPPETS, tab="snippets")
        self.key(window, "<Alt-Down>", window.search_entry)
        pump(window.root, lambda: self.titles(window)[:2] == ["Báo đã gửi hàng", "Địa chỉ nhận hàng"])
        self.assertEqual(window.list.selected_item["title"], "Địa chỉ nhận hàng", "the selection goes with it")
        self.key(window, "<Alt-Up>")
        pump(window.root, lambda: self.titles(window)[0] == "Địa chỉ nhận hàng")
        self.key(window, "<Control-e>")
        pump(window.root, lambda: window.prompt is not None)
        window.title_var.set("Nhà mới")
        window._save_snippet()
        pump(window.root, lambda: self.titles(window)[0] == "Nhà mới")
        self.key(window, "<Delete>", window.search_entry)
        pump(window.root, lambda: window.prompt is not None)
        self.assertIsInstance(window.root.focus_get(), ttk.Button)
        self.key(window, "<Return>")  # The safe answer has the focus.
        self.assertEqual(len(self.snippets.snapshot()["items"]), 3)
        self.key(window, "<Delete>", window.search_entry)
        pump(window.root, lambda: window.prompt is not None)
        delete = [button for button in descendants(window.prompt) if isinstance(button, ttk.Button)][-1]
        delete.invoke()
        pump(window.root, lambda: len(window.list.items) == 2)

    def test_deleting_all_of_them(self):
        window = self.open([("trong lịch sử", "local", ())], SNIPPETS, tab="snippets")
        window.clear_button.invoke()
        pump(window.root)
        self.assertIn(i18n.t("snippets_clear_title"), [str(label.cget("text")) for label in descendants(window.prompt)
                                                       if isinstance(label, ttk.Label)])
        self.assertIsInstance(window.root.focus_get(), ttk.Button)
        self.key(window, "<Return>")  # The safe answer has the focus.
        self.assertIsNone(window.prompt)
        self.assertEqual(self.snippets.snapshot()["total"], 3)
        window.clear_button.invoke()
        [button for button in descendants(window.prompt) if isinstance(button, ttk.Button)][-1].invoke()
        pump(window.root, lambda: not window.list.items)
        self.assertTrue(window.clear_button.instate(["disabled"]))
        self.assertEqual(len(self.service.list()), 1, "the history stays")

    def test_every_button_without_a_mouse(self):
        """F6 goes round them. Tk 8.6 tells a screen reader no names, so there is nothing to give it here."""
        window = self.open([("a", "local", ())], SNIPPETS)
        pump(window.root, lambda: window.pause_button.winfo_viewable())

        def round_trip(sequence="<F6>"):
            seen = []
            self.key(window, sequence, window.search_entry)
            while window.root.focus_get() is not window.search_entry:
                seen.append(window.root.focus_get())
                self.key(window, sequence)
            return seen

        everywhere = [window.enabled_box, window.filter_buttons["all"], window.pause_button, window.clear_button]
        self.assertEqual(round_trip(), everywhere)
        self.assertEqual(round_trip("<Shift-F6>"), everywhere[::-1])
        window._show_tab("snippets")
        pump(window.root, lambda: len(window.list.items) == 3)
        self.assertEqual(round_trip(), [window.new_button, window.pause_button, window.clear_button])
        self.pause.begin()
        pump(window.root, lambda: window.pause_bar.winfo_viewable())
        self.assertEqual(round_trip(), [window.new_button, window.resume_button, window.clear_button])
        for _ in range(2):
            self.key(window, "<F6>")
        self.assertIs(window.root.focus_get(), window.resume_button)
        self.key(window, "<Return>")
        pump(window.root, lambda: not window.pause_bar.winfo_viewable())
        self.assertFalse(self.pause.active)
        self.assertIs(window.root.focus_get(), window.search_entry, "the button that had the keyboard is gone")
        window._show_tab("history")
        pump(window.root, lambda: self.titles(window) == ["a"])
        self.key(window, "<F6>", window.search_entry)
        self.key(window, "<Return>")
        pump(window.root, lambda: not self.service.enabled)
        self.assertEqual(self.copied, [], "Enter on the switch copies nothing")

    def test_using_one(self):
        window = self.open(snippets=[("Ngoặc", "{{a}} giữ nguyên"), ("Thư", LETTER)], tab="snippets")
        self.key(window, "<Return>", window.search_entry)
        pump(window.root, lambda: self.copied)
        self.assertEqual(self.copied, [("{a}} giữ nguyên", False)])
        pump(window.root, lambda: self.closed)

        window = self.open(snippets=[("Thư", LETTER)], tab="snippets")
        self.key(window, "<Return>", window.search_entry)
        pump(window.root, lambda: window.prompt is not None)
        preview = lambda: window.preview.get("1.0", "end-1c")
        self.assertIn("Chào {tên khách},", preview())
        window.fields["tên khách"].set("chị Hoa")
        self.assertIn("Chào chị Hoa,", preview())
        self.assertNotIn("{ngày}", preview())
        self.key(window, "<Return>")
        window.fields["mã đơn"].set("Đ-7")
        shown = preview()
        self.key(window, "<Return>")  # In the last field.
        pump(window.root, lambda: self.copied)
        self.assertEqual(self.copied, [(shown, False)])

    def test_what_went_wrong_is_said_and_can_be_put_right(self):
        self.keys.error = RuntimeError("locked")
        window = self.open(tab="snippets")
        self.assertTrue(window.new_button.instate(["disabled"]))
        self.keys.error = None
        window.again_button.invoke()
        pump(window.root, lambda: window.new_button.instate(["!disabled"]))
        self.assertFalse(window.again_button.winfo_viewable())

        # The store refuses only when the first one is saved: what was typed stays on the screen.
        window._edit_snippet(text="đừng mất")
        self.keys.error = RuntimeError("denied")
        window._save_snippet()
        pump(window.root, lambda: window.page_note.cget("text") == i18n.t("snippets_state_title.no_store"))
        self.assertEqual(window._written()[1], "đừng mất")
        self.keys.error = None
        window._save_snippet()
        pump(window.root, lambda: window.prompt is None and self.titles(window) == ["đừng mất"])


class TestItemMenu(HistoryWindowCase):
    def test_what_each_item_offers(self):
        window = self.open([("https://a.vn/?utm_source=x", "local", ()), ("riêng", "local", (HERE,))])
        offered = {}
        for row, item in enumerate(window.list.items):
            window.list.selected = row
            self.key(window, "<Shift-F10>", window.search_entry)
            offered[item["text"]] = self.entries(self.menus[-1])
        self.assertEqual(offered, {
            "https://a.vn/?utm_source=x": ["Copy", "Clean link…", "Save as snippet…", "Pin", "Delete"],
            "riêng": ["Copy", "Send to my other devices", "Save as snippet…", "Pin", "Delete"]})

    def test_sending_what_was_kept_here(self):
        window = self.open([("riêng", "local", (HERE,))])
        self.key(window, "<Return>", window.search_entry)
        pump(window.root, lambda: self.copied)
        self.assertEqual((self.copied, self.sent), ([("riêng", True)], []), "copying it again must not send it")
        window = self.open([("riêng", "local", (HERE,))])
        window._menu_for_selected()
        self.choose(self.menus[-1], "Send to my other devices")
        pump(window.root, lambda: self.sent == ["riêng"] and not window.list.items[0].get("here"))

        window = self.open([("riêng", "local", (HERE,))], send=False)
        window._menu_for_selected()
        self.choose(self.menus[-1], "Send to my other devices")
        pump(window.root, lambda: window.status_label.cget("text") == i18n.t("item_not_sent"))
        self.assertTrue(window.list.items[0].get("here"))

    def test_cleaning_a_link(self):
        window = self.open([(LINK, "local", ()), ("https://a.vn/?q=1", "local", ())])
        window._clean_item(window.list.items[0])
        pump(window.root, lambda: window.status_label.cget("text") == i18n.t("link_nothing"))
        window._clean_item(window.list.items[1])
        pump(window.root, lambda: window.prompt is not None)
        old, new = (field.get("1.0", "end-1c") for field in window.link_fields)
        self.assertEqual((old, new), (LINK, "https://www.example.com/san-pham/ao-khoac-gio-nam?id=20261230#danh-gia"))
        self.key(window, "<Escape>")
        self.assertFalse(self.closed)
        window._clean_item(window.list.items[1])
        pump(window.root, lambda: window.prompt is not None)
        self.key(window, "<Return>")
        pump(window.root, lambda: self.copied)
        self.assertEqual(self.copied, [(new, False)])

    def test_the_window_opened_for_a_link_goes_with_it(self):
        window = self.open(link={"old": LINK, "new": "https://a.vn", "gone": ["utm_source"]})
        pump(window.root, lambda: window.prompt is not None)
        self.key(window, "<Escape>")
        self.assertTrue(self.closed)
        self.assertEqual(self.copied, [])

    def test_from_the_history_to_the_snippets(self):
        window = self.open([("{{ mẫu }} của {tên}", "local", ()), ("x" * (MAX_TEXT_CHARS + 1), "local", ())])
        window._item_to_snippet(window.list.items[0])
        pump(window.root, lambda: window.status_label.cget("text") == i18n.t("snippet_too_long"))
        window._item_to_snippet(window.list.items[1])
        pump(window.root, lambda: window.prompt is not None)
        self.assertIs(window.root.focus_get(), window.title_entry)
        window._save_snippet()
        pump(window.root, lambda: self.titles(window) == ["{{{{ mẫu }} của {tên}"])
        window._use_snippet(window.list.items[0])
        pump(window.root, lambda: window.prompt is not None)
        self.assertEqual(window.preview.get("1.0", "end-1c"), "{{ mẫu }} của {tên}")


class TestPausing(HistoryWindowCase):
    def test_begin_and_end(self):
        window = self.open([("a", "local", ())])
        self.assertFalse(window.pause_bar.winfo_viewable())
        self.key(window, "<Control-p>", window.search_entry)
        self.assertEqual(self.entries(self.menus[-1]), ["5 minutes", "15 minutes", "30 minutes", "Until I turn it back on"])
        self.choose(self.menus[-1], "30 minutes")
        pump(window.root, lambda: window.pause_bar.winfo_viewable())
        self.assertEqual(window.pause_label.cget("text"), "Sync is paused, 30 minutes left.")
        self.assertFalse(window.pause_button.winfo_viewable())
        window._pause_ends = time.monotonic() + 20  # As time goes by, without asking the app.
        window._write_pause()
        self.assertEqual(window.pause_label.cget("text"), "Sync is paused, less than a minute left.")
        window.resume_button.invoke()
        pump(window.root, lambda: not window.pause_bar.winfo_viewable())
        self.assertFalse(self.pause.active)
        self.assertTrue(window.pause_button.winfo_viewable())

    def test_beside_the_snippets_too(self):
        window = self.open(tab="snippets")
        pump(window.root, lambda: window.pause_button.winfo_viewable())
        self.pause.begin(5)  # From the tray.
        pump(window.root, lambda: window.pause_bar.winfo_viewable())
        self.key(window, "<Control-p>", window.search_entry)
        pump(window.root, lambda: not window.pause_bar.winfo_viewable())
        self.assertEqual(window.tab, "snippets")


class TestSpeed(HistoryWindowCase):
    def test_a_thousand_items_stay_smooth(self):
        words = "Hợp đồng thuê nhà số 12 ngõ 34 Đống Đa ký ngày thời hạn hai năm kể từ ngày bàn giao tiền cọc".split()
        def fill():
            store = self.service.store()
            store._db.execute("PRAGMA synchronous = OFF")
            for number in range(1000):
                store.add_text(f"{number} " + " ".join(words[number % 7:] * (1 + number % 40)))
        window = self.open(prepare=fill)
        self.panel._get_ready()
        self.assertEqual(len(window.list.items), 1000)

        def timed(action, *until):
            started = time.perf_counter()
            action()
            pump(window.root, *until) if until else window.root.update_idletasks()
            return (time.perf_counter() - started) * 1000

        scrolls = [timed(lambda: window.list.scroll_rows(3)) for _ in range(40)]
        searches = [timed(lambda text=text: window.search_var.set(text),
                          lambda: window._shown_query == text and window._search_timer is None)
                    for text in ("h", "ho", "hop", "hop d", "hop dong", "999", "")]
        listing = timed(lambda: self.service.list("hop dong"))
        print(f"\n1,000 items: scroll {sorted(scrolls)[20]:.1f} ms, at most {max(scrolls):.1f}; from a letter to its "
              f"result {[round(search) for search in searches]} ms, of which {listing:.0f} in the store")
        self.assertLess(sorted(scrolls)[20], 30)
        self.assertLess(sorted(searches)[3], 150)


class TestPrograms(WindowCase):
    def open(self, *rules, running=()):
        from gui.programs_window import ProgramsWindow

        self.config = Config(file_name=os.path.join(self.folder, "DATA"))
        self.rules = ProgramRules(self.config)
        for name, keep in rules:
            self.rules.set(name, keep)
        panel = ProgramsPanel(self.rules, running=lambda: list(running))
        app_end, window_end = multiprocessing.Pipe()
        process = mock.Mock()
        panel._process, panel._connection = process, app_end
        threading.Thread(target=panel._serve, args=(process, app_end), daemon=True).start()
        window = ProgramsWindow(window_end, tk.Tk())
        self.addCleanup(window.close)
        pump(window.root, lambda: window.rules is not None and bool(window._running) == bool(running))
        return window

    def test_looks(self):
        running = [{"name": "chrome.exe", "title": "Google Chrome"}, {"name": "notepad.exe", "title": ""}]
        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open(running=running)
            self.inspect(window.root, f"programs-empty-{name}", window.theme)
            window.close()
            window = self.open(("KeePassXC.exe", False), ("1Password.exe", True), ("Bitwarden.exe", True), running=running)
            window.name_var.set("Google Chrome (chrome.exe)")
            self.inspect(window.root, f"programs-{name}", window.theme)
            window.close()

    def test_adding_changing_and_removing(self):
        window = self.open(running=[{"name": "chrome.exe", "title": "Google Chrome"}])
        window.name_var.set("Google Chrome (chrome.exe)")
        window._on_return()
        pump(window.root, lambda: len(window.rows) == 1)
        self.assertEqual(self.rules.list(), [{"name": "chrome.exe", "keep": True}])
        window.name_var.set(r'"C:\Program Files\KeePass\KeePass.exe" ')
        window.add_button.invoke()
        pump(window.root, lambda: len(window.rows) == 2)
        name, _, box, remove = window.rows[1]
        self.assertEqual(name, "KeePass.exe")
        box.invoke()
        pump(window.root, lambda: self.rules.rule_for("keepass.EXE") == "nothing")
        window.rows[0][3].invoke()
        pump(window.root, lambda: len(window.rows) == 1)
        self.assertEqual(Config(file_name=self.config.file_name).load(), True)
        self.assertEqual(self.rules.list(), [{"name": "KeePass.exe", "keep": False}])


if __name__ == "__main__":
    unittest.main()
