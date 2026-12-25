"""
The queue manager.

This is where the IDM-style behaviour lives: several queues, a priority
order, a cap on how many downloads run at once, and schedule windows
that decide when anything is allowed to start.

The manager is a scheduler, not a worker. It decides *what* may run;
the transfer module does the running. That split is what lets the Linux
daemon, the desktop app and the Android service share the scheduling
rules without sharing threads.

The rules:

- A job is admitted when the number of *downloading* jobs in its queue
  is below that queue's limit, and the global limit is not reached.
- Admission is in priority order (lower number first) and then oldest
  first.
- A schedule window holds everything: outside the window nothing starts.
  A job blocked by a schedule sits in ``paused`` with the reason
  ``outside schedule``, which is visible in the UI and not an error.
"""

import datetime
import threading
import time

from .. import spec


def _parse_hhmm(text):
    """``"01:30"`` -> minutes since midnight, or None."""
    try:
        hours, _, minutes = str(text).strip().partition(":")
        return int(hours) * 60 + int(minutes)
    except (TypeError, ValueError):
        return None


class Schedule(object):
    """
    A window during which downloads may run.

    ``days`` are weekday numbers, Monday 0 to Sunday 6. An empty
    ``days`` means every day. ``start`` and ``end`` are ``"HH:MM"``.
    A window whose end is *before* its start wraps past midnight, so
    ``23:00`` to ``06:00`` means the small hours.
    """

    def __init__(self, schedule_id, days=None, start="00:00", end="23:59",
                 name=None):
        self.id = schedule_id
        self.name = name or schedule_id
        self.days = list(days or [])
        self.start = _parse_hhmm(start)
        self.end = _parse_hhmm(end)
        if self.start is None:
            self.start = 0
        if self.end is None:
            self.end = 24 * 60 - 1

    def to_dict(self):
        """The schedule as a plain dict."""
        return {"id": self.id, "name": self.name, "days": list(self.days),
                "start": self.start, "end": self.end}

    def allows(self, when=None):
        """True when the schedule is open at this moment."""
        when = when or datetime.datetime.now()
        minutes = when.hour * 60 + when.minute
        if self.days and when.weekday() not in self.days:
            return False
        if self.start <= self.end:
            return self.start <= minutes <= self.end
        # Wraps midnight.
        return minutes >= self.start or minutes <= self.end


class QueueManager(object):
    """
    Decides which jobs may run.

    The manager does not start anything by itself. A caller asks
    ``admit()`` for the next runnable job, and calls ``release()`` when
    that job stops. The desktop app and the Linux daemon run that loop
    in a thread; Android runs it inside the foreground service.
    """

    def __init__(self, store, max_concurrent=2):
        self.store = store
        self._lock = threading.RLock()
        self._max_concurrent = max(1, int(max_concurrent or 1))
        self._queues = {}
        self._schedules = {}
        self._running = set()
        self._limits = {}
        self._load_queues()

    # ---------------------------------------------------------- settings

    def _load_queues(self):
        """Read the queues out of the store."""
        try:
            rows = self.store.queues()
        except Exception:
            rows = []
        for row in rows:
            self._queues[row["id"]] = {
                "id": row["id"],
                "name": row["name"],
                "priority": row["priority"],
                "max_concurrent": row["max_concurrent"] or self._max_concurrent,
            }
        if not self._queues:
            self.add_queue("default", "Default", 0, self._max_concurrent)

    def add_queue(self, queue_id, name, priority=0, max_concurrent=0):
        """Create or update a queue."""
        with self._lock:
            self._queues[queue_id] = {
                "id": queue_id,
                "name": name,
                "priority": priority,
                "max_concurrent": max_concurrent or self._max_concurrent,
            }
        try:
            self.store.add_queue(queue_id, name, priority, max_concurrent)
        except Exception:
            pass
        return queue_id

    def queues(self):
        """Every queue, in priority order."""
        with self._lock:
            return sorted(self._queues.values(),
                          key=lambda q: (q["priority"], q["id"]))

    def set_max_concurrent(self, count):
        """Change the global concurrency limit."""
        with self._lock:
            self._max_concurrent = max(1, int(count or 1))

    @property
    def max_concurrent(self):
        """The global concurrency limit."""
        return self._max_concurrent

    def set_queue_limit(self, queue_id, count):
        """Change one queue's concurrency limit."""
        with self._lock:
            queue = self._queues.get(queue_id)
            if queue is not None:
                queue["max_concurrent"] = max(0, int(count or 0))
                self.store.add_queue(queue_id, queue["name"], queue["priority"],
                                     queue["max_concurrent"])

    def add_schedule(self, schedule):
        """Register a schedule. ``schedule`` is a ``Schedule``."""
        with self._lock:
            self._schedules[schedule.id] = schedule
        return schedule

    def schedule_for(self, job):
        """The schedule that governs a job, or None."""
        schedule_id = job.get("schedule_id")
        if not schedule_id:
            return None
        with self._lock:
            return self._schedules.get(schedule_id)

    def schedules(self):
        """Every registered schedule."""
        with self._lock:
            return list(self._schedules.values())

    # ------------------------------------------------------------- jobs

    def add(self, job):
        """Put a job into the queue."""
        with self._lock:
            job.setdefault("state", "queued")
            job.setdefault("priority", 0)
            job.setdefault("created", time.time())
            job.setdefault("queue_id", "default")
            self.store.add(job)
        return job

    def _limit_for(self, job):
        """How many jobs may run at once for this job's queue."""
        queue_id = job.get("queue_id") or "default"
        with self._lock:
            queue = self._queues.get(queue_id)
        if queue and queue.get("max_concurrent"):
            return queue["max_concurrent"]
        return self._max_concurrent

    def _running_in_queue(self, queue_id):
        """How many jobs of a queue are running."""
        count = 0
        for job_id in list(self._running):
            job = self.store.job(job_id)
            if job and (job.get("queue_id") or "default") == queue_id:
                count += 1
        return count

    def blocked_reason(self, job, when=None):
        """
        Why a job cannot start right now, or None when it can.

        The reasons are human-readable because they go straight into the
        UI: "outside schedule", "queue is full", "waiting for a slot".
        """
        schedule = self.schedule_for(job)
        if schedule is not None and not schedule.allows(when):
            return "outside schedule"
        queue_id = job.get("queue_id") or "default"
        limit = self._limit_for(job)
        if self._running_in_queue(queue_id) >= limit:
            return "queue is full"
        if len(self._running) >= self._max_concurrent:
            return "waiting for a slot"
        return None

    def admit(self, when=None):
        """
        The next job that may start, or None.

        Jobs are considered in priority order and then oldest first, so
        the queue is fair and a raised priority really does jump the
        line.
        """
        with self._lock:
            running = set(self._running)
        candidates = []
        for job in self.store.jobs(state="queued"):
            if job["id"] in running:
                continue
            candidates.append(job)
        candidates.sort(key=lambda j: (j.get("priority") or 0,
                                       j.get("created") or 0))
        for job in candidates:
            if self.blocked_reason(job, when) is None:
                return job
        return None

    def start(self, job_id):
        """Mark a job as running and reserve its slot."""
        with self._lock:
            if job_id in self._running:
                return False
            self._running.add(job_id)
        self.store.update(job_id, state="downloading",
                          started=self.store.job(job_id).get("started")
                          or time.time())
        return True

    def release(self, job_id):
        """Give a job's slot back."""
        with self._lock:
            self._running.discard(job_id)
        return True

    def pause(self, job_id, reason=None):
        """
        Pause a job.

        A job that is running is released, so the slot goes to the next
        one in the queue.
        """
        with self._lock:
            self._running.discard(job_id)
        self.store.update(job_id, state="paused", reason=reason)
        return True

    def resume(self, job_id):
        """Put a paused or failed job back in the queue."""
        self.store.update(job_id, state="queued", error=None, reason=None)
        return True

    def cancel(self, job_id):
        """Cancel a job and forget about it."""
        with self._lock:
            self._running.discard(job_id)
        self.store.update(job_id, state="failed", reason="canceled")
        return True

    def finish(self, job_id, error=None):
        """
        Finish a job, successfully or not.

        A failed job keeps its error so the UI can explain it.
        """
        with self._lock:
            self._running.discard(job_id)
        self.store.update(job_id, state="failed" if error else "completed",
                          finished=time.time(), error=error)
        return True

    def running(self):
        """The ids of the jobs that currently hold a slot."""
        with self._lock:
            return list(self._running)

    def reap(self):
        """
        Drop slots held by jobs that are no longer downloading.

        A crash or a restart can leave a slot reserved for a job that
        has since been paused or deleted. This tidies up.
        """
        with self._lock:
            for job_id in list(self._running):
                job = self.store.job(job_id)
                if job is None or job.get("state") != "downloading":
                    self._running.discard(job_id)
        return True

    def resume_after_restart(self):
        """
        Move jobs that were downloading when the process died.

        They come back ``paused``, not ``queued``: the user may want to
        look before the transfer starts again, and a job that
        auto-restarts is a job that surprises people.
        """
        changed = []
        for job in self.store.jobs(state="downloading"):
            self.store.update(job["id"], state="paused",
                              reason="interrupted - resume to continue")
            changed.append(job["id"])
        return changed
