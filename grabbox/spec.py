"""
The canonical GrabBox contract.

One place defines what a kind is, what a status is, which quality strings
mean what, and what a probe result or a job row looks like. The Rust
desktop (``desktop/src-tauri/src/spec.rs``) and the Android app
(``android/.../work/Spec.kt``) carry the same lists; ``tests/test_spec.py``
checks all three agree, so a rename in one layer cannot quietly drift from
the others.

See ``docs/SPEC.md`` for the prose version.
"""

# --------------------------------------------------------------- kinds

#: Every kind the engine may report. Order matters: the UI shows them in
#: this order, and the first match wins when a probe returns several.
KINDS = (
    "video",
    "audio",
    "image",
    "app",
    "archive",
    "document",
    "file",
    "other",
)

#: Kinds the user can pick for a download. ``other`` is not offered: it
#: means "we could not classify this", not "pick me".
CHOOSABLE_KINDS = ("video", "audio", "image", "app", "archive", "document",
                   "file")

#: Kinds a bare HTTP probe can settle on its own. Anything else needs an
#: extractor (yt-dlp and friends) to say what it is.
DIRECT_KINDS = ("video", "audio", "image", "app", "archive", "document")

#: Human labels. The UI shows these; they live here so the web UI, the
#: desktop and Android all say the same thing.
KIND_LABELS = {
    "video": "Video",
    "audio": "Audio",
    "image": "Image",
    "app": "Software",
    "archive": "Archive",
    "document": "Document",
    "file": "File",
    "other": "File",
}

#: File extension -> kind. Used to classify a URL when the server does not
#: tell us, and to guess a kind from a filename the user typed.
EXT_KINDS = {
    # video
    "mp4": "video", "mkv": "video", "webm": "video", "mov": "video",
    "avi": "video", "m4v": "video", "flv": "video", "ts": "video",
    "mpg": "video", "mpeg": "video", "3gp": "video", "wmv": "video",
    # audio
    "mp3": "audio", "m4a": "audio", "aac": "audio", "opus": "audio",
    "ogg": "audio", "oga": "audio", "flac": "audio", "wav": "audio",
    "wma": "audio", "aiff": "audio", "m4b": "audio",
    # images
    "jpg": "image", "jpeg": "image", "png": "image", "gif": "image",
    "webp": "image", "bmp": "image", "svg": "image", "avif": "image",
    "tif": "image", "tiff": "image", "ico": "image", "heic": "image",
    # software / installers
    "exe": "app", "msi": "app", "apk": "app", "dmg": "app", "pkg": "app",
    "deb": "app", "rpm": "app", "appimage": "app", "flatpakref": "app",
    "jar": "app", "ipa": "app", "snap": "app",
    # archives
    "zip": "archive", "rar": "archive", "7z": "archive", "tar": "archive",
    "gz": "archive", "tgz": "archive", "bz2": "archive", "xz": "archive",
    "zst": "archive", "iso": "archive", "img": "archive",
    # documents
    "pdf": "document", "epub": "document", "mobi": "document",
    "txt": "document", "md": "document", "csv": "document",
    "json": "document", "xml": "document", "srt": "document",
    "vtt": "document", "doc": "document", "docx": "document",
    "xls": "document", "xlsx": "document", "ppt": "document",
    "pptx": "document", "odt": "document", "ods": "document",
}


def is_kind(value):
    """True when ``value`` is one of the kinds we report."""
    return value in KINDS


def label_for(kind):
    """Human label for a kind."""
    return KIND_LABELS.get(kind, "File")


def kind_for_extension(ext):
    """Kind for a file extension (without the dot), or None."""
    if not ext:
        return None
    return EXT_KINDS.get(ext.strip().lower().lstrip("."))


# ------------------------------------------------------------ statuses

#: Every status a job can be in. A job is in exactly one at a time.
STATUSES = (
    "queued",
    "running",
    "paused",
    "done",
    "error",
    "canceled",
)

#: Torrent rows add this one while they upload.
EXTRA_STATUSES = ("seeding",)

#: Statuses that mean the job will not move on its own.
FINAL_STATUSES = ("done", "error", "canceled")

#: Statuses that mean bytes might still move.
ACTIVE_STATUSES = ("queued", "running", "seeding")


def is_status(value):
    return value in STATUSES or value in EXTRA_STATUSES


# ----------------------------------------------------------- qualities

#: Video quality ceilings, in pixels. ``best`` means no ceiling.
VIDEO_QUALITIES = ("best", "2160", "1440", "1080", "720", "480", "360")

#: Audio quality strings. ``best`` keeps the original stream and never
#: re-encodes; everything else names a container/codec to convert to.
AUDIO_QUALITIES = ("best", "m4a", "mp3", "opus", "flac", "aac", "wav", "ogg")

#: Direct files keep the bytes exactly as served.
FILE_QUALITIES = ("original",)

#: Every quality string any layer may send.
QUALITIES = tuple(sorted(set(VIDEO_QUALITIES + AUDIO_QUALITIES
                             + FILE_QUALITIES)))


def is_quality(value):
    return value in QUALITIES


def quality_group(value):
    """
    Which quality list a string belongs to: "video", "audio" or "file".

    The UI uses this to show the right dropdown for the chosen kind.

    ``best`` belongs to both the video and the audio list - it means "the
    original stream, no ceiling" in either case - so it is reported as
    "both" and the UI picks the dropdown from the chosen *kind* instead.
    """
    if value == "best":
        return "both"
    if value in VIDEO_QUALITIES:
        return "video"
    if value in AUDIO_QUALITIES:
        return "audio"
    return "file"


def default_quality(kind):
    """The quality the picker should start on for a kind."""
    if kind == "video":
        return "best"
    if kind == "audio":
        return "m4a"
    return "original"


# ------------------------------------------------------------- shapes

#: Field names every probe result carries. Used to build empty results so
#: no layer ever omits a field.
PROBE_FIELDS = (
    "ok", "url", "kind", "title", "thumb", "duration", "uploader",
    "is_playlist", "playlist_count", "formats", "entries", "direct",
    "archive_entries", "subtitles", "error", "hint", "note",
)

#: Field names every job row carries.
JOB_FIELDS = (
    "id", "url", "title", "kind", "status", "percent", "speed", "eta",
    "filename", "path", "error", "hint", "attempt", "attempts_total",
    "created", "finished", "playlist", "items_done", "items_total",
    "thumb", "size", "direct", "quality", "directory", "cookies",
    "filename_req", "downloaded", "segments", "log",
)


def empty_probe(url):
    """A probe result with every field present and nothing claimed yet."""
    return {
        "ok": False,
        "url": url,
        "kind": "other",
        "title": url,
        "thumb": None,
        "duration": None,
        "uploader": None,
        "is_playlist": False,
        "playlist_count": 0,
        "formats": [],
        "entries": [],
        "direct": None,
        "archive_entries": [],
        "subtitles": [],
        "error": None,
        "hint": None,
        "note": None,
    }


def empty_format():
    """A format row with every field present."""
    return {
        "format_id": None,
        "ext": None,
        "kind": "other",
        "height": None,
        "note": None,
        "size": None,
        "vcodec": None,
        "acodec": None,
        "abr": None,
        "tbr": None,
    }


# ------------------------------------------------------- resolver shape

#: Field names every *resolve* result carries.
#:
#: A resolve result is what the "download anything" resolver returns: one
#: answer for any URL, whether it is a web page with media on it, a bare
#: file, an app installer, a torrent, or something we could not classify.
#: It is a superset of the probe shape so one screen can render both, but
#: it also carries the *candidates* - the alternative things we found on the
#: page - which is what the floating per-element icon and the mobile
#: in-app browser need.
RESOLVE_FIELDS = (
    "ok", "url", "kind", "title", "thumb", "duration", "uploader",
    "is_playlist", "playlist_count", "formats", "entries", "direct",
    "archive_entries", "subtitles", "error", "hint", "note",
    "source", "candidates", "actions", "suggested_kind",
    "suggested_quality", "filename", "size", "supports_range",
)

#: Where the answer came from. The UI shows a small badge so the user can
#: tell "we asked the server and it is a 2 GB installer" from "we guessed
#: from the URL".
RESOLVE_SOURCES = (
    "direct",     # a plain HTTP file; HEAD / ranged GET settled it
    "extractor",  # yt-dlp (or another extractor) read the page
    "torrent",    # a magnet link or .torrent
    "page",       # a web page - we found candidates on it
    "unknown",    # nothing worked
)

#: Field names every candidate row carries. A candidate is one downloadable
#: thing we found, usually *on the page* - the floating icon uses these to
#: offer a choice without leaving the page.
CANDIDATE_FIELDS = (
    "url", "kind", "label", "size", "content_type", "from_dom",
)

#: Field names every action row carries. An action is a concrete thing the
#: user can do with this link ("Download the installer", "Open the magnet").
ACTION_FIELDS = (
    "id", "label", "kind", "url", "primary",
)


def empty_candidate(url=None, kind="other", label=None):
    """A candidate row with every field present."""
    return {
        "url": url,
        "kind": kind,
        "label": label or url or "",
        "size": None,
        "content_type": None,
        "from_dom": False,
    }


def empty_resolve(url):
    """A resolve result with every field present and nothing claimed yet."""
    result = empty_probe(url)
    result.update(
        source="unknown",
        candidates=[],
        actions=[],
        suggested_kind="file",
        suggested_quality=default_quality("file"),
        filename=None,
        size=None,
        supports_range=False,
    )
    return result


def empty_action(action_id=None, label=None, kind="file", url=None,
                 primary=False):
    """An action row with every field present."""
    return {
        "id": action_id,
        "label": label or "",
        "kind": kind,
        "url": url,
        "primary": bool(primary),
    }


# ------------------------------------------------------- engine contract

#: States a *transfer* job can be in. These are the states the shared
#: engine uses on every platform, and they are deliberately different
#: from the older job states above: the old ones describe what the UI
#: shows for a media download, these describe the life of a byte
#: transfer, which is the thing the queue manager schedules.
ENGINE_STATES = (
    "queued",       # accepted, waiting for a slot or a schedule window
    "downloading",  # bytes are moving right now
    "paused",       # deliberately stopped; can be resumed
    "completed",    # the file landed and was verified
    "failed",       # gave up; the reason is on the job
)

#: States that mean the job will not move on its own.
ENGINE_FINAL_STATES = ("completed", "failed")

#: States that mean bytes might still move.
ENGINE_ACTIVE_STATES = ("queued", "downloading")

#: States a single *segment* can be in.
SEGMENT_STATES = ("pending", "running", "done")

#: Field names every engine job row carries. The HTTP API, the CLI, the
#: desktop UI and the Android app all render this same row.
ENGINE_JOB_FIELDS = (
    "id", "url", "final_url", "filename", "path", "part_path", "category",
    "kind", "state", "priority", "size", "downloaded", "percent", "speed",
    "eta", "segments", "connections", "supports_range", "etag",
    "last_modified", "content_type", "referrer", "cookies", "user_agent",
    "headers", "queue_id", "schedule_id", "speed_limit_kbps", "error",
    "reason", "created", "started", "finished", "attempts", "checksum",
    "checksum_ok", "wifi_only", "allow_metered",
)

#: Field names every segment row carries.
SEGMENT_FIELDS = (
    "index", "start", "end", "downloaded", "state",
)

#: The categories completed files are sorted into. Each one is a
#: subfolder under the download root.
CATEGORIES = (
    "archives",
    "video",
    "audio",
    "documents",
    "programs",
    "other",
)

#: Human labels for the categories.
CATEGORY_LABELS = {
    "archives": "Archives",
    "video": "Video",
    "audio": "Audio",
    "documents": "Documents",
    "programs": "Programs",
    "other": "Other",
}

#: The default number of parallel connections for one download.
DEFAULT_CONNECTIONS = 8

#: The lowest and highest number of connections we allow.
MIN_CONNECTIONS = 1
MAX_CONNECTIONS = 16

#: How many times a segment is retried before the job fails.
MAX_ATTEMPTS = 5


def is_engine_state(value):
    """True when ``value`` is a state the engine reports."""
    return value in ENGINE_STATES


def is_segment_state(value):
    """True when ``value`` is a state a segment reports."""
    return value in SEGMENT_STATES


def category_label(category):
    """Human label for a category."""
    return CATEGORY_LABELS.get(category, "Other")


def empty_engine_job(job_id=None, url=None):
    """An engine job row with every field present."""
    return {
        "id": job_id,
        "url": url,
        "final_url": None,
        "filename": None,
        "path": None,
        "part_path": None,
        "category": "other",
        "kind": "file",
        "state": "queued",
        "priority": 0,
        "size": None,
        "downloaded": 0,
        "percent": 0.0,
        "speed": None,
        "eta": None,
        "segments": 0,
        "connections": DEFAULT_CONNECTIONS,
        "supports_range": False,
        "etag": None,
        "last_modified": None,
        "content_type": None,
        "referrer": None,
        "cookies": None,
        "user_agent": None,
        "headers": {},
        "queue_id": None,
        "schedule_id": None,
        "speed_limit_kbps": 0,
        "error": None,
        "reason": None,
        "created": 0.0,
        "started": None,
        "finished": None,
        "attempts": 0,
        "checksum": None,
        "checksum_ok": None,
        "wifi_only": False,
        "allow_metered": True,
    }


def empty_segment(index=0, start=0, end=0, downloaded=0, state="pending"):
    """A segment row with every field present."""
    return {
        "index": index,
        "start": start,
        "end": end,
        "downloaded": downloaded,
        "state": state,
    }
