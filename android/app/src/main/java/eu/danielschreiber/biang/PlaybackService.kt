package eu.danielschreiber.biang

import android.app.Notification
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.drawable.Icon
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.SystemClock
import android.util.Log

/** Keeps the process alive while the page plays audio in the background. */
class PlaybackService : Service() {
    private val handler = Handler(Looper.getMainLooper())
    private val idleStop = Runnable { quit() }
    private var lastStartId = 0

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        lastStartId = startId
        // Must happen for every startForegroundService(), even if we stop right away.
        Notifications.createChannels(this)
        startForeground(
            Notifications.PLAYBACK_ID,
            notification(),
            ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK,
        )
        instance = this
        when {
            intent?.action == ACTION_STOP -> {
                MainActivity.pauseAudio()
                wanted = false
                quit()
            }
            !wanted -> quit()
            else -> onPlayingChanged(playing)
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        handler.removeCallbacks(idleStop)
        if (instance === this) instance = null
        super.onDestroy()
    }

    // Stories play sentence by sentence with loading gaps: wait before stopping.
    private fun onPlayingChanged(now: Boolean) {
        handler.removeCallbacks(idleStop)
        if (!now) handler.postDelayed(idleStop, IDLE_STOP_MS)
    }

    // stopSelf(startId) does nothing while a newer start is still pending.
    private fun quit() {
        handler.removeCallbacks(idleStop)
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf(lastStartId)
    }

    private fun notification(): Notification {
        val open = Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        val stop = Intent(this, PlaybackService::class.java).setAction(ACTION_STOP)
        val stopAction = Notification.Action.Builder(
            Icon.createWithResource(this, R.drawable.ic_notification),
            getString(R.string.playback_stop),
            PendingIntent.getService(this, 0, stop, PendingIntent.FLAG_IMMUTABLE),
        ).build()
        return Notification.Builder(this, Notifications.CHANNEL_PLAYBACK)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(getString(R.string.playback_title))
            .setContentIntent(PendingIntent.getActivity(this, 0, open, PendingIntent.FLAG_IMMUTABLE))
            .addAction(stopAction)
            .setOngoing(true)
            .build()
    }

    companion object {
        private const val ACTION_STOP = "eu.danielschreiber.biang.STOP"
        private const val IDLE_STOP_MS = 20_000L
        private const val GAP_MS = 3_000L

        @Volatile
        var playing = false
            private set

        private var wanted = false
        private var instance: PlaybackService? = null

        /** Also true in the short gap between two sentences of a story. */
        val playingOrInGap: Boolean
            get() = playing || SystemClock.elapsedRealtime() - stoppedAt < GAP_MS

        private var stoppedAt = -GAP_MS

        fun reportPlaying(now: Boolean) {
            if (playing && !now) stoppedAt = SystemClock.elapsedRealtime()
            playing = now
            instance?.onPlayingChanged(now)
        }

        fun start(context: Context) {
            wanted = true
            try {
                context.startForegroundService(Intent(context, PlaybackService::class.java))
            } catch (e: IllegalStateException) {
                // Includes ForegroundServiceStartNotAllowedException.
                wanted = false
                Log.w("Biang", "playback service not started", e)
            }
        }

        // Not stopService(): stopping before startForeground() ran would crash the app.
        fun stop() {
            wanted = false
            instance?.quit()
        }
    }
}
