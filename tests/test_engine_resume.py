"""
Crash-safe resume, bandwidth limits, queue scheduling and categories.

These are the behaviours a download manager is judged on. A manager that
downloads a file once but cannot finish it after a reboot is not much
use, and a manager that ignores the user's speed limit is worse than
one with no limits at all.
"""

import os
import shutil
import tempfile
import threading
import time
import unittest

from grabbox import spec
from grabbox.engine import categorize, limiter, queue, store, transfer

from tools.testserver import TestServer

PAYLOAD = bytes(bytearray((i * 13 + 5) % 256 for i in range(300000)))


class ResumeTest(unittest.TestCase):
    """
    A download must survive the process that started it going away.
    """

    def setUp(self):
        self.server = TestServer()
        self.server.add_file("payload.bin", PAYLOAD)
        self.server.start()
        self.tmp = tempfile.mkdtemp(prefix="grabbox-resume-")
        self.db_path = os.path.join(self.tmp, "jobs.db")
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        self.server.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _job(self, job_id="job-1", connections=4):
        target = os.path.join(self.tmp, "payload.bin")
        job = spec.empty_engine_job(job_id, self.server.url("payload.bin"))
        job.update({
            "filename": "payload.bin",
            "path": target,
            "part_path": target + ".part",
            "connections": connections,
            "created": time.time(),
        })
        return job

    def test_a_paused_download_resumes_after_a_restart(self):
        # First run: start the download, let some bytes land, then stop
        # it the way a user would - from another thread, while it runs.
        db = store.Store(self.db_path)
        job = self._job()
        db.add(job)
        stop = transfer.Stop()
        runner = transfer.Transfer(job, db, stop=stop)
        errors = []

        def run_it():
            try:
                runner.run()
            except transfer.Paused:
                pass
            except Exception as exc:      # pragma: no cover - diagnostics
                errors.append(exc)

        worker = threading.Thread(target=run_it)
        worker.daemon = True
        worker.start()
        # Wait until the engine reports that some bytes have arrived.
        deadline = time.time() + 5.0
        while time.time() < deadline:
            if (db.job(job["id"]) or {}).get("downloaded"):
                break
            time.sleep(0.02)
        stop.set()
        worker.join(10.0)
        self.assertEqual(errors, [], "the first run raised %r" % (errors,))

        partial = db.job(job["id"])
        self.assertGreater(partial["downloaded"], 0,
                           "the first run should have fetched something")
        db.close()

        # Second run: a fresh process, a fresh store, the same job.
        db2 = store.Store(self.db_path)
        resumed = db2.job(job["id"])
        self.assertIsNotNone(resumed, "the job must survive the restart")
        self.assertGreater(resumed["downloaded"], 0)
        result = transfer.Transfer(resumed, db2).run()
        self.assertEqual(result["state"], "completed")
        with open(job["path"], "rb") as fh:
            self.assertEqual(fh.read(), PAYLOAD)

    def test_a_changed_etag_restarts_the_file_instead_of_gluing(self):
        db = store.Store(self.db_path)
        job = self._job()
        db.add(job)
        # Pretend we already downloaded half of it, with an old ETag.
        rows = []
        half = len(PAYLOAD) // 2
        rows.append(spec.empty_segment(index=0, start=0, end=half - 1,
                                        downloaded=half, state="done"))
        db.put_segments(job["id"], rows)
        db.update(job["id"], downloaded=half, etag='"an-old-etag"',
                  last_modified="Wed, 21 Oct 2026 07:28:00 GMT")
        # The part file holds the *old* bytes, which are not the payload.
        with open(job["part_path"], "wb") as fh:
            fh.write(b"\x00" * half)

        result = transfer.Transfer(job, db).run()
        self.assertEqual(result["state"], "completed")
        with open(job["path"], "rb") as fh:
            data = fh.read()
        self.assertEqual(data, PAYLOAD,
                         "stale bytes must not be glued onto the new file")

    def test_an_unchanged_etag_resumes_the_partial_file(self):
        db = store.Store(self.db_path)
        job = self._job(connections=1)
        db.add(job)
        info_tag = None
        from grabbox.engine import probe as probe_mod
        info = probe_mod.probe(job["url"])
        info_tag = info.get("etag")
        self.assertTrue(info_tag, "the test server must send an ETag")

        half = len(PAYLOAD) // 2
        rows = [spec.empty_segment(index=0, start=0, end=len(PAYLOAD) - 1,
                                   downloaded=half, state="running")]
        db.put_segments(job["id"], rows)
        db.update(job["id"], downloaded=half, etag=info_tag,
                  last_modified=info.get("last_modified"))
        with open(job["part_path"], "wb") as fh:
            fh.write(PAYLOAD[:half])

        result = transfer.Transfer(job, db).run()
        self.assertEqual(result["state"], "completed")
        with open(job["path"], "rb") as fh:
            self.assertEqual(fh.read(), PAYLOAD)

    def test_the_store_reconciles_a_database_that_is_ahead_of_the_file(self):
        # The database says we have more than the file holds. The engine
        # must trust the file and re-fetch, not assume it is done.
        db = store.Store(self.db_path)
        job = self._job()
        db.add(job)
        half = len(PAYLOAD) // 2
        rows = [spec.empty_segment(index=0, start=0, end=len(PAYLOAD) - 1,
                                   downloaded=len(PAYLOAD), state="done")]
        db.put_segments(job["id"], rows)
        db.update(job["id"], downloaded=len(PAYLOAD))
        with open(job["part_path"], "wb") as fh:
            fh.write(PAYLOAD[:half])

        result = transfer.Transfer(job, db).run()
        self.assertEqual(result["state"], "completed")
        with open(job["path"], "rb") as fh:
            self.assertEqual(fh.read(), PAYLOAD)


class LimiterTest(unittest.TestCase):
    """The speed limit must actually limit the speed."""

    def test_the_observed_rate_stays_under_the_cap(self):
        bucket = limiter.Bucket(64 * 1024)   # 64 KB/s
        start = time.monotonic()
        total = 0
        while total < 128 * 1024:
            bucket.take(16 * 1024)
            total += 16 * 1024
        elapsed = time.monotonic() - start
        rate = total / elapsed
        self.assertLessEqual(rate, 64 * 1024 * 1.5,
                             "the limiter let %d bytes/s through" % rate)

    def test_an_unlimited_bucket_never_blocks(self):
        bucket = limiter.Bucket(0)
        start = time.monotonic()
        for _ in range(100):
            bucket.take(1024 * 1024)
        self.assertLess(time.monotonic() - start, 1.0)

    def test_a_per_download_limit_is_reported_back(self):
        lim = limiter.Limiter(0)
        lim.set_for("job-1", 50)
        self.assertEqual(lim.limit_for("job-1"), 50)
        lim.set_for("job-1", 0)
        self.assertEqual(lim.limit_for("job-1"), 0)

    def test_the_global_limit_can_be_changed(self):
        lim = limiter.Limiter(0)
        lim.set_global(1024)
        self.assertEqual(lim.global_kbps, 1024)


class QueueTest(unittest.TestCase):
    """Priority, concurrency limits and schedules."""

    def setUp(self):
        self.db = store.Store(":memory:")
        self.manager = queue.QueueManager(self.db, max_concurrent=2)

    def _add(self, job_id, priority=0, **extra):
        job = spec.empty_engine_job(job_id, "http://example.com/%s" % job_id)
        job["priority"] = priority
        job["created"] = time.time()
        job.update(extra)
        self.manager.add(job)
        return job

    def test_jobs_are_admitted_in_priority_order(self):
        self._add("low", priority=10)
        self._add("high", priority=1)
        self._add("middle", priority=5)
        first = self.manager.admit()
        self.assertEqual(first["id"], "high")

    def test_equal_priorities_are_admitted_oldest_first(self):
        self._add("older", priority=0, created=time.time() - 100)
        self._add("newer", priority=0, created=time.time())
        first = self.manager.admit()
        self.assertEqual(first["id"], "older")

    def test_the_concurrency_limit_holds_admissions_back(self):
        self.manager.set_max_concurrent(1)
        self._add("one")
        self._add("two")
        job = self.manager.admit()
        self.assertIsNotNone(job)
        self.manager.start(job["id"])
        self.assertIsNone(self.manager.admit(),
                          "a second job must wait for a slot")
        self.manager.release(job["id"])
        self.assertIsNotNone(self.manager.admit())

    def test_a_queue_can_have_its_own_limit(self):
        self.manager.add_queue("slow", "Slow", 0, 1)
        self._add("a", queue_id="slow")
        self._add("b", queue_id="slow")
        first = self.manager.admit()
        self.manager.start(first["id"])
        self.assertIsNone(self.manager.admit(),
                          "the slow queue allows only one at a time")

    def test_pausing_a_job_frees_its_slot(self):
        self.manager.set_max_concurrent(1)
        self._add("one")
        self._add("two")
        job = self.manager.admit()
        self.manager.start(job["id"])
        self.manager.pause(job["id"])
        self.assertIsNotNone(self.manager.admit(),
                             "pausing must release the slot")

    def test_a_schedule_outside_its_window_blocks_a_job(self):
        import datetime
        schedule = queue.Schedule("night", days=[], start="01:00", end="02:00")
        self.manager.add_schedule(schedule)
        self._add("one", schedule_id="night")
        job = self.db.job("one")
        outside = datetime.datetime.now().replace(hour=12, minute=0)
        self.assertEqual(self.manager.blocked_reason(job, outside),
                         "outside schedule")
        inside = datetime.datetime.now().replace(hour=1, minute=30)
        self.assertIsNone(self.manager.blocked_reason(job, inside))

    def test_a_schedule_that_wraps_past_midnight_works(self):
        import datetime
        schedule = queue.Schedule("night", days=[], start="23:00", end="06:00")
        self.assertTrue(schedule.allows(datetime.datetime(2026, 1, 1, 23, 30)))
        self.assertTrue(schedule.allows(datetime.datetime(2026, 1, 1, 2, 0)))
        self.assertFalse(schedule.allows(datetime.datetime(2026, 1, 1, 12, 0)))

    def test_a_schedule_can_limit_itself_to_certain_days(self):
        import datetime
        # 2026-01-05 is a Monday (weekday 0).
        monday = datetime.datetime(2026, 1, 5, 12, 0)
        tuesday = datetime.datetime(2026, 1, 6, 12, 0)
        schedule = queue.Schedule("weekdays", days=[0], start="00:00",
                                  end="23:59")
        self.assertTrue(schedule.allows(monday))
        self.assertFalse(schedule.allows(tuesday))

    def test_interrupted_jobs_come_back_paused(self):
        self._add("one")
        self.db.update("one", state="downloading")
        changed = self.manager.resume_after_restart()
        self.assertEqual(changed, ["one"])
        self.assertEqual(self.db.job("one")["state"], "paused")

    def test_finishing_a_job_records_the_outcome(self):
        self._add("one")
        self.manager.finish("one")
        self.assertEqual(self.db.job("one")["state"], "completed")
        self.manager.finish("one", error="it broke")
        self.assertEqual(self.db.job("one")["state"], "failed")
        self.assertEqual(self.db.job("one")["error"], "it broke")


class CategorizeTest(unittest.TestCase):
    """Files land in the right folder."""

    def test_known_extensions_map_to_categories(self):
        cases = {
            "archive.zip": "archives",
            "movie.mkv": "video",
            "song.mp3": "audio",
            "book.pdf": "documents",
            "setup.exe": "programs",
            "unknown.xyz": "other",
        }
        for name, expected in cases.items():
            self.assertEqual(categorize.of(name), expected, name)

    def test_the_content_type_is_the_fallback(self):
        self.assertEqual(categorize.of("noextension", "video/mp4"), "video")
        self.assertEqual(categorize.of("noextension", "application/zip"),
                         "archives")
        self.assertEqual(categorize.of("noextension", "application/pdf"),
                         "documents")

    def test_the_extension_wins_over_the_content_type(self):
        self.assertEqual(categorize.of("song.mp3", "video/mp4"), "audio")

    def test_the_category_folder_is_under_the_root(self):
        path = categorize.folder_for("/downloads", "video")
        self.assertEqual(path, os.path.join("/downloads", "video"))

    def test_a_group_becomes_a_subfolder(self):
        path = categorize.folder_for("/downloads", "video", "course one")
        self.assertTrue(path.endswith(os.path.join("video", "course one")))

    def test_a_group_cannot_escape_its_folder(self):
        path = categorize.folder_for("/downloads", "video", "../../etc")
        self.assertTrue(path.startswith(os.path.join("/downloads", "video")))

    def test_a_batch_list_is_parsed(self):
        text = "\n".join([
            "# a comment",
            "",
            "https://example.com/a.zip",
            "[group one]",
            "https://example.com/b.zip\tcustom.zip",
            "https://example.com/c.zip\tname.zip\tReferer: https://example.com/",
        ])
        items = categorize.parse_list(text)
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0]["group"], None)
        self.assertEqual(items[1]["group"], "group one")
        self.assertEqual(items[1]["filename"], "custom.zip")
        self.assertEqual(items[2]["headers"]["Referer"], "https://example.com/")

    def test_a_batch_list_skips_junk(self):
        items = categorize.parse_list("not a url\n\n# comment\nhttp://ok/x.zip")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["url"], "http://ok/x.zip")
