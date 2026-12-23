package eu.danielschreiber.biang

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import android.util.Log
import android.webkit.CookieManager
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.util.Calendar
import kotlin.concurrent.thread

/** Polls the server every 15 minutes (no push, so it also works on phones without Google services). */
class ReminderJob : JobService() {
    @Volatile
    private var worker: Thread? = null

    @Volatile
    private var connection: HttpURLConnection? = null

    override fun onStartJob(params: JobParameters): Boolean {
        if (MainActivity.visible) return false
        val context = applicationContext
        worker = thread {
            try {
                poll(context)
            } catch (e: IOException) {
                Log.w(TAG, "reminder check failed", e)
            } catch (e: JSONException) {
                Log.w(TAG, "reminder check: bad answer", e)
            } finally {
                jobFinished(params, false)
            }
        }
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean {
        worker?.interrupt()
        // Closing a TLS socket is network I/O, so not on the main thread.
        connection?.let { open -> thread { open.disconnect() } }
        return false
    }

    private fun poll(context: Context) {
        val cookie = CookieManager.getInstance().getCookie(AppConfig.HOME)
        if (cookie.isNullOrBlank()) return
        val status = fetch(cookie) ?: return

        val prefs = context.getSharedPreferences("reminder", Context.MODE_PRIVATE)
        val notified = Notified(prefs.getString("leftover_day", null), prefs.getString("daily_day", null))
        val hour = Calendar.getInstance().get(Calendar.HOUR_OF_DAY)
        when (decide(status, hour, notified)) {
            Decision.LEFTOVER -> if (Notifications.show(context, Kind.LEFTOVER, status)) {
                prefs.edit().putString("leftover_day", status.day).apply()
            }
            Decision.DAILY -> if (Notifications.show(context, Kind.DAILY, status)) {
                prefs.edit().putString("daily_day", status.day).apply()
            }
            Decision.CLEAR -> Notifications.cancel(context)
            Decision.NOTHING -> Unit
        }
    }

    private fun fetch(cookie: String): DueStatus? {
        val open = URL(AppConfig.HOME + "api/review/due-status").openConnection() as HttpURLConnection
        connection = open
        try {
            open.setRequestProperty("Cookie", cookie)
            open.setRequestProperty("Accept", "application/json")
            open.connectTimeout = TIMEOUT_MS
            open.readTimeout = TIMEOUT_MS
            open.instanceFollowRedirects = false
            val code = open.responseCode
            if (code != HttpURLConnection.HTTP_OK) {
                // 401 = logged out
                Log.w(TAG, "due-status answered $code")
                return null
            }
            val json = JSONObject(open.inputStream.bufferedReader().use { it.readText() })
            return DueStatus(
                dueNow = json.getInt("due_now"),
                laterToday = json.getInt("later_today"),
                otherDue = json.getInt("other_due"),
                ready = json.getBoolean("ready"),
                day = json.getString("day"),
            )
        } finally {
            open.disconnect()
            connection = null
        }
    }

    companion object {
        private const val TAG = "Biang"
        private const val JOB_ID = 1
        private const val TIMEOUT_MS = 15_000
        private const val PERIOD_MS = 15 * 60 * 1000L

        fun schedule(context: Context) {
            val scheduler = context.getSystemService(JobScheduler::class.java)
            if (scheduler.getPendingJob(JOB_ID) != null) return
            val job = JobInfo.Builder(JOB_ID, ComponentName(context, ReminderJob::class.java))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPeriodic(PERIOD_MS)
                .setPersisted(true)
                .build()
            if (scheduler.schedule(job) != JobScheduler.RESULT_SUCCESS) {
                Log.w(TAG, "reminder job not scheduled")
            }
        }
    }
}
