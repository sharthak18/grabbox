package app.grabbox.work

/**
 * The GrabBox contract, Kotlin side.
 *
 * These lists mirror `grabbox/spec.py` and
 * `desktop/src-tauri/src/spec.rs` exactly. `tests/test_spec.py` parses all
 * three files and fails if they drift apart, so a rename in one layer
 * cannot quietly break the others.
 *
 * See `docs/SPEC.md` for the prose version.
 */
object Spec {

    // ------------------------------------------------------------ kinds

    /** Every kind the engine may report. Order matters: the UI shows them
     *  in this order. */
    val KINDS = listOf(
        "video", "audio", "image", "app", "archive", "document", "file", "other",
    )

    /** Kinds the user can pick for a download. */
    val CHOOSABLE_KINDS = listOf(
        "video", "audio", "image", "app", "archive", "document", "file",
    )

    /** Kinds a bare HTTP probe can settle on its own. */
    val DIRECT_KINDS = listOf(
        "video", "audio", "image", "app", "archive", "document",
    )

    /** Human labels for kinds. */
    val KIND_LABELS = mapOf(
        "video" to "Video",
        "audio" to "Audio",
        "image" to "Image",
        "app" to "Software",
        "archive" to "Archive",
        "document" to "Document",
        "file" to "File",
        "other" to "File",
    )

    /** True when [value] is one of the kinds we report. */
    fun isKind(value: String?): Boolean = value != null && value in KINDS

    /** Human label for a kind. */
    fun labelFor(kind: String?): String = KIND_LABELS[kind] ?: "File"

    // --------------------------------------------------------- statuses

    /** Every status a job can be in. */
    val STATUSES = listOf("queued", "running", "paused", "done", "error", "canceled")

    /** Torrent rows add this one while they upload. */
    val EXTRA_STATUSES = listOf("seeding")

    /** Statuses that mean the job will not move on its own. */
    val FINAL_STATUSES = listOf("done", "error", "canceled")

    /** Statuses that mean bytes might still move. */
    val ACTIVE_STATUSES = listOf("queued", "running", "seeding")

    /** True when [value] is a status any layer may send. */
    fun isStatus(value: String?): Boolean =
        value != null && (value in STATUSES || value in EXTRA_STATUSES)

    // ------------------------------------------------------- qualities

    /** Video quality ceilings, in pixels. "best" means no ceiling. */
    val VIDEO_QUALITIES = listOf("best", "2160", "1440", "1080", "720", "480", "360")

    /** Audio quality strings. "best" keeps the original stream, never
     *  re-encodes; everything else names a container to convert to. */
    val AUDIO_QUALITIES = listOf("best", "m4a", "mp3", "opus", "flac", "aac", "wav", "ogg")

    /** Direct files keep the bytes exactly as served. */
    val FILE_QUALITIES = listOf("original")

    /** Every quality string any layer may send. */
    val QUALITIES: List<String> =
        (VIDEO_QUALITIES + AUDIO_QUALITIES + FILE_QUALITIES).sorted().distinct()

    /** Which quality list a string belongs to: "video", "audio" or "file".
     *
     * "best" belongs to both the video and the audio list - it means "the
     * original stream, no ceiling" in either case - so it is reported as
     * "both" and the UI picks the dropdown from the chosen *kind* instead. */
    fun qualityGroup(value: String?): String = when (value) {
        "best" -> "both"
        in VIDEO_QUALITIES -> "video"
        in AUDIO_QUALITIES -> "audio"
        else -> "file"
    }

    /** The quality the picker should start on for a kind. */
    fun defaultQuality(kind: String?): String = when (kind) {
        "video" -> "best"
        "audio" -> "m4a"
        else -> "original"
    }

    // ---------------------------------------------------------- shapes

    /** Field names every probe result carries. */
    val PROBE_FIELDS = listOf(
        "ok", "url", "kind", "title", "thumb", "duration", "uploader",
        "is_playlist", "playlist_count", "formats", "entries", "direct",
        "archive_entries", "subtitles", "error", "hint", "note",
    )

    /** Field names every job row carries. */
    val JOB_FIELDS = listOf(
        "id", "url", "title", "kind", "status", "percent", "speed", "eta",
        "filename", "path", "error", "hint", "attempt", "attempts_total",
        "created", "finished", "playlist", "items_done", "items_total",
        "thumb", "size", "direct", "quality", "directory", "cookies",
        "filename_req", "downloaded", "segments", "log",
    )

    // ------------------------------------------------------ resolver shape

    /** Field names every *resolve* result carries. */
    val RESOLVE_FIELDS = listOf(
        "ok", "url", "kind", "title", "thumb", "duration", "uploader",
        "is_playlist", "playlist_count", "formats", "entries", "direct",
        "archive_entries", "subtitles", "error", "hint", "note",
        "source", "candidates", "actions", "suggested_kind",
        "suggested_quality", "filename", "size", "supports_range",
    )

    /** Where the answer came from. */
    val RESOLVE_SOURCES = listOf("direct", "extractor", "torrent", "page", "unknown")

    /** Field names every candidate row carries. */
    val CANDIDATE_FIELDS = listOf("url", "kind", "label", "size", "content_type", "from_dom")

    /** Field names every action row carries. */
    val ACTION_FIELDS = listOf("id", "label", "kind", "url", "primary")

    // ------------------------------------------------------- engine contract

    /** States a *transfer* job can be in. These describe the life of a
     *  byte transfer, which is what the queue manager schedules. */
    val ENGINE_STATES = listOf("queued", "downloading", "paused", "completed", "failed")

    /** States that mean the job will not move on its own. */
    val ENGINE_FINAL_STATES = listOf("completed", "failed")

    /** States that mean bytes might still move. */
    val ENGINE_ACTIVE_STATES = listOf("queued", "downloading")

    /** States a single *segment* can be in. */
    val SEGMENT_STATES = listOf("pending", "running", "done")

    /** Field names every engine job row carries. */
    val ENGINE_JOB_FIELDS = listOf(
        "id", "url", "final_url", "filename", "path", "part_path",
        "category", "kind", "state", "priority", "size", "downloaded",
        "percent", "speed", "eta", "segments", "connections",
        "supports_range", "etag", "last_modified", "content_type",
        "referrer", "cookies", "user_agent", "headers", "queue_id",
        "schedule_id", "speed_limit_kbps", "error", "reason", "created",
        "started", "finished", "attempts", "checksum", "checksum_ok",
        "wifi_only", "allow_metered",
    )

    /** Field names every segment row carries. */
    val SEGMENT_FIELDS = listOf("index", "start", "end", "downloaded", "state")

    /** The categories completed files are sorted into. */
    val CATEGORIES = listOf(
        "archives", "video", "audio", "documents", "programs", "other",
    )

    /** Human labels for the categories. */
    val CATEGORY_LABELS = mapOf(
        "archives" to "Archives",
        "video" to "Video",
        "audio" to "Audio",
        "documents" to "Documents",
        "programs" to "Programs",
        "other" to "Other",
    )

    /** The default number of parallel connections for one download. */
    const val DEFAULT_CONNECTIONS = 8

    /** The lowest and highest number of connections we allow. */
    const val MIN_CONNECTIONS = 1
    const val MAX_CONNECTIONS = 16

    /** How many times a segment is retried before the job fails. */
    const val MAX_ATTEMPTS = 5

    /** True when [value] is a state the engine reports. */
    fun isEngineState(value: String?): Boolean = value != null && value in ENGINE_STATES

    /** True when [value] is a state a segment reports. */
    fun isSegmentState(value: String?): Boolean = value != null && value in SEGMENT_STATES

    /** Human label for a category. */
    fun categoryLabel(category: String?): String = CATEGORY_LABELS[category] ?: "Other"
}
