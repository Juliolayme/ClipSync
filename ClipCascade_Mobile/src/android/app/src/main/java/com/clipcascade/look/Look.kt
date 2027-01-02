package com.clipcascade.look

import android.app.ActivityManager
import android.app.UiModeManager
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BlendMode
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.RadialGradient
import android.graphics.Shader
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import android.util.Log
import androidx.annotation.RequiresApi
import com.clipcascade.BuildConfig

/** The colours of what is drawn here, from docs/v1/ui/LOOK.md. Everything else has its own in theme.js. */
internal class Shades(
    val ground: Int,
    val spots: IntArray, // top left, right, lower left, bottom right
    val accent: Int,
    val accentTop: Int,
    val tile: Int,
    val raised: Int,
    val glass: Int,
    val saturation: Float,
    val limit: IntArray, // red, green and blue of what shines through glass: at least that in the light, at most that in the dark
    val dimLimit: IntArray, // the same under a sheet, where the page is darkened
    val plain: Int,
    val scrim: Int,
    val shadow: Int,
    val rim: IntArray, // upper left, middle, lower right
)

private fun white(alpha: Double) = Color.argb((alpha * 255).toInt(), 255, 255, 255)

internal object Look {
    private const val TAG = "ClipLook"
    private const val LITTLE_MEMORY = 2_500_000_000L // phones sold with 2 GB, whose graphics chips are weak too
    private const val WALL_SHRINK = 4 // The wall is all soft, so a small picture of it is enough.

    private val light = Shades(
        ground = 0xFFDFEEFC.toInt(),
        spots = intArrayOf(0xFF8FD0FF.toInt(), 0xFF7FE3DC.toInt(), 0xFFB6C4FF.toInt(), 0xFFFFF3DC.toInt()),
        accent = 0xFF0B5FD6.toInt(), accentTop = 0xFF1A86EE.toInt(),
        tile = white(0.56), raised = white(0.78),
        glass = white(0.58), saturation = 1.7f, limit = intArrayOf(154, 154, 154), dimLimit = intArrayOf(208, 208, 208), plain = 0xFFFBFDFF.toInt(),
        scrim = Color.argb(71, 15, 28, 52), shadow = 0xFF142850.toInt(),
        rim = intArrayOf(white(0.95), white(0.25), white(0.70)),
    )
    private val dark = Shades(
        ground = 0xFF0A1426.toInt(),
        spots = intArrayOf(0xFF0E3F73.toInt(), 0xFF0A555E.toInt(), 0xFF2F3886.toInt(), 0xFF14233F.toInt()),
        accent = 0xFF1863CF.toInt(), accentTop = 0xFF2F7FE6.toInt(),
        tile = white(0.085), raised = white(0.15),
        glass = Color.argb(148, 34, 46, 70), saturation = 1.5f, limit = intArrayOf(88, 92, 180), dimLimit = intArrayOf(88, 92, 180), plain = 0xFF1A2438.toInt(),
        scrim = Color.argb(122, 0, 0, 0), shadow = Color.BLACK,
        rim = intArrayOf(white(0.50), white(0.06), white(0.24)),
    )

    // Only for measuring: what this start of the app tries out.
    val flags: String = try {
        Runtime.getRuntime().exec(arrayOf("getprop", "debug.clip.look")).inputStream.bufferedReader().readText().trim()
    } catch (_: Exception) { "" }
    private val tried = flags.split(',')
    fun has(flag: String) = flag in tried

    fun shades(isDark: Boolean) = if (isDark) dark else light

    /** Whether glass blurs what is behind it now. Otherwise it is a plain pane. */
    var blurs = false
        private set
    private var failed = false

    /** What the person chose in the settings, and nothing until then. */
    private var chosen: Boolean? = null
    /** Found out by looking at how long frames take, see Pace. Kept for this version of the app. */
    private var isSlow = false
    private var hasLittleMemory = false
    private var isRead = false

    /** No glass and no movement. Without a choice of the person this phone decides. */
    val isLess get() = chosen ?: (isSlow || hasLittleMemory)
    val isChosen get() = chosen != null

    private const val STORE = "look"
    private const val LESS = "fewer_effects"
    private const val SLOW = "slow_in_version"

    private fun store(context: Context) = context.applicationContext.getSharedPreferences(STORE, Context.MODE_PRIVATE)

    @Synchronized // The screens ask from a thread of their own.
    fun read(context: Context) {
        if (isRead) return
        isRead = true
        val store = store(context)
        if (store.contains(LESS)) chosen = store.getBoolean(LESS, false)
        isSlow = store.getInt(SLOW, 0) == BuildConfig.VERSION_CODE
        val memory = ActivityManager.MemoryInfo()
        val manager = context.applicationContext.getSystemService(ActivityManager::class.java)
        manager?.getMemoryInfo(memory)
        hasLittleMemory = manager?.isLowRamDevice == true || memory.totalMem in 1 until LITTLE_MEMORY
    }

    fun choose(context: Context, less: Boolean) {
        read(context)
        chosen = less
        store(context).edit().putBoolean(LESS, less).apply()
    }

    fun foundSlow(context: Context) {
        isSlow = true
        store(context).edit().putInt(SLOW, BuildConfig.VERSION_CODE).apply()
    }

    /** True when that has changed. */
    fun check(context: Context): Boolean {
        val reason = reasonAgainstBlur(context)
        val now = reason == null
        if (now == blurs) return false
        blurs = now
        Log.i(TAG, if (now) "Glass blurs what is behind it" else "Glass is a plain pane: $reason")
        return true
    }

    fun gaveUp(error: Throwable) {
        Log.w(TAG, "The blur did not work, glass is a plain pane from now on", error)
        failed = true
        blurs = false
    }

    private fun reasonAgainstBlur(view: Context): String? {
        // Android 14 never lets go of whoever asks for its UiModeManager: a whole screen stayed in memory each time it was made anew.
        val context = view.applicationContext
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) return "Android before 12"
        if (failed) return "the blur failed"
        if (has("noblur")) return "measuring"
        read(context)
        if (isLess) return if (isChosen) "fewer effects were chosen" else if (isSlow) "this phone draws it slowly" else "little memory"
        if (context.getSystemService(PowerManager::class.java)?.isPowerSaveMode == true) return "battery saver"
        // What the person asked Android for: letters with more contrast, or no blurred windows.
        if (isOn { Settings.Secure.getInt(context.contentResolver, CONTRAST, 0) }) return "text with high contrast"
        if (isOn { Settings.Global.getInt(context.contentResolver, NO_BLUR, 0) }) return "blur is switched off"
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE &&
            (context.getSystemService(UiModeManager::class.java)?.contrast ?: 0f) >= 0.5f) return "more contrast"
        return null
    }

    const val CONTRAST = "high_text_contrast_enabled"
    const val NO_BLUR = "disable_window_blurs"

    private fun isOn(read: () -> Int) = try { read() == 1 } catch (_: SecurityException) { false }

    /** With fewer effects the wall is one colour. The soft spots are the dearest part of a frame, because they cover all of it. */
    val isFlat get() = isLess || has("flatwall")

    private var wall: Bitmap? = null
    private var wallFor = listOf<Any>()
    private var mesh: Mesh? = null
    private var meshFor: Bitmap? = null

    /**
     * The same picture as points with colours, between which the graphics chip finds the rest by itself. It covers
     * the whole window in every frame, and this is much less work than looking each point up in the picture.
     */
    private class Mesh(picture: Bitmap, width: Int, height: Int) {
        private val corners = FloatArray((ACROSS + 1) * (DOWN + 1) * 2)
        private val colors = IntArray((ACROSS + 1) * (DOWN + 1))
        private val triangles = ShortArray(ACROSS * DOWN * 6)
        // Nothing below shines through it. Android cannot see that, and would mix it in, point by point.
        private val paint = Paint().apply { if (!has("mixwall")) setReplacing(this) }

        init {
            var at = 0
            for (row in 0..DOWN) for (column in 0..ACROSS) {
                corners[2 * at] = width * column / ACROSS.toFloat()
                corners[2 * at + 1] = height * row / DOWN.toFloat()
                colors[at++] = picture.getPixel(
                    (picture.width * column / ACROSS).coerceAtMost(picture.width - 1), (picture.height * row / DOWN).coerceAtMost(picture.height - 1),
                )
            }
            at = 0
            for (row in 0 until DOWN) for (column in 0 until ACROSS) {
                val corner = row * (ACROSS + 1) + column
                for (next in intArrayOf(0, 1, ACROSS + 1, 1, ACROSS + 2, ACROSS + 1)) triangles[at++] = (corner + next).toShort()
            }
        }

        fun draw(canvas: Canvas) = canvas.drawVertices(
            Canvas.VertexMode.TRIANGLES, corners.size, corners, 0, null, 0, colors, 0, triangles, 0, triangles.size, paint,
        )

        private companion object {
            const val ACROSS = 20
            const val DOWN = 40
        }
    }

    @RequiresApi(Build.VERSION_CODES.Q)
    private fun setReplacing(paint: Paint) { paint.blendMode = BlendMode.SRC }

    /** False when that is not possible: before Android 10 the graphics chip cannot draw it. */
    fun drawWall(canvas: Canvas, width: Int, height: Int, isDark: Boolean): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q || !canvas.isHardwareAccelerated) return false
        val picture = wall(width, height, isDark)
        val drawn = mesh?.takeIf { meshFor === picture } ?: Mesh(picture, width, height).also { mesh = it; meshFor = picture }
        drawn.draw(canvas)
        return true
    }

    /** The still picture behind everything, drawn once for each size and theme. */
    fun wall(width: Int, height: Int, isDark: Boolean): Bitmap {
        val wanted = listOf(width, height, isDark, isFlat)
        wall?.let { if (wallFor == wanted) return it }
        val w = (width / WALL_SHRINK).coerceAtLeast(1)
        val h = (height / WALL_SHRINK).coerceAtLeast(1)
        val picture = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(picture)
        val shades = shades(isDark)
        canvas.drawColor(shades.ground)
        wall = picture
        wallFor = wanted
        if (isFlat) return picture
        val paint = Paint().apply { isDither = true }
        fun spot(color: Int, x: Float, y: Float, wide: Float, high: Float, end: Float) {
            paint.shader = RadialGradient(0f, 0f, 1f, intArrayOf(color, color and 0xFFFFFF), floatArrayOf(0f, end), Shader.TileMode.CLAMP)
                .apply { setLocalMatrix(Matrix().apply { setScale(wide * w, high * h); postTranslate(x * w, y * h) }) }
            canvas.drawRect(0f, 0f, w.toFloat(), h.toFloat(), paint)
        }
        spot(shades.spots[3], 0.88f, 0.98f, 0.70f, 0.40f, 0.76f)
        spot(shades.spots[2], 0.08f, 0.74f, 0.70f, 0.46f, 0.74f)
        spot(shades.spots[1], 0.96f, 0.30f, 0.58f, 0.40f, 0.72f)
        spot(shades.spots[0], 0.12f, 0.08f, 0.60f, 0.42f, 0.72f)
        return picture
    }

    /** As color-mix() of CSS does it: `part` of the first colour, the rest of the second. */
    fun mix(first: Int, part: Float, second: Int): Int {
        val a = Color.alpha(first) / 255f * part
        val b = Color.alpha(second) / 255f * (1 - part)
        val alpha = a + b
        if (alpha <= 0f) return 0
        fun channel(of: (Int) -> Int) = ((of(first) * a + of(second) * b) / alpha).toInt().coerceIn(0, 255)
        return Color.argb((alpha * 255).toInt(), channel(Color::red), channel(Color::green), channel(Color::blue))
    }
}
