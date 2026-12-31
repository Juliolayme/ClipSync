"""Getting the text from an image: the picture, the order of the text, the other process and the history."""
import io
import multiprocessing
import os
import threading
import time
import unittest
from unittest import mock

import v1_support

v1_support.ensure_crypto()

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from history.panel import HistoryPanel  # noqa: E402
from history.present import item_title  # noqa: E402
from history.store import HERE, PREVIEW_CHARS, HistoryStore  # noqa: E402
from ocr import layout, picture, reading, service  # noqa: E402
from test_v1_history import KEY, ServiceCase, encoded, lying_photo  # noqa: E402

TEXT = ("Hóa đơn tiền điện tháng 12", "Người nhận: Nguyễn Thị Hồng Phượng", "Số tiền: 1.250.000 đồng")


def need_tesseract():
    if not service.is_available():
        if v1_support.REAL_DEPS:
            raise AssertionError("tesserocr or its language file is missing")
        raise unittest.SkipTest("needs tesserocr")


def letters(size):
    """A font with Vietnamese letters, or a skip."""
    for path in ("C:/Windows/Fonts/segoeui.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    if v1_support.REAL_DEPS:
        raise AssertionError("no font with Vietnamese letters")
    raise unittest.SkipTest("needs a font with Vietnamese letters")


def written(lines=TEXT, size=15, paper=(255, 255, 255), ink=(30, 30, 30), width=460):
    image = Image.new("RGB", (width, 2 * size + round(2.2 * size) * len(lines)), paper)
    for row, line in enumerate(lines):
        ImageDraw.Draw(image).text((20, size + round(2.2 * size) * row), line, font=letters(size), fill=ink)
    return image


class TestPicture(unittest.TestCase):
    def test_nothing_on_it(self):
        for image in (Image.new("RGB", (1, 1)), Image.new("RGB", (4000, 1), "red"), Image.new("L", (300, 200), 128),
                      Image.new("RGBA", (300, 200), (0, 0, 0, 0)), Image.new("1", (64, 64)),
                      Image.new("P", (40, 40)), Image.new("CMYK", (90, 90))):
            self.assertIsNone(picture.prepare(image), image.mode)

    def test_dark_on_white_whatever_it_was(self):
        for paper, ink in (((255, 255, 255), (0, 0, 0)), ((20, 20, 22), (230, 230, 230)), ((0, 120, 240), (255,) * 3)):
            image = Image.new("RGB", (400, 200), paper)
            ImageDraw.Draw(image).rectangle((100, 90, 180, 94), fill=ink)
            for one_surface in (False, True):
                ready = picture.on_white(picture.flatten(image), one_surface)
                self.assertEqual((ready.getpixel((20, 20)), ready.getpixel((140, 92))), (255, 0), paper)

    def test_see_through_is_white(self):
        image = Image.new("RGBA", (300, 100), (0, 0, 0, 0))
        ImageDraw.Draw(image).rectangle((100, 40, 180, 50), fill=(0, 0, 0, 255))
        self.assertEqual(picture.flatten(image).getpixel((5, 5)), 255)
        self.assertIsNotNone(picture.prepare(image))
        for mode in ("RGBA", "LA"):  # White letters for a dark page.
            image = Image.new("RGBA", (300, 100), (0, 0, 0, 0))
            ImageDraw.Draw(image).rectangle((100, 40, 180, 50), fill=(255, 255, 255, 255))
            self.assertIsNotNone(picture.prepare(image.convert(mode)), mode)

    def test_a_little_text_on_a_large_screen_is_seen(self):
        image = Image.new("RGB", (3840, 2160), "white")
        ImageDraw.Draw(image).rectangle((100, 100, 140, 103), fill=(40, 40, 40))
        self.assertIsNotNone(picture.prepare(image))

    def test_size(self):
        self.assertEqual(picture.scale_for(400, 300), 3)
        self.assertEqual(picture.scale_for(1920, 1080), 1.5)
        for size in ((3840, 2160), (4000, 3000), (8000, 8000), (130, 12_000), (22_500, 60)):
            scale = picture.scale_for(*size)
            self.assertLessEqual(max(size) * scale, 32_767)
            self.assertLessEqual(size[0] * size[1] * scale * scale, picture.MAX_PIXELS * 1.001)

    def test_a_photo_that_lies_on_its_side_is_turned(self):
        with Image.open(io.BytesIO(lying_photo())) as photo:
            self.assertEqual(photo.size, (20, 60))
            ready = picture.prepare(photo, one_surface=True)
        self.assertGreater(ready.width, 1.5 * ready.height)

    def test_slant_is_undone(self):
        image = Image.new("L", (900, 500), 255)
        for row in range(8):
            ImageDraw.Draw(image).rectangle((120, 80 + 45 * row, 780, 92 + 45 * row), fill=0)
        self.assertEqual(picture.slant(image), 0)
        for angle in (-9, 4):
            turned = image.rotate(angle, Image.BICUBIC, fillcolor=255)
            self.assertAlmostEqual(picture.slant(turned), -angle, delta=0.4)


class TestLayout(unittest.TestCase):
    """Boxes of 20 high, on rows 30 apart."""

    @staticmethod
    def piece(left, row, text, width=None, top=0):
        return layout.Piece(left, row * 30 + top, left + (width or 10 * len(text)), row * 30 + top + 20, text)

    def test_nothing(self):
        self.assertEqual(layout.as_text([]), "")

    def test_a_line_is_cut_at_a_wide_gap_only(self):
        words = [("Bút", (0, 0, 30, 20)), ("bi", (38, 0, 55, 20)), ("4.500", (300, 2, 350, 18))]
        self.assertEqual([piece.text for piece in layout.pieces(words)], ["Bút bi", "4.500"])

    def test_a_list_beside_a_page_is_read_first(self):
        found = [self.piece(0, row, f"Thư mục {row}") for row in range(5)]
        found += [self.piece(300, row, f"Dòng thứ {row} của một bài viết khá dài") for row in range(8)]
        lines = layout.as_text(found).splitlines()
        self.assertEqual(lines[:5], [f"Thư mục {row}" for row in range(5)])
        self.assertEqual(lines[-1], "Dòng thứ 7 của một bài viết khá dài")

    def test_amounts_stay_with_their_goods(self):
        found = [self.piece(160, 0, "TIỆM TRÀ"), self.piece(100, 5, "Cảm ơn và hẹn gặp lại quý khách")]
        for row, (what, count, price) in enumerate((("Trà sen", "2", "58.000"), ("Bánh", "1", "9.000")), 1):
            found += [self.piece(0, row, what), self.piece(200, row, count), self.piece(420, row, price, top=2)]
        found += [self.piece(0, 3, "Cộng"), self.piece(420, 3, "67.000")]
        self.assertEqual([line for line in layout.as_text(found).splitlines() if line], [
            "TIỆM TRÀ", "Trà sen 2 58.000", "Bánh 1 9.000", "Cộng 67.000", "Cảm ơn và hẹn gặp lại quý khách"])

    def test_a_form_keeps_what_was_filled_in_on_its_row(self):
        form = (("Họ tên", "Nguyễn Văn An"), ("Địa chỉ", "Đà Nẵng"), ("Nghề nghiệp", "Giáo viên"))
        found = [self.piece(place, row, text) for row, cells in enumerate(form) for place, text in zip((0, 300), cells)]
        self.assertEqual(layout.as_text(found).splitlines(), [" ".join(cells) for cells in form])

    def test_a_conversation_keeps_its_order(self):
        found = [self.piece(0, 0, "Alo"), self.piece(400, 1, "Ừ"), self.piece(0, 2, "Đi chưa"), self.piece(400, 3, "Rồi")]
        self.assertEqual([line for line in layout.as_text(found).splitlines() if line], ["Alo", "Ừ", "Đi chưa", "Rồi"])

    def test_a_title_over_two_columns(self):
        found = [self.piece(100, 0, "Tiêu đề chạy ngang qua cả hai cột báo", top=-40)]
        for row in range(4):
            found += [self.piece(0, row, f"trái {row} thêm vài chữ nữa"),
                      self.piece(300, row, f"phải {row} thêm vài chữ nữa")]
        lines = [line for line in layout.as_text(found).splitlines() if line]
        self.assertEqual([line.split()[0] for line in lines], ["Tiêu"] + ["trái"] * 4 + ["phải"] * 4)

    def test_very_many_rows(self):
        found = [self.piece(0, row, f"dòng {row}") for row in range(3000)]
        started = time.monotonic()
        self.assertEqual(len(layout.as_text(found).splitlines()), 3000)
        self.assertLess(time.monotonic() - started, 10)


class TestWords(unittest.TestCase):
    def kept(self, *words):
        return [word[0] for word in reading._without_marks([(text, sure, None) for text, sure in words])]

    def test_marks_at_the_ends_go(self):
        self.assertEqual(self.kept(("‘", 20), ("Dạ", 96), ("-", 30), ("vâng", 95), ("|", 40)), ["Dạ", "-", "vâng"])
        self.assertEqual(self.kept(("“Dạ”", 90), ("!", 95)), ["“Dạ”", "!"])

    def test_corners_and_icons_go_but_short_answers_stay(self):
        for corner in ([("N", 67), ("⁄", 92)], [("7", 52), ("`", 83)], [("~", 99)], [("Ñ!ạ", 10), ("xzy", 5)]):
            self.assertEqual(self.kept(*corner), [])
        self.assertEqual(self.kept(("Ừ", 95)), ["Ừ"])
        self.assertEqual(self.kept(("12", 91)), ["12"])


class TestSecondLook(unittest.TestCase):
    def test_only_what_can_be_text(self):
        def piece(text, height):
            return layout.Piece(0, 0, 50, height, text)

        found = [piece("Cho rau vào sau cùng", 40), piece("tắt bếp", 38)]
        more = [piece("4", 7), piece("z ` `", 30), piece("M", 30), piece("12", 26), piece("8", 26), piece("thêm chữ", 40)]
        self.assertEqual([one.text for one in reading._worth_adding(more, found)], ["12", "8", "thêm chữ"])


    def test_marks_are_not_a_line_of_their_own(self):
        lines = [layout.Piece(0, 0, 90, height, text) for text, height in (
            ("Cho rau vào sau cùng", 40), ("z ` ` 4 4", 9), ("tắt bếp", 38), ("12", 25))]
        self.assertEqual([piece.text for piece in reading._without_specks(lines)],
                         ["Cho rau vào sau cùng", "tắt bếp", "12"])
        self.assertEqual(reading._without_specks([]), [])


class TestTesseract(unittest.TestCase):
    """The real thing, on pictures drawn here. docs/v1/ocr_trial measures it on many more."""

    def setUp(self):
        need_tesseract()

    def test_light_dark_and_large(self):
        for options in ({}, {"paper": (30, 30, 32), "ink": (225, 225, 228)}, {"size": 44, "width": 1100}):
            self.assertEqual(reading.read_picture(written(**options)).splitlines(), list(TEXT), options)

    def test_a_headline_cut_out_of_a_screen(self):
        self.assertEqual(reading.read_picture(written(["GIẢM GIÁ LỚN"], size=90, width=900)), "GIẢM GIÁ LỚN")

    def test_no_number_of_a_table_goes_missing(self):
        rows = (("Mặt hàng", "Số lượng", "Đơn giá"), ("Gạo thơm túi 5 kg", "12", "145.000"),
                ("Bột giặt túi 3 kg", "8", "119.000"), ("Dầu ăn can 5 lít", "6", "265.000"))
        for size in (12, 13, 15, 18):
            image = Image.new("RGB", (size * 46, size * 11), "white")
            for row, cells in enumerate(rows):
                for right, cell in zip((None, size * 32, size * 44), cells):
                    left = size * 2 if right is None else right - letters(size).getlength(cell)
                    ImageDraw.Draw(image).text((left, size * (2 * row + 1.5)), cell, font=letters(size), fill=(30, 30, 30))
            text = reading.read_picture(image)
            for row in rows[1:]:
                self.assertIn(" ".join(row), text, size)

    def test_a_few_short_words(self):
        for size in (15, 22):
            words = reading.read_picture(written(["Chi", "VND", "Hủy", "Lưu", "12"], size=size)).split()
            self.assertGreaterEqual(len({"Chi", "VND", "Lưu", "12"} & set(words)), 3, words)

    def test_a_very_long_screenshot(self):
        lines = [f"Dòng thứ {row} của trang rất dài" for row in range(330)]
        text = reading.read_picture(written(lines))
        self.assertIn("Dòng thứ 5 của", text)
        self.assertIn("Dòng thứ 329 của", text)

    def test_grain_is_not_text(self):
        self.assertEqual(reading.read_picture(Image.effect_noise((400, 300), 50)), "")

    def test_nothing_to_read(self):
        self.assertEqual(reading.read_picture(Image.new("RGB", (500, 300), "white")), "")


# Stand-ins for the other process.

def _answers(connection):
    connection.recv_bytes()
    connection.send("chữ")


def _fails(connection):
    raise MemoryError("not for a window or a log")


def _dies(connection):
    os._exit(3)


def _dies_after_reading(connection):
    connection.recv_bytes()
    os._exit(3)


def _never_answers(connection):
    connection.recv_bytes()
    time.sleep(60)


def _never_listens(connection):
    time.sleep(60)


class TestReader(unittest.TestCase):
    def test_what_can_happen(self):
        large = bytes(8 * 1024 * 1024)
        for work, limit, state in (
                (_answers, 30, (service.DONE, "chữ")), (_dies, 30, (service.FAILED, "")),
                (_fails, 30, (service.FAILED, "")),
                (_dies_after_reading, 30, (service.FAILED, "")), (_never_answers, 2, (service.SLOW, "")),
                (_never_listens, 2, (service.SLOW, ""))):
            reader = service.PictureReader(work, limit)
            self.assertEqual(reader.read(large), state, work.__name__)
            self.assertIsNone(reader._job)

    def test_a_damaged_picture_and_a_real_one(self):
        need_tesseract()
        reader = service.PictureReader()
        self.assertEqual(reader.read(b"not a picture"), (service.FAILED, ""))
        state, text = reader.read(encoded(written()))
        self.assertEqual((state, text.splitlines()), (service.DONE, list(TEXT)))

    def read_in_background(self, reader, results):
        thread = threading.Thread(target=lambda: results.append(reader.read(b"x")), daemon=True)
        thread.start()
        deadline = time.monotonic() + 20
        while (reader._job is None or reader._job.process is None) and time.monotonic() < deadline:
            time.sleep(0.01)
        return thread

    def test_stopping_and_starting_another(self):
        reader, results = service.PictureReader(_never_answers), []
        first = self.read_in_background(reader, results)
        process = reader._job.process
        reader.stop()
        first.join(20)
        self.assertEqual(results, [(service.STOPPED, "")])
        self.assertFalse(process.is_alive())

        second = self.read_in_background(reader, results)
        reader._work = _answers
        self.assertEqual(reader.read(b"x"), (service.DONE, "chữ"))
        second.join(20)
        self.assertEqual(results[1:], [(service.STOPPED, "")])
        reader.stop()  # Nothing is running; that is fine.

    def test_stopped_before_it_started(self):
        reader = service.PictureReader(_answers)
        job = reader.begin()
        reader.stop()
        self.assertEqual(reader.read(b"x", job), (service.STOPPED, ""))
        late, current = reader.begin(), reader.begin()
        self.assertEqual(reader.read(b"x", late), (service.STOPPED, ""), "it must not end the newer one either")
        self.assertEqual(reader.read(b"x", current), (service.DONE, "chữ"))


class FakeReader:
    def __init__(self, answer=(service.DONE, "HÓA ĐƠN\nTiền điện tháng 12"), wait=False):
        self.answer, self.read_images, self.stops = answer, [], 0
        self.go_on = threading.Event()
        if not wait:
            self.go_on.set()

    def begin(self):
        return "job"

    def read(self, content, job):
        self.read_images.append(content)
        self.go_on.wait(20)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def stop(self):
        self.stops += 1


class TestHistory(ServiceCase):
    def start(self, reader):
        self.history = self.service()
        store = self.history.store()
        self.image_id = store.add_image(encoded(Image.new("RGB", (64, 48), "red")), marks=(HERE,))
        self.text_id = store.add_text("một đoạn chữ")
        self.reader = reader
        self.copied = []
        self.panel = HistoryPanel(
            self.history, lambda kind, content, here=False: self.copied.append((content, here)), reader=reader)
        self.panel._connection, self.window = multiprocessing.Pipe()
        self.addCleanup(self.window.close)

    def ask(self, operation, **values):
        return self.panel._answer({"op": operation, "seq": 7, **values})

    def later(self):
        """What the window is told about the image. That the list changed is told too."""
        while self.window.poll(20):
            message = self.window.recv()
            if message["event"] == "read":
                return message
        self.fail("The window was told nothing")

    def test_read_then_found_by_a_search(self):
        self.start(FakeReader())
        self.assertTrue(self.ask("list")["reads_images"])
        self.assertIsNone(self.history.found_text(self.image_id))
        self.assertEqual(self.ask("read", id=self.image_id), {"state": "reading", "text": ""})
        self.assertEqual(self.later(), {
            "event": "read", "number": 7, "state": "done", "text": "HÓA ĐƠN\nTiền điện tháng 12"})
        self.assertEqual([item["id"] for item in self.history.list("hoa don dien")], [self.image_id])
        self.assertIn("HÓA ĐƠN Tiền điện", item_title(self.history.list("hoa don")[0]))
        # The second time it is there at once.
        self.assertEqual(self.ask("read", id=self.image_id)["text"], "HÓA ĐƠN\nTiền điện tháng 12")
        self.assertEqual(len(self.reader.read_images), 1)

    def test_nothing_is_read_unasked(self):
        self.start(FakeReader())
        self.ask("list", query="hoa")
        self.ask("thumbnail", id=self.image_id)
        self.ask("copy", id=self.image_id)
        self.assertEqual(self.reader.read_images, [])

    def test_only_images_that_are_there(self):
        self.start(FakeReader())
        for item_id in (self.text_id, 12345):
            self.assertEqual(self.ask("read", id=item_id), {"state": "gone", "text": ""})
            self.assertFalse(self.history.keep_found_text(item_id, "x"))
        self.assertEqual(self.reader.read_images, [])
        self.assertEqual(self.history.get(self.text_id), ("text", "một đoạn chữ"))

    def test_an_image_deleted_meanwhile_leaves_nothing(self):
        self.start(FakeReader(wait=True))
        self.ask("read", id=self.image_id)
        self.history.delete(self.image_id)
        self.reader.go_on.set()
        answer = self.later()
        self.assertEqual((answer["state"], answer["text"]), ("gone", ""))
        self.assertEqual(self.history.list("hoa don"), [])

    def test_failures_are_told_and_not_kept(self):
        for state in (service.FAILED, service.SLOW):
            self.start(FakeReader((state, "")))
            self.ask("read", id=self.image_id)
            self.assertEqual(self.later()["state"], state)
            self.assertIsNone(self.history.found_text(self.image_id))

    def test_no_text_is_an_answer_too(self):
        self.start(FakeReader((service.DONE, "")))
        self.ask("read", id=self.image_id)
        self.assertEqual(self.later()["state"], "done")
        self.assertIsNone(self.history.found_text(self.image_id), "a later version may find something")
        self.assertNotIn("·", item_title(self.history.list()[-1]))

    def test_text_of_an_image_kept_here_stays_here(self):
        self.start(FakeReader())
        self.ask("copy_text", text="đã sửa", id=self.image_id)
        self.ask("copy_text", text="mẫu câu")
        self.ask("copy_text", text="từ mục khác", id=self.text_id, here=False)
        self.history.delete(self.image_id)
        self.ask("copy_text", text="ảnh đã mất", id=self.image_id, here=True)
        self.assertEqual(self.copied, [
            ("đã sửa", True), ("mẫu câu", False), ("từ mục khác", False), ("ảnh đã mất", True)])

    def test_errors_do_not_leave_the_page_waiting(self):
        self.start(FakeReader(OSError("no more processes")))
        self.ask("read", id=self.image_id)
        self.assertEqual(self.later()["state"], "failed")
        self.start(FakeReader())
        with mock.patch.object(self.history, "keep_found_text", side_effect=OSError("disk full")):
            self.ask("read", id=self.image_id)
            answer = self.later()
        self.assertEqual((answer["state"], answer["text"][:7]), ("done", "HÓA ĐƠN"))

    def test_reading_ends_with_the_window_and_the_app(self):
        self.start(FakeReader())
        self.ask("read_stop")
        self.assertEqual(self.reader.stops, 1)
        self.panel.close()
        self.assertEqual(self.reader.stops, 2)

    def test_a_window_that_closes_ends_only_its_own_reading(self):
        self.start(FakeReader(wait=True))
        windows = []
        for number in (1, 1):
            app_end, window_end = multiprocessing.Pipe()
            thread = threading.Thread(target=self.panel._serve, args=(mock.Mock(), app_end), daemon=True)
            thread.start()
            window_end.send({"op": "read", "seq": number, "id": self.image_id})
            self.assertEqual(window_end.recv()["value"]["state"], "reading")
            windows.append((window_end, thread))
        windows[0][0].close()
        windows[0][1].join(20)
        self.assertEqual(self.reader.stops, 0)
        self.reader.go_on.set()
        self.assertTrue(windows[1][0].poll(20))
        self.assertEqual(windows[1][0].recv()["event"], "read")
        windows[1][0].close()
        windows[1][1].join(20)
        self.assertEqual(self.reader.stops, 1)

    def test_without_tesseract_it_is_not_offered(self):
        self.start(FakeReader())
        self.panel.reader = None
        self.assertFalse(self.ask("list")["reads_images"])
        self.assertEqual(self.ask("read", id=self.image_id)["state"], "gone")
        self.panel._window_closed()

    def test_saved_sealed_and_kept_by_later_changes(self):
        path = os.path.join(self.folder, "found")
        store = HistoryStore(path, KEY)
        item_id = store.add_image(encoded(Image.new("RGB", (64, 48), "red")))
        store.keep_ready(True)
        self.assertEqual(store.list("bi mat"), [])
        long_text = "Bí mật Đà Lạt " * 2000
        self.assertTrue(store.keep_found_text(item_id, long_text))
        self.assertEqual(len(store.list("bi mat")), 1)
        self.assertLessEqual(len(store.list()[0]["found"]), PREVIEW_CHARS)
        store.add_image(encoded(Image.new("RGB", (64, 48), "red")))  # Copied once more.
        store.was_sent(item_id)
        store.close()
        with open(path, "rb") as saved:
            content = saved.read()
        for secret in ("Bí mật".encode(), b"bi mat"):
            self.assertNotIn(secret, content)
        store = HistoryStore(path, KEY)
        self.assertEqual(store.found_text(item_id), long_text)
        self.assertEqual([item["id"] for item in store.list("da lat")], [item_id])
        store.delete(item_id)
        self.assertEqual(store.list("da lat"), [])
        store.close()


if __name__ == "__main__":
    unittest.main()
