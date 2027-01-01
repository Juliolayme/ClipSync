package com.clipcascade.reading

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** Boxes of 20 high, on rows 30 apart. The same cases as in the desktop app, test_v1_reading.py. */
class LayoutTest {
    private fun piece(left: Int, row: Int, text: String, top: Int = 0) =
        Piece(Box(left, row * 30 + top, left + 10 * text.length, row * 30 + top + 20), text)

    private fun lines(found: List<Piece>) = Layout.asText(found).lines().filter { it.isNotEmpty() }

    @Test fun nothing() = assertEquals("", Layout.asText(emptyList()))

    @Test fun aLineIsCutAtAWideGapOnly() {
        val words = listOf(Word("Bút", 99.0, Box(0, 0, 30, 20)), Word("bi", 99.0, Box(38, 0, 55, 20)), Word("4.500", 99.0, Box(300, 2, 350, 18)))
        assertEquals(listOf("Bút bi", "4.500"), Layout.pieces(words).map { it.text })
    }

    @Test fun aListBesideAPageIsReadFirst() {
        val found = List(5) { piece(0, it, "Thư mục $it") } + List(8) { piece(300, it, "Dòng thứ $it của một bài viết khá dài") }
        val lines = lines(found)
        assertEquals(List(5) { "Thư mục $it" }, lines.take(5))
        assertEquals("Dòng thứ 7 của một bài viết khá dài", lines.last())
    }

    @Test fun amountsStayWithTheirGoods() {
        val found = listOf(piece(160, 0, "TIỆM TRÀ"), piece(100, 5, "Cảm ơn và hẹn gặp lại quý khách"),
            piece(0, 1, "Trà sen"), piece(200, 1, "2"), piece(420, 1, "58.000", top = 2),
            piece(0, 2, "Bánh"), piece(200, 2, "1"), piece(420, 2, "9.000", top = 2),
            piece(0, 3, "Cộng"), piece(420, 3, "67.000"))
        assertEquals(listOf("TIỆM TRÀ", "Trà sen 2 58.000", "Bánh 1 9.000", "Cộng 67.000", "Cảm ơn và hẹn gặp lại quý khách"), lines(found))
    }

    @Test fun aFormKeepsWhatWasFilledInOnItsRow() {
        val form = listOf("Họ tên" to "Nguyễn Văn An", "Địa chỉ" to "Đà Nẵng", "Nghề nghiệp" to "Giáo viên")
        val found = form.flatMapIndexed { row, (name, value) -> listOf(piece(0, row, name), piece(300, row, value)) }
        assertEquals(form.map { (name, value) -> "$name $value" }, lines(found))
    }

    @Test fun aConversationKeepsItsOrder() {
        val found = listOf(piece(0, 0, "Alo"), piece(400, 1, "Ừ"), piece(0, 2, "Đi chưa"), piece(400, 3, "Rồi"))
        assertEquals(listOf("Alo", "Ừ", "Đi chưa", "Rồi"), lines(found))
    }

    @Test fun aTitleOverTwoColumns() {
        val found = listOf(piece(100, 0, "Tiêu đề chạy ngang qua cả hai cột báo", top = -40)) +
            (0..3).flatMap { listOf(piece(0, it, "trái $it thêm vài chữ nữa"), piece(300, it, "phải $it thêm vài chữ nữa")) }
        assertEquals(listOf("Tiêu") + List(4) { "trái" } + List(4) { "phải" }, lines(found).map { it.substringBefore(' ') })
    }

    @Test fun veryManyRows() {
        val started = System.nanoTime()
        assertEquals(3000, lines(List(3000) { piece(0, it, "dòng $it") }).size)
        assertTrue((System.nanoTime() - started) / 1e9 < 10)
    }
}
