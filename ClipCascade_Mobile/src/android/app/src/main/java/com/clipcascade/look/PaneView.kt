package com.clipcascade.look

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapShader
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.ComposeShader
import android.graphics.LinearGradient
import android.graphics.Matrix
import android.graphics.Outline
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PorterDuff
import android.graphics.RadialGradient
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.RenderEffect
import android.graphics.RenderNode
import android.graphics.Shader
import android.os.Build
import android.view.View
import android.view.ViewOutlineProvider
import android.view.ViewTreeObserver
import androidx.annotation.RequiresApi
import com.facebook.react.views.view.ReactViewGroup
import kotlin.math.ceil
import kotlin.math.hypot
import kotlin.math.min

/**
 * One surface of the look, with its rim of light. `kind`:
 * - tile, raised: lies on the page. A see-through colour and never a blur, so that long lists stay quick.
 * - glass: floats over the page and blurs it, see GlassHost. A plain pane where that is not wanted or not possible.
 * - accent, danger: a button in full colour.
 * - ball: the state on the first screen, in the colour `tone`.
 * - drop: under the chosen tab, on glass.
 * - top, bottom: the wall once more over the end of a page, so that what scrolls fades out there.
 *   It hides the page for `corner` dp at its outer end, which Android's own bar covers.
 */
internal class PaneView(context: Context) : ReactViewGroup(context), ViewTreeObserver.OnPreDrawListener {
    private companion object {
        const val TAP_MS = 600L // until Android has faded it out
        const val BLUR_DP = 26f // as in CSS: the standard deviation
        const val SHRINK = 4 // A blurred picture needs no more points than this. It saves most of the work.
        val plain = Paint().apply { isFilterBitmap = false }
    }

    var kind = "tile"
        set(value) {
            field = value
            change()
            takePart()
        }
    var corner = 0f
        set(value) { field = value; change() }
    var isDark = false
        set(value) { field = value; change() }
    var tone = Color.TRANSPARENT
        set(value) { field = value; change() }

    /** Lies over a darkened page. */
    var dims = false
        set(value) { field = value; change() }

    /** Without a shadow, for example while a button is switched off. */
    var isFlat = false
        set(value) { field = value; change() }

    private val dp = resources.displayMetrics.density
    private val area = RectF()
    private val edge = RectF()
    private val shape = Path()
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG or Paint.DITHER_FLAG or Paint.FILTER_BITMAP_FLAG)
    private val rim = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private var radius = 0f
    private var isStale = true
    private var edges: Edges? = null
    private var fade: Bitmap? = null
    private val isFade get() = kind == "top" || kind == "bottom"
    private val fadeFor = IntArray(4) // what it was drawn for: where it is, the size of the window, and a wall of one colour or not
    private var isBlurred = false // whether the glass was blurred when this was prepared
    private var isTapped = false
    private val afterTap = Runnable {
        isTapped = false
        invalidate()
    }

    private var blurred: RenderNode? = null
    private var effectFor: Pair<Boolean, Boolean>? = null
    private val here = IntArray(2)
    private val behind = IntArray(2)
    private var drawnX = 0
    private var drawnY = 0
    private var drawnWidth = 0
    private var host: GlassHost? = null

    init {
        outlineProvider = object : ViewOutlineProvider() {
            override fun getOutline(view: View, outline: Outline) {
                outline.setRoundRect(0, 0, view.width, view.height, min(corner * dp, min(view.width, view.height) / 2f))
            }
        }
    }

    private fun change() {
        isStale = true
        val lift = if (isFlat) 0f else when (kind) { "glass" -> 10f; "accent" -> 5f; else -> 0f }
        elevation = lift * dp
        if (lift > 0 && Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            val shades = Look.shades(isDark)
            val color = if (kind == "accent") shades.accent else shades.shadow
            outlineSpotShadowColor = color
            outlineAmbientShadowColor = color
        }
        invalidateOutline()
        invalidate()
    }

    /** Whether the page has changed behind this glass and it has not been drawn since. */
    var isWaiting = false
        private set

    // Not in two frames after each other: nobody sees on a blurred picture that it is one frame late.
    private var fresh = 0
    private val grow = object : Runnable {
        override fun run() {
            if (--fresh > 0) return postOnAnimation(this)
            if (isWaiting) invalidate()
        }
    }

    fun blurAgain() {
        isWaiting = true
        if (fresh == 0) invalidate()
    }

    /** `changed` in the window, and with some room, because what stands beside the glass shines into it and pages come in from a little below. */
    fun isNear(changed: Rect): Boolean {
        val room = ceil((2 * BLUR_DP + 24) * dp).toInt()
        return drawnWidth == 0 || changed.intersects(drawnX - room, drawnY - room, drawnX + drawnWidth + room, drawnY + height + room)
    }

    /** What a tap spreads over a row stays inside the round corners. Only meanwhile, because a clip costs something in every frame. */
    override fun childDrawableStateChanged(child: View) {
        super.childDrawableStateChanged(child)
        if (!child.isPressed && !isTapped) return
        removeCallbacks(afterTap)
        if (!child.isPressed) {
            postDelayed(afterTap, TAP_MS)
        } else if (!isTapped) {
            isTapped = true
            invalidate()
        }
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        isStale = true
        invalidateOutline()
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        takePart()
    }

    override fun onDetachedFromWindow() {
        leave()
        super.onDetachedFromWindow()
    }

    private fun takePart() {
        leave()
        if (!isAttachedToWindow) return
        if (kind == "glass" || kind == "drop") host = GlassHost.current?.also { it.add(this) }
        if (kind == "glass" || isFade) viewTreeObserver.addOnPreDrawListener(this)
    }

    private fun leave() {
        viewTreeObserver.removeOnPreDrawListener(this)
        removeCallbacks(grow)
        fresh = 0
        host?.remove(this)
        host = null
    }

    // A sheet that rises shows another part of the page at every step.
    override fun onPreDraw(): Boolean {
        if (isFade) {
            // It shows the part of the wall that it covers, which is another one when only the window has changed.
            getLocationInWindow(here)
            val window = rootView
            val flat = if (Look.isFlat) 1 else 0
            if (fadeFor[0] != here[1] || fadeFor[1] != window.width || fadeFor[2] != window.height || fadeFor[3] != flat) {
                fadeFor[0] = here[1]
                fadeFor[1] = window.width
                fadeFor[2] = window.height
                fadeFor[3] = flat
                isStale = true
                invalidate()
            }
            return true
        }
        val now = GlassHost.current
        if (host !== now) {
            host?.remove(this)
            host = now?.also { it.add(this) }
        }
        if (Look.blurs) {
            getLocationInWindow(here)
            if (here[0] != drawnX || here[1] != drawnY) {
                drawnX = here[0]
                drawnY = here[1]
                invalidate()
            }
        }
        return true
    }

    override fun dispatchDraw(canvas: Canvas) {
        isWaiting = false
        if (width > 0 && height > 0) {
            if (isStale || kind == "drop" && isBlurred != Look.blurs) prepare()
            if (isFade) {
                fade?.let { canvas.drawBitmap(it, 0f, 0f, plain) }
                return
            }
            if (kind == "glass" && !drawBlurred(canvas)) canvas.drawPath(shape, fill.apply { color = Look.shades(isDark).plain })
            edges?.draw(canvas) ?: drawShape(canvas, true)
        }
        if (isTapped) {
            val saved = canvas.save()
            canvas.clipPath(shape)
            super.dispatchDraw(canvas)
            canvas.restoreToCount(saved)
        } else super.dispatchDraw(canvas)
    }

    private fun drawShape(canvas: Canvas, filled: Boolean) {
        if (filled) canvas.drawRoundRect(area, radius, radius, fill)
        val round = (radius - rim.strokeWidth / 2).coerceAtLeast(0f)
        canvas.drawRoundRect(edge, round, round, rim)
    }

    private fun prepare() {
        isStale = false
        isBlurred = Look.blurs
        val shades = Look.shades(isDark)
        val w = width.toFloat()
        val h = height.toFloat()
        area.set(0f, 0f, w, h)
        radius = min(corner * dp, min(w, h) / 2)
        shape.reset()
        shape.addRoundRect(area, radius, radius, Path.Direction.CW)
        fill.shader = null
        when (kind) {
            "tile" -> fill.color = shades.tile
            "raised" -> fill.color = shades.raised
            // White on a white pane would not show. In the dark a little less light keeps the word on it at 4.5 to 1.
            "drop" -> fill.color = when {
                isDark -> Color.argb(26, 255, 255, 255)
                Look.blurs -> shades.raised
                else -> Look.mix(shades.accent, 0.14f, 0)
            }
            "top", "bottom" -> {
                fill.color = Color.BLACK
                fill.shader = fading(h)
            }
            "danger" -> fill.color = 0xFFB3261E.toInt()
            "accent" -> {
                fill.color = Color.BLACK
                fill.shader = LinearGradient(0f, -0.6f * h, 0f, 0.62f * h, shades.accentTop, shades.accent, Shader.TileMode.CLAMP)
            }
            "ball" -> {
                fill.color = Color.BLACK
                fill.shader = ball(w, h)
            }
        }
        val isButton = kind == "accent" || kind == "danger"
        val colors = if (isButton) intArrayOf(0xBFFFFFFF.toInt(), 0x0DFFFFFF, 0x0DFFFFFF, 0x4DFFFFFF)
            else intArrayOf(shades.rim[0], shades.rim[1], shades.rim[1], shades.rim[2])
        // From the upper left to the lower right, a little steeper than 45 degrees.
        val dx = 0.42f
        val dy = 0.91f
        val half = (w * dx + h * dy) / 2
        rim.strokeWidth = dp
        rim.shader = LinearGradient(
            w / 2 - dx * half, h / 2 - dy * half, w / 2 + dx * half, h / 2 + dy * half,
            colors, floatArrayOf(0f, 0.38f, 0.62f, 1f), Shader.TileMode.CLAMP,
        )
        edge.set(area)
        edge.inset(dp / 2, dp / 2)
        edges = null
        fade = null
        when (kind) {
            "tile", "raised" -> edges = Edges.of(width, height, radius, dp, fill.color, kind, isDark) { drawShape(it, true) }
            "drop" -> edges = Edges.of(width, height, radius, dp, fill.color, "drop, $isBlurred", isDark) { drawShape(it, true) }
            "glass" -> edges = Edges.of(width, height, radius, dp, 0, kind, isDark) { drawShape(it, false) }
            "top", "bottom" -> fade = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888).also { Canvas(it).drawRect(area, fill) }
        }
    }

    private fun fading(h: Float): Shader {
        val window = rootView
        val wall = Look.wall(window.width.coerceAtLeast(1), window.height.coerceAtLeast(1), isDark)
        getLocationInWindow(here)
        val picture = BitmapShader(wall, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP)
        picture.setLocalMatrix(Matrix().apply {
            setScale(window.width / wall.width.toFloat(), window.height / wall.height.toFloat())
            postTranslate(-here[0].toFloat(), -here[1].toFloat())
        })
        val solid = (corner * dp / h).coerceIn(0f, 0.95f)
        val veil = if (kind == "top") LinearGradient(0f, 0f, 0f, h, intArrayOf(Color.BLACK, Color.BLACK, 0), floatArrayOf(0f, solid, 1f), Shader.TileMode.CLAMP)
            else LinearGradient(0f, 0f, 0f, h, intArrayOf(0, Color.BLACK, Color.BLACK), floatArrayOf(0f, 1 - solid, 1f), Shader.TileMode.CLAMP)
        return ComposeShader(picture, veil, PorterDuff.Mode.DST_IN)
    }

    private fun ball(w: Float, h: Float): Shader {
        val x = 0.32f * w
        val y = 0.22f * h
        fun white(alpha: Int) = Color.argb(alpha, 255, 255, 255)
        val colors = if (isDark) intArrayOf(white(102), Look.mix(tone, 0.30f, white(13)), Look.mix(tone, 0.46f, 0))
            else intArrayOf(white(242), Look.mix(tone, 0.22f, white(140)), Look.mix(tone, 0.42f, white(102)))
        return RadialGradient(x, y, hypot(w - x, h - y), colors, floatArrayOf(0f, 0.62f, 1f), Shader.TileMode.CLAMP)
    }

    private fun drawBlurred(canvas: Canvas): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S || !Look.blurs || !canvas.isHardwareAccelerated) return false
        val page = host?.content ?: return false
        return try {
            blur(canvas, page)
            true
        } catch (error: RuntimeException) {
            Look.gaveUp(error)
            host?.redrawAll()
            false
        }
    }

    private fun moved(by: FloatArray, sign: Int) = ColorMatrix(floatArrayOf(
        1f, 0f, 0f, 0f, sign * by[0],
        0f, 1f, 0f, 0f, sign * by[1],
        0f, 0f, 1f, 0f, sign * by[2],
        0f, 0f, 0f, 1f, 0f,
    ))

    @RequiresApi(Build.VERSION_CODES.S)
    private fun blur(canvas: Canvas, page: RenderNode) {
        val shades = Look.shades(isDark)
        val deviation = BLUR_DP * dp / SHRINK
        val margin = ceil(BLUR_DP * dp * 2).toInt()
        val node = blurred ?: RenderNode("glass").also { blurred = it }
        if (effectFor != isDark to dims) {
            effectFor = isDark to dims
            // Android turns a radius into a standard deviation this way.
            val spread = (deviation - 0.5f) / 0.57735f
            // A dark picture under light glass, or a white one under dark glass, would leave too little contrast for the
            // words. Each colour ends at 0 and at 255: so what is taken away first and given back afterwards is a limit.
            val limit = if (dims) shades.dimLimit else shades.limit
            val shift = FloatArray(3) { (if (isDark) 255 - limit[it] else -limit[it]).toFloat() }
            val colors = ColorMatrix().apply { setSaturation(shades.saturation) }
            colors.postConcat(moved(shift, 1))
            node.setRenderEffect(RenderEffect.createColorFilterEffect(
                ColorMatrixColorFilter(moved(shift, -1)),
                RenderEffect.createColorFilterEffect(
                    ColorMatrixColorFilter(colors), RenderEffect.createBlurEffect(spread, spread, Shader.TileMode.CLAMP),
                ),
            ))
        }
        getLocationInWindow(here)
        host?.getLocationInWindow(behind)
        drawnX = here[0]
        drawnY = here[1]
        drawnWidth = width
        if (Look.has("half") && fresh == 0) {
            fresh = 2
            postOnAnimation(grow)
        }
        val w = (width + 2 * margin) / SHRINK + 1
        val h = (height + 2 * margin) / SHRINK + 1
        node.setPosition(0, 0, w, h)
        val recording = node.beginRecording(w, h)
        try {
            recording.drawColor(shades.ground)
            recording.scale(1f / SHRINK, 1f / SHRINK)
            recording.translate((margin - here[0] + behind[0]).toFloat(), (margin - here[1] + behind[1]).toFloat())
            recording.drawRenderNode(page)
        } finally {
            node.endRecording()
        }
        val saved = canvas.save()
        try {
            canvas.clipPath(shape)
            canvas.translate(-margin.toFloat(), -margin.toFloat())
            canvas.scale(SHRINK.toFloat(), SHRINK.toFloat())
            canvas.drawRenderNode(node)
        } finally {
            canvas.restoreToCount(saved)
        }
        if (dims) canvas.drawPath(shape, fill.apply { color = shades.scrim })
        canvas.drawPath(shape, fill.apply { color = shades.glass })
    }
}
