"""The filter, undo and what may be sensitive, in the real history window."""
import sys
import time
import unittest
from unittest import mock

import v1_support

v1_support.ensure_crypto()

import i18n  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from gui.history_parts import DOTS  # noqa: E402
from history.store import HERE, MAX_ITEMS, REMOTE  # noqa: E402
import test_v1_ui_group1  # noqa: E402
from test_v1_ui import LOOKS, pump  # noqa: E402
from test_v1_ui_group1 import FakeReader, HistoryWindowCase  # noqa: E402
from utils import sensitive  # noqa: E402

CODE = "Mã OTP của bạn là 482913. Không chia sẻ mã này cho bất kỳ ai, kể cả nhân viên ngân hàng."
CARD = "4242 4242 4242 4242"  # Published for tests.
UNDO = "<Command-z>" if sys.platform == "darwin" else "<Control-z>"
LINK = "https://example.com/san-pham?id=5"
LONG_LINK = "https://example.com/" + "a/" * 400
MIXED = [
    (LINK, "local", ()), (LONG_LINK, "local", ()), (LONG_LINK + " xem nhé", "local", ()),
    ("Mai 9 giờ họp ở phòng 302 nhé", REMOTE, ()), (CARD, "local", (HERE,)), (CODE, REMOTE, ()),
]


class Group5Case(HistoryWindowCase):
    def open(self, history=(), image=False, **options):
        """Judged as in the app: there the history is opened before the first copy is added."""
        def prepare():
            self.service.start()
            store = self.service.store()
            if image:
                picture = Image.new("RGB", (900, 600), "white")
                ImageDraw.Draw(picture).rectangle((80, 80, 700, 400), fill=(60, 110, 190))
                store.add_image(picture)
            for text, source, marks in history:
                store.add_text(text, source, marks)

        window = super().open(prepare=prepare, **options)
        self.assertEqual(len(window.list.items), len(history) + image)
        return window

    def row(self, window, text):
        return next(item for item in window.list.items if text in item["text"])

    def secret(self, window, kind="otp"):
        return next(item for item in window.list.items if item.get("secret") == kind)

    def on_screen(self, window):
        window.root.update()
        return " | ".join(text for text, *_ in window.list.shown)

    def wait(self, window, condition):
        pump(window.root, condition)


class TestLooks(Group5Case):
    def test_looks(self):
        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open(MIXED, image=True)
            window.list.select(self.secret(window)["id"])
            self.inspect(window.root, f"g5-list-{name}", window.theme)
            window._reveal(self.secret(window))
            self.wait(window, lambda: window._revealed)
            self.service.set_pinned(self.secret(window, "card")["id"], True)
            self.wait(window, lambda: self.secret(window, "card")["pinned"])
            self.inspect(window.root, f"g5-revealed-{name}", window.theme)

            window._set_filter("image")
            window.filter_buttons["image"].focus_set()
            window._delete(window.list.items[0])
            self.wait(window, lambda: window.filter_off_button.winfo_viewable() and window.undo_bar.winfo_viewable())
            self.inspect(window.root, f"g5-none-{name}", window.theme)
            window.root.geometry(f"{window.theme.px(400)}x{window.theme.px(360)}")
            self.inspect(window.root, f"g5-none-small-{name}", window.theme)
            button = window.filter_off_button
            self.assertTrue(0 < button.winfo_y() < window.list.winfo_height() - button.winfo_height())
            window._set_filter("all")
            self.inspect(window.root, f"g5-deleted-small-{name}", window.theme)
            window.close()

    @unittest.skipIf(sys.platform in ("win32", "darwin"), "They keep the thread while a menu is open")
    def test_menu(self):
        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open(MIXED)
            del window._pop_up
            window.list.select(self.secret(window)["id"])
            window._menu_for_selected()
            self.photograph_menu(window, f"g5-menu-{name}")
            window._menu.unpost()
            window.close()

    def photograph_menu(self, window, name):
        test_v1_ui_group1.TestLooks.photograph_menu(self, window, name)

    def test_settings(self):
        from gui.login import LoginForm

        for language, dark in LOOKS:
            name = self.look(language, dark)
            window = self.open()
            window.close()
            form = LoginForm(self.config)
            self.addCleanup(form.destroy)
            form._toggle_extra_config()
            pump(form)
            self.inspect(form, f"g5-settings-{name}", form.theme)
            form.sensitive_box.current(1)
            form.sensitive_box.event_generate("<<ComboboxSelected>>")
            pump(form)
            self.assertEqual(sensitive.choice(self.config), sensitive.SKIP)
            self.assertEqual(form.sensitive_box.get(), i18n.t("sensitive_choice.skip"))


class TestFilter(Group5Case):
    def test_what_each_shows_together_with_the_search(self):
        self.look("vi", False)
        window = self.open(MIXED, image=True)
        self.service.set_pinned(self.row(window, "họp")["id"], True)
        self.wait(window, lambda: window.list.items[0]["pinned"])
        counts = {}
        for name in window.filter_buttons:
            window.filter_buttons[name].invoke()
            counts[name] = len(window.list.items)
            self.assertIn(i18n.tn("history_count", counts[name]), window.status_label.cget("text"))
        # A link with a word behind it is a text, also when the list has room for less than the link.
        self.assertEqual(counts, {"all": 7, "text": 4, "link": 2, "image": 1, "pinned": 1})
        window._set_filter("link")
        window.search_var.set("san pham")
        self.wait(window, lambda: self.titles(window) == [LINK])
        window.search_var.set("hop")
        self.wait(window, lambda: not window.list.items)
        self.assertIn("“Link”", window.list.message[1])
        self.assertTrue(window.clear_button.instate(["!disabled"]))
        window.filter_off_button.invoke()
        self.assertEqual(len(window.list.items), 1)
        self.assertFalse(window.filter_off_button.winfo_manager())

    def test_keyboard(self):
        self.look("en", False)
        window = self.open(MIXED, image=True)
        self.key(window, "<Alt-Right>", window.search_entry)
        self.assertEqual(window.filter, "text")
        self.assertIs(window.root.focus_get(), window.search_entry, "one can go on typing")
        self.key(window, "<Alt-Left>")
        self.key(window, "<Alt-Left>")
        self.assertEqual(window.filter, "pinned")
        self.assertIn("“Pinned”", self.on_screen(window))
        for _ in range(2):
            self.key(window, "<F6>")
        self.assertIs(window.root.focus_get(), window.filter_buttons["pinned"])
        self.key(window, "<Right>")
        self.key(window, "<Right>")
        self.assertIs(window.root.focus_get(), window.filter_buttons["text"])
        self.assertEqual(window.filter, "text")
        self.key(window, "<Left>")
        self.assertEqual(window.filter, "all")
        window._set_filter("pinned")
        for _ in range(3):
            self.key(window, "<F6>", window.search_entry if _ == 0 else None)
        self.assertIs(window.root.focus_get(), window.filter_off_button)
        self.key(window, "<Return>")
        self.assertEqual((window.filter, len(window.list.items)), ("all", 7))
        self.assertIs(window.root.focus_get(), window.search_entry)
        self.assertEqual(self.copied, [])

    def test_it_stays_over_the_other_tab_and_new_copies(self):
        window = self.open(MIXED)
        window._set_filter("link")
        window._show_tab("snippets")
        self.wait(window, lambda: not window.list.items)
        self.assertFalse(window.filter_row.winfo_viewable())
        self.assertFalse(window.filter_off_button.winfo_manager())
        window._show_tab("history")
        self.wait(window, lambda: len(window.list.items) == 2)
        self.service.record("text", "https://example.com/moi")
        self.service.record("text", "chữ mới")
        self.wait(window, lambda: self.titles(window)[0] == "https://example.com/moi")
        self.assertEqual(len(window.list.items), 3)


class TestUndo(Group5Case):
    def test_back_to_its_place_with_pin_and_marks(self):
        self.look("vi", False)
        window = self.open([("một", "local", ()), ("hai", REMOTE, (HERE,)), ("ba", "local", ())])
        self.service.set_pinned(self.row(window, "một")["id"], True)
        self.wait(window, lambda: self.titles(window) == ["một", "ba", "hai"])
        before = self.service.list()
        for text in ("hai", "một"):
            window.list.select(self.row(window, text)["id"])
            self.key(window, "<Delete>", window.search_entry)
            self.wait(window, lambda: text not in self.titles(window))
        self.assertEqual(self.titles(window), ["ba"])
        self.assertTrue(window.undo_bar.winfo_viewable())
        self.key(window, UNDO)
        self.wait(window, lambda: self.titles(window) == ["một", "ba"])
        self.wait(window, lambda: window.list.selected_item["text"] == "một")
        self.assertTrue(window.undo_bar.winfo_viewable(), "the one before can come back too")
        window.undo_button.invoke()
        self.wait(window, lambda: len(window.list.items) == 3)
        self.wait(window, lambda: not window.undo_bar.winfo_viewable())
        self.assertEqual(self.service.list(), before)
        self.key(window, UNDO)
        self.assertEqual(self.service.list(), before, "nothing is left to undo")

    def test_the_next_key_is_for_the_list_without_it(self):
        """Delete and then Enter, or Delete twice, faster than the list comes back."""
        window = self.open([("một", "local", ()), ("hai", "local", ()), ("ba", "local", ()), ("bốn", "local", ())])
        for sequence in ("<Delete>", "<Delete>", "<Return>"):
            window.search_entry.focus_force()
            window.search_entry.event_generate(sequence)
        self.wait(window, lambda: self.copied)
        self.assertEqual(self.copied, [("hai", False)])
        self.assertEqual([item["text"] for item in self.service.list()], ["hai", "một"])

    def test_one_that_is_deleted_is_not_copied_any_more(self):
        window = self.open([("một", "local", ()), ("hai", "local", ())])
        deleted = window.list.items[0]
        self.assertTrue(self.service.delete_later(deleted["id"]))
        for operation in ("copy", "send", "text", "link"):
            self.assertFalse(self.panel._answer({"op": operation, "id": deleted["id"]}), operation)
        self.assertEqual((self.copied, self.sent), ([], []))
        self.service.undo()
        self.assertEqual(self.service.get(deleted["id"]), ("text", "hai"))

    def test_after_its_time_and_after_the_window(self):
        window = self.open([("một", "local", ()), ("hai", "local", ())])
        store = self.service.store()
        first = self.row(window, "một")["id"]
        store.delete_later(first, seconds=1)
        self.service._wake()
        window.refresh()
        self.wait(window, lambda: window.undo_bar.winfo_viewable())
        self.assertIsNotNone(store.get(first))
        self.wait(window, lambda: not window.undo_bar.winfo_viewable())
        self.wait(window, lambda: store.get(first) is None)
        second = self.row(window, "hai")["id"]
        window._delete(window.list.items[0])
        self.wait(window, lambda: not window.list.items)
        self.assertIsNotNone(store.get(second))
        window.close()
        deadline = time.monotonic() + 5
        while store.get(second) is not None:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.01)

    def test_clear_all_has_no_undo(self):
        window = self.open([("một", "local", ()), ("hai", "local", ())])
        window._delete(window.list.items[0])
        self.wait(window, lambda: window.undo_bar.winfo_viewable())
        window._clear()
        self.wait(window, lambda: not window.list.items)
        self.assertFalse(window.undo_bar.winfo_viewable())
        self.assertIsNone(self.service.undo())


class TestSensitive(Group5Case):
    def test_never_on_the_screen_until_asked_and_only_in_this_window(self):
        self.look("vi", False)
        window = self.open(MIXED)
        # Without the ids: those are long random numbers, and one held 4242.
        known = self.on_screen(window) + repr([value for item in window._found for value in item.values() if isinstance(value, str)])
        self.assertNotIn("482913", known)
        self.assertNotIn("4242", known)
        self.assertIn("Có thể là mã OTP", self.on_screen(window))
        self.assertIn(DOTS, self.on_screen(window))
        window.search_var.set("482913")
        self.wait(window, lambda: not window.list.items)
        window.search_var.set("ma otp")  # What the row says can be found.
        self.wait(window, lambda: len(window.list.items) == 1)
        window._menu_for_selected()
        self.choose(self.menus[-1], "Hiện")
        self.wait(window, lambda: "482913" in self.on_screen(window))
        window._menu_for_selected()
        self.choose(self.menus[-1], "Ẩn lại")
        self.assertNotIn("482913", self.on_screen(window))
        window._reveal(self.secret(window))
        self.wait(window, lambda: window._revealed)
        window.search_var.set("")
        self.wait(window, lambda: len(window.list.items) == len(MIXED))
        self.assertTrue(window._revealed)
        window._copy(self.secret(window))
        self.wait(window, lambda: self.copied)
        self.assertEqual(self.copied, [(CODE, False)])
        self.service.delete(self.secret(window)["id"])
        self.wait(window, lambda: not window._revealed)

    def test_a_deletion_that_fails_is_said(self):
        window = self.open(MIXED)
        with mock.patch.object(self.service, "delete_later", side_effect=OSError("disk full")):
            window._delete(window.list.items[0])
            self.wait(window, lambda: window.status_label.cget("text") == i18n.t("history_clear_failed"))
        self.assertEqual(len(window.list.items), len(MIXED))

    def test_marked_by_mistake(self):
        self.look("vi", False)
        window = self.open(MIXED)
        window.list.select(self.secret(window)["id"])
        window._menu_for_selected()
        self.assertNotIn("Lưu thành mẫu câu…", self.entries(self.menus[-1]))
        self.choose(self.menus[-1], "Không phải nội dung nhạy cảm")
        self.wait(window, lambda: CODE in self.titles(window))
        self.assertEqual(window.status_label.cget("text"), "Từ giờ mục này như mọi mục khác.")
        window._menu_for_selected()
        entries = self.entries(self.menus[-1])
        self.assertIn("Lưu thành mẫu câu…", entries)
        self.assertNotIn("Hiện", entries)
        self.service.record("text", CODE)
        self.service.flush()
        self.wait(window, lambda: self.titles(window)[0] == CODE)

    def test_the_choice_reaches_an_open_window(self):
        window = self.open(MIXED)
        self.assertTrue(self.service.set_sensitive_choice(sensitive.NORMAL))
        self.wait(window, lambda: CODE in self.titles(window) and CARD in self.titles(window))

    def test_text_read_from_an_image_is_not_kept_when_it_may_be_sensitive(self):
        window = self.open([], image=True)
        self.panel.reader = reader = FakeReader(text=f"Số thẻ {CARD}")
        reader.go_on.set()
        window._read_image(window.list.items[0])
        self.wait(window, lambda: window._reading is None)
        self.assertIn(CARD, window.read_field.get("1.0", "end"), "the person asked for it")
        window._close_prompt()
        window.refresh()
        pump(window.root)
        self.assertNotIn("4242", self.on_screen(window) + repr(window._found))
        self.assertEqual(self.service.list("4242"), [])


class TestSpeed(Group5Case):
    def test_a_full_list(self):
        """docs/v1/GROUP1.md, section 6. The limits are for the test machines; here they are only kept in sight."""
        history = []
        for number in range(MAX_ITEMS):
            history.append((CODE.replace("482913", f"{100000 + number}") if number % 20 == 0 else
                            f"https://example.com/{number}?x={'y' * 80}" if number % 3 == 0 else
                            f"mục số {number} " + "chữ thường ngày " * 12, "local", ()))
        window = self.open(history)
        self.service.keep_ready(True)
        self.service.list("x")
        times = {}

        def measure(name, act, done):
            began = time.perf_counter()
            act()
            while not done():
                window.root.update()
                self.assertLess(time.perf_counter() - began, 10, name)
            window.root.update_idletasks()
            times[name] = round((time.perf_counter() - began) * 1000)

        measure("filter", lambda: window._set_filter("link"), lambda: len(window.list.items) == 317)
        measure("filter and search", lambda: window.search_var.set("example.com/99"),
                lambda: 0 < len(window.list.items) < 20)
        measure("search", lambda: window._set_filter("all") or window.search_var.set("muc so 98"),
                lambda: self.titles(window) and "mục số 98" in self.titles(window)[-1])
        window.search_var.set("")
        self.wait(window, lambda: len(window.list.items) == MAX_ITEMS)
        gone = window.list.items[3]["id"]
        measure("delete", lambda: window._delete(window.list.items[3]), lambda: len(window.list.items) == MAX_ITEMS - 1)
        measure("undo", window._undo, lambda: len(window.list.items) == MAX_ITEMS)
        self.assertEqual(window.list.items[3]["id"], gone)
        began = time.perf_counter()
        self.service.store().use_judge(sensitive.kind_of)
        times["look at the marks when the app starts"] = round((time.perf_counter() - began) * 1000)
        print("\n[speed, ms]", times)
        self.assertLess(max(times.values()), 1000)


if __name__ == "__main__":
    unittest.main()
