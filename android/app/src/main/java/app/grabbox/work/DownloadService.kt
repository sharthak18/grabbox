package app.grabbox.work

import android.app.Notification
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import app.grabbox.service.NetworkPolicy
import app.grabbox.service.Notifications
import com.yausername.youtubedl_android.YoutubeDL
import java.io.File

/**
 * Foreground service that actually runs the downloads: one thread per job,
 * walking the retry ladder, reporting progress into JobStore and into the
 * notification shade. Downloads keep going when the app is swiped away.
 */
class DownloadService : Service() {

    companion object {
        const val ACTION_START = "app.grabbox.action.START_DOWNLOAD"
        const val ACTION_CANCEL = "app.grabbox.action.CANCEL_DOWNLOAD"
        const val ACTION_PAUSE = "app.grabbox.action.PAUSE_DOWNLOAD"
        const val ACTION_RESUME = "app.grabbox.action.RESUME_DOWNLOAD"
        const val EXTRA_JOB_ID = "jobId"
        private const val NOTIFY_ACTIVE = 1001

        /** IDM manners: this many at once, the rest wait their turn. */
        const val MAX_PARALLEL = 2

        fun start(context: Context, jobId: String) {
            val intent = Intent(context, DownloadService::class.java)
                .setAction(ACTION_START)
                .putExtra(EXTRA_JOB_ID, jobId)
            context.startForegroundService(intent)
        }

        fun cancel(context: Context, jobId: String) {
            val intent = Intent(context, DownloadService::class.java)
                .setAction(ACTION_CANCEL)
                .putExtra(EXTRA_JOB_ID, jobId)
            context.startService(intent)
        }

        fun pause(context: Context, jobId: String) {
            val intent = Intent(context, DownloadService::class.java)
                .setAction(ACTION_PAUSE)
                .putExtra(EXTRA_JOB_ID, jobId)
            context.startService(intent)
        }

        fun resume(context: Context, jobId: String) {
            val intent = Intent(context, DownloadService::class.java)
                .setAction(ACTION_RESUME)
                .putExtra(EXTRA_JOB_ID, jobId)
            context.startForegroundService(intent)
        }
    }

    private val running = java.util.concurrent.ConcurrentHashMap.newKeySet<String>()
    private val canceled = java.util.concurrent.ConcurrentHashMap.newKeySet<String>()
    private val paused = java.util.concurrent.ConcurrentHashMap.newKeySet<String>()
    private val slotHolders = java.util.concurrent.ConcurrentHashMap.newKeySet<String>()
    private val slots = java.util.concurrent.Semaphore(MAX_PARALLEL)

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_CANCEL -> {
                val id = intent.getStringExtra(EXTRA_JOB_ID) ?: return START_NOT_STICKY
                canceled.add(id)
                paused.remove(id)
                YoutubeDL.getInstance().destroyProcessById(id)
                JobStore.update(id) {
                    if (it.active || it.status == "paused") {
                        it.copy(status = "canceled")
                    } else {
                        it
                    }
                }
                if (!JobStore.hasActive()) stopIfIdle()
                return START_NOT_STICKY
            }
            ACTION_PAUSE -> {
                val id = intent.getStringExtra(EXTRA_JOB_ID) ?: return START_NOT_STICKY
                paused.add(id)
                // Killing the process mid-stream is safe: the .part file
                // stays, and Resume continues it instead of restarting.
                YoutubeDL.getInstance().destroyProcessById(id)
                JobStore.update(id) {
                    if (it.active) it.copy(status = "paused") else it
                }
                return START_NOT_STICKY
            }
            ACTION_RESUME -> {
                val id = intent.getStringExtra(EXTRA_JOB_ID) ?: return START_NOT_STICKY
                paused.remove(id)
                canceled.remove(id)
                if (!running.contains(id)) {
                    running.add(id)
                    startInForeground(id)
                    Thread { runJob(id) }.start()
                }
                return START_STICKY
            }
            ACTION_START -> {
                val id = intent.getStringExtra(EXTRA_JOB_ID) ?: return START_NOT_STICKY
                paused.remove(id)
                canceled.remove(id)
                if (!running.contains(id)) {
                    running.add(id)
                    startInForeground(id)
                    Thread { runJob(id) }.start()
                }
                return START_STICKY
            }
        }
        return START_NOT_STICKY
    }

    private fun startInForeground(jobId: String) {
        val notification = progressNotification(jobId, "Getting ready…", -1f)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NOTIFY_ACTIVE, notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC,
            )
        } else {
            startForeground(NOTIFY_ACTIVE, notification)
        }
    }

    // ------------------------------------------------------------- worker --

    private fun runJob(jobId: String) {
        val job = JobStore.get(jobId) ?: return stopIfIdle()
        val outDir = File(job.outDir).apply { mkdirs() }
        val ladder = Engine.ladder(job.url)

        // At most MAX_PARALLEL at once; the rest wait their turn. A pause
        // or cancel that lands while waiting is honoured before we start.
        while (!slots.tryAcquire(500, java.util.concurrent.TimeUnit.MILLISECONDS)) {
            if (jobId in canceled || jobId in paused) return finish(jobId)
        }
        slotHolders.add(jobId)
        JobStore.update(jobId) { it.copy(status = "running", attempts = ladder.size) }

        // The horse takes direct files: segmented and resumable. Any
        // failure that isn't an explicit pause/cancel falls through to
        // the yt-dlp ladder below, exactly like the Python core.
        if (Engine.turbo && !job.playlist && job.kind == "file") {
            if (runHorse(jobId, job, outDir)) return finish(jobId)
        }

        var lastError = ""
        var lastHint = ""
        ladder.forEachIndexed { index, (_, rungArgs) ->
            if (jobId in canceled) return finish(jobId)
            if (jobId in paused) return finish(jobId)
            val attempt = index + 1
            JobStore.update(jobId) { it.copy(attempt = attempt, percent = -1f) }
            val request = Engine.buildRequest(
                job.url, job.kind, job.quality, outDir, job.playlist,
                job.customName, rungArgs,
            )
            var lastNotify = 0L
            try {
                YoutubeDL.getInstance().execute(request, jobId) { progress, eta, line ->
                    val now = System.currentTimeMillis()
                    // youtubedl-android reports progress in 0..1; convert to percent.
                    val pct = when {
                        progress.isNaN() || progress < 0f -> -1f
                        progress <= 1f -> progress * 100f
                        else -> progress
                    }
                    JobStore.update(jobId) { it.copy(percent = pct, etaSec = eta) }
                    // final filename often arrives on output lines
                    if (line != null) {
                        extractPath(line)?.let { path ->
                            JobStore.update(jobId) {
                                it.copy(filePath = path, filename = File(path).name)
                            }
                        }
                    }
                    if (now - lastNotify > 1200) {
                        lastNotify = now
                        notifyProgress(jobId)
                    }
                }
                // execute() throws on non-zero exit; reaching here = success
                val final = JobStore.get(jobId)?.filePath
                    ?: newestFile(outDir)?.absolutePath
                    ?: outDir.absolutePath
                JobStore.update(jobId) {
                    it.copy(status = "done", percent = 100f, filePath = final,
                        filename = File(final).name, error = null, hint = null)
                }
                notifyDone(jobId)
                return finish(jobId)
            } catch (e: Exception) {
                if (jobId in paused) {
                    // Paused on purpose: keep the .part, keep the place.
                    JobStore.update(jobId) { it.copy(status = "paused", error = null, hint = null) }
                    return finish(jobId)
                }
                if (jobId in canceled) {
                    JobStore.update(jobId) { it.copy(status = "canceled") }
                    return finish(jobId)
                }
                lastError = Engine.firstLine(e.message ?: "download failed")
                lastHint = Engine.diagnose(e.message ?: "")
                JobStore.update(jobId) { it.copy(error = lastError, hint = lastHint.ifBlank { null }) }
            }
        }

        // Every rung failed.
        JobStore.update(jobId) { it.copy(status = "error", error = lastError, hint = lastHint.ifBlank { null }) }
        notifyFailed(jobId, lastError)
        finish(jobId)
    }

    /**
     * One native horse attempt for a direct file. Mirrors the Python
     * core's `_run_horse`: the probed filename decides the destination,
     * the user's own name wins when given, and an existing destination
     * (with no saved segment map to resume) is sidestepped with " (n)".
     * Returns true when the job is fully handled (done / paused /
     * canceled); false means the yt-dlp ladder gets its turn.
     */
    private fun runHorse(jobId: String, job: JobStore.Job, outDir: File): Boolean {
        var name = job.filename?.ifBlank { null } ?: job.title.ifBlank { "download" }
        job.customName?.takeIf { it.isNotBlank() }?.let { custom ->
            val safe = Engine.sanitizeFilename(custom)
            name = if (Engine.looksLikeFinalName(safe, job.kind)) {
                safe
            } else {
                val dot = name.lastIndexOf('.')
                safe + if (dot > 0) name.substring(dot) else ""
            }
        }
        var dest = File(outDir, name)
        if (dest.exists() && !File(dest.path + ".horse.json").exists()) {
            val dot = name.lastIndexOf('.')
            val stem = if (dot > 0) name.substring(0, dot) else name
            val ext = if (dot > 0) name.substring(dot) else ""
            var n = 1
            while (true) {
                val cand = "$stem ($n)$ext"
                val candFile = File(outDir, cand)
                if (!candFile.exists()) {
                    name = cand
                    dest = candFile
                    break
                }
                n++
            }
        }
        JobStore.update(jobId) { it.copy(filename = name) }

        var lastNotify = 0L
        return try {
            val file = Horse.download(
                url = job.url,
                dest = dest,
                connections = Engine.connections,
                rateLimitBps = Engine.speedLimitKbps * 1024L,
                shouldStop = {
                    when {
                        jobId in paused -> "pause"
                        jobId in canceled -> "cancel"
                        else -> null
                    }
                },
                progress = { done, total, speed ->
                    val pct = if (total != null && total > 0) {
                        (done * 100f / total).coerceIn(0f, 100f)
                    } else {
                        -1f
                    }
                    val eta = if (total != null && speed > 0) {
                        ((total - done) / speed).toLong()
                    } else {
                        0L
                    }
                    JobStore.update(jobId) { it.copy(percent = pct, etaSec = eta) }
                    val nowMs = System.currentTimeMillis()
                    if (nowMs - lastNotify > 1200) {
                        lastNotify = nowMs
                        notifyProgress(jobId)
                    }
                },
                // The "Wi-Fi only" rule: when the network is not
                // allowed the transfer waits instead of failing. The
                // job's own setting wins over the global one.
                canUseNetwork = {
                    val rules = NetworkPolicy.rules
                    val jobRules = NetworkPolicy.Rules(
                        wifiOnly = job.wifiOnly || rules.wifiOnly,
                        allowMetered = job.allowMetered && rules.allowMetered,
                    )
                    NetworkPolicy.allowedWith(this, jobRules)
                },
            )
            JobStore.update(jobId) {
                it.copy(
                    status = "done", percent = 100f, filePath = file.absolutePath,
                    filename = file.name, error = null, hint = null,
                )
            }
            notifyDone(jobId)
            true
        } catch (e: Horse.HorsePaused) {
            // Paused on purpose, or held by the network rule. Either way
            // the .part file stays and the job can be resumed. The hint
            // says which, because "Waiting for Wi-Fi" and "Paused" are
            // different things to a user.
            val waiting = NetworkPolicy.blockedReason(this)
            JobStore.update(jobId) {
                it.copy(status = "paused", error = null, hint = waiting)
            }
            true
        } catch (e: Horse.HorseError) {
            if (jobId in canceled) {
                JobStore.update(jobId) { it.copy(status = "canceled") }
                true
            } else {
                false // engine (yt-dlp) takes over
            }
        }
    }

    private fun finish(jobId: String) {
        running.remove(jobId)
        canceled.remove(jobId)
        paused.remove(jobId)
        if (slotHolders.remove(jobId)) slots.release()
        stopIfIdle()
    }

    private fun stopIfIdle() {
        if (running.isEmpty()) {
            // REMOVE, not DETACH: DETACH leaves the "Getting ready…" progress
            // notification stranded in the shade next to the done/failed one.
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
        }
    }

    // ---------------------------------------------------- path extraction --

    /** yt-dlp tells us the real file on lines like `[download] Destination: X`. */
    private fun extractPath(line: String): String? {
        val prefixes = listOf("[download] Destination: ", "[ExtractAudio] Destination: ")
        prefixes.forEach { p ->
            if (line.startsWith(p)) return line.removePrefix(p).trim()
        }
        if (line.startsWith("[Merger]") || line.startsWith("[MoveFiles]")) {
            val start = line.indexOf('"')
            val end = line.lastIndexOf('"')
            if (start in 0 until end) return line.substring(start + 1, end)
        }
        return null
    }

    private fun newestFile(dir: File): File? =
        dir.listFiles()?.filter { it.isFile && !it.name.startsWith(".") }
            ?.maxByOrNull { it.lastModified() }

    // -------------------------------------------------------- notification --

    private fun progressNotification(jobId: String, text: String, percent: Float): Notification {
        val job = JobStore.get(jobId)
        val title = job?.filename ?: job?.title ?: "GrabBox download"
        val paused = job?.status == "paused"
        val details = buildString {
            if (job != null && job.percent >= 0) {
                append("${job.percent.toInt()}%")
                append(" · attempt ${job.attempt}/${job.attempts}")
            } else {
                append("attempt ${job?.attempt ?: 1}/${job?.attempts ?: 1}")
            }
        }
        return Notifications.progress(
            this, jobId, title,
            if (text.isBlank()) details else text,
            percent,
            paused = paused,
        )
    }

    private fun notifyProgress(jobId: String) {
        val job = JobStore.get(jobId) ?: return
        val text = if (job.percent >= 0)
            "${job.percent.toInt()}% · attempt ${job.attempt}/${job.attempts}"
        else "attempt ${job.attempt}/${job.attempts}"
        Notifications.show(this, jobId, progressNotification(jobId, text, job.percent))
    }

    private fun notifyDone(jobId: String) {
        val job = JobStore.get(jobId) ?: return
        Notifications.show(
            this, jobId,
            Notifications.done(this, jobId, job.filename ?: job.title,
                job.filename ?: job.title),
        )
    }

    private fun notifyFailed(jobId: String, error: String) {
        Notifications.show(
            this, jobId,
            Notifications.failed(this, jobId, error),
        )
    }
}
