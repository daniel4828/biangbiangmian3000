package eu.danielschreiber.biang

import android.webkit.JavascriptInterface

/** window.BiangNative. Calls arrive on a background thread. */
class NativeBridge(private val activity: MainActivity) {
    @JavascriptInterface
    fun setPull(allowed: Boolean) {
        activity.runOnUiThread { activity.pullAllowed = allowed }
    }

    @JavascriptInterface
    fun setBar(color: String) {
        activity.runOnUiThread { activity.setBarColor(color) }
    }

    @JavascriptInterface
    fun setPlaying(playing: Boolean) {
        activity.runOnUiThread { PlaybackService.reportPlaying(playing) }
    }
}
