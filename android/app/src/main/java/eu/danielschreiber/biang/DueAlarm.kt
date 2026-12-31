package eu.danielschreiber.biang

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.SystemClock
import android.util.Log
import org.json.JSONException
import java.io.IOException
import kotlin.concurrent.thread

/**
 * One exact alarm for the moment the last card is due again. The 15-minute job is far
 * too coarse for learning steps of a few minutes.
 */
object DueAlarm {
    private const val TAG = "Biang"
    private const val KEY_ENABLED = "due_alarm"

    fun setEnabled(context: Context, enabled: Boolean) {
        prefs(context).edit().putBoolean(KEY_ENABLED, enabled).apply()
        if (!enabled) cancel(context)
    }

    private fun enabled(context: Context) = prefs(context).getBoolean(KEY_ENABLED, true)

    /** Asks the server and sets or removes the alarm. Without an answer an alarm stays as it is. */
    fun sync(context: Context) {
        val app = context.applicationContext
        if (!enabled(app)) return
        thread {
            val status = ask() ?: return@thread
            apply(app, status)
        }
    }

    fun apply(context: Context, status: DueStatus) {
        val seconds = alarmDelay(enabled(context), status)
        if (seconds == null) {
            cancel(context)
            return
        }
        val alarms = context.getSystemService(AlarmManager::class.java)
        // A few seconds late, so that the cards really are due.
        val at = SystemClock.elapsedRealtime() + (seconds + 5) * 1000L
        val exact = Build.VERSION.SDK_INT < Build.VERSION_CODES.S || alarms.canScheduleExactAlarms()
        if (exact) {
            alarms.setExactAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, at, intent(context))
        } else {
            alarms.setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, at, intent(context))
        }
    }

    private fun cancel(context: Context) {
        context.getSystemService(AlarmManager::class.java).cancel(intent(context))
    }

    fun ask(timeoutMs: Int = 15_000): DueStatus? = try {
        DueApi.fetch(timeoutMs)
    } catch (e: IOException) {
        Log.w(TAG, "due alarm: no answer", e)
        null
    } catch (e: JSONException) {
        Log.w(TAG, "due alarm: bad answer", e)
        null
    }

    /** The alarm fired: check again, the cards may be done on another device by now. */
    fun fire(context: Context) {
        if (!enabled(context) || MainActivity.reviewingNow) return
        // Short timeout: a broadcast receiver only has about ten seconds.
        val status = ask(timeoutMs = 4_000)
        if (status == null) {
            Notifications.show(context, Kind.ALL_DUE, DueStatus(0, 0, 0, true, ""))
        } else if (status.laterToday > 0) {
            apply(context, status)
        } else if (status.dueNow > 0 && Notifications.show(context, Kind.ALL_DUE, status)) {
            // The 15-minute job must not say the same again today.
            prefs(context).edit().putString("leftover_day", status.day).apply()
        }
    }

    private fun intent(context: Context): PendingIntent = PendingIntent.getBroadcast(
        context, 0, Intent(context, DueAlarmReceiver::class.java),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    private fun prefs(context: Context) = context.getSharedPreferences("reminder", Context.MODE_PRIVATE)
}

class DueAlarmReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val pending = goAsync()
        val app = context.applicationContext
        thread {
            try {
                DueAlarm.fire(app)
            } finally {
                pending.finish()
            }
        }
    }
}
