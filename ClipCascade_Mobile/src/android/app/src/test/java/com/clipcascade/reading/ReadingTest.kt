package com.clipcascade.reading

import java.awt.Color
import java.awt.Font
import java.awt.Graphics2D
import java.awt.RenderingHints
import java.awt.image.BufferedImage
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test

class ReadingTest {
    private fun piece(text: String, height: Int) = Piece(Box(0, 0, 50, height), text)

    private fun kept(vararg words: Pair<String, Int>) =
        Reading.withoutMarks(words.map { (text, sure) -> Word(text, sure.toDouble(), Box(0, 0, 1, 1)) }).map { it.text }

    @Test fun marksAtTheEndsGo() {
        assertEquals(listOf("Dạ", "-", "vâng"), kept("‘" to 20, "Dạ" to 96, "-" to 30, "vâng" to 95, "|" to 40))
        assertEquals(listOf("“Dạ”", "!"), kept("“Dạ”" to 90, "!" to 95))
    }

    @Test fun cornersAndIconsGoButShortAnswersStay() {
        for (corner in listOf(arrayOf("N" to 67, "⁄" to 92), arrayOf("7" to 52, "`" to 83), arrayOf("~" to 99), arrayOf("Ñ!ạ" to 10, "xzy" to 5))) {
            assertEquals(emptyList<String>(), kept(*corner))
        }
        assertEquals(listOf("Ừ"), kept("Ừ" to 95))
        assertEquals(listOf("12"), kept("12" to 91))
    }

    @Test fun onlyWhatCanBeTextIsAdded() {
        val found = listOf(piece("Cho rau vào sau cùng", 40), piece("tắt bếp", 38))
        val more = listOf(piece("4", 7), piece("z ` `", 30), piece("M", 30), piece("12", 26), piece("8", 26), piece("thêm chữ", 40))
        assertEquals(listOf("12", "8", "thêm chữ"), Reading.worthAdding(more, found).map { it.text })
    }

    @Test fun marksAreNotALineOfTheirOwn() {
        val lines = listOf(piece("Cho rau vào sau cùng", 40), piece("z ` ` 4 4", 9), piece("tắt bếp", 38), piece("12", 25))
        assertEquals(listOf("Cho rau vào sau cùng", "tắt bếp", "12"), Reading.withoutSpecks(lines).map { it.text })
        assertEquals(emptyList<Piece>(), Reading.withoutSpecks(emptyList()))
    }

    @Test fun theAnswerOfTheLibrary() {
        assertEquals(emptyList<List<Word>>(), Tesseract.parse(""))
        assertEquals(
            listOf(listOf(Word("Hóa", 96.5, Box(1, 2, 30, 20)), Word("đơn", 91.0, Box(35, 2, 60, 21))), listOf(Word("a b", 5.0, Box(0, 40, 9, 60)))),
            Tesseract.parse("0 96500 1 2 30 20 Hóa\n1 91000 35 2 60 21 đơn\n1 0 0 0 0 0 \n0 5000 0 40 9 60 a b\n"))
    }

    /** Sees the same words whatever is on the picture, and notes what it was asked. */
    private class Finder(private val page: List<List<Word>>, private val rest: List<List<Word>> = emptyList()) : WordFinder {
        val asked = mutableListOf<Boolean>()
        override fun lines(picture: Grey, sparse: Boolean) = (if (sparse) rest else page).also { asked += sparse }
    }

    private val someBars = bars(600, 200, 255, 0, Box(50, 40, 300, 60), Box(400, 42, 440, 58))

    @Test fun whatIsLeftIsLookedAtOnceMore() {
        // Three times as large when it is read.
        val words = listOf(listOf(Word("Gạo", 95.0, Box(150, 120, 400, 180)), Word("thơm", 95.0, Box(420, 120, 900, 180))))
        val finder = Finder(words, listOf(listOf(Word("12", 96.0, Box(1200, 126, 1320, 174)))))
        assertEquals("Gạo thơm 12", Reading.read(finder, someBars))
        assertEquals(listOf(false, true), finder.asked)
        // When all of it was seen there is no second look.
        val all = Finder(listOf(words[0] + Word("12", 96.0, Box(1200, 126, 1320, 174))))
        assertEquals("Gạo thơm 12", Reading.read(all, someBars))
        assertEquals(listOf(false), all.asked)
    }

    @Test fun lettersForADarkPage() {
        // White letters on nothing: on white there is nothing to see.
        val finder = Finder(listOf(listOf(Word("chữ", 95.0, Box(150, 120, 1320, 180)))))
        val blank = bars(600, 200, 255, 0)
        assertEquals("", Reading.read(finder, blank))
        assertEquals(emptyList<Boolean>(), finder.asked)
        assertEquals("chữ", Reading.read(finder, blank) { someBars })
    }

    @Test fun whatIsSeeThrough() {
        val colours = intArrayOf(0x00000000, 0xff000000.toInt(), 0xffffffff.toInt(), 0x80ffffff.toInt(), 0xffff0000.toInt())
        for ((behind, wanted) in listOf(255 to listOf(255, 0, 255, 255, 76), 0 to listOf(0, 0, 255, 128, 76))) {
            val grey = Grey(5, 1).also { Colours.toGrey(colours, 5, it, 0, behind) }
            assertEquals(wanted, List(5) { grey[it, 0] })
        }
    }
}

/** With the library itself, where it was built for this computer. docs/v1/ocr_trial measures it on many more pictures. */
class TesseractTest {
    private val text = listOf("Hóa đơn tiền điện tháng 12", "Người nhận: Nguyễn Thị Hồng Phượng", "Số tiền: 1.250.000 đồng")

    private fun read(vararg pictures: Grey): List<String> {
        val tesseract = tesseract()
        assumeTrue("needs the library for this computer", tesseract != null)
        return tesseract!!.use { pictures.map { picture -> Reading.read(it, picture) } }
    }

    private fun drawn(width: Int, height: Int, paper: Int = 0xffffff, draw: Graphics2D.() -> Unit) =
        greyOf(BufferedImage(width, height, BufferedImage.TYPE_INT_RGB).apply {
            createGraphics().apply {
                setRenderingHint(RenderingHints.KEY_TEXT_ANTIALIASING, RenderingHints.VALUE_TEXT_ANTIALIAS_ON)
                color = Color(paper)
                fillRect(0, 0, width, height)
                draw()
                dispose()
            }
        })

    private fun written(lines: List<String> = text, size: Int = 15, width: Int = 460, paper: Int = 0xffffff, ink: Int = 0x1e1e1e) =
        drawn(width, 2 * size + size * 11 / 5 * lines.size, paper) {
            color = Color(ink)
            font = Font("DejaVu Sans", Font.PLAIN, size)
            lines.forEachIndexed { row, line -> drawString(line, 20, size * 2 + size * 11 / 5 * row) }
        }

    @Test fun lightDarkAndLarge() {
        val read = read(written(), written(paper = 0x1e1e20, ink = 0xe1e1e4), written(size = 44, width = 1100))
        for (one in read) assertEquals(text, one.lines())
    }

    @Test fun noNumberOfATableGoesMissing() {
        val rows = listOf(listOf("Mặt hàng", "Số lượng", "Đơn giá"), listOf("Gạo thơm túi 5 kg", "12", "145.000"),
            listOf("Bột giặt túi 3 kg", "8", "119.000"), listOf("Dầu ăn can 5 lít", "6", "265.000"))
        val sizes = listOf(12, 13, 15, 18)
        val read = read(*sizes.map { size ->
            drawn(size * 46, size * 11) {
                color = Color(0x1e1e1e)
                font = Font("DejaVu Sans", Font.PLAIN, size)
                rows.forEachIndexed { row, cells ->
                    val y = size * (2 * row + 1) + size * 3 / 2
                    drawString(cells[0], size * 2, y)
                    drawString(cells[1], size * 32 - fontMetrics.stringWidth(cells[1]), y)
                    drawString(cells[2], size * 44 - fontMetrics.stringWidth(cells[2]), y)
                }
            }
        }.toTypedArray())
        for ((size, one) in sizes.zip(read)) for (row in rows.drop(1)) assertTrue("$size: $one", row.joinToString(" ") in one)
    }

    @Test fun nothingToRead() {
        val random = java.util.Random(1)
        val grain = Grey(400, 300, ByteArray(120_000) { (128 + random.nextGaussian() * 50).toInt().coerceIn(0, 255).toByte() })
        assertEquals(listOf("", ""), read(bars(500, 300, 255, 0), grain))
    }

    @Test fun aVeryLongScreenshot() {
        val (read) = read(written(List(330) { "Dòng thứ $it của trang rất dài" }))
        assertTrue("Dòng thứ 5 của" in read && "Dòng thứ 329 của" in read)
    }

    @Test fun aDamagedLanguageFileIsRefused() {
        assumeTrue("needs the library for this computer", tesseract()?.close() != null)
        for (damaged in listOf(ByteArray(0), ByteArray(5000) { it.toByte() })) {
            assertTrue(runCatching { Tesseract(damaged) }.isFailure)
        }
        assertNotNull(tesseract()?.close())
    }
}
