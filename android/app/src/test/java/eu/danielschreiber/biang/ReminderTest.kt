package eu.danielschreiber.biang

import org.junit.Assert.assertEquals
import org.junit.Test

class ReminderTest {
    private val day = "2026-12-23"
    private val none = Notified(null, null)
    private val leftovers = DueStatus(dueNow = 3, laterToday = 0, otherDue = 0, ready = true, day = day)
    private val daily = DueStatus(dueNow = 0, laterToday = 0, otherDue = 20, ready = false, day = day)

    @Test
    fun clearWhenNothingIsDue() {
        val s = DueStatus(dueNow = 0, laterToday = 2, otherDue = 0, ready = false, day = day)
        assertEquals(Decision.CLEAR, decide(s, 12, none))
    }

    @Test
    fun alarmForTheLastCardComingBack() {
        val pending = DueStatus(0, 7, 0, false, day, lastDueInS = 480)
        assertEquals(480, alarmDelay(true, pending))
        assertEquals(null, alarmDelay(false, pending))
        assertEquals(null, alarmDelay(true, leftovers))
    }

    @Test
    fun leftoverWithinItsHours() {
        assertEquals(Decision.NOTHING, decide(leftovers, 7, none))
        assertEquals(Decision.LEFTOVER, decide(leftovers, 8, none))
        assertEquals(Decision.LEFTOVER, decide(leftovers, 22, none))
        assertEquals(Decision.NOTHING, decide(leftovers, 23, none))
    }

    @Test
    fun leftoverOncePerDay() {
        assertEquals(Decision.NOTHING, decide(leftovers, 12, Notified(day, null)))
        assertEquals(Decision.LEFTOVER, decide(leftovers, 12, Notified("2026-12-22", day)))
    }

    @Test
    fun dailyOnlyInTheEvening() {
        assertEquals(Decision.NOTHING, decide(daily, 16, none))
        assertEquals(Decision.DAILY, decide(daily, 17, none))
        assertEquals(Decision.DAILY, decide(daily, 22, none))
        assertEquals(Decision.NOTHING, decide(daily, 23, none))
    }

    @Test
    fun dailyOncePerDay() {
        assertEquals(Decision.NOTHING, decide(daily, 18, Notified(null, day)))
        assertEquals(Decision.DAILY, decide(daily, 18, Notified(day, "2026-12-22")))
    }

    @Test
    fun nothingWhileOnlyWaiting() {
        val s = DueStatus(dueNow = 1, laterToday = 1, otherDue = 0, ready = false, day = day)
        assertEquals(Decision.NOTHING, decide(s, 18, none))
    }
}
