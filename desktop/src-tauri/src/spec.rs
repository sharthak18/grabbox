//! The GrabBox contract, Rust side.
//!
//! These lists mirror `grabbox/spec.py` and
//! `android/.../work/Spec.kt` exactly. `tests/test_spec.py` parses all
//! three files and fails if they drift apart, so a rename in one layer
//! cannot quietly break the others.
//!
//! See `docs/SPEC.md` for the prose version.

// ---------------------------------------------------------------- kinds

/// Every kind the engine may report. Order matters: the UI shows them in
/// this order.
pub const KINDS: &[&str] = &[
    "video", "audio", "image", "app", "archive", "document", "file", "other",
];

/// Kinds the user can pick for a download.
pub const CHOOSABLE_KINDS: &[&str] =
    &["video", "audio", "image", "app", "archive", "document", "file"];

/// Kinds a bare HTTP probe can settle on its own.
pub const DIRECT_KINDS: &[&str] =
    &["video", "audio", "image", "app", "archive", "document"];

/// Human labels for kinds.
pub const KIND_LABELS: &[(&str, &str)] = &[
    ("video", "Video"),
    ("audio", "Audio"),
    ("image", "Image"),
    ("app", "Software"),
    ("archive", "Archive"),
    ("document", "Document"),
    ("file", "File"),
    ("other", "File"),
];

/// True when `value` is one of the kinds we report.
pub fn is_kind(value: &str) -> bool {
    KINDS.contains(&value)
}

/// Human label for a kind.
pub fn label_for(kind: &str) -> &'static str {
    KIND_LABELS
        .iter()
        .find(|(k, _)| *k == kind)
        .map(|(_, label)| *label)
        .unwrap_or("File")
}

// ------------------------------------------------------------- statuses

/// Every status a job can be in.
pub const STATUSES: &[&str] =
    &["queued", "running", "paused", "done", "error", "canceled"];

/// Torrent rows add this one while they upload.
pub const EXTRA_STATUSES: &[&str] = &["seeding"];

/// Statuses that mean the job will not move on its own.
pub const FINAL_STATUSES: &[&str] = &["done", "error", "canceled"];

/// Statuses that mean bytes might still move.
pub const ACTIVE_STATUSES: &[&str] = &["queued", "running", "seeding"];

/// True when `value` is a status any layer may send.
pub fn is_status(value: &str) -> bool {
    STATUSES.contains(&value) || EXTRA_STATUSES.contains(&value)
}

// ------------------------------------------------------------ qualities

/// Video quality ceilings, in pixels. `best` means no ceiling.
pub const VIDEO_QUALITIES: &[&str] =
    &["best", "2160", "1440", "1080", "720", "480", "360"];

/// Audio quality strings. `best` keeps the original stream, never re-encodes.
pub const AUDIO_QUALITIES: &[&str] =
    &["best", "m4a", "mp3", "opus", "flac", "aac", "wav", "ogg"];

/// Direct files keep the bytes exactly as served.
pub const FILE_QUALITIES: &[&str] = &["original"];

/// Every quality string any layer may send.
pub fn qualities() -> Vec<&'static str> {
    let mut all: Vec<&'static str> = Vec::new();
    all.extend_from_slice(VIDEO_QUALITIES);
    all.extend_from_slice(AUDIO_QUALITIES);
    all.extend_from_slice(FILE_QUALITIES);
    all.sort_unstable();
    all.dedup();
    all
}

/// Which quality list a string belongs to: "video", "audio" or "file".
///
/// `best` belongs to both the video and the audio list - it means "the
/// original stream, no ceiling" in either case - so it is reported as
/// "both" and the UI picks the dropdown from the chosen *kind* instead.
pub fn quality_group(value: &str) -> &'static str {
    if value == "best" {
        "both"
    } else if VIDEO_QUALITIES.contains(&value) {
        "video"
    } else if AUDIO_QUALITIES.contains(&value) {
        "audio"
    } else {
        "file"
    }
}

/// The quality the picker should start on for a kind.
pub fn default_quality(kind: &str) -> &'static str {
    match kind {
        "video" => "best",
        "audio" => "m4a",
        _ => "original",
    }
}

// ---------------------------------------------------------------- shapes

/// Field names every probe result carries.
pub const PROBE_FIELDS: &[&str] = &[
    "ok",
    "url",
    "kind",
    "title",
    "thumb",
    "duration",
    "uploader",
    "is_playlist",
    "playlist_count",
    "formats",
    "entries",
    "direct",
    "archive_entries",
    "subtitles",
    "error",
    "hint",
    "note",
];

/// Field names every job row carries.
pub const JOB_FIELDS: &[&str] = &[
    "id",
    "url",
    "title",
    "kind",
    "status",
    "percent",
    "speed",
    "eta",
    "filename",
    "path",
    "error",
    "hint",
    "attempt",
    "attempts_total",
    "created",
    "finished",
    "playlist",
    "items_done",
    "items_total",
    "thumb",
    "size",
    "direct",
    "quality",
    "directory",
    "cookies",
    "filename_req",
    "downloaded",
    "segments",
    "log",
];

// ------------------------------------------------------ resolver shape

/// Field names every *resolve* result carries.
pub const RESOLVE_FIELDS: &[&str] = &[
    "ok",
    "url",
    "kind",
    "title",
    "thumb",
    "duration",
    "uploader",
    "is_playlist",
    "playlist_count",
    "formats",
    "entries",
    "direct",
    "archive_entries",
    "subtitles",
    "error",
    "hint",
    "note",
    "source",
    "candidates",
    "actions",
    "suggested_kind",
    "suggested_quality",
    "filename",
    "size",
    "supports_range",
];

/// Where the answer came from.
pub const RESOLVE_SOURCES: &[&str] =
    &["direct", "extractor", "torrent", "page", "unknown"];

/// Field names every candidate row carries.
pub const CANDIDATE_FIELDS: &[&str] =
    &["url", "kind", "label", "size", "content_type", "from_dom"];

/// Field names every action row carries.
pub const ACTION_FIELDS: &[&str] = &["id", "label", "kind", "url", "primary"];

// ------------------------------------------------------- engine contract

/// States a *transfer* job can be in. These describe the life of a byte
/// transfer, which is what the queue manager schedules.
pub const ENGINE_STATES: &[&str] =
    &["queued", "downloading", "paused", "completed", "failed"];

/// States that mean the job will not move on its own.
pub const ENGINE_FINAL_STATES: &[&str] = &["completed", "failed"];

/// States that mean bytes might still move.
pub const ENGINE_ACTIVE_STATES: &[&str] = &["queued", "downloading"];

/// States a single *segment* can be in.
pub const SEGMENT_STATES: &[&str] = &["pending", "running", "done"];

/// Field names every engine job row carries.
pub const ENGINE_JOB_FIELDS: &[&str] = &[
    "id",
    "url",
    "final_url",
    "filename",
    "path",
    "part_path",
    "category",
    "kind",
    "state",
    "priority",
    "size",
    "downloaded",
    "percent",
    "speed",
    "eta",
    "segments",
    "connections",
    "supports_range",
    "etag",
    "last_modified",
    "content_type",
    "referrer",
    "cookies",
    "user_agent",
    "headers",
    "queue_id",
    "schedule_id",
    "speed_limit_kbps",
    "error",
    "reason",
    "created",
    "started",
    "finished",
    "attempts",
    "checksum",
    "checksum_ok",
    "wifi_only",
    "allow_metered",
];

/// Field names every segment row carries.
pub const SEGMENT_FIELDS: &[&str] =
    &["index", "start", "end", "downloaded", "state"];

/// The categories completed files are sorted into.
pub const CATEGORIES: &[&str] = &[
    "archives",
    "video",
    "audio",
    "documents",
    "programs",
    "other",
];

/// Human labels for the categories.
pub const CATEGORY_LABELS: &[(&str, &str)] = &[
    ("archives", "Archives"),
    ("video", "Video"),
    ("audio", "Audio"),
    ("documents", "Documents"),
    ("programs", "Programs"),
    ("other", "Other"),
];

/// The default number of parallel connections for one download.
pub const DEFAULT_CONNECTIONS: u8 = 8;

/// The lowest and highest number of connections we allow.
pub const MIN_CONNECTIONS: u8 = 1;
pub const MAX_CONNECTIONS: u8 = 16;

/// How many times a segment is retried before the job fails.
pub const MAX_ATTEMPTS: u32 = 5;

/// True when `value` is a state the engine reports.
pub fn is_engine_state(value: &str) -> bool {
    ENGINE_STATES.contains(&value)
}

/// True when `value` is a state a segment reports.
pub fn is_segment_state(value: &str) -> bool {
    SEGMENT_STATES.contains(&value)
}

/// Human label for a category.
pub fn category_label(category: &str) -> &'static str {
    CATEGORY_LABELS
        .iter()
        .find(|(c, _)| *c == category)
        .map(|(_, label)| *label)
        .unwrap_or("Other")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_kind_has_a_label() {
        for kind in KINDS {
            assert_ne!(label_for(kind), "", "kind {kind} has no label");
        }
    }

    #[test]
    fn qualities_are_unique() {
        let all = qualities();
        let mut sorted = all.clone();
        sorted.sort_unstable();
        sorted.dedup();
        assert_eq!(all.len(), sorted.len());
    }

    #[test]
    fn default_quality_belongs_to_its_group() {
        assert_eq!(quality_group(default_quality("video")), "video");
        assert_eq!(quality_group(default_quality("audio")), "audio");
        assert_eq!(quality_group(default_quality("file")), "file");
    }
}
