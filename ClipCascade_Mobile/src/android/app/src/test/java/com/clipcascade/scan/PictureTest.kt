package com.clipcascade.scan

import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.roundToInt
import kotlin.math.sin
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The picture on the screen: upright, not distorted and without empty edges. */
class PictureTest {
    /** Where a point of the upright picture, from -0.5 to 0.5 each way, lands around the middle of the view. */
    private fun place(viewWidth: Int, viewHeight: Int, picture: Picture, rotation: Int, x: Float, y: Float): Pair<Float, Float> {
        val fit = fillView(viewWidth, viewHeight, picture, rotation)
        val angle = Math.toRadians(fit.degrees.toDouble())
        val (across, down) = x * viewWidth * fit.scaleX to y * viewHeight * fit.scaleY
        return (across * cos(angle) - down * sin(angle)).toFloat() to (across * sin(angle) + down * cos(angle)).toFloat()
    }

    @Test fun fillsEveryViewWithoutDistortion() {
        for (sensor in listOf(0, 90, 180, 270)) for (rotation in 0..3) {
            for ((width, height) in listOf(1080 to 1500, 1500 to 1080, 1080 to 300, 400 to 900, 700 to 700)) {
                val picture = Picture(1280, 720, sensor, false)
                val case = "sensor $sensor, display $rotation, view $width x $height"
                val right = place(width, height, picture, rotation, 0.5f, 0f)
                val bottom = place(width, height, picture, rotation, 0f, 0.5f)
                // Half the picture as drawn, each way.
                val across = maxOf(abs(right.first), abs(bottom.first))
                val down = maxOf(abs(right.second), abs(bottom.second))
                assertTrue(case, across >= width / 2f - 0.1f && down >= height / 2f - 0.1f)
                assertTrue("$case: too large", abs(across - width / 2f) < 0.1f || abs(down - height / 2f) < 0.1f)
                val long = maxOf(across, down) / minOf(across, down)
                assertEquals(case, 1280f / 720f, long, 0.01f)
            }
        }
    }

    @Test fun staysUprightWhenThePhoneTurns() {
        val picture = Picture(1280, 720, 90, false)
        // Which way the usual top of the phone points on the screen.
        for ((rotation, expected) in listOf(0 to (0 to -1), 1 to (-1 to 0), 2 to (0 to 1), 3 to (1 to 0))) {
            val (x, y) = place(1000, 1000, picture, rotation, 0f, -0.5f)
            val length = maxOf(abs(x), abs(y))
            assertEquals("display $rotation", expected, (x / length).roundToInt() to (y / length).roundToInt())
        }
    }

    @Test fun takesASizeThatIsNeitherCoarseNorSlow() {
        val usual = listOf(4000 to 3000, 1920 to 1080, 1280 to 960, 1280 to 720, 640 to 480, 320 to 240)
        assertEquals(1280 to 720, bestSize(usual))
        assertEquals(1280 to 960, bestSize(usual - (1280 to 720)))
        assertEquals(640 to 480, bestSize(listOf(640 to 480, 320 to 240)))
        assertEquals(4000 to 3000, bestSize(listOf(4000 to 3000)))
        assertNull(bestSize(emptyList()))
    }
}
