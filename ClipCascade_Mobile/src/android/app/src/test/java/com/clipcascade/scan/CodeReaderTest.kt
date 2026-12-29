package com.clipcascade.scan

import com.google.zxing.BarcodeFormat
import com.google.zxing.EncodeHintType
import com.google.zxing.MultiFormatWriter
import com.google.zxing.qrcode.decoder.ErrorCorrectionLevel
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.sin
import kotlin.random.Random
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

/** Reads camera pictures drawn here, with codes made by ZXing's own writer. */
class CodeReaderTest {
    private val link = "https://clip.example.com/link#1,yMnKy8zNzs_Q0dLT1NXW1w,AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8,192.168.1.10"
    private val reader = CodeReader()

    /** What the camera gives: brightness only, with bytes between the rows that are not part of the picture. */
    private class Frame(val width: Int, val height: Int, val pixels: FloatArray) {
        fun bytes(rowStride: Int = width): ByteArray {
            // As on a phone, the last row ends with the picture.
            val bytes = ByteArray(rowStride * (height - 1) + width) { if (it % 2 == 0) 0 else -1 }
            for (y in 0 until height) for (x in 0 until width) {
                bytes[y * rowStride + x] = pixels[y * width + x].toInt().coerceIn(0, 255).toByte()
            }
            return bytes
        }
    }

    /** A code on a white card on a grey wall, turned and as large as asked for. */
    private fun draw(text: String, module: Float, degrees: Double = 0.0, width: Int = 1280, height: Int = 720,
                     dark: Float = 30f, light: Float = 220f, mirrored: Boolean = false): Frame {
        val code = MultiFormatWriter().encode(text, BarcodeFormat.QR_CODE, 0, 0,
            mapOf(EncodeHintType.ERROR_CORRECTION to ErrorCorrectionLevel.M, EncodeHintType.MARGIN to 4, EncodeHintType.CHARACTER_SET to "UTF-8"))
        val (c, s) = Math.toRadians(degrees).let { cos(it) to sin(it) }
        val steps = 3 // points for each pixel and direction, for soft edges as in a real picture
        val pixels = FloatArray(width * height)
        for (y in 0 until height) for (x in 0 until width) {
            var sum = 0f
            for (i in 0 until steps * steps) {
                val dx = (x + (i % steps + 0.5) / steps - width / 2.0) * (if (mirrored) -1 else 1)
                val dy = y + (i / steps + 0.5) / steps - height / 2.0
                val column = floor((dx * c + dy * s) / module + code.width / 2.0).toInt()
                val row = floor((dy * c - dx * s) / module + code.height / 2.0).toInt()
                sum += if (column !in 0 until code.width || row !in 0 until code.height) (dark + light) / 2
                else if (code.get(column, row)) dark else light
            }
            pixels[y * width + x] = sum / (steps * steps)
        }
        return Frame(width, height, pixels)
    }

    private fun Frame.blurred(radius: Int): Frame {
        fun pass(from: FloatArray, step: Int, position: (Int) -> Int, length: Int) = FloatArray(from.size) { i ->
            var sum = 0f
            for (offset in -radius..radius) {
                sum += from[i + ((position(i) + offset).coerceIn(0, length - 1) - position(i)) * step]
            }
            sum / (2 * radius + 1)
        }
        return Frame(width, height, pass(pass(pixels, 1, { it % width }, width), width, { it / width }, height))
    }

    private fun Frame.changed(change: (x: Int, y: Int, value: Float) -> Float) =
        Frame(width, height, FloatArray(pixels.size) { change(it % width, it / width, pixels[it]) })

    private fun read(frame: Frame, rowStride: Int = frame.width) =
        reader.read(frame.bytes(rowStride), rowStride, frame.width, frame.height)

    @Test fun readsACodeStraightAhead() = assertEquals(link, read(draw(link, 8f)))

    @Test fun readsItTurnedAnyWay() {
        for (degrees in listOf(8.0, 30.0, 45.0, 90.0, 135.0, 180.0, 215.0, 270.0, 340.0)) {
            assertEquals("$degrees degrees", link, read(draw(link, 7f, degrees)))
        }
    }

    @Test fun readsItAcrossATallPictureAndInAMirror() {
        assertEquals(link, read(draw(link, 7f, 90.0, width = 720, height = 1280)))
        assertEquals(link, read(draw(link, 7f, mirrored = true)))
    }

    @Test fun readsASmallOne() {
        for (module in listOf(4f, 3f)) assertEquals("$module pixels", link, read(draw(link, module)))
        assertEquals(link, read(draw(link, 3.4f, 12.0)))
        assertEquals("short", read(draw("short", 5f, 20.0, width = 640, height = 480)))
    }

    @Test fun readsABlurredOne() {
        assertEquals(link, read(draw(link, 8f, 10.0).blurred(3)))
        assertEquals(link, read(draw(link, 5f).blurred(2)))
    }

    @Test fun readsItThroughShadowNoiseAndLittleContrast() {
        val random = Random(7)
        val seen = draw(link, 7f, 5.0)
        assertEquals("shadow", link, read(seen.changed { x, _, value -> value * (0.35f + 0.65f * x / seen.width) }))
        assertEquals("noise", link, read(seen.changed { _, _, value -> value + random.nextInt(-20, 21) }))
        assertEquals("contrast", link, read(draw(link, 7f, 5.0, dark = 90f, light = 150f)))
    }

    @Test fun skipsTheBytesBetweenTheRows() {
        val frame = draw(link, 7f, 25.0)
        for (rowStride in listOf(1280, 1281, 1344, 1536)) assertEquals("$rowStride bytes", link, read(frame, rowStride))
    }

    @Test fun readsVietnameseAndLongTexts() {
        val note = "Quét mã này để vào Wi-Fi của quán: Đường Nguyễn Huệ"
        assertEquals(note, read(draw(note, 7f)))
        val long = link + ",10.0.0.2,100.101.102.103" + "/x".repeat(60)
        assertEquals(long, read(draw(long, 5f, 3.0)))
    }

    @Test fun findsNothingWhereNothingIs() {
        val random = Random(3)
        assertNull(read(Frame(640, 480, FloatArray(640 * 480) { 128f })))
        assertNull(read(Frame(640, 480, FloatArray(640 * 480) { 0f })))
        assertNull(read(Frame(640, 480, FloatArray(640 * 480) { random.nextInt(256).toFloat() })))
        // Half of a code is not a code, and the next picture is read as before.
        val whole = draw(link, 7f)
        assertNull(read(whole.changed { x, _, value -> if (x < whole.width / 2) 200f else value }))
        assertEquals(link, read(whole))
    }

    @Test fun isFastEnoughForALivePicture() {
        val frame = draw(link, 7f, 17.0).bytes()
        repeat(20) { reader.read(frame, 1280, 1280, 720) }
        val started = System.nanoTime()
        repeat(20) { assertNotNull(reader.read(frame, 1280, 1280, 720)) }
        val each = (System.nanoTime() - started) / 20 / 1_000_000
        println("One picture takes $each ms here")
        assert(each < 200) { "$each ms" }
    }
}
