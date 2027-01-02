package com.clipcascade.look

/**
 * Whether this phone keeps up with the effects, from how long each frame took. Nothing of Android in here, see PaceTest.
 * Slow means that most frames of two parts in a row took longer than `limit`. Parts that are fine end it after a while,
 * so that nobody has to be asked about every frame for ever.
 */
internal class Pace(private val limit: Double) {
    enum class Answer { NOT_YET, FINE, SLOW }

    private var skipped = 0
    private var frames = 0
    private var late = 0
    private var slowParts = 0
    private var fineParts = 0

    fun add(milliseconds: Double): Answer {
        if (skipped < WARMING_UP) {
            skipped++
            return Answer.NOT_YET
        }
        frames++
        if (milliseconds > limit) late++
        if (frames < PART) return Answer.NOT_YET
        val isSlow = late * 2 > PART
        frames = 0
        late = 0
        if (isSlow) slowParts++ else {
            slowParts = 0
            fineParts++
        }
        return if (slowParts == 2) Answer.SLOW else if (fineParts == ENOUGH) Answer.FINE else Answer.NOT_YET
    }

    companion object {
        const val WARMING_UP = 40 // The first frames of an app are slow on every phone.
        const val PART = 60
        const val ENOUGH = 15 // about a quarter of a minute of movement

        /** Fewer than twenty pictures in a second, or three of the screen's own frames where that is slower. */
        fun limitAt(refreshRate: Float) = maxOf(50.0, 3000.0 / refreshRate.coerceAtLeast(1f))
    }
}
