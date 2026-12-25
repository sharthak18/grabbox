//! Segment math, mirroring `grabbox/engine/segments.py` and the Kotlin
//! `Segments.kt`.
//!
//! A large file is split into fixed-size chunks. Each chunk is a
//! *segment*: a byte range `[start, end]` that one worker claims and
//! downloads.
//!
//! Fixed-size segments are simple but not optimal. If segment 1 is on a
//! slow connection and segment 8 is on a fast one, the download waits for
//! segment 1 even though seven connections sit idle. The fix is
//! work-stealing: a worker that finishes early does not stop, it takes
//! whatever is left of the *unclaimed* work.

use crate::spec;

/// One segment of a download.
#[derive(Debug, Clone, PartialEq)]
pub struct Segment {
    pub index: u32,
    pub start: u64,
    pub end: u64,
    pub downloaded: u64,
    pub state: String,
}

impl Segment {
    /// A new, empty segment.
    pub fn new(index: u32, start: u64, end: u64) -> Self {
        Segment {
            index,
            start,
            end,
            downloaded: 0,
            state: "pending".to_string(),
        }
    }

    /// How many bytes this segment covers.
    pub fn span(&self) -> u64 {
        self.end.saturating_sub(self.start).saturating_add(1)
    }

    /// How many bytes of this segment have been fetched.
    pub fn done(&self) -> u64 {
        self.downloaded.min(self.span())
    }

    /// Whether the segment is finished.
    pub fn is_done(&self) -> bool {
        self.state == "done" || self.done() >= self.span()
    }
}

/// Cut a file of `size` bytes into `connections` segments.
///
/// A file smaller than the number of connections produces fewer segments
/// than asked for: there is no point opening eight connections for three
/// kilobytes.
pub fn plan(size: u64, connections: u32) -> Vec<Segment> {
    let mut connections = if connections == 0 {
        spec::DEFAULT_CONNECTIONS as u32
    } else {
        connections
    };
    if connections < spec::MIN_CONNECTIONS as u32 {
        connections = spec::MIN_CONNECTIONS as u32;
    }
    if connections > spec::MAX_CONNECTIONS as u32 {
        connections = spec::MAX_CONNECTIONS as u32;
    }
    if size == 0 {
        return Vec::new();
    }
    let count = u64::from(connections).min(size);
    let chunk = size / count;
    let remainder = size % chunk;
    let mut segments = Vec::with_capacity(count as usize);
    let mut start = 0u64;
    for index in 0..count {
        // The first `remainder` segments take one extra byte so the file
        // divides exactly.
        let length = chunk + if index < remainder { 1 } else { 0 };
        let end = start + length - 1;
        segments.push(Segment::new(index as u32, start, end));
        start = end + 1;
    }
    segments
}

/// Total bytes fetched across a segment map.
pub fn total_downloaded(segments: &[Segment]) -> u64 {
    segments.iter().map(|s| s.done()).sum()
}

/// Whether every segment is finished.
pub fn is_complete(segments: &[Segment]) -> bool {
    !segments.is_empty() && segments.iter().all(|s| s.is_done())
}

/// The part of `[start, end]` that is *not* covered by `taken`.
///
/// `taken` is a list of `(lo, hi)` pairs already claimed. The result is
/// the gaps between them: what a worker hands out when it finishes
/// early and the range it did not need.
pub fn split_leftover(start: u64, end: u64, taken: &[(u64, u64)]) -> Vec<(u64, u64)> {
    let mut gaps = Vec::new();
    let mut cursor = start;
    let mut sorted: Vec<(u64, u64)> = taken.to_vec();
    sorted.sort_unstable();
    for (lo, hi) in sorted {
        if hi < cursor {
            continue;
        }
        if lo > end {
            break;
        }
        if lo > cursor {
            gaps.push((cursor, lo.saturating_sub(1).min(end)));
        }
        cursor = cursor.max(hi.saturating_add(1));
        if cursor > end {
            break;
        }
    }
    if cursor <= end {
        gaps.push((cursor, end));
    }
    gaps.into_iter().filter(|(lo, hi)| lo <= hi).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn segments_cover_the_whole_file() {
        let plan = plan(1000, 8);
        assert_eq!(plan.len(), 8);
        assert_eq!(plan[0].start, 0);
        assert_eq!(plan[7].end, 999);
        let total: u64 = plan.iter().map(|s| s.span()).sum();
        assert_eq!(total, 1000);
    }

    #[test]
    fn segments_are_contiguous() {
        let plan = plan(1000, 8);
        for pair in plan.windows(2) {
            assert_eq!(pair[0].end + 1, pair[1].start);
        }
    }

    #[test]
    fn a_small_file_gets_fewer_segments() {
        assert_eq!(plan(3, 8).len(), 3);
    }

    #[test]
    fn an_unknown_size_gives_no_segments() {
        assert!(plan(0, 8).is_empty());
    }

    #[test]
    fn the_connection_count_is_clamped() {
        assert_eq!(plan(1000, 999).len(), spec::MAX_CONNECTIONS as usize);
        assert_eq!(plan(1000, 0).len(), spec::DEFAULT_CONNECTIONS as usize);
        assert_eq!(plan(1000, 1).len(), 1);
    }

    #[test]
    fn the_leftover_is_what_is_left() {
        let gaps = split_leftover(0, 99, &[(0, 49)]);
        assert_eq!(gaps, vec![(50, 99)]);
    }

    #[test]
    fn nothing_left_means_no_gap() {
        assert!(split_leftover(0, 99, &[(0, 99)]).is_empty());
    }
}
