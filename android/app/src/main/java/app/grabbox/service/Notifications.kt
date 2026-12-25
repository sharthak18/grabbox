package app.grabbox.service

import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat
import app.grabbox.GrabBoxApp
import app.grabbox.MainActivity
import app.grabbox.R
import app.grabbox.work.DownloadService

/**
 * The notification shade, for the downloads that are running.
 *
 * The notification is the app's main handle on a download that is
 * happening while the app is in the background, so it carries the three
 * actions that matter: Pause, Resume and Cancel. A user should be able
 * to act on a download from the shade without opening the app.
 *
 * Each download gets its own notification, so several downloads can be
 * watched at once.
 */
object Notifications {

    /** The notification id for a job. Stable, so updates replace it. */
    fun idFor(jobId: String): Int = jobId.hashCode()

    /**
     * A progress notification with the actions attached.
     *
     * [percent] below zero means "working, but we cannot say how far
     * along it is", which is what a job that has just started looks
     * like.
     */
    fun progress(
        context: Context,
        jobId: String,
        title: String,
        text: String,
        percent: Float,
        paused: Boolean = false,
        speed: String? = null,
        eta: String? = null,
    ): Notification {
        val builder = NotificationCompat.Builder(context, GrabBoxApp.CHANNEL_DOWNLOADS)
            .setSmallIcon(R.drawable.ic_stat_grabbox)
            .setContentTitle(title)
            .setContentText(text)
            .setOnlyAlertOnce(true)
            .setOngoing(!paused)
            .setContentIntent(openApp(context))
            .setPriority(NotificationCompat.PRIORITY_LOW)

        if (percent >= 0) {
            builder.setProgress(100, percent.toInt(), false)
        } else {
            builder.setProgress(100, 0, true)
        }

        // The three actions a user needs from the shade.
        if (paused) {
            builder.addAction(
                R.drawable.ic_stat_grabbox,
                "Resume",
                serviceAction(context, DownloadService.ACTION_RESUME, jobId),
            )
        } else {
            builder.addAction(
                R.drawable.ic_stat_grabbox,
                "Pause",
                serviceAction(context, DownloadService.ACTION_PAUSE, jobId),
            )
        }
        builder.addAction(
            R.drawable.ic_stat_grabbox,
            "Cancel",
            serviceAction(context, DownloadService.ACTION_CANCEL, jobId),
        )

        if (speed != null || eta != null) {
            val details = listOfNotNull(speed, eta).joinToString(" · ")
            if (details.isNotBlank()) builder.setSubText(details)
        }
        return builder.build()
    }

    /** A notification for a download that finished. */
    fun done(context: Context, jobId: String, title: String, text: String): Notification =
        NotificationCompat.Builder(context, GrabBoxApp.CHANNEL_DOWNLOADS)
            .setSmallIcon(R.drawable.ic_stat_grabbox)
            .setContentTitle("Download complete")
            .setContentText(text.ifBlank { title })
            .setAutoCancel(true)
            .setContentIntent(openApp(context))
            .build()

    /** A notification for a download that failed. */
    fun failed(context: Context, jobId: String, error: String): Notification =
        NotificationCompat.Builder(context, GrabBoxApp.CHANNEL_DOWNLOADS)
            .setSmallIcon(R.drawable.ic_stat_grabbox)
            .setContentTitle("Download failed")
            .setContentText(error.take(160))
            .setAutoCancel(true)
            .setContentIntent(openApp(context))
            .addAction(
                R.drawable.ic_stat_grabbox,
                "Cancel",
                serviceAction(context, DownloadService.ACTION_CANCEL, jobId),
            )
            .build()

    /** Post a notification. */
    fun show(context: Context, jobId: String, notification: Notification) {
        context.getSystemService(NotificationManager::class.java)
            ?.notify(idFor(jobId), notification)
    }

    /** Remove a notification. */
    fun clear(context: Context, jobId: String) {
        context.getSystemService(NotificationManager::class.java)
            ?.cancel(idFor(jobId))
    }

    /** A pending intent that opens the app. */
    private fun openApp(context: Context): PendingIntent = PendingIntent.getActivity(
        context, 0, Intent(context, MainActivity::class.java),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    /** A pending intent that asks the service to do something. */
    private fun serviceAction(context: Context, action: String, jobId: String): PendingIntent {
        val intent = Intent(context, DownloadService::class.java)
            .setAction(action)
            .putExtra(DownloadService.EXTRA_JOB_ID, jobId)
        val requestCode = (action + jobId).hashCode()
        return PendingIntent.getService(
            context, requestCode, intent,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
    }
}
