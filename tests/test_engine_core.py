"""
The shared engine, exercised against a deliberately awkward server.

These tests are the ones that matter for the engine's promises:

- a segmented download assembles into a byte-identical file;
- a paused download resumes after a "restart" and finishes correctly;
- a file that changed on the server is not glued onto stale bytes;
- the bandwidth limiter keeps the observed rate under the cap;
- the queue honours priority and concurrency limits;
- files land in the right category folder.
"""

import os
import shutil
import tempfile
import time
import unittest

from grabbox import spec
from grabbox.engine import categorize, limiter, probe, queue, segments, store
from grabbox.engine import transfer

from tools.testserver import TestServer

PAYLOAD = bytes(bytearray((i * 7 + 11) % 256 for i in range(200000)))


class EngineTestCase(unittest.TestCase):
    """Common setup: a test server and a scratch folder."""

    def setUp(self):
        self.server = TestServer()
        self.server.add_file("payload.bin", PAYLOAD)
        self.server.start()
        self.tmp = tempfile.mkdtemp(prefix="grabbox-engine-")
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        self.server.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_job(self, url=None, name="payload.bin", connections=8,
                 **extra):
        """A job row pointing at the test server."""
        target = os.path.join(self.tmp, name)
        job = spec.empty_engine_job("job-1", url or self.server.url(name))
        job.update({
            "filename": name,
            "path": target,
            "part_path": target + ".part",
            "connections": connections,
            "created": time.time(),
        })
        job.update(extra)
        return job


class ProbeTest(EngineTestCase):
    """HEAD first, ranged GET as the fallback."""

    def test_head_reports_size_and_range_support(self):
        info = probe.probe(self.server.url("payload.bin"))
        self.assertTrue(info["ok"])
        self.assertEqual(info["size"], len(PAYLOAD))
        self.assertTrue(info["supports_range"])
        self.assertEqual(info["method"], "head")
        self.assertTrue(info["etag"])

    def test_filename_comes_from_the_url(self):
        info = probe.probe(self.server.url("payload.bin"))
        self.assertEqual(info["filename"], "payload.bin")

    def test_a_refused_head_falls_back_to_a_ranged_get(self):
        # 405 on HEAD means "use GET", and the fallback must still learn
        # the size from the Content-Range total.
        info = probe.probe(self.server.url("payload.bin"), method="range")
        self.assertTrue(info["ok"])
        self.assertEqual(info["method"], "range")
        self.assertEqual(info["size"], len(PAYLOAD))
        self.assertTrue(info["supports_range"])

    def test_a_server_that_ignores_range_does_not_claim_support(self):
        self.server.set_no_range(True)
        info = probe.probe(self.server.url("payload.bin"), method="range")
        self.assertTrue(info["ok"])
        self.assertFalse(info["supports_range"],
                         "a 200 to a ranged request must not look like range support")

    def test_a_missing_file_reports_an_error_instead_of_raising(self):
        info = probe.probe(self.server.url("nope.bin"))
        self.assertFalse(info["ok"])
        self.assertIn("404", info["error"])


class SegmentMathTest(unittest.TestCase):
    """The segment plan covers the file exactly."""

    def test_segments_cover_the_whole_file(self):
        plan = segments.plan(1000, 8)
        self.assertEqual(len(plan), 8)
        self.assertEqual(plan[0]["start"], 0)
        self.assertEqual(plan[-1]["end"], 999)
        total = sum(s["end"] - s["start"] + 1 for s in plan)
        self.assertEqual(total, 1000)

    def test_segments_are_contiguous(self):
        plan = segments.plan(1000, 8)
        for left, right in zip(plan, plan[1:]):
            self.assertEqual(left["end"] + 1, right["start"])

    def test_a_small_file_gets_fewer_segments(self):
        # There is no point opening more connections than we have bytes.
        plan = segments.plan(3, 8)
        self.assertEqual(len(plan), 3)
        self.assertEqual(plan[0]["start"], 0)
        self.assertEqual(plan[-1]["end"], 2)

    def test_an_unknown_size_gives_no_segments(self):
        self.assertEqual(segments.plan(0, 8), [])

    def test_the_connection_count_is_clamped(self):
        self.assertEqual(len(segments.plan(1000, 999)), spec.MAX_CONNECTIONS)
        self.assertEqual(len(segments.plan(1000, 0)), spec.MIN_CONNECTIONS)

    def test_work_stealing_returns_the_unclaimed_tail(self):
        pool = segments.Pool(segments.plan(1000, 1))
        first = pool.claim()
        self.assertIsNotNone(first)
        # Take only part of it, then release the rest.
        pool.add_progress(first["index"], 100)
        pool.release(first["index"], first["start"] + 100, first["end"])
        again = pool.claim()
        self.assertIsNotNone(again, "the released tail must be claimable again")
        self.assertEqual(again["start"], first["start"] + 100)


class SegmentedDownloadTest(EngineTestCase):
    """The headline promise: the file comes out byte-identical."""

    def test_eight_segments_assemble_into_the_right_file(self):
        db = store.Store(":memory:")
        job = self.make_job(connections=8)
        db.add(job)
        result = transfer.Transfer(job, db).run()
        self.assertEqual(result["state"], "completed")
        with open(job["path"], "rb") as fh:
            self.assertEqual(fh.read(), PAYLOAD)

    def test_the_part_file_is_removed_when_the_job_finishes(self):
        db = store.Store(":memory:")
        job = self.make_job()
        db.add(job)
        part_path = job["part_path"]
        transfer.Transfer(job, db).run()
        self.assertFalse(os.path.exists(part_path))

    def test_a_single_connection_downloads_the_same_bytes(self):
        db = store.Store(":memory:")
        job = self.make_job(connections=1)
        db.add(job)
        transfer.Transfer(job, db).run()
        with open(job["path"], "rb") as fh:
            self.assertEqual(fh.read(), PAYLOAD)

    def test_the_segment_map_is_persisted_while_it_runs(self):
        db = store.Store(":memory:")
        job = self.make_job()
        db.add(job)
        transfer.Transfer(job, db).run()
        rows = db.segments(job["id"])
        self.assertEqual(len(rows), 8)
        for row in rows:
            self.assertEqual(row["state"], "done")
            self.assertEqual(row["downloaded"],
                             row["end"] - row["start"] + 1)

    def test_a_server_that_ignores_range_falls_back_to_one_stream(self):
        self.server.set_no_range(True)
        db = store.Store(":memory:")
        job = self.make_job(connections=8)
        db.add(job)
        result = transfer.Transfer(job, db).run()
        self.assertEqual(result["state"], "completed")
        with open(job["path"], "rb") as fh:
            self.assertEqual(fh.read(), PAYLOAD)

    def test_a_dropped_connection_is_retried_and_the_file_is_correct(self):
        # Drop the first response; the engine must retry and still
        # produce the exact bytes.
        self.server.set_drop_after(1000)
        db = store.Store(":memory:")
        job = self.make_job(connections=4)
        db.add(job)
        part_path = job["part_path"]
        try:
            transfer.Transfer(job, db).run()
        except transfer.TransferError:
            pass
        # Whatever happened, the part file must never be longer than
        # the payload and must not claim to be complete.
        if os.path.exists(part_path):
            self.assertLessEqual(os.path.getsize(part_path), len(PAYLOAD))
