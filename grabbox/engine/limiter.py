"""
Bandwidth limiting.

Two limits can apply to a download:

- a **global** limit, shared by everything the engine is downloading;
- a **per-download** limit, for one job.

The arrangement is a token bucket. The global bucket holds the total
allowance; a per-download bucket draws from it. A download with no
per-download limit draws straight from the global bucket.

That is the arrangement that makes a global cap fair. If the cap were
applied per download, eight concurrent downloads would each get the full
limit and the total would be eight times what the user asked for.

Limits are in kilobytes per second, because that is what users type.
Zero means unlimited.
"""

import threading
import time


class Bucket(object):
    """
    A token bucket that hands out bytes at no more than ``rate`` per
    second.

    ``rate`` is in bytes per second; 0 means unlimited, and the bucket
    then never blocks.
    """

    def __init__(self, rate=0, capacity=None):
        self._lock = threading.Lock()
        self._rate = max(0, int(rate or 0))
        # Allow a burst of one second's worth, so a slow link does not
        # trickle. Without it, every read would wait for a single byte.
        self._capacity = capacity if capacity is not None else max(
            self._rate, 65536)
        # Start empty. A full bucket would let the first second through
        # at full speed, which is exactly the burst the limit exists to
        # prevent.
        self._tokens = 0.0
        self._last = time.monotonic()

    @property
    def rate(self):
        """The limit in bytes per second."""
        with self._lock:
            return self._rate

    def set_rate(self, rate):
        """Change the limit. The bucket refills to the new capacity."""
        with self._lock:
            self._rate = max(0, int(rate or 0))
            self._capacity = max(self._rate, 65536)
            self._tokens = min(self._tokens, float(self._capacity))
            self._last = time.monotonic()

    def _refill(self):
        """Add the tokens that accrued since the last call."""
        now = time.monotonic()
        elapsed = now - self._last
        self._last = now
        if self._rate > 0:
            self._tokens = min(float(self._capacity),
                               self._tokens + elapsed * self._rate)

    def take(self, count):
        """
        Wait until ``count`` bytes may be sent. Returns True.

        When the bucket is unlimited this returns immediately. Otherwise
        it sleeps for as long as it takes to accumulate the tokens, which
        is what actually throttles the transfer.
        """
        if self._rate <= 0:
            return True
        count = max(0, int(count))
        if count <= 0:
            return True
        while True:
            with self._lock:
                self._refill()
                if self._tokens >= count:
                    self._tokens -= count
                    return True
                needed = (count - self._tokens) / float(self._rate)
            # A request bigger than the whole bucket can never be
            # satisfied in one go, so serve it in bucket-sized pieces.
            # Otherwise we would wait forever for more tokens than the
            # bucket will ever hold.
            if count > self._capacity:
                with self._lock:
                    self._tokens = 0.0
                time.sleep(self._capacity / float(self._rate))
                continue
            # Sleep a little longer than strictly needed so we do not
            # spin. The cap is 50 ms, which is short enough to feel
            # responsive and long enough not to burn CPU.
            time.sleep(max(0.005, min(needed, 0.05)))

    def penalise(self, seconds=1.0):
        """
        Drain the bucket.

        Used when a server throttles us (a 429 or 503): the next request
        should not be able to burst straight through.
        """
        with self._lock:
            self._tokens = 0.0
            self._last = time.monotonic() + max(0.0, seconds)


class Limiter(object):
    """
    The global and per-download limits, together.

    ``global_kbps`` caps everything. ``set_for(job_id, kbps)`` caps one
    download. A download with no cap of its own draws from the global
    bucket only.
    """

    def __init__(self, global_kbps=0):
        self._lock = threading.Lock()
        self._global = Bucket(global_kbps * 1024)
        self._per = {}

    @property
    def global_kbps(self):
        """The global limit in KB/s (0 = unlimited)."""
        return self._global.rate // 1024

    def set_global(self, kbps):
        """Change the global limit."""
        self._global.set_rate(max(0, int(kbps or 0)) * 1024)

    def set_for(self, job_id, kbps):
        """
        Set the limit for one download. Passing 0 or None removes it.
        """
        kbps = max(0, int(kbps or 0))
        with self._lock:
            if not kbps:
                self._per.pop(job_id, None)
                return
            self._per[job_id] = Bucket(kbps * 1024)

    def limit_for(self, job_id):
        """The per-download limit in KB/s (0 = unlimited)."""
        with self._lock:
            bucket = self._per.get(job_id)
            return bucket.rate // 1024 if bucket else 0

    def take(self, job_id, count):
        """
        Wait until ``count`` bytes may be sent for ``job_id``.

        The per-download bucket is charged first, then the global one.
        Both must allow the bytes before the transfer proceeds.
        """
        with self._lock:
            bucket = self._per.get(job_id)
        if bucket is not None:
            bucket.take(count)
        self._global.take(count)

    def penalise(self, job_id, seconds=1.0):
        """Drain both buckets for a download that hit a rate limit."""
        with self._lock:
            bucket = self._per.get(job_id)
        if bucket is not None:
            bucket.penalise(seconds)
        self._global.penalise(seconds)
