package com.clipcascade.look

import com.clipcascade.look.Pace.Answer
import org.junit.Assert.assertEquals
import org.junit.Test

class PaceTest {
    private fun Pace.addAll(count: Int, milliseconds: (Int) -> Double): Answer {
        repeat(count) { number -> add(milliseconds(number)).let { if (it != Answer.NOT_YET) return it } }
        return Answer.NOT_YET
    }

    private fun warm() = Pace(50.0).apply { addAll(Pace.WARMING_UP) { 500.0 } }

    @Test fun aSlowPhoneIsFoundAfterTwoParts() {
        val pace = warm()
        assertEquals(Answer.NOT_YET, pace.addAll(2 * Pace.PART - 1) { 90.0 })
        assertEquals(Answer.SLOW, pace.add(90.0))
    }

    @Test fun aStartThatIsSlowSaysNothing() {
        val pace = warm()
        assertEquals(Answer.NOT_YET, pace.addAll(Pace.PART) { 90.0 })
        assertEquals(Answer.FINE, pace.addAll(100 * Pace.PART) { 12.0 })
    }

    @Test fun aFewLateFramesAreNoSlowPhone() {
        assertEquals(Answer.FINE, warm().addAll(100 * Pace.PART) { if (it % 3 == 0) 200.0 else 16.0 })
    }

    @Test fun slowPartsApartFromEachOtherDoNotCount() {
        assertEquals(Answer.FINE, warm().addAll(100 * Pace.PART) { if (it / Pace.PART % 2 == 0) 90.0 else 16.0 })
    }

    @Test fun aScreenThatIsSlowByItselfGetsMoreTime() {
        assertEquals(50.0, Pace.limitAt(120f), 0.01)
        assertEquals(50.0, Pace.limitAt(60f), 0.01)
        assertEquals(100.0, Pace.limitAt(30f), 0.01)
    }
}
