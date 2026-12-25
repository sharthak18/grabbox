"""
The transfer loop.

This is where bytes actually move. It handles:

- segmented downloading with ``Range: bytes=start-end`` and ``206``
  responses;
- a single sequential stream when the server will not range, or when we
  do not know the size;
- safe offset writes into the ``.part`` file;
- retries with exponential backoff and jitter;
- work-stealing, so a fast connection does not sit idle while a slow
  one grinds;
- crash-safe resume: the on-disk segment map is reconciled with the
  file's real length before any bytes are requested;
- bandwidth limiting through the shared limiter;
- a network policy hook, so Android's "Wi-Fi only" rule can hold a
  transfer instead of failing it.

The finished file is verified (size, and a checksum when the server
gave us one) and only then moved into place with an atomic rename. A
half-written file never appears under its final name.
"""

import hashlib
import os
import random
import shutil
import threading
import time
import urllib.error
import urllib.request

from .. import spec
from . import probe as probe_mod
from . import segments as segments_mod

USER_AGENT = probe_mod.USER_AGENT

#: How long to wait between retry attempts, at the start of the ladder.
#: Each attempt multiplies it and adds jitter.
BASE_BACKOFF = 0.5

#: The longest we will wait between attempts.
MAX_BACKOFF = 30.0

#: How many bytes we read from the socket at a time.
CHUNK = 64 * 1024

#: How many bytes to fetch before writing the progress out. Small enough
#: that a crash costs little, large enough that the database is not
#: written on every block.
CHECKPOINT_BYTES = 512 * 1024


class TransferError(Exception):
    """A transfer failed for a reason worth showing the user."""

    def __init__(self, message, hint=None):
        Exception.__init__(self, message)
        self.message = message
        self.hint = hint


class Paused(Exception):
    """The transfer was asked to stop."""


class Stop(object):
    """A cancellation flag a worker can poll."""

    def __init__(self):
        self._event = threading.Event()

    def set(self):
        """Ask the workers to stop."""
        self._event.set()

    def is_set(self):
        """True when the workers should stop."""
        return self._event.is_set()

    def wait(self, timeout=None):
        """Sleep, but wake early when asked to stop."""
        return self._event.wait(timeout)


def _request(url, headers, method="GET", start=None, end=None, timeout=30):
    """
    Open a request and return the response object.

    Raises ``urllib.error.HTTPError`` for a bad status, so the caller
    can tell a 404 from a dropped connection.
    """
    hdrs = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if headers:
        hdrs.update(headers)
    if start is not None:
        if end is not None:
            hdrs["Range"] = "bytes=%d-%d" % (start, end)
        else:
            hdrs["Range"] = "bytes=%d-" % start
    req = urllib.request.Request(url, method=method, headers=hdrs)
    return urllib.request.urlopen(req, timeout=timeout)


def _backoff(attempt):
    """How long to wait before attempt number ``attempt`` (1-based)."""
    delay = min(MAX_BACKOFF, BASE_BACKOFF * (2 ** max(0, attempt - 1)))
    # Jitter, so eight workers do not all retry at the same instant.
    return delay * (0.5 + random.random() * 0.5)


def _validators_match(job, info):
    """
    True when the remote file is still the one we started downloading.

    The server tells us what it has now (``ETag`` or ``Last-Modified``);
    we compare it with what it told us then. If either changed, the file
    on the server is a different file and the partial data must be
    thrown away rather than glued onto it.
    """
    old_etag = job.get("etag")
    new_etag = info.get("etag")
    if old_etag and new_etag and old_etag != new_etag:
        return False
    old_modified = job.get("last_modified")
    new_modified = info.get("last_modified")
    if old_modified and new_modified and old_modified != new_modified:
        return False
    # If we had a validator and the server now offers none, we cannot
    # prove the file is unchanged. Treat that as changed.
    if old_etag and not new_etag:
        return False
    if old_modified and not new_modified:
        return False
    return True


def _on_disk_size(path):
    """How many bytes the ``.part`` file really holds."""
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _reconcile(segment_rows, part_path, expected_size=None):
    """
    Make the segment map agree with the file on disk.

    The rule is the one from the store's docstring: the filesystem wins
    on the low end, the database wins on the high end, and the smaller
    wins. A crash can leave the database ahead of the file (we claimed
    bytes we never wrote) or behind it (we wrote bytes we never
    recorded). Both are safe; both cost a re-fetch.

    ``expected_size`` is the size the part file was pre-allocated to.
    The file is pre-allocated so every worker can seek to its own
    offset, which means its *length* says nothing about how much has
    really been fetched - the segment map is the only witness to that.
    So when the file is at its full pre-allocated length, the map is
    trusted as-is.
    """
    if not segment_rows:
        return segment_rows
    on_disk = _on_disk_size(part_path)
    preallocated = (expected_size is not None
                    and on_disk >= int(expected_size))
    total = 0
    for row in segment_rows:
        span = row["end"] - row["start"] + 1
        row["downloaded"] = min(int(row.get("downloaded") or 0), span)
        if row["downloaded"] >= span:
            row["state"] = "done"
        total += row["downloaded"]
    if not preallocated and total > on_disk:
        # The database claims more than the file holds. Walk the
        # segments backwards and give back the difference, so the early
        # segments keep their data.
        excess = total - on_disk
        for row in reversed(segment_rows):
            if excess <= 0:
                break
            give = min(excess, row["downloaded"])
            row["downloaded"] -= give
            excess -= give
            if row["downloaded"] < (row["end"] - row["start"] + 1):
                row["state"] = "pending"
    # A file that is empty while the map claims data is a different
    # layout; start over.
    if (not preallocated and segment_rows and segment_rows[0]["start"] == 0
            and on_disk == 0):
        for row in segment_rows:
            row["downloaded"] = 0
            row["state"] = "pending"
    return segment_rows


def _hash_file(path, algorithm="sha256", chunk=CHUNK):
    """The checksum of a finished file, or None when it cannot be read."""
    try:
        digest = hashlib.new(algorithm)
    except ValueError:
        return None
    try:
        with open(path, "rb") as fh:
            while True:
                block = fh.read(chunk)
                if not block:
                    break
                digest.update(block)
    except (IOError, OSError):
        return None
    return digest.hexdigest()


def _atomic_move(source, target):
    """Move a finished file into place, atomically where possible."""
    target_dir = os.path.dirname(os.path.abspath(target))
    if target_dir:
        os.makedirs(target_dir, exist_ok=True)
    try:
        os.replace(source, target)
        return True
    except OSError:
        # A cross-device move (a download folder on another filesystem)
        # cannot be atomic, but it still has to happen.
        try:
            shutil.move(source, target)
            return True
        except OSError:
            return False


class Transfer(object):
    """
    One download, from probe to finished file.

    ``job`` is a job row. ``store`` is the ``Store``. ``limiter`` is
    the shared ``Limiter``. The optional ``policy`` is a callable that
    returns True when the network may be used; Android passes a
    Wi-Fi-only rule there.
    """

    def __init__(self, job, store, limiter=None, policy=None, stop=None,
                 progress=None):
        self.job = job
        self.store = store
        self.limiter = limiter
        self.policy = policy
        self.stop = stop or Stop()
        self.progress = progress
        self._lock = threading.Lock()
        # Set when the server ignores a Range header, so the caller can
        # fall back to a single stream.
        self._range_refused = False

    # --------------------------------------------------------- helpers

    def _request_headers(self):
        """The headers every request for this job carries."""
        headers = {}
        extra = self.job.get("headers") or {}
        if isinstance(extra, dict):
            headers.update(extra)
        if self.job.get("referrer"):
            headers.setdefault("Referer", self.job["referrer"])
        if self.job.get("cookies"):
            headers.setdefault("Cookie", self.job["cookies"])
        if self.job.get("user_agent"):
            headers.setdefault("User-Agent", self.job["user_agent"])
        return headers

    def _allowed(self):
        """Ask the policy whether the network may be used."""
        if self.policy is None:
            return True
        try:
            return bool(self.policy(self.job))
        except Exception:
            return True

    def _report(self, downloaded, size, speed=None):
        """Tell the caller where we are."""
        if self.progress is None:
            return
        try:
            self.progress(self.job["id"], downloaded, size, speed)
        except Exception:
            pass

    def _set_state(self, state, **extra):
        """Write a new state to the store."""
        try:
            self.store.update(self.job["id"], state=state, **extra)
        except Exception:
            pass
        self.job.update(extra)
        self.job["state"] = state

    def _reset(self, part_path):
        """
        Throw away the partial data.

        Both the file and the segment map go, because a map that still
        claims bytes we no longer have would make the engine believe the
        download is further along than it is.
        """
        try:
            if os.path.exists(part_path):
                os.remove(part_path)
        except OSError:
            pass
        try:
            self.store.clear_segments(self.job["id"])
        except Exception:
            pass
        try:
            self.store.update(self.job["id"], downloaded=0)
        except Exception:
            pass

    def _checkpoint(self, pool):
        """
        Write the segment map out.

        Called after every segment finishes, so a crash loses at most
        the bytes of the segments that were in flight - and those get
        re-fetched, because the on-disk length is the authority.
        """
        rows = pool.segments()
        try:
            self.store.put_segments(self.job["id"], rows)
        except Exception:
            pass
        downloaded = pool.downloaded()
        try:
            self.store.update(self.job["id"], downloaded=downloaded)
        except Exception:
            pass
        self.job["downloaded"] = downloaded

    def _persist(self, pool, size):
        """Write the segment map and the byte count back to the store."""
        rows = pool.segments()
        try:
            self.store.put_segments(self.job["id"], rows)
        except Exception:
            pass
        downloaded = pool.downloaded()
        try:
            self.store.update(self.job["id"], downloaded=downloaded)
        except Exception:
            pass
        self.job["downloaded"] = downloaded
        self._report(downloaded, size)

    # -------------------------------------------------------- the flow

    def run(self):
        """
        Download the job to completion.

        Returns the finished job row. Raises ``TransferError`` when the
        download failed and ``Paused`` when it was stopped on purpose.
        """
        job = self.job
        job_id = job["id"]
        part_path = job.get("part_path")
        final_path = job.get("path")
        if not part_path or not final_path:
            raise TransferError("the job has no file paths",
                                "The download folder may have changed. "
                                "Remove the job and add it again.")

        headers = self._request_headers()

        # 1. Probe, so we know the size and whether ranges work.
        info = probe_mod.probe(job["url"], headers=headers)
        if not info.get("ok"):
            raise TransferError(
                info.get("error") or "could not reach the file",
                "Check the link and your connection.")

        # 2. Decide whether the partial data is still valid.
        stored = self.store.job(job_id) or job
        resuming = bool(stored.get("downloaded")) or bool(
            self.store.segments(job_id))
        if resuming and not _validators_match(stored, info):
            # The file changed on the server. Start over rather than
            # gluing two different files together.
            self._reset(part_path)
        self.store.update(job_id,
                          etag=info.get("etag"),
                          last_modified=info.get("last_modified"),
                          content_type=info.get("content_type"),
                          final_url=info.get("final_url"),
                          supports_range=bool(info.get("supports_range")))

        size = info.get("size")
        supports_range = bool(info.get("supports_range"))
        if not size or not supports_range:
            # Fall back to one sequential stream. This is the path for a
            # server that ignores Range, and for a file whose length we
            # could not learn.
            return self._run_single(info, headers, part_path, final_path)

        # 3. Plan the segments.
        connections = int(job.get("connections") or spec.DEFAULT_CONNECTIONS)
        rows = self.store.segments(job_id)
        # A segment map from a different file is worse than no map at
        # all: its offsets belong to bytes that will never be here. The
        # size is the cheapest witness that the map and the file still
        # belong together, so a mismatch throws the map away.
        if rows and rows[-1]["end"] != size - 1:
            rows = []
        if not rows:
            rows = segments_mod.plan(size, connections)
            self.store.put_segments(job_id, rows)
        rows = _reconcile(rows, part_path, expected_size=size)

        pool = segments_mod.Pool(rows)
        self._open_part(part_path, size)
        self._set_state("downloading")

        count = max(1, min(connections, len(pool.segments())))
        workers = []
        self._range_refused = False
        for _ in range(count):
            worker = threading.Thread(target=self._worker,
                                      args=(pool, info, headers))
            worker.daemon = True
            worker.start()
            workers.append(worker)

        try:
            for worker in workers:
                while worker.is_alive():
                    worker.join(0.2)
                    if self.stop.is_set():
                        break
                    self._report(pool.downloaded(), size)
                    if not self._allowed():
                        # A network rule closed under us. Hold the
                        # transfer instead of failing it.
                        self.stop.set()
                        break
        except KeyboardInterrupt:
            self.stop.set()
            for worker in workers:
                worker.join(2.0)
            raise Paused()

        if self._range_refused:
            # The server advertised range support but then ignored the
            # range. That is common enough - a CDN that answers HEAD
            # generously and GET without honouring the header - so the
            # right answer is to start over as a single stream, not to
            # fail the download.
            for worker in workers:
                worker.join(2.0)
            self._reset(part_path)
            # The stop flag was raised to end the workers; clear it so
            # the single-stream path can run.
            self.stop = Stop()
            info = dict(info)
            info["supports_range"] = False
            return self._run_single(info, headers, part_path, final_path)

        if self.stop.is_set() and not pool.is_finished():
            self._persist(pool, size)
            raise Paused()

        self._persist(pool, size)
        return self._finish(size, part_path, final_path)

    def _open_part(self, part_path, size):
        """Create the ``.part`` file and make it the right length."""
        try:
            parent = os.path.dirname(os.path.abspath(part_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
            if not os.path.exists(part_path):
                with open(part_path, "wb") as fh:
                    if size:
                        # Pre-allocate so every worker can seek and
                        # write at its own offset without racing.
                        fh.truncate(size)
        except (IOError, OSError):
            pass

    # ------------------------------------------------------ single stream

    def _run_single(self, info, headers, part_path, final_path):
        """
        Download with one connection.

        Used when the server will not range, or when the size is
        unknown. The bytes are appended to the ``.part`` file, so a
        pause in the middle still resumes.
        """
        size = info.get("size")
        self._set_state("downloading")
        url = info.get("final_url") or self.job["url"]
        offset = _on_disk_size(part_path)
        attempts = 0
        while True:
            if self.stop.is_set():
                raise Paused()
            if not self._allowed():
                raise Paused()
            attempts += 1
            if attempts > spec.MAX_ATTEMPTS:
                raise TransferError("the server kept refusing the download",
                                    "The link may have expired.")
            try:
                request_headers = dict(headers)
                if offset:
                    # Resume from where the file stopped.
                    request_headers["Range"] = "bytes=%d-" % offset
                response = _request(url, request_headers)
                try:
                    status = getattr(response, "status", 200)
                    if offset and status != 206:
                        # The server ignored our resume request, so it
                        # would send the whole file again. Start over
                        # rather than writing it on top of itself.
                        offset = 0
                        self._reset(part_path)
                    with open(part_path, "ab" if offset else "wb") as fh:
                        while True:
                            if self.stop.is_set():
                                fh.flush()
                                raise Paused()
                            block = response.read(CHUNK)
                            if not block:
                                break
                            if self.limiter is not None:
                                self.limiter.take(self.job["id"], len(block))
                            fh.write(block)
                            offset += len(block)
                            self._report(offset, size)
                finally:
                    response.close()
                break
            except Paused:
                raise
            except urllib.error.HTTPError as exc:
                if exc.code in (416, 404, 410):
                    raise TransferError(
                        "the server returned HTTP %s" % exc.code,
                        "The link may have expired.")
                if attempts >= spec.MAX_ATTEMPTS:
                    raise TransferError(
                        "the server returned HTTP %s" % exc.code)
                self.stop.wait(_backoff(attempts))
            except Exception as exc:
                if attempts >= spec.MAX_ATTEMPTS:
                    raise TransferError(str(exc))
                self.stop.wait(_backoff(attempts))

        self.store.update(self.job["id"], downloaded=offset)
        return self._finish(size, part_path, final_path)

    # --------------------------------------------------------- the worker

    def _worker(self, pool, info, headers):
        """One worker: claim a piece of work and fetch it."""
        url = info.get("final_url") or self.job["url"]
        attempts = 0
        while not self.stop.is_set():
            work = pool.claim()
            if work is None:
                return
            index = work["index"]
            start = work["start"] + work["taken"]
            end = work["end"]
            if start > end:
                pool.mark_done(index)
                continue
            try:
                self._fetch_range(pool, index, url, headers, start, end)
                pool.mark_done(index)
                self._checkpoint(pool)
                attempts = 0
            except Paused:
                # The transfer was stopped on purpose. Hand the
                # range back and leave quietly - an exception raised
                # out of a worker thread prints a traceback that looks
                # like a crash to whoever is watching the log.
                pool.release(index, start, end)
                return
            except TransferError:
                # The server does not do what we asked. If it ignored
                # the range, the caller will fall back to a single
                # stream. Anything else stops the download.
                pool.release(index, start, end)
                self._range_refused = True
                self.stop.set()
                return
            except Exception:
                attempts += 1
                pool.release(index, start, end)
                if attempts >= spec.MAX_ATTEMPTS:
                    self.stop.set()
                    return
                if self.limiter is not None:
                    self.limiter.penalise(self.job["id"])
                self.stop.wait(_backoff(attempts))

    def _fetch_range(self, pool, index, url, headers, start, end):
        """
        Fetch one byte range and write it at the right offset.

        The write is a seek-then-write into the ``.part`` file, so two
        workers writing different ranges cannot corrupt each other.
        """
        request_headers = dict(headers)
        request_headers["Range"] = "bytes=%d-%d" % (start, end)
        response = _request(url, request_headers)
        try:
            status = getattr(response, "status", 200)
            if status != 206:
                # The server ignored the range. That is fatal for a
                # segmented download - we would write the wrong bytes.
                raise TransferError(
                    "the server ignored the range request",
                    "It cannot be downloaded in pieces, so it is retried "
                    "as a single stream.")
            with open(self.job["part_path"], "r+b") as fh:
                fh.seek(start)
                since_checkpoint = 0
                while True:
                    if self.stop.is_set():
                        fh.flush()
                        # Record what we got before stopping, so a
                        # resume knows where to pick up.
                        self._checkpoint(pool)
                        raise Paused()
                    block = response.read(CHUNK)
                    if not block:
                        break
                    if self.limiter is not None:
                        self.limiter.take(self.job["id"], len(block))
                    fh.write(block)
                    pool.add_progress(index, len(block))
                    since_checkpoint += len(block)
                    if since_checkpoint >= CHECKPOINT_BYTES:
                        # Record progress as it happens, so a crash
                        # costs a re-fetch and not the whole file.
                        fh.flush()
                        os.fsync(fh.fileno())
                        self._checkpoint(pool)
                        since_checkpoint = 0
        finally:
            response.close()

    # ---------------------------------------------------------- finishing

    def _finish(self, size, part_path, final_path):
        """
        Verify the file and move it into place.

        The size check is the important one: a truncated file that looks
        finished is worse than a visible failure.
        """
        actual = _on_disk_size(part_path)
        if size and actual != size:
            raise TransferError(
                "the file is %d bytes but should be %d" % (actual, size),
                "The connection dropped. Resume the download to try again.")
        checksum = None
        expected = self.job.get("checksum")
        if expected:
            checksum = _hash_file(part_path)
            if checksum and checksum.lower() != str(expected).lower():
                self.store.update(self.job["id"], checksum=checksum,
                                  checksum_ok=False)
                raise TransferError("the checksum does not match",
                                    "The file may be damaged.")
        if not _atomic_move(part_path, final_path):
            raise TransferError("could not move the file into place",
                                "Check that the download folder still exists.")
        self.store.update(self.job["id"],
                          path=final_path,
                          part_path=None,
                          downloaded=actual,
                          checksum=checksum,
                          checksum_ok=True if checksum else None,
                          state="completed",
                          finished=time.time(),
                          error=None)
        self.job.update({"path": final_path, "part_path": None,
                         "downloaded": actual, "state": "completed",
                         "checksum": checksum, "finished": time.time()})
        return self.job
