package eu.danielschreiber.biang

import android.Manifest
import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build

/** The channels are the user's on/off switches. */
object Notifications {
    const val CHANNEL_LEFTOVER = "leftover"
    const val CHANNEL_DAILY = "daily"
    const val CHANNEL_PLAYBACK = "playback"
    const val PLAYBACK_ID = 2
    private const val REMINDER_ID = 1

    fun createChannels(context: Context) {
        val channels = listOf(
            Triple(CHANNEL_LEFTOVER, R.string.channel_leftover, NotificationManager.IMPORTANCE_DEFAULT),
            Triple(CHANNEL_DAILY, R.string.channel_daily, NotificationManager.IMPORTANCE_DEFAULT),
            Triple(CHANNEL_PLAYBACK, R.string.channel_playback, NotificationManager.IMPORTANCE_LOW),
        ).map { (id, name, importance) -> NotificationChannel(id, context.getString(name), importance) }
        manager(context).createNotificationChannels(channels)
    }

    private fun canPost(context: Context): Boolean =
        manager(context).areNotificationsEnabled() &&
            (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
                context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) ==
                PackageManager.PERMISSION_GRANTED)

    /** False if Android does not let us post; the day then stays unmarked. */
    @SuppressLint("MissingPermission")
    fun show(context: Context, kind: Kind, status: DueStatus): Boolean {
        if (!canPost(context)) return false
        createChannels(context)
        val resources = context.resources
        val channel: String
        val title: String
        val text: String
        when (kind) {
            Kind.LEFTOVER -> {
                channel = CHANNEL_LEFTOVER
                title = context.getString(R.string.leftover_title)
                text = resources.getQuantityString(R.plurals.leftover_text, status.dueNow, status.dueNow)
            }
            Kind.DAILY -> {
                val count = status.dueNow + status.otherDue
                channel = CHANNEL_DAILY
                title = context.getString(R.string.daily_title)
                text = resources.getQuantityString(R.plurals.daily_text, count, count)
            }
            Kind.ALL_DUE -> {
                channel = CHANNEL_LEFTOVER
                title = context.getString(R.string.all_due_title)
                // 0 = the server was not reachable when the alarm fired.
                text = if (status.dueNow == 0) {
                    context.getString(R.string.all_due_text_offline)
                } else {
                    resources.getQuantityString(R.plurals.leftover_text, status.dueNow, status.dueNow)
                }
            }
        }
        val open = Intent(context, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        val content = PendingIntent.getActivity(
            context, 0, open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val notification = Notification.Builder(context, channel)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setContentIntent(content)
            .setAutoCancel(true)
            .build()
        manager(context).notify(REMINDER_ID, notification)
        return true
    }

    fun cancel(context: Context) {
        manager(context).cancel(REMINDER_ID)
    }

    private fun manager(context: Context): NotificationManager =
        context.getSystemService(NotificationManager::class.java)
}
