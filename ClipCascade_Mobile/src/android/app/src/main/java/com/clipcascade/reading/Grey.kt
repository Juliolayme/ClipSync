package com.clipcascade.reading

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.round
import kotlin.math.sin

/**
 * A picture of grey levels, 0 is black. What is done to it counts as in Pillow, which the desktop app uses, so
 * that both apps see the same and the trial in docs/v1/ocr_trial speaks for both. Each step for every point avoids
 * making objects: reading starts in a new process, where Android has not made the code fast yet.
 */
internal class Grey(val width: Int, val height: Int, val levels: ByteArray = ByteArray(width * height)) {
    init {
        require(width > 0 && height > 0 && levels.size == width * height) { "Not a picture" }
    }

    operator fun get(x: Int, y: Int): Int = levels[y * width + x].toInt() and 0xff

    inline fun map(change: (Int) -> Int): Grey {
        val table = ByteArray(256) { change(it).toByte() }
        return Grey(width, height, ByteArray(levels.size) { table[levels[it].toInt() and 0xff] })
    }

    fun histogram(): IntArray = IntArray(256).also { count -> for (level in levels) count[level.toInt() and 0xff]++ }

    fun differenceTo(other: Grey): Grey = Grey(width, height, ByteArray(levels.size) {
        abs((levels[it].toInt() and 0xff) - (other.levels[it].toInt() and 0xff)).toByte()
    })

    /** Only every so many points. */
    fun few(newWidth: Int, newHeight: Int): Grey {
        val columns = IntArray(newWidth) { ((it + 0.5) * width / newWidth).toInt() }
        val result = Grey(newWidth, newHeight)
        for (y in 0 until newHeight) {
            val row = ((y + 0.5) * height / newHeight).toInt() * width
            for (x in 0 until newWidth) result.levels[y * newWidth + x] = levels[row + columns[x]]
        }
        return result
    }

    fun resized(newWidth: Int, newHeight: Int, filter: Filter): Grey {
        val across = if (newWidth == width) this else across(newWidth, filter)
        return if (newHeight == height) across else across.down(newHeight, filter)
    }

    private fun across(newWidth: Int, filter: Filter): Grey {
        val parts = Parts(width, newWidth, filter)
        val result = Grey(newWidth, height)
        var to = 0
        for (y in 0 until height) {
            val row = y * width
            for (x in 0 until newWidth) {
                var sum = HALF
                val first = row + parts.first[x]
                val at = x * parts.most
                for (i in 0 until parts.count[x]) sum += (levels[first + i].toInt() and 0xff) * parts.weights[at + i]
                result.levels[to++] = level(sum)
            }
        }
        return result
    }

    private fun down(newHeight: Int, filter: Filter): Grey {
        val parts = Parts(height, newHeight, filter)
        val result = Grey(width, newHeight)
        val sums = IntArray(width)
        for (y in 0 until newHeight) {
            sums.fill(HALF)
            for (i in 0 until parts.count[y]) {
                val weight = parts.weights[y * parts.most + i]
                val row = (parts.first[y] + i) * width
                for (x in 0 until width) sums[x] += (levels[row + x].toInt() and 0xff) * weight
            }
            for (x in 0 until width) result.levels[y * width + x] = level(sums[x])
        }
        return result
    }

    /** The middle one of all levels in a square of this size around each point. */
    fun middle(size: Int): Grey {
        val around = size / 2
        val rank = size * size / 2
        val result = Grey(width, height)
        val count = IntArray(256)
        for (y in 0 until height) {
            count.fill(0)
            var below = 0 // How many of the square are darker than `now`.
            var now = 0
            fun column(x: Int, change: Int) {
                val at = x.coerceIn(0, width - 1)
                for (row in y - around..y + around) {
                    val level = get(at, row.coerceIn(0, height - 1))
                    count[level] += change
                    if (level < now) below += change
                }
            }
            for (x in -around..around) column(x, 1)
            for (x in 0 until width) {
                if (x > 0) {
                    column(x - around - 1, -1)
                    column(x + around, 1)
                }
                while (below > rank) below -= count[--now]
                while (below + count[now] <= rank) below += count[now++]
                result.levels[y * width + x] = now.toByte()
            }
        }
        return result
    }

    /**
     * Turned against the clock around the middle. [whole] makes the picture larger, so that no corner is cut off,
     * and looks at 16 points for each new one instead of 4. What was outside gets the level [outside].
     */
    fun turned(degrees: Double, whole: Boolean, outside: Int): Grey {
        val angle = -(degrees * PI / 180)
        val cos = round(cos(angle) * 1e15) / 1e15
        val sin = round(sin(angle) * 1e15) / 1e15
        val (middleX, middleY) = width / 2.0 to height / 2.0
        var startX = -cos * middleX - sin * middleY + middleX
        var startY = sin * middleX - cos * middleY + middleY
        var (newWidth, newHeight) = width to height
        if (whole) {
            val xs = listOf(0, width, width, 0).zip(listOf(0, 0, height, height)) { x, y -> cos * x + sin * y + startX }
            val ys = listOf(0, width, width, 0).zip(listOf(0, 0, height, height)) { x, y -> -sin * x + cos * y + startY }
            newWidth = (ceil(xs.max()) - floor(xs.min())).toInt()
            newHeight = (ceil(ys.max()) - floor(ys.min())).toInt()
            val (moveX, moveY) = -(newWidth - width) / 2.0 to -(newHeight - height) / 2.0
            startX += cos * moveX + sin * moveY
            startY += -sin * moveX + cos * moveY
        }
        val result = Grey(newWidth, newHeight)
        for (y in 0 until newHeight) {
            for (x in 0 until newWidth) {
                val fromX = cos * (x + 0.5) + sin * (y + 0.5) + startX
                val fromY = -sin * (x + 0.5) + cos * (y + 0.5) + startY
                val inside = fromX >= 0 && fromX < width && fromY >= 0 && fromY < height
                result.levels[y * newWidth + x] =
                    (if (!inside) outside else if (whole) between16(fromX - 0.5, fromY - 0.5) else between4(fromX - 0.5, fromY - 0.5))
                        .toByte()
            }
        }
        return result
    }

    private fun between4(x: Double, y: Double): Int {
        val column = floor(x).toInt()
        val row = floor(y).toInt()
        val left = max(column, 0)
        val right = min(column + 1, width - 1)
        val upper = onRow(left, right, max(row, 0), x - column)
        val lower = if (row + 1 < height) onRow(left, right, row + 1, x - column) else upper
        return (upper + (lower - upper) * (y - row)).toInt()
    }

    private fun onRow(left: Int, right: Int, y: Int, part: Double): Double =
        get(left, y) + (get(right, y) - get(left, y)) * part

    private fun between16(x: Double, y: Double): Int {
        val column = floor(x).toInt()
        val row = floor(y).toInt()
        val part = x - column
        val first = curveOnRow(column, (row - 1).coerceIn(0, height - 1), part)
        val second = if (row in 0 until height) curveOnRow(column, row, part) else first
        val third = if (row + 1 < height) curveOnRow(column, row + 1, part) else second
        val fourth = if (row + 2 < height) curveOnRow(column, row + 2, part) else third
        return curve(first, second, third, fourth, y - row).coerceIn(0.0, 255.0).toInt()
    }

    private fun curveOnRow(column: Int, y: Int, part: Double): Double = curve(
        get(max(column - 1, 0), y).toDouble(), get(column.coerceIn(0, width - 1), y).toDouble(),
        get(min(column + 1, width - 1), y).toDouble(), get(min(column + 2, width - 1), y).toDouble(), part)

    private fun curve(one: Double, two: Double, three: Double, four: Double, part: Double): Double =
        two + part * (three - one + part * (2 * (one - two) + three - four + part * (two - one - three + four)))

    /** What the note of a camera says about how the picture was held, as in Exif. */
    fun upright(orientation: Int): Grey {
        if (orientation !in 2..8) return this
        val sideways = orientation >= 5
        val result = if (sideways) Grey(height, width) else Grey(width, height)
        val right = width - 1
        val bottom = height - 1
        for (y in 0 until result.height) {
            for (x in 0 until result.width) {
                result.levels[y * result.width + x] = when (orientation) {
                    2 -> get(right - x, y)
                    3 -> get(right - x, bottom - y)
                    4 -> get(x, bottom - y)
                    5 -> get(y, x)
                    6 -> get(y, bottom - x)
                    7 -> get(right - y, bottom - x)
                    else -> get(right - y, x)
                }.toByte()
            }
        }
        return result
    }

    /** How the levels around a new point count, up to [reach] old points away. */
    enum class Filter(val reach: Double) {
        EVEN(0.5) {
            override fun weight(away: Double) = if (away > -0.5 && away <= 0.5) 1.0 else 0.0
        },
        LINEAR(1.0) {
            override fun weight(away: Double) = max(0.0, 1 - abs(away))
        },
        SHARP(3.0) { // Lanczos
            override fun weight(away: Double) = if (away >= -3 && away < 3) wave(away) * wave(away / 3) else 0.0
            private fun wave(at: Double) = if (at == 0.0) 1.0 else sin(at * PI) / (at * PI)
        };

        abstract fun weight(away: Double): Double
    }

    /** Which old points make a new one, and how much each counts. */
    private class Parts(size: Int, newSize: Int, filter: Filter) {
        private val scale = size.toDouble() / newSize
        private val wider = max(1.0, scale)
        private val reach = filter.reach * wider
        val most = ceil(reach).toInt() * 2 + 1
        val first = IntArray(newSize)
        val count = IntArray(newSize)
        val weights = IntArray(newSize * most)

        init {
            val exact = DoubleArray(most)
            for (at in 0 until newSize) {
                val middle = (at + 0.5) * scale
                first[at] = max(0, (middle - reach + 0.5).toInt())
                count[at] = min(size, (middle + reach + 0.5).toInt()) - first[at]
                var sum = 0.0
                for (i in 0 until count[at]) {
                    exact[i] = filter.weight((i + first[at] - middle + 0.5) / wider)
                    sum += exact[i]
                }
                for (i in 0 until count[at]) {
                    val weight = (if (sum != 0.0) exact[i] / sum else exact[i]) * (1 shl BITS)
                    weights[at * most + i] = (if (weight < 0) weight - 0.5 else weight + 0.5).toInt()
                }
            }
        }
    }

    private companion object {
        const val BITS = 22
        const val HALF = 1 shl (BITS - 1)
        fun level(sum: Int): Byte = (sum shr BITS).coerceIn(0, 255).toByte()
    }
}
