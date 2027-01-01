package com.clipcascade.look

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Rect
import android.util.LruCache
import kotlin.math.ceil

/**
 * The corners and the lines around a see-through shape, drawn once and then used by every surface of the same
 * size and kind. What is in the middle has one colour, so the graphics chip fills it without any work for the
 * shape or its light. Drawing both anew for each point of each frame was most of what a long list cost.
 */
internal class Edges private constructor(private val width: Int, private val height: Int, radius: Float, line: Float, private val color: Int, paint: (Canvas) -> Unit) {
    private class Part(val from: Rect, val to: Rect)

    private val corner = ceil(radius).toInt()
    private val line = ceil(line).toInt()
    // Two halves of an odd number, so that no point is drawn twice.
    private val left = minOf(corner, width - width / 2)
    private val right = minOf(corner, width / 2)
    private val top = minOf(corner, height - height / 2)
    private val bottom = minOf(corner, height / 2)
    private val middle = listOf(
        Rect(left, this.line, width - right, height - this.line),
        Rect(this.line, top, left, height - bottom),
        Rect(width - right, top, width - this.line, height - bottom),
    ).filter { it.width() > 0 && it.height() > 0 }
    private val long = width - left - right
    private val high = height - top - bottom
    private val parts = listOf(
        Part(Rect(0, 0, left, top), Rect(0, 0, left, top)),
        Part(Rect(corner, 0, corner + right, top), Rect(width - right, 0, width, top)),
        Part(Rect(2 * corner, 0, 2 * corner + left, bottom), Rect(0, height - bottom, left, height)),
        Part(Rect(3 * corner, 0, 3 * corner + right, bottom), Rect(width - right, height - bottom, width, height)),
        Part(Rect(0, corner, long, corner + this.line), Rect(left, 0, width - right, this.line)),
        Part(Rect(0, corner + this.line, long, corner + 2 * this.line), Rect(left, height - this.line, width - right, height)),
    ).filter { it.to.width() > 0 && it.to.height() > 0 }
    private val sides = if (high <= 0) emptyList() else listOf(
        Part(Rect(0, 0, this.line, high), Rect(0, top, this.line, height - bottom)),
        Part(Rect(this.line, 0, 2 * this.line, high), Rect(width - this.line, top, width, height - bottom)),
    )
    private val picture = picture(maxOf(4 * corner, long), corner + 2 * this.line, parts, paint)
    private val sidePicture = if (sides.isEmpty()) null else picture(2 * this.line, high, sides, paint)
    private val bytes = picture.byteCount + (sidePicture?.byteCount ?: 0)

    private fun picture(wide: Int, high: Int, parts: List<Part>, paint: (Canvas) -> Unit): Bitmap {
        val picture = Bitmap.createBitmap(wide, high, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(picture)
        for (part in parts) {
            val saved = canvas.save()
            canvas.clipRect(part.from)
            canvas.translate((part.from.left - part.to.left).toFloat(), (part.from.top - part.to.top).toFloat())
            paint(canvas)
            canvas.restoreToCount(saved)
        }
        return picture
    }

    fun draw(canvas: Canvas) {
        if (color != 0) {
            fill.color = color
            for (area in middle) canvas.drawRect(area, fill)
        }
        for (part in parts) canvas.drawBitmap(picture, part.from, part.to, copy)
        sidePicture?.let { for (part in sides) canvas.drawBitmap(it, part.from, part.to, copy) }
    }

    companion object {
        private const val MOST_BYTES = 6 * 1024 * 1024 // a few of each of the sizes on a screen
        // Without soft edges: the parts lie beside each other without a gap, and nothing is drawn twice.
        private val fill = Paint().apply { isAntiAlias = false }
        private val copy = Paint().apply { isAntiAlias = false; isFilterBitmap = false }

        private val known = object : LruCache<List<Any>, Edges>(MOST_BYTES) {
            override fun sizeOf(key: List<Any>, value: Edges) = value.bytes
        }

        /** `paint` draws the whole shape; `color` is what is in its middle, 0 for nothing. */
        fun of(width: Int, height: Int, radius: Float, line: Float, color: Int, kind: String, isDark: Boolean, paint: (Canvas) -> Unit): Edges {
            val key = listOf(width, height, radius, line, color, kind, isDark)
            return known.get(key) ?: Edges(width, height, radius, line, color, paint).also { known.put(key, it) }
        }
    }
}
