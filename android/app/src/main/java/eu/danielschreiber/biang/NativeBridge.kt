package eu.danielschreiber.biang

import android.webkit.JavascriptInterface

/** window.BiangNative. Calls arrive on a background thread. */
class NativeBridge(private val activity: MainActivity) {
    @JavascriptInterface
    fun setPull(allowed: Boolean) {
        activity.runOnUiThread { activity.pullAllowed = allowed }
    }

    @JavascriptInterface
    fun setBars(top: String, bottom: String) {
        activity.runOnUiThread { activity.setBarColors(top, bottom) }
    }

    @JavascriptInterface
    fun setPlaying(playing: Boolean) {
        activity.runOnUiThread { PlaybackService.reportPlaying(playing) }
    }

    /** Called on every view change of the page; `enabled` is the switch in its settings. */
    @JavascriptInterface
    fun dueReminder(enabled: Boolean, view: String) {
        activity.runOnUiThread {
            MainActivity.reviewing = view == "review"
            DueAlarm.setEnabled(activity, enabled)
            // The done screen can stay open while the phone is locked or put away.
            if (view == "done" || view == "settings") DueAlarm.sync(activity)
        }
    }
}
