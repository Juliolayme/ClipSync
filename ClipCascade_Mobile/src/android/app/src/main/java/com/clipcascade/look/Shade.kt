package com.clipcascade.look

import android.graphics.Bitmap
import android.graphics.BlurMaskFilter
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Rect
import android.graphics.RectF
import kotlin.math.ceil

/**
 * The shadow under a pane of glass, drawn once and then used as a picture. Android's own is worked out again in
 * every frame, and the glass makes a new frame whenever something behind it moves. This one has the same light.
 */
internal class Shade(private val width: Int, private val height: Int, radius: Float, dp: Float, color: Int, drop: Float) {
    private val margin = ceil(MARGIN_DP * dp / SHRINK).toInt() * SHRINK
    private val picture = Bitmap.createBitmap((width + 2 * margin) / SHRINK + 1, (height + 2 * margin) / SHRINK + 1, Bitmap.Config.ARGB_8888)
    private val parts: List<Rect>

    init {
        val canvas = Canvas(picture)
        val paint = Paint(Paint.ANTI_ALIAS_FLAG)
        fun cast(alpha: Float, spread: Float, wider: Float, higher: Float, down: Float) {
            paint.color = Color.argb((alpha * 255).toInt(), Color.red(color), Color.green(color), Color.blue(color))
            // Android turns a radius into a standard deviation this way.
            paint.maskFilter = BlurMaskFilter((spread * dp / SHRINK - 0.5f).coerceAtLeast(0.5f) / 0.57735f, BlurMaskFilter.Blur.NORMAL)
            val area = RectF(margin - wider, margin + down - higher, margin + width + wider, margin + down + height + higher)
            val round = (radius + minOf(wider, higher)).coerceAtLeast(0f) / SHRINK
            canvas.drawRoundRect(area.left / SHRINK, area.top / SHRINK, area.right / SHRINK, area.bottom / SHRINK, round, round, paint)
        }
        // The light throws a shadow a fiftieth larger than the pane. Half of its soft edge lies inside.
        cast(0.19f, 7f, 0.0102f * width - 2 * dp, 0.0102f * height - 2 * dp, drop)
        cast(0.039f, 2.5f, dp, dp, 0f)
        // Nobody sees what lies under the glass itself. Only a tall pane has enough of that to leave it out.
        val end = ceil((margin + radius) / SHRINK).toInt()
        val w = picture.width
        val h = picture.height
        val side = margin / SHRINK + 1
        parts = if (h <= 3 * end) listOf(Rect(0, 0, w, h))
            else listOf(Rect(0, 0, w, end), Rect(0, end, side, h - end), Rect(w - side, end, w, h - end), Rect(0, h - end, w, h))
    }

    fun draw(canvas: Canvas) {
        val saved = canvas.save()
        canvas.translate(-margin.toFloat(), -margin.toFloat())
        canvas.scale(SHRINK.toFloat(), SHRINK.toFloat())
        for (part in parts) canvas.drawBitmap(picture, part, part, copy)
        canvas.restoreToCount(saved)
    }

    companion object {
        private const val SHRINK = 4 // It is soft, so a small picture is enough.
        private const val MARGIN_DP = 40f
        private val copy = Paint(Paint.FILTER_BITMAP_FLAG)

        /** How far down Android's light throws the shadow of a pane 10 dp above the page: further for one lower on the screen. */
        fun drop(centre: Float) = centre * 10 / 490
    }
}
