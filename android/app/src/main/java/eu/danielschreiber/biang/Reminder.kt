package eu.danielschreiber.biang

/** Answer of GET /api/review/due-status. */
data class DueStatus(
    val dueNow: Int,
    val laterToday: Int,
    val otherDue: Int,
    val ready: Boolean,
    val day: String,
    /** Seconds until the last card that comes back today; null if none does. */
    val lastDueInS: Int? = null,
)

/** Anki days on which each reminder was already shown. */
data class Notified(val leftoverDay: String?, val dailyDay: String?)

enum class Kind { LEFTOVER, DAILY, ALL_DUE }

/** CLEAR removes a shown reminder: nothing is left to do. */
enum class Decision { NOTHING, LEFTOVER, DAILY, CLEAR }

fun decide(s: DueStatus, hour: Int, n: Notified): Decision = when {
    s.dueNow + s.otherDue == 0 -> Decision.CLEAR
    s.ready && n.leftoverDay != s.day && hour in 8..22 -> Decision.LEFTOVER
    !s.ready && s.otherDue > 0 && n.dailyDay != s.day && hour in 17..22 -> Decision.DAILY
    else -> Decision.NOTHING
}

/** Seconds after which the last card is due again, or null if no alarm is needed. */
fun alarmDelay(enabled: Boolean, s: DueStatus): Int? =
    if (enabled && s.laterToday > 0) s.lastDueInS else null
