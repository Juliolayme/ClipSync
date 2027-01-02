package com.clipcascade.look

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.database.ContentObserver
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.RenderNode
import android.graphics.drawable.ColorDrawable
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import android.view.FrameMetrics
import android.view.View
import android.view.Window
import androidx.core.content.ContextCompat
import com.facebook.react.bridge.ReactContext
import com.facebook.react.views.view.ReactViewGroup

/** The colour of the window, only where no wall covers it: until the first screen is there, and behind the keyboard. */
internal class Ground(color: Int) : ColorDrawable(color) {
    override fun draw(canvas: Canvas) {
        val covered = GlassHost.current?.height ?: 0
        if (covered == 0) return super.draw(canvas)
        if (covered >= bounds.height()) return
        val saved = canvas.save()
        canvas.clipRect(bounds.left, covered, bounds.right, bounds.bottom)
        super.draw(canvas)
        canvas.restoreToCount(saved)
    }
}

/**
 * What stands behind the glass: the wall and the screens on it. From Android 12
 * on it is drawn through a RenderNode of its own, which the panes of glass draw
 * a second time, blurred (see PaneView). Without glass it is an ordinary view.
 */
internal class GlassHost(context: Context) : ReactViewGroup(context) {
    companion object {
        /** There is one window with glass. */
        var current: GlassHost? = null
            private set

        private var isPaceKnown = false // since the app was started
    }

    var isDark = false
        set(value) {
            field = value
            invalidate()
        }

    /** What was drawn last, for the panes. */
    var content: RenderNode? = null
        private set

    private val panes = LinkedHashSet<PaneView>()
    private val paint = Paint(Paint.FILTER_BITMAP_FLAG)
    private val area = RectF()
    private val changed = Rect()
    private val here = IntArray(2)

    private val settings = object : ContentObserver(Handler(Looper.getMainLooper())) {
        override fun onChange(selfChange: Boolean) = check()
    }
    private val battery = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) = check()
    }

    fun add(pane: PaneView) {
        if (panes.add(pane)) invalidate()
    }

    fun remove(pane: PaneView) {
        panes.remove(pane)
    }

    private fun check() {
        if (Look.check(context)) redrawAll()
    }

    /** Listens to how long frames take until it is known whether this phone is too slow for the effects. */
    private var listener: Window.OnFrameMetricsAvailableListener? = null
    private var measuredWindow: Window? = null

    private fun measure() {
        if (listener != null || isPaceKnown || Look.isLess || Look.isChosen) return
        val window = (context as? ReactContext)?.currentActivity?.window ?: return
        val pace = Pace(Pace.limitAt(display?.refreshRate ?: 60f))
        val next = Window.OnFrameMetricsAvailableListener { _, metrics, _ ->
            if (metrics.getMetric(FrameMetrics.FIRST_DRAW_FRAME) == 1L) return@OnFrameMetricsAvailableListener
            val answer = pace.add(metrics.getMetric(FrameMetrics.TOTAL_DURATION) / 1e6)
            if (answer == Pace.Answer.NOT_YET || listener == null) return@OnFrameMetricsAvailableListener
            isPaceKnown = true
            stopMeasuring()
            if (answer == Pace.Answer.SLOW && !Look.isChosen) {
                Look.foundSlow(context)
                effectsChanged()
                LookModule.effectsChanged(context as? ReactContext)
            }
        }
        listener = next
        measuredWindow = window
        window.addOnFrameMetricsAvailableListener(next, Handler(Looper.getMainLooper()))
    }

    private fun stopMeasuring() {
        listener?.let { measuredWindow?.removeOnFrameMetricsAvailableListener(it) }
        listener = null
        measuredWindow = null
    }

    fun effectsChanged() {
        if (Look.isChosen) stopMeasuring()
        Look.check(context)
        redrawAll() // the wall too
    }

    /** After the frame that is drawn now, because that one is not invalidated by itself. */
    fun redrawAll() = post {
        invalidate()
        panes.forEach { it.invalidate() }
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        current = this
        Look.check(context)
        if (Look.has("layerhost")) setLayerType(LAYER_TYPE_HARDWARE, null)
        rootView.invalidate()
        measure()
        ContextCompat.registerReceiver(
            context, battery, IntentFilter(PowerManager.ACTION_POWER_SAVE_MODE_CHANGED), ContextCompat.RECEIVER_NOT_EXPORTED,
        )
        context.contentResolver.registerContentObserver(Settings.Secure.getUriFor(Look.CONTRAST), false, settings)
        context.contentResolver.registerContentObserver(Settings.Global.getUriFor(Look.NO_BLUR), false, settings)
    }

    override fun onDetachedFromWindow() {
        if (current === this) current = null
        stopMeasuring()
        rootView.invalidate()
        context.unregisterReceiver(battery)
        context.contentResolver.unregisterContentObserver(settings)
        super.onDetachedFromWindow()
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        rootView.invalidate()
    }

    override fun onWindowFocusChanged(hasWindowFocus: Boolean) {
        super.onWindowFocusChanged(hasWindowFocus)
        if (hasWindowFocus) check()
    }

    // Something inside has changed, also when it only moved. The glass draws again when that can be behind it, and not
    // for a ring that turns or a word that changes somewhere else on the page.
    override fun onDescendantInvalidated(child: View, target: View) {
        super.onDescendantInvalidated(child, target)
        if (!Look.blurs || panes.isEmpty()) return
        // What is turned, shrunk or moved by itself can have been anywhere before.
        val isPlaced = target.matrix.isIdentity && target.width > 0 && target.height > 0
        if (isPlaced) {
            changed.set(0, 0, target.width, target.height)
            try { offsetDescendantRectToMyCoords(target, changed) } catch (_: IllegalArgumentException) { changed.set(0, 0, width, height) }
        } else changed.set(0, 0, width, height)
        getLocationInWindow(here)
        changed.offset(here[0], here[1])
        panes.forEach { if (it.kind == "glass" && it.isNear(changed)) it.blurAgain() }
    }

    override fun dispatchDraw(canvas: Canvas) {
        if (!canvas.isHardwareAccelerated) return drawAll(canvas) // A picture of the screen: the next frame is as before.
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S || !Look.blurs || panes.isEmpty()) {
            content = null
            drawAll(canvas)
            return
        }
        val node = content ?: RenderNode("behind the glass")
        node.setPosition(0, 0, width, height)
        val recording = node.beginRecording(width, height)
        try {
            drawAll(recording)
        } finally {
            node.endRecording()
        }
        content = node
        canvas.drawRenderNode(node)
        // Those that wait to be drawn in this same frame need no other one after it.
        panes.forEach { if (it.kind == "glass" && !it.isWaiting) it.blurAgain() }
    }

    private fun drawAll(canvas: Canvas) {
        // As large as the window, so that it stays where it is when the keyboard takes some room.
        val window = rootView
        if (window.width > 0 && window.height > 0) {
            area.set(0f, 0f, window.width.toFloat(), window.height.toFloat())
            if (Look.isFlat) canvas.drawColor(Look.shades(isDark).ground)
            else if (!Look.drawWall(canvas, window.width, window.height, isDark)) canvas.drawBitmap(Look.wall(window.width, window.height, isDark), null, area, paint)
        }
        super.dispatchDraw(canvas)
    }
}
