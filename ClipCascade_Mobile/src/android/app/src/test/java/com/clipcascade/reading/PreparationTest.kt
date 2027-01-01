package com.clipcascade.reading

import java.util.zip.CRC32
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A picture of one grey with bars of another. */
internal fun bars(width: Int, height: Int, paper: Int, ink: Int, vararg boxes: Box): Grey =
    Grey(width, height).also { picture ->
        picture.levels.fill(paper.toByte())
        for (box in boxes) for (y in box.top until box.bottom) {
            picture.levels.fill(ink.toByte(), y * width + box.left, y * width + box.right)
        }
    }

class PreparationTest {
    private val pattern = Grey(97, 61, ByteArray(97 * 61) { ((it % 97).let { x -> x * x * 7 + it / 97 * 13 + x * (it / 97) }).toByte() })

    private fun sum(bytes: ByteArray) = CRC32().also { it.update(bytes) }.value

    private fun check(picture: Grey, width: Int, height: Int, sum: Long) =
        assertEquals(Triple(width, height, sum), Triple(picture.width, picture.height, sum(picture.levels)))

    /** The sums come from Pillow, with the same steps on the same picture. */
    @Test fun countsExactlyLikeTheDesktopApp() {
        check(pattern.resized(250, 140, Grey.Filter.SHARP), 250, 140, 216230898)
        check(pattern.resized(40, 33, Grey.Filter.SHARP), 40, 33, 4201519866)
        check(pattern.resized(230, 145, Grey.Filter.LINEAR), 230, 145, 2724073060)
        check(pattern.resized(31, 1, Grey.Filter.EVEN), 31, 1, 2996030894)
        check(pattern.few(19, 12), 19, 12, 3117446327)
        check(pattern.middle(15), 97, 61, 112421315)
        check(pattern.turned(7.4, whole = true, outside = 255), 105, 73, 3300792475)
        check(pattern.turned(-3.2, whole = false, outside = 0), 97, 61, 1309251267)
        // Red, green, blue and how much covers what is behind, for each point.
        val parts = IntArray(64 * 4 * 4) { (it * 37 + (it shr 3)) and 255 }
        val colours = IntArray(64 * 4) { (parts[4 * it + 3] shl 24) or (parts[4 * it] shl 16) or (parts[4 * it + 1] shl 8) or parts[4 * it + 2] }
        for ((behind, sum) in listOf(255 to 2110191861L, 0 to 2985756553L)) {
            check(Grey(64, 4).also { Colours.toGrey(colours, colours.size, it, 0, behind) }, 64, 4, sum)
        }
    }

    @Test fun aPictureIsTurnedAsTheCameraNoted() {
        val picture = Grey(3, 2, byteArrayOf(1, 2, 3, 4, 5, 6))
        for ((orientation, wanted) in mapOf(
            1 to listOf(1, 2, 3, 4, 5, 6), 2 to listOf(3, 2, 1, 6, 5, 4), 3 to listOf(6, 5, 4, 3, 2, 1),
            4 to listOf(4, 5, 6, 1, 2, 3), 5 to listOf(1, 4, 2, 5, 3, 6), 6 to listOf(4, 1, 5, 2, 6, 3),
            7 to listOf(6, 3, 5, 2, 4, 1), 8 to listOf(3, 6, 2, 5, 1, 4), 0 to listOf(1, 2, 3, 4, 5, 6))) {
            val turned = picture.upright(orientation)
            assertEquals("$orientation", if (orientation >= 5) 2 to 3 else 3 to 2, turned.width to turned.height)
            assertArrayEquals("$orientation", ByteArray(6) { wanted[it].toByte() }, turned.levels)
        }
    }

    @Test fun nothingOnIt() {
        for (picture in listOf(Grey(1, 1), bars(4000, 1, 90, 0), bars(300, 200, 128, 0), bars(1, 3000, 255, 0))) {
            for (oneSurface in listOf(false, true)) assertNull(Preparation.prepare(picture, oneSurface))
        }
    }

    @Test fun darkOnWhiteWhateverItWas() {
        for ((paper, ink) in listOf(255 to 0, 21 to 230, 100 to 255)) {
            for (oneSurface in listOf(false, true)) {
                val ready = Preparation.onWhite(bars(400, 200, paper, ink, Box(100, 90, 180, 94)), oneSurface)!!
                assertEquals("$paper", 255 to 0, ready[20, 20] to ready[140, 92])
            }
        }
    }

    @Test fun aLittleTextOnALargeScreenIsSeen() {
        assertNotNull(Preparation.prepare(bars(3840, 2160, 255, 40, Box(100, 100, 141, 104))))
    }

    @Test fun size() {
        assertEquals(3.0, Preparation.scaleFor(400, 300), 0.0)
        assertEquals(1.5, Preparation.scaleFor(1920, 1080), 0.0)
        for ((width, height) in listOf(3840 to 2160, 4000 to 3000, 8000 to 8000, 130 to 12_000, 22_500 to 60)) {
            val scale = Preparation.scaleFor(width, height)
            assertTrue("$width x $height", maxOf(width, height) * scale <= 32_767)
            assertTrue("$width x $height", width * height.toDouble() * scale * scale <= Preparation.MAX_POINTS * 1.001)
        }
    }

    @Test fun slantIsUndone() {
        val lines = bars(900, 500, 255, 0, *Array(8) { Box(120, 80 + 45 * it, 781, 93 + 45 * it) })
        assertEquals(0.0, Preparation.slant(lines), 0.0)
        for (angle in listOf(-9.0, 4.0)) {
            assertEquals(-angle, Preparation.slant(lines.turned(angle, whole = false, outside = 255)), 0.4)
        }
    }
}
