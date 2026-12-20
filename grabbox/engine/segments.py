"""
Segment math and the work-stealing pool.

A large file is split into fixed-size chunks. Each chunk is a *segment*:
a byte range ``[start, end]`` that one worker claims and downloads.

Fixed-size segments are simple but not optimal. If segment 1 is on a
slow connection and segment 8 is on a fast one, the download waits for
segment 1 even though seven connections sit idle. The fix is
work-stealing: a worker that finishes early does not stop, it takes
whatever is left of the *unclaimed* work.

There are two ways to split a file:

- **Fixed** - N equal segments. Simple, predictable, and the segment
  boundaries are stable across a resume, which is what makes the
  on-disk offset map meaningful.
- **Dynamic** - the file is cut into many small pieces and workers pull
  them from a shared queue. Faster on a mixed-speed link, but the
  boundaries are not stable, so a resume needs to store the exact
  ``[start, end]`` of every piece.

GrabBox uses fixed segments with work-stealing *between* them: the
leftover range of a segment that finishes early is split and offered to
other workers. That keeps the resume map simple while still using every
connection.
"""

import threading

from .. import spec


def plan(size, connections):
    """
    Cut a file of ``size`` bytes into ``connections`` segments.

    Returns a list of segment dicts. A file smaller than the number of
    connections produces fewer segments than asked for - there is no
    point opening eight connections for three kilobytes.
    """
    if connections is None:
        connections = spec.DEFAULT_CONNECTIONS
    connections = int(connections)
    if connections < spec.MIN_CONNECTIONS:
        connections = spec.MIN_CONNECTIONS
    if connections > spec.MAX_CONNECTIONS:
        connections = spec.MAX_CONNECTIONS
    if not size or size <= 0:
        return []
    # Never make more segments than there are bytes: a one-byte segment
    # is just overhead.
    count = min(connections, size)
    chunk = size // count
    remainder = size % chunk if chunk else 0
    segments = []
    start = 0
    for index in range(count):
        # The first `remainder` segments take one extra byte so the file
        # divides exactly.
        length = chunk + (1 if index < remainder else 0)
        end = start + length - 1
        segments.append(spec.empty_segment(index=index, start=start, end=end))
        start = end + 1
    return segments


def total_downloaded(segments):
    """Bytes already on disk, according to the segment map."""
    return sum(int(seg.get("downloaded") or 0) for seg in segments)


def is_complete(segments):
    """True when every segment has downloaded its whole range."""
    return bool(segments) and all(
        seg.get("state") == "done" for seg in segments)


def split_leftover(start, end, taken):
    """
    The part of ``[start, end]`` that is *not* covered by ``taken``.

    ``taken`` is a list of ``(lo, hi)`` pairs already claimed. The result
    is a list of the gaps between them. This is what a worker hands out
    when it finishes early: the range it did not need.
    """
    gaps = []
    cursor = start
    for lo, hi in sorted(taken):
        if hi < cursor:
            continue
        if lo > end:
            break
        if lo > cursor:
            gaps.append((cursor, min(lo - 1, end)))
        cursor = max(cursor, hi + 1)
        if cursor > end:
            break
    if cursor <= end:
        gaps.append((cursor, end))
    return [(lo, hi) for lo, hi in gaps if lo <= hi]


class Pool(object):
    """
    The shared pool of work for one download.

    Workers ask for a range of bytes. The pool hands out segments that
    are still pending, and - when a segment is only partly downloaded -
    hands out the part that is missing. When a worker is done with a
    segment it may give back the tail it did not need, and another
    worker picks that up.

    Every method is thread-safe. The pool is the only shared mutable
    state in a transfer, so it keeps a lock and does nothing else.
    """

    def __init__(self, segments):
        self._lock = threading.Lock()
        self._segments = []
        for seg in segments:
            row = spec.empty_segment(
                index=seg.get("index", 0),
                start=int(seg.get("start") or 0),
                end=int(seg.get("end") or 0),
            )
            row["downloaded"] = int(seg.get("downloaded") or 0)
            row["state"] = seg.get("state") or "pending"
            self._segments.append(row)
        # Bytes that were claimed by a worker but never fetched, because
        # the worker was interrupted. Another worker may take them.
        self._orphans = []

    # ------------------------------------------------------------ reading

    def segments(self):
        """A snapshot of the segment map."""
        with self._lock:
            return [dict(seg) for seg in self._segments]

    def downloaded(self):
        """Total bytes fetched so far."""
        with self._lock:
            return total_downloaded(self._segments)

    def remaining(self):
        """Bytes still to fetch."""
        with self._lock:
            done = total_downloaded(self._segments)
            size = sum(seg["end"] - seg["start"] + 1 for seg in self._segments)
            return max(0, size - done)

    # ------------------------------------------------------------ writing

    def add_progress(self, index, count):
        """
        Record that ``count`` bytes of segment ``index`` arrived.

        Returns the new downloaded total for that segment.
        """
        with self._lock:
            for seg in self._segments:
                if seg["index"] == index:
                    span = seg["end"] - seg["start"] + 1
                    seg["downloaded"] = min(span, seg["downloaded"] + count)
                    if seg["downloaded"] >= span:
                        seg["state"] = "done"
                    else:
                        seg["state"] = "running"
                    return seg["downloaded"]
            return 0

    def mark_done(self, index):
        """Mark a segment complete."""
        with self._lock:
            for seg in self._segments:
                if seg["index"] == index:
                    seg["state"] = "done"
                    seg["downloaded"] = seg["end"] - seg["start"] + 1
                    return True
            return False

    def reset(self, index):
        """Put a segment back to pending, keeping its downloaded count."""
        with self._lock:
            for seg in self._segments:
                if seg["index"] == index:
                    if seg["state"] != "done":
                        seg["state"] = "pending"
                    return True
            return False

    # ----------------------------------------------------------- claiming

    def claim(self):
        """
        Take a piece of work, or return ``None`` when there is none left.

        The returned dict is ``{"index", "start", "end", "taken"}`` where
        ``taken`` is how many bytes of that range are already on disk -
        the worker resumes from ``start + taken``.
        """
        with self._lock:
            # Orphans first: they are the leftovers of an interrupted
            # attempt and nothing else will pick them up.
            if self._orphans:
                index, start, end = self._orphans.pop(0)
                for seg in self._segments:
                    if seg["index"] == index:
                        taken = max(0, min(end - start + 1,
                                           seg["downloaded"]))
                        return {"index": index, "start": start, "end": end,
                                "taken": taken}
                return {"index": index, "start": start, "end": end,
                        "taken": 0}

            for seg in self._segments:
                if seg["state"] == "done":
                    continue
                span = seg["end"] - seg["start"] + 1
                taken = seg["downloaded"]
                if taken >= span:
                    seg["state"] = "done"
                    continue
                seg["state"] = "running"
                return {"index": seg["index"], "start": seg["start"],
                        "end": seg["end"], "taken": taken}
            return None

    def release(self, index, start=None, end=None):
        """
        Give back a range that was claimed but not fetched.

        When a worker claims a whole segment but the connection dies
        half-way, the un-fetched tail goes back to the pool so another
        worker can take it. That is the "work-stealing" part: no
        connection sits idle because a neighbour is stuck.
        """
        with self._lock:
            for seg in self._segments:
                if seg["index"] != index:
                    continue
                lo = seg["start"] if start is None else start
                hi = seg["end"] if end is None else end
                have = seg["downloaded"]
                # Only the part beyond what we already have is worth
                # giving back.
                lo = max(lo, seg["start"] + have)
                if lo > hi:
                    return False
                seg["state"] = "pending"
                self._orphans.append((index, lo, hi))
                return True
            return False

    def is_finished(self):
        """True when there is no work left."""
        with self._lock:
            if self._orphans:
                return False
            return all(seg["state"] == "done" for seg in self._segments)
