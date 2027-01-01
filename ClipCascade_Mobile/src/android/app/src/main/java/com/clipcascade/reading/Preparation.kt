package com.clipcascade.reading

import kotlin.math.max
import kotlin.math.min
import kotlin.math.round
import kotlin.math.sqrt

/**
 * Gets a picture ready for reading: dark letters on white, large enough and upright.
 * The same as ClipCascade_Desktop/src/ocr/picture.py, where the numbers were tried out.
 */
internal object Preparation {
    // Tesseract reads best when a capital letter is about 30 points high. The usual text on a screen has 9 to 12.
    private const val FULL_WIDTH = 2200
    private const val MIN_SCALE = 1.5
    private const val MAX_SCALE = 3.0
    const val MAX_POINTS = 12_000_000 // More than an A4 page at 300 dots per inch. Beyond it reading only gets slower.
    private const val MAX_SIDE = 30_000 // Tesseract refuses more than 32,767.
    private const val MAX_SLANT = 15
    private const val FAINTEST = 24 // Of 255. Anything closer to its surroundings is no letter.
    private const val FEWEST_POINTS = 20

    fun scaleFor(width: Int, height: Int): Double {
        val scale = (FULL_WIDTH.toDouble() / width).coerceIn(MIN_SCALE, MAX_SCALE)
        return minOf(scale, sqrt(MAX_POINTS / (width.toDouble() * height)), MAX_SIDE.toDouble() / max(width, height))
    }

    private fun Grey.scaled(by: Double) =
        resized(max(1, round(width * by).toInt()), max(1, round(height * by).toInt()), Grey.Filter.SHARP)

    /**
     * The picture to read, or null if there is nothing on it. [oneSurface] compares with the most common grey
     * instead of with what is around a point, for letters so large that they surround themselves.
     */
    fun prepare(picture: Grey, oneSurface: Boolean = false): Grey? {
        val first = scaleFor(picture.width, picture.height)
        // A photo from a new phone. The rest is quicker on what will be read anyway.
        val white = onWhite(if (first < 1) picture.scaled(first) else picture, oneSurface) ?: return null
        val angle = slant(white)
        val straight = if (angle == 0.0) white else white.turned(angle, whole = true, outside = 255)
        val scale = scaleFor(straight.width, straight.height)
        return if (scale in 0.95..1.05) straight else straight.scaled(scale)
    }

    /**
     * Keeps only how far each point is from what surrounds it, as dark on white. That makes light letters on dark
     * dark ones, also where a picture has both, and takes away shadows.
     */
    fun onWhite(picture: Grey, oneSurface: Boolean): Grey? {
        val apart = if (oneSurface) {
            val common = picture.histogram().let { count -> count.indexOf(count.max()) }
            picture.map { level -> if (level > common) level - common else common - level }
        } else {
            // Letters cover less than half of a surface, so the middle value around a point is the surface.
            val step = max(1, round(max(picture.width, picture.height) / 500.0).toInt())
            picture.differenceTo(
                picture.few(max(1, picture.width / step), max(1, picture.height / step)).middle(15)
                    .resized(picture.width, picture.height, Grey.Filter.LINEAR))
        }
        val count = apart.histogram()
        // The grain of a photo or a scan is everywhere, letters are not. On a screenshot it is 0.
        var grain = 3 * levelReachedBy(count, count.sum() / 2.0)
        val standingOut = (max(FAINTEST, grain)..255).sumOf { count[it] }
        if (standingOut < FEWEST_POINTS) return null // One even surface.
        val strongest = levelReachedBy(count, standingOut / 10.0)
        grain = min(grain, strongest / 2)
        return apart.map { level -> 255 - ((level - grain) * 255).floorDiv(strongest - grain).coerceIn(0, 255) }
    }

    /** The highest level that this many points have or are above. */
    private fun levelReachedBy(count: IntArray, points: Double): Int {
        var left = points
        for (level in 255 downTo 1) {
            left -= count[level]
            if (left <= 0) return level
        }
        return 0
    }

    /** By how many degrees the lines of text lean: upright lines leave the clearest gaps between them. */
    fun slant(picture: Grey): Double {
        val small = picture.map { 255 - it }.let { dark ->
            val scale = min(1.0, 600.0 / max(dark.width, dark.height))
            dark.resized(max(1, round(dark.width * scale).toInt()), max(1, round(dark.height * scale).toInt()), Grey.Filter.EVEN)
        }

        fun gaps(angle: Double): Double {
            val rows = (if (angle == 0.0) small else small.turned(angle, whole = false, outside = 0))
                .resized(1, small.height, Grey.Filter.EVEN).levels.map { it.toInt() and 0xff }
            val sum = rows.sum().toDouble()
            return (rows.sumOf { it * it } - sum * sum / rows.size) / rows.size
        }

        val whole = (-MAX_SLANT..MAX_SLANT).maxBy { gaps(it.toDouble()) }
        val best = (-10..10 step 2).map { whole + it / 10.0 }.maxBy(::gaps)
        // A few words can look a little better askew by chance.
        return if (gaps(best) > 1.15 * gaps(0.0)) best else 0.0
    }
}
