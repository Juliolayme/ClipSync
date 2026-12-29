package com.clipcascade.scan

import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

/** The pictures of an open camera. The sensor sits turned by [sensorDegrees] in the phone. */
internal data class Picture(val width: Int, val height: Int, val sensorDegrees: Int, val hasTorch: Boolean)

/** How to draw the picture around the middle of the view: first stretch, then turn. */
internal data class Fit(val scaleX: Float, val scaleY: Float, val degrees: Float)

/**
 * Fills the view with the picture, upright and without distortion; what does
 * not fit is cut off. Android draws the picture upright for a phone in its
 * usual position ([displayRotation] 0) and squeezes it into the view.
 */
internal fun fillView(viewWidth: Int, viewHeight: Int, picture: Picture, displayRotation: Int): Fit {
    val sideways = picture.sensorDegrees % 180 != 0
    val width = (if (sideways) picture.height else picture.width).toFloat()
    val height = (if (sideways) picture.width else picture.height).toFloat()
    val turned = displayRotation % 2 != 0
    val scale = max(viewWidth / (if (turned) height else width), viewHeight / (if (turned) width else height))
    return Fit(width * scale / viewWidth, height * scale / viewHeight, -90f * displayRotation)
}

/** Fine enough for a code on a screen half a metre away, small enough to look at many of them each second. */
internal fun bestSize(sizes: List<Pair<Int, Int>>): Pair<Int, Int>? {
    val distance = { (width, height): Pair<Int, Int> -> abs(width.toLong() * height - 1280 * 720) }
    return sizes.filter { (width, height) -> max(width, height) <= 1920 && min(width, height) >= 480 }.minByOrNull(distance)
        ?: sizes.minByOrNull(distance)
}
