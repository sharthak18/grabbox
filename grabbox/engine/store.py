"""
SQLite persistence for jobs and segment offsets.

The store is the source of truth for progress. Not the in-memory
counters - those are a cache of this.

That distinction is what makes a crash survivable. Consider the two
orders of events a crash can catch us in:

- Bytes land on disk, then the database row is written. The database is
  behind. On resume we take the *smaller* of what the database says and
  what the file actually contains, so we re-fetch a few bytes. No harm.
- The database row is written, then the bytes land on disk. The
  database is ahead. On resume the file is shorter than the database
  claims, so again we take the smaller number.

Either way the file on disk is never longer than the data we actually
have, and never shorter than what we can prove. The rule is simple:
**the filesystem wins on the low end, the database wins on the high
end, and the smaller wins.**

SQLite in WAL mode handles the "app was killed mid-write" case without
corruption, which is exactly the case Android cares about.
"""

import json
import os
import sqlite3
import threading
import time

from .. import spec

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id           TEXT PRIMARY KEY,
    url          TEXT NOT NULL,
    final_url    TEXT,
    filename     TEXT,
    path         TEXT,
    part_path    TEXT,
    category     TEXT NOT NULL DEFAULT 'other',
    kind         TEXT NOT NULL DEFAULT 'file',
    state        TEXT NOT NULL DEFAULT 'queued',
    priority     INTEGER NOT NULL DEFAULT 0,
    size         INTEGER,
    downloaded   INTEGER NOT NULL DEFAULT 0,
    supports_range INTEGER NOT NULL DEFAULT 0,
    etag         TEXT,
    last_modified TEXT,
    content_type TEXT,
    referrer     TEXT,
    cookies      TEXT,
    user_agent   TEXT,
    headers      TEXT,
    queue_id     TEXT,
    schedule_id  TEXT,
    speed_limit_kbps INTEGER NOT NULL DEFAULT 0,
    error        TEXT,
    reason       TEXT,
    created      REAL NOT NULL,
    started      REAL,
    finished     REAL,
    attempts     INTEGER NOT NULL DEFAULT 0,
    checksum     TEXT,
    checksum_ok  INTEGER,
    wifi_only    INTEGER NOT NULL DEFAULT 0,
    allow_metered INTEGER NOT NULL DEFAULT 1,
    group_name   TEXT
);

CREATE TABLE IF NOT EXISTS segments (
    job_id     TEXT NOT NULL,
    idx        INTEGER NOT NULL,
    start_byte INTEGER NOT NULL,
    end_byte   INTEGER NOT NULL,
    downloaded INTEGER NOT NULL DEFAULT 0,
    state      TEXT NOT NULL DEFAULT 'pending',
    PRIMARY KEY (job_id, idx)
);

CREATE TABLE IF NOT EXISTS queues (
    id       TEXT PRIMARY KEY,
    name     TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 0,
    max_concurrent INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_jobs_state ON jobs(state);
CREATE INDEX IF NOT EXISTS idx_jobs_queue ON jobs(queue_id);
"""

#: Columns of ``jobs`` that are stored as text but are numbers or
#: booleans in the job row.
_BOOL_COLUMNS = ("wifi_only", "allow_metered", "checksum_ok")
_JSON_COLUMNS = ("headers",)


class Store(object):
    """
    The database behind the engine.

    ``path`` is the SQLite file. Pass ``":memory:"`` for a throwaway
    store (the tests do).
    """

    def __init__(self, path=None):
        self.path = path or ":memory:"
        self._lock = threading.RLock()
        parent = os.path.dirname(os.path.abspath(self.path))
        if parent and self.path != ":memory:":
            try:
                os.makedirs(parent, exist_ok=True)
            except OSError:
                pass
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.executescript(SCHEMA)
            self._db.commit()

    def close(self):
        """Close the database."""
        with self._lock:
            try:
                self._db.close()
            except sqlite3.Error:
                pass

    # ------------------------------------------------------------ writing

    def add(self, job):
        """
        Insert a job and its segments.

        ``job`` is a job row as described by ``spec.ENGINE_JOB_FIELDS``.
        """
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO jobs (id, url, final_url, filename,"
                " path, part_path, category, kind, state, priority, size,"
                " downloaded, supports_range, etag, last_modified,"
                " content_type, referrer, cookies, user_agent, headers,"
                " queue_id, schedule_id, speed_limit_kbps, error, reason,"
                " created, started, finished, attempts, checksum,"
                " checksum_ok, wifi_only, allow_metered)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,"
                "?,?,?,?,?,?,?)",
                self._job_params(job))
            for seg in job.get("segments_rows") or []:
                self.put_segment(job["id"], seg)
            self._db.commit()
        return job

    def _job_params(self, job):
        """The ``jobs`` row for a job dict."""
        def text(key):
            value = job.get(key)
            return None if value is None else str(value)

        def number(key, default=0):
            value = job.get(key)
            try:
                return int(value)
            except (TypeError, ValueError):
                return default

        def flag(key, default=0):
            value = job.get(key)
            if value is None:
                return default
            return 1 if value else 0

        headers = job.get("headers") or {}
        if not isinstance(headers, str):
            headers = json.dumps(headers, sort_keys=True)
        return (
            text("id"), text("url"), text("final_url"), text("filename"),
            text("path"), text("part_path"), text("category") or "other",
            text("kind") or "file",
            text("state") or "queued", number("priority"), number("size", None)
            if job.get("size") is not None else None,
            number("downloaded"), flag("supports_range"), text("etag"),
            text("last_modified"),
            text("content_type"), text("referrer"), text("cookies"),
            text("user_agent"), headers, text("queue_id"), text("schedule_id"),
            number("speed_limit_kbps"), text("error"), text("reason"),
            float(job.get("created") or time.time()),
            float(job["started"]) if job.get("started") else None,
            float(job["finished"]) if job.get("finished") else None,
            number("attempts"), text("checksum"),
            flag("checksum_ok", None), flag("wifi_only"), flag("allow_metered", 1),
        )

    def put_segment(self, job_id, seg):
        """Write one segment row."""
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO segments (job_id, idx, start_byte,"
                " end_byte, downloaded, state) VALUES (?,?,?,?,?,?)",
                (job_id, int(seg.get("index") or 0), int(seg.get("start") or 0),
                 int(seg.get("end") or 0), int(seg.get("downloaded") or 0),
                 seg.get("state") or "pending"))
        return seg

    def put_segments(self, job_id, segments):
        """Write every segment row for a job, in one transaction."""
        with self._lock:
            for seg in segments:
                self._db.execute(
                    "INSERT OR REPLACE INTO segments (job_id, idx,"
                    " start_byte, end_byte, downloaded, state)"
                    " VALUES (?,?,?,?,?,?)",
                    (job_id, int(seg.get("index") or 0),
                     int(seg.get("start") or 0), int(seg.get("end") or 0),
                     int(seg.get("downloaded") or 0),
                     seg.get("state") or "pending"))
            self._db.commit()
        return segments

    def clear_segments(self, job_id):
        """
        Forget a job's segment map.

        Used when the remote file changed and the partial data has to be
        thrown away: keeping the old offsets would make the engine
        believe bytes it does not have are already on disk.
        """
        with self._lock:
            self._db.execute("DELETE FROM segments WHERE job_id = ?",
                             (job_id,))
            self._db.commit()
        return True

    def update(self, job_id, **fields):
        """Update some columns of a job row."""
        if not fields:
            return False
        columns = []
        values = []
        for key, value in fields.items():
            if key in ("headers",):
                value = value if isinstance(value, str) else json.dumps(
                    value or {}, sort_keys=True)
            elif key in _BOOL_COLUMNS:
                value = None if value is None else (1 if value else 0)
            columns.append(key)
            values.append(value)
        values.append(job_id)
        sql = "UPDATE jobs SET %s WHERE id = ?" % ", ".join(
            "%s = ?" % c for c in columns)
        with self._lock:
            self._db.execute(sql, values)
            self._db.commit()
        return True

    def set_state(self, job_id, state, **extra):
        """Move a job to a new state, with any extra columns."""
        if extra.get("error") is not None or extra.get("reason") is not None:
            pass
        return self.update(job_id, state=state, **extra)

    def remove(self, job_id):
        """Delete a job and its segments."""
        with self._lock:
            self._db.execute("DELETE FROM segments WHERE job_id = ?", (job_id,))
            self._db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            self._db.commit()
        return True

    # ------------------------------------------------------------ reading

    def _row_to_job(self, row):
        """Turn a database row into a job dict with every field present."""
        job = spec.empty_engine_job(row["id"], row["url"])
        job.update({
            "final_url": row["final_url"],
            "filename": row["filename"],
            "path": row["path"],
            "part_path": row["part_path"],
            "category": row["category"] or "other",
            "kind": row["kind"] or "file",
            "state": row["state"] or "queued",
            "priority": row["priority"] or 0,
            "size": row["size"],
            "downloaded": row["downloaded"] or 0,
            "supports_range": bool(row["supports_range"]),
            "etag": row["etag"],
            "last_modified": row["last_modified"],
            "content_type": row["content_type"],
            "referrer": row["referrer"],
            "cookies": row["cookies"],
            "user_agent": row["user_agent"],
            "headers": _safe_json(row["headers"]),
            "queue_id": row["queue_id"],
            "schedule_id": row["schedule_id"],
            "speed_limit_kbps": row["speed_limit_kbps"] or 0,
            "error": row["error"],
            "reason": row["reason"],
            "created": row["created"],
            "started": row["started"],
            "finished": row["finished"],
            "attempts": row["attempts"] or 0,
            "checksum": row["checksum"],
            "checksum_ok": None if row["checksum_ok"] is None
            else bool(row["checksum_ok"]),
            "wifi_only": bool(row["wifi_only"]),
            "allow_metered": bool(row["allow_metered"]),
        })
        return job

    def job(self, job_id):
        """One job, or None."""
        with self._lock:
            row = self._db.execute("SELECT * FROM jobs WHERE id = ?",
                                   (job_id,)).fetchone()
        return self._row_to_job(row) if row else None

    def jobs(self, state=None, queue_id=None):
        """
        The job list, newest first.

        ``state`` filters by state; ``queue_id`` filters by queue.
        """
        sql = "SELECT * FROM jobs"
        clauses = []
        params = []
        if state:
            clauses.append("state = ?")
            params.append(state)
        if queue_id:
            clauses.append("queue_id = ?")
            params.append(queue_id)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY priority ASC, created ASC"
        with self._lock:
            rows = self._db.execute(sql, params).fetchall()
        return [self._row_to_job(row) for row in rows]

    def segments(self, job_id):
        """The segment map for a job, in order."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM segments WHERE job_id = ? ORDER BY idx",
                (job_id,)).fetchall()
        out = []
        for row in rows:
            out.append(spec.empty_segment(
                index=row["idx"], start=row["start_byte"],
                end=row["end_byte"], downloaded=row["downloaded"],
            ))
            out[-1]["state"] = row["state"] or "pending"
        return out

    def count(self, state=None):
        """How many jobs are in a state (or in total)."""
        with self._lock:
            if state:
                row = self._db.execute(
                    "SELECT COUNT(*) AS n FROM jobs WHERE state = ?",
                    (state,)).fetchone()
            else:
                row = self._db.execute(
                    "SELECT COUNT(*) AS n FROM jobs").fetchone()
        return row["n"] if row else 0

    # ------------------------------------------------------------ queues

    def add_queue(self, queue_id, name, priority=0, max_concurrent=0):
        """Create or update a queue."""
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO queues (id, name, priority,"
                " max_concurrent) VALUES (?,?,?,?)",
                (queue_id, name, priority, max_concurrent))
            self._db.commit()
        return queue_id

    def queues(self):
        """Every queue, in priority order."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM queues ORDER BY priority ASC, id ASC"
            ).fetchall()
        return [{"id": row["id"], "name": row["name"],
                 "priority": row["priority"],
                 "max_concurrent": row["max_concurrent"]} for row in rows]


def _safe_json(text):
    """Parse a JSON column, tolerating rubbish in it."""
    if not text:
        return {}
    if isinstance(text, dict):
        return text
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError):
        return {}
