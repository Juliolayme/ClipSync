package com.clipcascade.pause

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PauseClockTest {
    private val minute = 60_000L
    private val noon = 1_800_000_000_000L
    private val from = Moment(noon, 500 * minute, 7)
    private val pause = Pause(15 * minute, from)

    private fun later(minutes: Long, clock: Long = minutes, start: Int = 7) =
        Moment(noon + clock * minute, (500 + minutes) * minute, start)

    @Test
    fun `it runs out after its length`() {
        assertEquals(15 * minute, pause.left(from))
        assertEquals(5 * minute, pause.left(later(10)))
        assertEquals(0, pause.left(later(15)))
        assertEquals(-minute, pause.left(later(16)))
    }

    @Test
    fun `a changed clock makes it neither longer nor shorter`() {
        for (clock in listOf(-5000L, 0L, 14L, 99_999L)) assertEquals(5 * minute, pause.left(later(10, clock)))
    }

    @Test
    fun `after a start of the phone the clock tells`() {
        fun started(clock: Long) = Moment(noon + clock * minute, 1 * minute, 8)
        assertEquals(5 * minute, pause.left(started(10)))
        assertTrue(pause.left(started(16)) <= 0)
        // A clock that was set back, or starts in 1970: never longer than chosen.
        assertEquals(15 * minute, pause.left(started(-9999)))
        assertEquals(15 * minute, pause.left(Moment(0, minute, 8)))
    }

    @Test
    fun `from then on the clock no longer matters`() {
        val carried = pause.carriedOver(Moment(0, minute, 8))
        assertEquals(15 * minute, carried.length)
        assertEquals(3 * minute, carried.left(Moment(0, 13 * minute, 8)))
        assertEquals(3 * minute, carried.left(Moment(noon, 13 * minute, 8)))
        assertEquals(pause, pause.carriedOver(later(3)))
        assertEquals("a phone that does not count its starts", 5 * minute, Pause(15 * minute, from.copy(start = -1)).left(later(10, start = -1)))
    }

    @Test
    fun `without an end it stays`() {
        val open = Pause(Pause.NO_END, from)
        assertEquals(Pause.NO_END, open.left(later(999_999)))
        assertEquals(open, open.carriedOver(Moment(0, 0, 9)))
    }

    @Test
    fun `what was copied during a pause counts as seen afterwards`() {
        assertTrue(Pause.wasSeen(noon - 1, noon, noon + minute))
        assertTrue(Pause.wasSeen(noon, noon, noon + minute))
        assertFalse(Pause.wasSeen(noon + 1, noon, noon + minute))
        assertFalse("there was no pause yet", Pause.wasSeen(noon, 0, noon))
        assertFalse("the clock was set back by a day", Pause.wasSeen(noon - 1400 * minute, noon, noon - 1440 * minute))
    }
}
