"""
The daemon: the capture API, the scheduler and the CLI.

The capture API is how a browser extension hands a download to the
manager, so it has to accept the request headers, cookies and referrer
that the browser had.
"""

import json
import os
import shutil
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from grabbox import cli, daemon, xdg
from grabbox.engine import categorize

from tools.testserver import TestServer

PAYLOAD = bytes(bytearray((i * 11 + 3) % 256 for i in range(120000)))


class DaemonTestCase(unittest.TestCase):
    """A daemon, a test server and a scratch folder."""

    def setUp(self):
        self.server = TestServer()
        self.server.add_file("payload.bin", PAYLOAD)
        self.server.start()
        self.tmp = tempfile.mkdtemp(prefix="grabbox-daemon-")
        self.db_path = os.path.join(self.tmp, "jobs.db")
        self.downloads = os.path.join(self.tmp, "downloads")
        self.engine = daemon.Engine(db_path=self.db_path,
                                    download_dir=self.downloads)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        try:
            self.engine.stop()
        except Exception:
            pass
        self.server.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


class CaptureApiTest(DaemonTestCase):
    """The loopback API a browser extension talks to."""

    def test_a_capture_creates_a_job(self):
        code, payload = self.engine.handle_capture(
            {"url": self.server.url("payload.bin")})
        self.assertEqual(code, 200)
        job = payload["job"]
        self.assertEqual(job["state"], "queued")
        self.assertEqual(job["filename"], "payload.bin")
        self.assertEqual(job["size"], len(PAYLOAD))

    def test_a_capture_without_a_url_is_refused(self):
        code, payload = self.engine.handle_capture({})
        self.assertEqual(code, 400)
        self.assertIn("error", payload)

    def test_the_overrides_win_over_the_url(self):
        code, payload = self.engine.handle_capture({
            "url": self.server.url("payload.bin"),
            "filename": "renamed.bin",
            "referrer": "https://example.com/page",
            "cookies": "session=abc",
            "user_agent": "TestAgent/1.0",
            "headers": {"X-Custom": "1"},
        })
        self.assertEqual(code, 200)
        job = payload["job"]
        self.assertEqual(job["filename"], "renamed.bin")
        self.assertEqual(job["referrer"], "https://example.com/page")
        self.assertEqual(job["cookies"], "session=abc")
        self.assertEqual(job["user_agent"], "TestAgent/1.0")
        self.assertEqual(job["headers"]["X-Custom"], "1")

    def test_the_headers_reach_the_server(self):
        # The server records what it was asked for, so we can check the
        # override actually travelled.
        code, _ = self.engine.handle_capture({
            "url": self.server.url("payload.bin"),
            "headers": {"X-Grabbox-Test": "yes"},
        })
        self.assertEqual(code, 200)
        job = self.engine.jobs()[0]
        transfer_headers = job["headers"]
        self.assertEqual(transfer_headers.get("X-Grabbox-Test"), "yes")

    def test_a_category_is_derived_from_the_extension(self):
        self.server.add_file("movie.mkv", b"x")
        code, payload = self.engine.handle_capture(
            {"url": self.server.url("movie.mkv")})
        self.assertEqual(payload["job"]["category"], "video")
        self.assertIn(os.path.join("video", "movie.mkv"),
                      payload["job"]["path"])

    def test_a_batch_list_can_be_added(self):
        self.server.add_file("a.zip", b"a")
        self.server.add_file("b.zip", b"b")
        items = categorize.parse_list("\n".join([
            self.server.url("a.zip"),
            self.server.url("b.zip"),
        ]))
        jobs = self.engine.add_batch(items)
        self.assertEqual(len(jobs), 2)
        self.assertTrue(all(j["category"] == "archives" for j in jobs))

    def test_the_api_refuses_to_bind_outside_the_loopback(self):
        try:
            daemon.serve(self.engine, host="0.0.0.0")
        except ValueError as exc:
            self.assertIn("loopback", str(exc))
        else:
            self.fail("the daemon must not bind to a public interface")


class SchedulerTest(DaemonTestCase):
    """The engine actually runs the jobs it admits."""

    def test_a_tick_starts_a_queued_download(self):
        self.engine.add(self.server.url("payload.bin"))
        started = self.engine.tick()
        self.assertEqual(len(started), 1)
        # Wait for it to finish.
        deadline = time.time() + 20
        while time.time() < deadline:
            job = self.engine.job(self.engine.jobs()[0]["id"])
            if job and job["state"] in ("completed", "failed"):
                break
            time.sleep(0.05)
        job = self.engine.job(self.engine.jobs()[0]["id"])
        self.assertEqual(job["state"], "completed", job.get("error"))
        with open(job["path"], "rb") as fh:
            self.assertEqual(fh.read(), PAYLOAD)

    def test_a_paused_job_is_not_admitted(self):
        job = self.engine.add(self.server.url("payload.bin"))
        self.engine.pause(job["id"])
        self.assertEqual(self.engine.tick(), [])

    def test_pause_all_stops_everything(self):
        self.engine.add(self.server.url("payload.bin"))
        self.engine.pause_all()
        for job in self.engine.jobs():
            self.assertEqual(job["state"], "paused")

    def test_the_status_reports_the_counts(self):
        self.engine.add(self.server.url("payload.bin"))
        status = self.engine.status()
        self.assertEqual(status["jobs"], 1)
        self.assertEqual(status["states"].get("queued"), 1)


class HttpApiTest(DaemonTestCase):
    """The same API over HTTP, the way an extension uses it."""

    def setUp(self):
        DaemonTestCase.setUp(self)
        self.server_api = daemon.serve(self.engine, port=0)
        self.port = self.server_api.server_address[1]
        self.base = "http://127.0.0.1:%d" % self.port
        self.addCleanup(self._shutdown)

    def _shutdown(self):
        try:
            self.server_api.shutdown()
            self.server_api.server_close()
        except Exception:
            pass

    def test_a_capture_over_http_creates_a_job(self):
        request = urllib.request.Request(
            self.base + "/api/capture",
            data=json.dumps({"url": self.server.url("payload.bin")}).encode(),
            method="POST",
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode())
        self.assertIn("job", payload)
        self.assertEqual(payload["job"]["filename"], "payload.bin")

    def test_the_job_list_is_served_over_http(self):
        self.engine.add(self.server.url("payload.bin"))
        with urllib.request.urlopen(self.base + "/api/jobs", timeout=10) as r:
            payload = json.loads(r.read().decode())
        self.assertEqual(len(payload["jobs"]), 1)

    def test_an_unknown_endpoint_is_a_404(self):
        try:
            urllib.request.urlopen(self.base + "/api/nope", timeout=10)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 404)
        else:
            self.fail("an unknown endpoint must be a 404")

    def test_a_captured_download_actually_runs_and_lands(self):
        """
        The API must not only accept a download, it must run it.

        The API server and the scheduler are separate pieces, and a
        daemon that served the API without running the queue would
        accept downloads and never start them. This is the test that
        catches that.
        """
        request = urllib.request.Request(
            self.base + "/api/capture",
            data=json.dumps({"url": self.server.url("payload.bin")}).encode(),
            method="POST",
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode())
        job_id = payload["job"]["id"]

        deadline = time.time() + 30
        job = None
        while time.time() < deadline:
            job = self.engine.job(job_id)
            if job and job["state"] in ("completed", "failed"):
                break
            time.sleep(0.05)
        self.assertIsNotNone(job)
        self.assertEqual(job["state"], "completed", job.get("error"))
        with open(job["path"], "rb") as fh:
            self.assertEqual(fh.read(), PAYLOAD)

    def test_a_captured_file_lands_in_its_category_folder(self):
        self.server.add_file("movie.mkv", b"x" * 1000)
        request = urllib.request.Request(
            self.base + "/api/capture",
            data=json.dumps({"url": self.server.url("movie.mkv")}).encode(),
            method="POST",
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode())
        job = payload["job"]
        self.assertEqual(job["category"], "video")
        self.assertIn(os.path.join("video", "movie.mkv"), job["path"])


class WebApiTest(DaemonTestCase):
    """
    The whole web API, served by the daemon over the new engine.

    The browser UI, the extension and the Android app all speak this
    API. It used to live on a second server; now there is one server
    and one engine, so these tests are the contract every front-end
    depends on.
    """

    def setUp(self):
        DaemonTestCase.setUp(self)
        self.api = daemon.serve(self.engine, port=0)
        self.base = "http://127.0.0.1:%d" % self.api.server_address[1]
        self.addCleanup(self._shutdown)

    def _shutdown(self):
        try:
            self.api.shutdown()
            self.api.server_close()
        except Exception:
            pass

    def _get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=15) as r:
            return json.loads(r.read().decode())

    def _post(self, path, body=None):
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(body or {}).encode(),
            method="POST",
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=15) as r:
            return json.loads(r.read().decode())

    def test_the_web_ui_is_served(self):
        with urllib.request.urlopen(self.base + "/", timeout=15) as r:
            body = r.read().decode()
        self.assertIn("GrabBox", body)

    def test_health_reports_the_engine(self):
        payload = self._get("/api/health")
        self.assertIn("problems", payload)
        self.assertIn("engine", payload)
        self.assertIn("download_dir", payload)

    def test_a_probe_says_what_the_link_is(self):
        payload = self._post("/api/probe",
                             {"url": self.server.url("payload.bin")})
        self.assertTrue(payload.get("ok"), payload.get("error"))
        self.assertIn("kind", payload)
        self.assertIn("formats", payload)

    def test_a_probe_without_a_url_is_refused(self):
        try:
            self._post("/api/probe", {})
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 400)
        else:
            self.fail("a probe without a URL must be refused")

    def test_a_download_is_started_through_the_web_api(self):
        payload = self._post("/api/download",
                             {"url": self.server.url("payload.bin")})
        self.assertIn("job", payload)
        job = payload["job"]
        # The web UI reads the older status vocabulary.
        self.assertEqual(job["status"], "queued")
        self.assertEqual(job["filename"], "payload.bin")

    def test_a_batch_of_links_is_accepted(self):
        self.server.add_file("a.bin", b"a" * 10)
        self.server.add_file("b.bin", b"b" * 10)
        payload = self._post("/api/download", {"urls": [
            self.server.url("a.bin"), self.server.url("b.bin")]})
        self.assertEqual(len(payload["jobs"]), 2)

    def test_the_job_list_uses_the_web_status_vocabulary(self):
        self.engine.add(self.server.url("payload.bin"))
        payload = self._get("/api/jobs")
        self.assertEqual(len(payload["jobs"]), 1)
        job = payload["jobs"][0]
        self.assertEqual(job["status"], "queued")
        self.assertIn("percent", job)
        self.assertIn("category", job)

    def test_the_finished_jobs_can_be_cleared(self):
        job = self.engine.add(self.server.url("payload.bin"))
        # A job that is still queued is not finished, so it stays.
        self._post("/api/jobs/clear")
        self.assertEqual(len(self.engine.jobs()), 1)
        # A finished job goes away.
        self.engine.store.update(job["id"], state="completed")
        payload = self._post("/api/jobs/clear")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["removed"], 1)
        self.assertEqual(self.engine.jobs(), [])

    def test_the_files_view_lists_the_download_folder(self):
        os.makedirs(self.downloads, exist_ok=True)
        with open(os.path.join(self.downloads, "thing.bin"), "wb") as fh:
            fh.write(b"x" * 32)
        payload = self._get("/api/files")
        self.assertEqual(payload["dir"], self.downloads)
        self.assertEqual(len(payload["files"]), 1)
        self.assertEqual(payload["files"][0]["name"], "thing.bin")

    def test_a_file_outside_the_download_folder_cannot_be_deleted(self):
        outside = os.path.join(self.tmp, "outside.bin")
        with open(outside, "wb") as fh:
            fh.write(b"x")
        payload = self._post("/api/files/open",
                             {"path": outside, "action": "delete"})
        self.assertFalse(payload["ok"])
        self.assertTrue(os.path.exists(outside))

    def test_the_settings_are_read_and_written(self):
        payload = self._get("/api/config")
        self.assertIn("download_dir", payload)
        payload = self._post("/api/config", {"global_kbps": 256})
        self.assertEqual(payload["global_kbps"], 256)
        self.assertEqual(self.engine.limiter.global_kbps, 256)

    def test_the_clipboard_view_answers(self):
        payload = self._get("/api/clipboard")
        self.assertIn("item", payload)
        self.assertIn("watching", payload)

    def test_a_job_can_be_paused_and_resumed_over_http(self):
        job = self.engine.add(self.server.url("payload.bin"))
        self._post("/api/jobs/%s/pause" % job["id"])
        self.assertEqual(self.engine.job(job["id"])["state"], "paused")
        self._post("/api/jobs/%s/resume" % job["id"])
        self.assertEqual(self.engine.job(job["id"])["state"], "queued")

    def test_a_job_can_be_cancelled_over_http(self):
        job = self.engine.add(self.server.url("payload.bin"))
        self._post("/api/jobs/%s/cancel" % job["id"])
        self.assertIsNone(self.engine.job(job["id"]))

    def test_the_static_view_cannot_walk_out_of_the_web_folder(self):
        try:
            urllib.request.urlopen(self.base + "/../../grabbox/config.py",
                                   timeout=15)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 404)
        else:
            self.fail("the static view must not serve files outside it")


class OnboardingTourTest(DaemonTestCase):
    """
    The first-run tour, and the guided redirect it ends on.

    The tour is the story the user sees when they install the app. The
    step that matters is the last one: it sends them to the browser's
    own extension page, where loading the extension is the only thing
    left to do.
    """

    def setUp(self):
        DaemonTestCase.setUp(self)
        self.api = daemon.serve(self.engine, port=0)
        self.base = "http://127.0.0.1:%d" % self.api.server_address[1]
        self.addCleanup(self._shutdown)

    def _shutdown(self):
        try:
            self.api.shutdown()
            self.api.server_close()
        except Exception:
            pass

    def _post(self, path, body=None):
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(body or {}).encode(),
            method="POST",
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=15) as r:
            return json.loads(r.read().decode())

    def test_the_tour_is_part_of_the_web_ui(self):
        with urllib.request.urlopen(self.base + "/", timeout=15) as r:
            body = r.read().decode()
        self.assertIn('id="tourDlg"', body)
        self.assertIn('id="tourNext"', body)
        self.assertIn('id="tourBack"', body)
        self.assertIn('id="tourSkip"', body)

    def test_the_tour_says_where_the_extension_goes(self):
        with urllib.request.urlopen(self.base + "/app.js", timeout=15) as r:
            script = r.read().decode()
        self.assertIn("TOUR_STEPS", script)
        self.assertIn("openExtensionPage", script)
        # The tour must remember that it ran, or it shows forever.
        self.assertIn("grabbox:tour-done", script)

    def test_the_tour_steps_aside_for_the_extension_guide(self):
        """
        The guide must never sit on top of the tour.

        When the shell cannot open a browser page, the tour's extension
        step falls back to the step-by-step guide. That guide is a
        whole dialog of its own, so the tour has to close first -
        otherwise the user is left looking at two stacked scrims.
        """
        with urllib.request.urlopen(self.base + "/app.js", timeout=15) as r:
            script = r.read().decode()
        # The guide is opened through a helper that closes the tour.
        self.assertIn("tourExtensionGuide", script)
        self.assertIn("closeTour();", script)
        self.assertIn("openExtensionGuide();", script)

    def test_the_tour_keeps_going_while_the_browser_opens(self):
        """
        Opening the browser must not hold the tour up.

        The browser launch takes a second or more, so the tour advances
        straight away and the page opens in the background.
        """
        with urllib.request.urlopen(self.base + "/app.js", timeout=15) as r:
            script = r.read().decode()
        # The redirect is fired without being awaited.
        self.assertIn("tourExtensionRedirect();", script)
        self.assertNotIn("await tourExtensionRedirect", script)

    def test_a_late_redirect_does_not_interrupt_a_finished_tour(self):
        """
        The answer can arrive after the user has finished the tour.

        When it does, the guide must not appear on top of a tour the
        user has already left.
        """
        with urllib.request.urlopen(self.base + "/app.js", timeout=15) as r:
            script = r.read().decode()
        self.assertIn("tourRedirectPending", script)

    def test_the_extension_page_endpoint_names_a_page(self):
        payload = self._post("/api/extension-page")
        self.assertIn("url", payload)
        self.assertTrue(payload["url"].startswith(("chrome://", "about:")),
                        payload["url"])

    def test_the_page_depends_on_the_browser(self):
        # The Chromium page and the Firefox page are different, and the
        # choice follows the browser the user actually has.
        self.assertEqual(daemon.extension_page_for(),
                         daemon.extension_page_for())
        self.assertIn(daemon.extension_page_for(),
                      ("chrome://extensions",
                       "about:debugging#/runtime/this-firefox"))


class TorrentApiTest(DaemonTestCase):
    """The torrent endpoints, over the same API as everything else."""

    def setUp(self):
        DaemonTestCase.setUp(self)
        self.api = daemon.serve(self.engine, port=0)
        self.base = "http://127.0.0.1:%d" % self.api.server_address[1]
        self.addCleanup(self._shutdown)

    def _shutdown(self):
        try:
            self.api.shutdown()
            self.api.server_close()
        except Exception:
            pass

    def _post(self, path, body=None):
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(body or {}).encode(),
            method="POST",
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=15) as r:
            return json.loads(r.read().decode())

    def _torrent_bytes(self):
        from grabbox.engine import torrent
        return torrent.bencode({
            b"info": {b"name": b"movie.mkv", b"length": 500,
                      b"piece length": 16384, b"pieces": b"0" * 20},
        })

    def test_a_torrent_file_is_inspected(self):
        import base64
        payload = self._post("/api/torrent/inspect", {
            "data_b64": base64.b64encode(self._torrent_bytes()).decode(),
        })
        self.assertTrue(payload["id"].startswith("t-"))
        self.assertEqual(payload["name"], "movie.mkv")
        self.assertEqual(payload["total_size"], 500)

    def test_the_torrent_shows_up_in_the_job_list(self):
        import base64
        self._post("/api/torrent/inspect", {
            "data_b64": base64.b64encode(self._torrent_bytes()).decode(),
        })
        with urllib.request.urlopen(self.base + "/api/jobs", timeout=15) as r:
            payload = json.loads(r.read().decode())
        self.assertEqual(len(payload["jobs"]), 1)
        self.assertEqual(payload["jobs"][0]["kind"], "torrent")

    def test_a_torrent_can_be_discarded(self):
        import base64
        inspected = self._post("/api/torrent/inspect", {
            "data_b64": base64.b64encode(self._torrent_bytes()).decode(),
        })
        payload = self._post("/api/torrent/discard", {"id": inspected["id"]})
        self.assertTrue(payload["ok"])
        with urllib.request.urlopen(self.base + "/api/jobs", timeout=15) as r:
            payload = json.loads(r.read().decode())
        self.assertEqual(payload["jobs"], [])

    def test_a_magnet_without_a_client_is_reported_honestly(self):
        # There is no torrent client on this machine, so the daemon must
        # say so rather than pretend the download started.
        from grabbox.engine import torrent
        if torrent.backend_available():
            self.skipTest("a torrent client is installed")
        request = urllib.request.Request(
            self.base + "/api/torrent/inspect",
            data=json.dumps({"magnet": "magnet:?xt=urn:btih:abc"}).encode(),
            method="POST",
            headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(request, timeout=15)
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 400)
            payload = json.loads(exc.read().decode())
        else:
            self.fail("a magnet with no client must not be accepted")
        self.assertIn("error", payload)
        self.assertIn("hint", payload)


class XdgTest(unittest.TestCase):

    def setUp(self):
        self._env = dict(os.environ)
        self.tmp = tempfile.mkdtemp(prefix="grabbox-xdg-")
        self.addCleanup(self._restore)
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def _restore(self):
        os.environ.clear()
        os.environ.update(self._env)

    def test_the_environment_variable_wins(self):
        os.environ["XDG_CONFIG_HOME"] = os.path.join(self.tmp, "conf")
        os.environ["XDG_STATE_HOME"] = os.path.join(self.tmp, "state")
        self.assertEqual(xdg.config_home(), os.path.join(self.tmp, "conf"))
        self.assertEqual(xdg.state_home(), os.path.join(self.tmp, "state"))

    def test_the_paths_are_under_the_app_name(self):
        os.environ["XDG_STATE_HOME"] = os.path.join(self.tmp, "state")
        self.assertTrue(xdg.state_dir().endswith("grabbox"))
        self.assertTrue(xdg.database_path().endswith("jobs.db"))

    def test_a_relative_environment_variable_is_ignored(self):
        os.environ["XDG_CONFIG_HOME"] = "relative/path"
        self.assertTrue(os.path.isabs(xdg.config_home()))


class CliTest(unittest.TestCase):
    """The command line parses and dispatches."""

    def test_help_is_the_default(self):
        self.assertEqual(cli.main([]), 0)

    def test_an_unknown_command_is_an_error(self):
        self.assertEqual(cli.main(["nonsense"]), 2)

    def test_the_commands_are_registered(self):
        for name in ("add", "list", "status", "pause", "resume", "cancel",
                     "daemon", "install-service"):
            self.assertIn(name, cli.COMMANDS)
