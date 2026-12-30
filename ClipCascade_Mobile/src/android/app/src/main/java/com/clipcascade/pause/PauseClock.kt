package com.clipcascade.pause

/**
 * One moment. [wall] is the clock people see, which can be set to anything.
 * [running] counts since the phone was started and cannot, and [start] tells
 * one start of the phone from another (-1 when the phone does not say).
 */
data class Moment(val wall: Long, val running: Long, val start: Int)

/** A pause of sync. [length] is in milliseconds; [NO_END] lasts until somebody ends it. */
data class Pause(val length: Long, val from: Moment) {
    /** Milliseconds left: [NO_END], or 0 and less when it is over. Never more than its length. */
    fun left(now: Moment): Long {
        if (length == NO_END) return NO_END
        return if (sameStart(now)) length - (now.running - from.running)
        // The clock was set back, or is not set yet after a start: rather too long than too short.
        else length - maxOf(0, now.wall - from.wall)
    }

    /** After the phone was started again only its clock can tell, once. From then on the clock no longer matters. */
    fun carriedOver(now: Moment): Pause = if (length == NO_END || sameStart(now)) this else Pause(left(now), now)

    private fun sameStart(now: Moment) = from.start >= 0 && now.start == from.start && now.running >= from.running

    companion object {
        const val NO_END = Long.MAX_VALUE

        /** What was copied up to the end of a pause counts as seen. */
        fun wasSeen(copiedAt: Long, endedAt: Long, now: Long): Boolean =
            // An end in the future means that the clock was set back since. New copies must not wait for it.
            endedAt <= now && copiedAt <= endedAt
    }
}
