package eu.danielschreiber.biang

import android.util.Log
import android.webkit.CookieManager
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/** GET /api/review/due-status with the WebView's login cookie. Blocks; call off the main thread. */
object DueApi {
    /** Null if logged out or the server answered with an error. */
    fun fetch(timeoutMs: Int = 15_000, onOpen: (HttpURLConnection) -> Unit = {}): DueStatus? {
        val cookie = CookieManager.getInstance().getCookie(AppConfig.HOME)
        if (cookie.isNullOrBlank()) return null
        val open = URL(AppConfig.HOME + "api/review/due-status").openConnection() as HttpURLConnection
        onOpen(open)
        try {
            open.setRequestProperty("Cookie", cookie)
            open.setRequestProperty("Accept", "application/json")
            open.connectTimeout = timeoutMs
            open.readTimeout = timeoutMs
            open.instanceFollowRedirects = false
            val code = open.responseCode
            if (code != HttpURLConnection.HTTP_OK) {
                // 401 = logged out
                Log.w("Biang", "due-status answered $code")
                return null
            }
            val json = JSONObject(open.inputStream.bufferedReader().use { it.readText() })
            return DueStatus(
                dueNow = json.getInt("due_now"),
                laterToday = json.getInt("later_today"),
                otherDue = json.getInt("other_due"),
                ready = json.getBoolean("ready"),
                day = json.getString("day"),
                lastDueInS = if (json.isNull("last_due_in_s")) null else json.getInt("last_due_in_s"),
            )
        } finally {
            open.disconnect()
        }
    }
}
