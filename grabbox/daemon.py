"""
The engine daemon: it owns the queue and serves the capture API.

This is the Linux surface's brain. It runs a small HTTP server on the
loopback interface and a scheduler thread that keeps the queue moving.

The capture API is what a browser extension or a helper script posts
to. It exists because a browser cannot write to the download folder, and
because the manager needs the request headers, cookies and referrer
that the browser had but a pasted URL does not.

    POST /api/capture      add a download, with optional overrides
    GET  /api/jobs         the job list
    POST /api/jobs/<id>/pause
    POST /api/jobs/<id>/resume
    POST /api/jobs/<id>/cancel
    POST /api/pause-all
    POST /api/resume-all
    GET  /api/status        counts and the current settings
    POST /api/settings       change the speed limits and the download dir

On top of that it serves the *whole* web API, so the browser UI, the
extension and the Android app all talk to one server:

    GET  /                     the web UI
    GET  /api/health           yt-dlp / ffmpeg / JS runtime status
    POST /api/probe            what is this link? (kind, formats, size)
    POST /api/download         start a download
    POST /api/jobs/clear       forget the finished jobs
    GET  /api/files            what is already in the download folder
    POST /api/files/open       open a file / reveal it / delete it
    GET  /api/clipboard        newest URL seen on the clipboard
    GET|POST /api/config       settings

Every endpoint answers with the same JSON shapes as the desktop app,
so the one web UI drives both.

The server binds to ``127.0.0.1`` only. It is not exposed to the
network, and the daemon refuses to start on another interface.
"""

import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from . import spec, xdg
from . import __version__
from . import clipboard as clipboard_mod
from . import downloader, files, ytdlp_env as env
from .engine import categorize, limiter, probe, queue, store, torrent, transfer

DEFAULT_PORT = 8770

#: Where the web UI lives.
WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")

#: Origins allowed to call the API: the browser extension and the
#: web UI, both of which live on the loopback interface.
_ALLOWED_ORIGIN_RE = re.compile(
    r"^(chrome-extension|moz-extension|safari-web-extension)://"
    r"|^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$", re.I)

#: Hosts where a bare GET returns a web page rather than the file.
#: A link to one of these needs an extractor, not a plain HTTP fetch.
_EXTRACTOR_HOSTS = (
    "youtube.com", "youtu.be", "vimeo.com", "dailymotion.com",
    "twitch.tv", "tiktok.com", "instagram.com", "facebook.com",
    "fb.watch", "twitter.com", "x.com", "reddit.com", "soundcloud.com",
    "spotify.com", "bandcamp.com", "bilibili.com", "nicovideo.jp",
    "ted.com", "rumble.com", "odysee.com", "streamable.com", "imgur.com",
)


def _default_browser_name():
    """
    The name of the system's default browser, if we can find it.

    Each OS records the default browser in its own place, so we read
    the usual spots and look for a browser we recognise. When we cannot
    tell, the caller falls back to the Chromium page.
    """
    home = os.path.expanduser("~")

    # Linux and BSD: the desktop entry's "browser" preference.
    mimeapps = os.path.join(home, ".config", "mimeapps.list")
    try:
        with open(mimeapps, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.startswith("x-scheme-handler/http"):
                    continue
                name = line.split(";")[0].strip().lower()
                if "firefox" in name:
                    return "firefox"
                if "chrom" in name or "edge" in name or "brave" in name:
                    return name
    except OSError:
        pass

    # Windows: the shell writes the chosen browser's ProgID under
    # "UserChoice". We read it with "reg query", which is present on
    # every Windows install.
    if sys.platform.startswith("win"):
        name = _windows_default_browser()
        if name:
            return name

    # macOS: the default handler for web URLs.
    try:
        plist = os.path.join(home, "Library", "Preferences",
                             "com.apple.LaunchServices", "com.apple.launchservices.secure.plist")
        with open(plist, "rb") as fh:
            text = fh.read().decode("utf-8", "replace").lower()
        if "firefox" in text:
            return "firefox"
    except OSError:
        pass

    return None


def _windows_default_browser():
    """
    The default browser on Windows, read from the shell's own setting.

    The shell keeps the choice under
    "UserChoice\\UrlAssociations\\http" as a ProgID. We read it with
    "reg query", which is present on every Windows install, so nothing
    extra has to be installed.
    """
    key = (r"HKCU\Software\Microsoft\Windows\Shell\Associations"
           r"\UrlAssociations\http\UserChoice")
    try:
        out = subprocess.run(
            ["reg", "query", key, "/v", "ProgId"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    text = out.stdout.decode("utf-8", "replace").lower()
    for needle, name in (("firefox", "firefox"), ("msedge", "edge"),
                         ("edge", "edge"), ("brave", "brave"),
                         ("chrome", "chrome")):
        if needle in text:
            return name
    return None


def extension_page_for():
    """
    The page of the browser where extensions are loaded.

    Chromium browsers and Firefox keep their extensions on different
    pages. The Chromium page is the better guess when we cannot tell,
    because it is what most people have, and the Firefox page stays one
    click away in the tour.
    """
    name = (_default_browser_name() or "").lower()
    if "firefox" in name:
        return "about:debugging#/runtime/this-firefox"
    return "chrome://extensions"


#: How often the scheduler looks for work, in seconds.
TICK = 0.4


class Engine(object):
    """
    The running manager: the store, the queue and the worker threads.

    The queue decides what may run; the workers do the running. Each
    active job gets its own thread, which runs the transfer to
    completion.
    """

    def __init__(self, db_path=None, download_dir=None, max_concurrent=2,
                 global_kbps=0, connections=8):
        self.db_path = db_path or xdg.database_path()
        self.download_dir = download_dir or xdg.default_download_dir()
        self.store = store.Store(self.db_path)
        self.limiter = limiter.Limiter(global_kbps)
        self.manager = queue.QueueManager(self.store,
                                          max_concurrent=max_concurrent)
        self.connections = connections
        self._lock = threading.Lock()
        self._workers = {}
        self._stops = {}
        self._policy = None
        self._running = True
        self._scheduler = None
        self._watcher = None
        self.torrents = torrent.TorrentManager(download_dir=self.download_dir)
        # Jobs that were mid-flight when the process died come back
        # paused, so the user decides whether to continue.
        self.manager.resume_after_restart()

    # ---------------------------------------------------------- settings

    def set_policy(self, policy):
        """
        Install the network policy.

        The policy is a callable that takes a job and returns True when
        the network may be used. Android passes a Wi-Fi-only rule here.
        """
        self._policy = policy

    def set_global_limit(self, kbps):
        """Change the global speed limit."""
        self.limiter.set_global(kbps)

    def set_max_concurrent(self, count):
        """Change how many downloads may run at once."""
        self.manager.set_max_concurrent(count)

    def set_connections(self, count):
        """Change the default number of connections per download."""
        self.connections = max(spec.MIN_CONNECTIONS,
                                min(int(count or spec.DEFAULT_CONNECTIONS),
                                    spec.MAX_CONNECTIONS))

    # ------------------------------------------------------------- adding

    def add(self, url, filename=None, headers=None, cookies=None,
            referrer=None, user_agent=None, priority=0, category=None,
            queue_id=None, schedule_id=None, speed_limit_kbps=0,
            group=None, connections=None, wifi_only=False,
            allow_metered=True, job_id=None, kind=None):
        """
        Add a download.

        Every override the caller supplies wins over the value derived
        from the URL, which is what makes "download this exact request,
        with my cookies" possible.
        """
        url = (url or "").strip()
        if not url:
            raise ValueError("no url")
        job_id = job_id or ("j-" + uuid.uuid4().hex[:12])
        info = probe.probe(url, headers=headers)
        name = filename or info.get("filename") or "download"
        name = os.path.basename(name) or "download"
        cat = category or categorize.of(name, info.get("content_type"))
        folder = categorize.folder_for(self.download_dir, cat, group)
        target = os.path.join(folder, name)
        job = spec.empty_engine_job(job_id, url)
        job.update({
            "filename": name,
            "path": target,
            "part_path": target + ".part",
            "category": cat,
            "kind": kind or "file",
            "state": "queued",
            "priority": priority,
            "size": info.get("size"),
            "supports_range": bool(info.get("supports_range")),
            "etag": info.get("etag"),
            "last_modified": info.get("last_modified"),
            "content_type": info.get("content_type"),
            "final_url": info.get("final_url"),
            "referrer": referrer,
            "cookies": cookies,
            "user_agent": user_agent,
            "headers": headers or {},
            "queue_id": queue_id or "default",
            "schedule_id": schedule_id,
            "speed_limit_kbps": speed_limit_kbps,
            "created": time.time(),
            "connections": connections or self.connections,
            "wifi_only": wifi_only,
            "allow_metered": allow_metered,
        })
        self.manager.add(job)
        if speed_limit_kbps:
            self.limiter.set_for(job_id, speed_limit_kbps)
        return job

    def add_batch(self, items):
        """
        Add a list of batch entries.

        Each entry is a dict from ``categorize.parse_list``. Returns
        the jobs that were created.
        """
        jobs = []
        for item in items or []:
            try:
                jobs.append(self.add(
                    item.get("url"),
                    filename=item.get("filename"),
                    headers=item.get("headers"),
                    group=item.get("group")))
            except Exception:
                continue
        return jobs

    # ---------------------------------------------------------- the queue

    def jobs(self):
        """Every job, newest first."""
        return self.manager.store.jobs()

    def job(self, job_id):
        """One job, or None."""
        return self.store.job(job_id)

    def pause(self, job_id):
        """Pause a job."""
        with self._lock:
            stop = self._stops.get(job_id)
            if stop is not None:
                stop.set()
        self.manager.pause(job_id, reason="paused by the user")
        return True

    def resume(self, job_id):
        """Resume a paused job."""
        self.manager.resume(job_id)
        return True

    def cancel(self, job_id):
        """Cancel a job and remove its partial data."""
        with self._lock:
            stop = self._stops.get(job_id)
            if stop is not None:
                stop.set()
        job = self.store.job(job_id)
        self.manager.cancel(job_id)
        if job and job.get("part_path"):
            try:
                if os.path.exists(job["part_path"]):
                    os.remove(job["part_path"])
            except OSError:
                pass
        self.store.remove(job_id)
        return True

    def pause_all(self):
        """Pause everything that is running or queued."""
        for job in self.store.jobs():
            if job.get("state") in ("downloading", "queued"):
                self.pause(job["id"])
        return True

    def resume_all(self):
        """Resume everything that is paused."""
        for job in self.store.jobs():
            if job.get("state") == "paused":
                self.resume(job["id"])
        return True

    def status(self):
        """A summary of what the engine is doing."""
        jobs = self.store.jobs()
        counts = {}
        for job in jobs:
            counts[job["state"]] = counts.get(job["state"], 0) + 1
        return {
            "jobs": len(jobs),
            "states": counts,
            "max_concurrent": self.manager.max_concurrent,
            "global_kbps": self.limiter.global_kbps,
            "connections": self.connections,
            "download_dir": self.download_dir,
            "database": self.db_path,
            "running": len(self._workers),
        }

    # ------------------------------------------------------ the scheduler

    def tick(self):
        """
        One pass of the scheduler.

        Admit whatever may run and start a worker for it. Called on a
        timer by ``run_forever``, and directly by the tests.
        """
        if not self._running:
            return []
        self.manager.reap()
        started = []
        while True:
            job = self.manager.admit()
            if job is None:
                break
            with self._lock:
                if job["id"] in self._workers:
                    # Already running; release the slot and look again.
                    self.manager.release(job["id"])
                    break
                stop = transfer.Stop()
                self._stops[job["id"]] = stop
                worker = threading.Thread(target=self._run_job,
                                          args=(job, stop))
                worker.daemon = True
                self._workers[job["id"]] = worker
                worker.start()
            self.manager.start(job["id"])
            started.append(job["id"])
        return started

    def _run_job(self, job, stop):
        """Run one job to completion."""
        job_id = job["id"]
        try:
            if self._needs_extractor(job):
                self._run_extractor(job, stop)
            else:
                transfer.Transfer(job, self.store, limiter=self.limiter,
                                  policy=self._policy, stop=stop).run()
            self.manager.finish(job_id)
        except transfer.Paused:
            self.manager.pause(job_id, reason="paused")
        except transfer.TransferError as exc:
            self.manager.finish(job_id, error=exc.message)
        except Exception as exc:      # pragma: no cover - safety net
            self.manager.finish(job_id, error=str(exc))
        finally:
            with self._lock:
                self._workers.pop(job_id, None)
                self._stops.pop(job_id, None)

    def _needs_extractor(self, job):
        """
        Does this URL need an extractor rather than a plain HTTP fetch?

        A streaming site hides the real file behind a page, so the bytes
        have to be fetched by an extractor. A plain file does not, and
        the engine's own segmented transfer handles it better.
        """
        kind = job.get("kind")
        if kind and kind != "file":
            return True
        url = (job.get("url") or "").lower()
        # These are the hosts where a bare GET returns a web page.
        return any(host in url for host in _EXTRACTOR_HOSTS)

    def _run_extractor(self, job, stop):
        """
        Fetch a job with an extractor.

        The extractor (yt-dlp and friends) knows how to find the real
        media behind a page. The retry ladder is the same one the
        desktop app uses, so a link that fails once on the plain
        extractor gets another chance with a different client.
        """
        ladder = env.client_ladder(job["url"])
        last_error = None
        for label, extractor_args, extra in ladder:
            if stop.is_set():
                raise transfer.Paused()
            try:
                path = self._fetch_with_extractor(job, extractor_args, extra)
            except transfer.Paused:
                raise
            except Exception as exc:
                last_error = exc
                self.store.update(job["id"], reason="retrying: %s" % label)
                continue
            if path:
                self.store.update(
                    job["id"], path=path, part_path=None,
                    downloaded=job.get("size") or 0, state="completed",
                    finished=time.time(), error=None)
                job.update({"path": path, "part_path": None,
                            "state": "completed"})
                return
        raise transfer.TransferError(
            str(last_error) if last_error else "the download failed",
            "The link may have expired, or the site may need a different "
            "client. Try again in a moment.")

    def _fetch_with_extractor(self, job, extractor_args, extra):
        """
        One extractor attempt.

        Returns the finished file's path, or None when the extractor
        could not do anything with this link.
        """
        import yt_dlp        # imported late: it is optional

        outdir = os.path.dirname(job.get("path") or self.download_dir)
        try:
            os.makedirs(outdir, exist_ok=True)
        except OSError:
            pass
        opts = {
            "quiet": True, "no_warnings": True, "noprogress": True,
            "outtmpl": {"default": os.path.join(outdir, "%(title)s.%(ext)s")},
            "noplaylist": True,
            "retries": 5, "fragment_retries": 5, "extractor_retries": 3,
        }
        if job.get("cookies"):
            opts["cookiefile"] = job["cookies"]
        if job.get("user_agent"):
            opts["http_headers"] = {"User-Agent": job["user_agent"]}
        if extractor_args:
            opts["extractor_args"] = extractor_args
        if extra:
            opts.update(extra)
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(job["url"], download=True)
        if not info:
            return None
        path = info.get("requested_downloads")
        if path:
            return path[0].get("filepath")
        return info.get("filepath") or job.get("path")

    def run_forever(self, tick=TICK):
        """The scheduler loop. Returns when ``stop()`` is called."""
        while self._running:
            try:
                self.tick()
            except Exception:
                pass
            time.sleep(tick)

    def start_scheduler(self, tick=TICK):
        """
        Start the scheduler in the background.

        The API server and the scheduler are separate concerns, but a
        daemon that serves the API without running the queue would
        accept downloads and never start them. So the API starts the
        scheduler too, unless something else already owns it.
        """
        with self._lock:
            if self._scheduler is not None:
                return self._scheduler
            thread = threading.Thread(target=self.run_forever, args=(tick,),
                                      name="grabbox-scheduler")
            thread.daemon = True
            self._scheduler = thread
            thread.start()
        return thread

    def stop(self):
        """Stop the scheduler and every worker."""
        self._running = False
        with self._lock:
            for stop in list(self._stops.values()):
                stop.set()
        scheduler = self._scheduler
        if scheduler is not None:
            scheduler.join(3.0)
            self._scheduler = None
        for worker in list(self._workers.values()):
            worker.join(3.0)
        try:
            self.torrents.stop()
        except Exception:
            pass
        self.store.close()

    # ---------------------------------------------------------- the API

    def handle_capture(self, body):
        """
        Handle a capture request.

        Returns ``(status, payload)``. The payload is the job row, so a
        caller can show the user what was created.
        """
        url = (body.get("url") or "").strip()
        if not url:
            return 400, {"error": "no url"}
        try:
            job = self.add(
                url,
                filename=body.get("filename"),
                headers=body.get("headers"),
                cookies=body.get("cookies"),
                referrer=body.get("referrer"),
                user_agent=body.get("user_agent"),
                priority=int(body.get("priority") or 0),
                category=body.get("category"),
                queue_id=body.get("queue_id"),
                schedule_id=body.get("schedule_id"),
                speed_limit_kbps=int(body.get("speed_limit_kbps") or 0),
                group=body.get("group"),
                connections=body.get("connections"),
                wifi_only=bool(body.get("wifi_only")),
                allow_metered=body.get("allow_metered", True),
                kind=body.get("kind"))
        except ValueError as exc:
            return 400, {"error": str(exc)}
        except Exception as exc:
            return 500, {"error": str(exc)}
        return 200, {"job": job}

    # ------------------------------------------------- the web-facing API

    def probe_url(self, url, cookies=None):
        """
        What is this link?

        Delegates to the shared probe so the browser UI sees exactly the
        same shapes the desktop app produces: the kind, the formats, the
        size, the archive contents, the failure hint.

        The engine's own HTTP probe is the fallback. The extractors
        (yt-dlp and friends) know about streaming sites; the HTTP probe
        knows about plain files. Neither one covers everything, so
        whichever can answer does, and the other fills in the gaps.
        """
        url = (url or "").strip()
        if not url:
            return spec.empty_probe("")
        result = spec.empty_probe(url)
        direct = self._direct_probe(url)
        try:
            rich = downloader.probe_url(url, cookies=cookies or None)
        except Exception as exc:      # pragma: no cover - safety net
            rich = {"error": str(exc)}
        if rich.get("ok"):
            # Keep whatever the HTTP probe knew that the extractor did
            # not report: the direct size and filename are the useful
            # parts.
            if direct.get("ok") and not rich.get("direct"):
                rich["direct"] = direct
            return rich
        if direct.get("ok"):
            result.update(direct)
            result["ok"] = True
            result["title"] = direct.get("filename") or url
            result["kind"] = direct.get("kind") or "file"
            if rich.get("error"):
                result["hint"] = rich.get("hint")
            return result
        result.update(rich)
        return result

    def _direct_probe(self, url):
        """The engine's HTTP-only probe, in the shared probe shape."""
        info = probe.probe(url)
        if not info.get("ok"):
            return {"ok": False, "error": info.get("error")}
        name = info.get("filename") or ""
        kind = "file"
        if name:
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            found = spec.kind_for_extension(ext)
            if found:
                kind = found
        return {
            "ok": True,
            "kind": kind,
            "filename": name,
            "size": info.get("size"),
            "content_type": info.get("content_type"),
            "supports_range": bool(info.get("supports_range")),
            "etag": info.get("etag"),
            "final_url": info.get("final_url"),
        }

    def start_download(self, body):
        """
        Start a download from a web-API request.

        Accepts the same fields as the capture API, plus the ones only
        the UI sends: a list of URLs for a batch, and a folder override.
        Returns ``(status, payload)``.
        """
        urls = body.get("urls")
        if isinstance(urls, list) and urls:
            jobs = []
            for raw in urls:
                raw = (raw or "").strip()
                if not raw:
                    continue
                try:
                    jobs.append(self.add(
                        raw,
                        cookies=body.get("cookies"),
                        group=body.get("group")))
                except Exception:
                    continue
            return 200, {"jobs": jobs}
        code, payload = self.handle_capture(body)
        if code == 200:
            job = payload.get("job") or {}
            # The web UI reads a flat job row, not the engine row.
            payload = {"job": self.public_job(job)}
        return code, payload

    def public_job(self, job):
        """
        A job row in the shape the web UI expects.

        The engine's own row uses the transfer vocabulary
        (``queued``/``downloading``/``completed``/``failed``). The web
        UI has always spoken the older vocabulary
        (``queued``/``running``/``done``/``error``/``canceled``), so the
        two are translated here rather than in three places.
        """
        if not job:
            return {}
        state = job.get("state") or "queued"
        status = {
            "queued": "queued",
            "downloading": "running",
            "paused": "paused",
            "completed": "done",
            "failed": "error",
        }.get(state, "queued")
        size = job.get("size") or 0
        done = job.get("downloaded") or 0
        percent = round(min(100.0, (done * 100.0 / size) if size else 0.0), 2)
        return {
            "id": job.get("id"),
            "url": job.get("url"),
            "title": job.get("filename") or job.get("url"),
            "kind": job.get("kind") or "file",
            "status": status,
            "percent": percent if size else -1.0,
            "filename": job.get("filename"),
            "path": job.get("path"),
            "error": job.get("error"),
            "hint": job.get("reason"),
            "created": job.get("created"),
            "finished": job.get("finished"),
            "size": size,
            "downloaded": done,
            "category": job.get("category"),
            "speed": 0,
            "attempt": job.get("attempts") or 1,
            "attempts": job.get("attempts") or 1,
            "items_done": 0,
            "items_total": 0,
            "segments": 0,
        }

    def public_jobs(self):
        """Every job, in the shape the web UI expects."""
        return [self.public_job(job) for job in self.jobs()]

    def clear_finished(self):
        """Forget the jobs that are done or failed."""
        removed = 0
        for job in self.jobs():
            if job.get("state") in ("completed", "failed"):
                try:
                    self.store.remove(job["id"])
                    removed += 1
                except Exception:
                    continue
        return removed

    def list_files(self):
        """What is already in the download folder."""
        return {
            "dir": self.download_dir,
            "files": files.list_files(self.download_dir),
        }

    def file_action(self, path, action="reveal"):
        """Open, reveal or delete a file in the download folder."""
        target = path or self.download_dir
        if action == "delete":
            return files.delete(target, self.download_dir)
        if action == "open":
            return files.open_file(target)
        return files.open_in_file_manager(target)

    def health(self):
        """What is installed, and what is missing."""
        version = env.installed_version()
        age = env.version_age_days(version)
        js_name, js_path = env.find_js_runtime()
        ffmpeg = env.find_ffmpeg()
        problems = []
        if not version:
            problems.append("ytdlp-missing")
        if age is not None and age > env.STALE_AFTER_DAYS:
            problems.append("ytdlp-stale")
        if not ffmpeg:
            problems.append("ffmpeg-missing")
        if not js_name:
            problems.append("js-missing")
        return {
            "app": "GrabBox",
            "app_version": __version__,
            "version": version,
            "problems": problems,
            "download_dir": self.download_dir,
            "database": self.db_path,
            "engine": {
                "jobs": len(self.jobs()),
                "max_concurrent": self.manager.max_concurrent,
                "global_kbps": self.limiter.global_kbps,
                "connections": self.connections,
            },
        }

    def config_data(self):
        """The settings the web UI edits."""
        return {
            "download_dir": self.download_dir,
            "concurrency": self.manager.max_concurrent,
            "global_kbps": self.limiter.global_kbps,
            "connections": self.connections,
            "cookies_browser": None,
            "watch_clipboard": False,
        }

    def apply_config(self, body):
        """Change the settings the web UI edits."""
        if "global_kbps" in body:
            self.set_global_limit(int(body["global_kbps"] or 0))
        if "concurrency" in body:
            self.set_max_concurrent(int(body["concurrency"] or 1))
        if "max_concurrent" in body:
            self.set_max_concurrent(int(body["max_concurrent"] or 1))
        if "connections" in body:
            self.set_connections(int(body["connections"] or 8))
        if body.get("download_dir"):
            self.download_dir = os.path.abspath(
                os.path.expanduser(str(body["download_dir"])))
            try:
                os.makedirs(self.download_dir, exist_ok=True)
            except OSError:
                pass
        if "watch_clipboard" in body:
            self.set_clipboard_watch(bool(body["watch_clipboard"]))
        return self.config_data()

    def set_clipboard_watch(self, enabled):
        """Start or stop watching the clipboard for copied links."""
        if enabled:
            if self._watcher is None:
                self._watcher = clipboard_mod.Watcher()
            self._watcher.start()
        elif self._watcher is not None:
            self._watcher.stop()
        return True

    def take_clipboard(self):
        """
        The newest URL seen on the clipboard, if any.

        The watcher polls the clipboard in the background, so a link
        copied in any application shows up here without the browser
        extension being involved.
        """
        item = self._watcher.take() if self._watcher is not None else None
        return {"item": item, "watching": self._watcher is not None
                and self._watcher.enabled}

    def open_extension_page(self):
        """
        Open the browser's extension page, the guided redirect step of
        the onboarding tour.

        Chromium browsers and Firefox keep their extensions on
        different pages, and we cannot always tell which browser the
        user has. We look at the system's browser list and fall back
        to the Chromium page, which the tour also offers as a second
        button for Firefox users.
        """
        url = extension_page_for()
        opened = False
        try:
            opened = bool(webbrowser.open(url))
        except Exception:
            opened = False
        return {"ok": opened, "url": url}

    # ---------------------------------------------------------- torrents

    def torrent_inspect(self, magnet=None, data_b64=None):
        """
        Read a torrent's description.

        Returns the same shape the desktop app returns, so the one web
        UI drives both. Raises ``torrent.TorrentError`` when the
        torrent cannot be read.
        """
        if data_b64:
            raw = torrent.decode_torrent_b64(data_b64)
            return self.torrents.inspect(torrent_bytes=raw)
        if not magnet:
            raise torrent.TorrentError("no magnet link")
        return self.torrents.inspect(magnet=magnet)

    def torrent_select(self, job_id, files=None):
        """Choose which files of a torrent to download, and start it."""
        self.torrents.select(job_id, files)
        return self.torrents.start(job_id, files)

    def torrent_discard(self, job_id):
        """Forget a torrent."""
        return self.torrents.discard(job_id)

    def torrent_rows(self):
        """The torrents, in the job row shape the UI renders."""
        return self.torrents.rows()


class _Handler(BaseHTTPRequestHandler):
    """The HTTP face of the daemon."""

    protocol_version = "HTTP/1.1"
    server_version = "GrabBox-daemon/1.0"

    def log_message(self, fmt, *args):
        if getattr(self.server, "verbose", False):
            print("[grabbox] %s" % (fmt % args), flush=True)

    @property
    def engine(self):
        return self.server.engine

    def _cors(self):
        """
        Allow the browser extension and the web UI to call us.

        Only loopback origins and extension origins are allowed: the
        daemon holds the user's cookies, so it must not be reachable
        from a page on the open web.
        """
        origin = self.headers.get("Origin")
        if not origin:
            return
        if not _ALLOWED_ORIGIN_RE.match(origin):
            return
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Vary", "Origin")

    def _send(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _static(self, name):
        """Serve one file out of the web directory."""
        if not name:
            name = "index.html"
        # Keep the path inside the web directory: a name with a ".."
        # must not walk out of it.
        safe = os.path.normpath(name).lstrip("/\\")
        if safe.startswith("..") or os.path.isabs(safe):
            return self._send(404, {"error": "not found"})
        full = os.path.join(WEB_DIR, safe)
        if not os.path.isfile(full):
            return self._send(404, {"error": "not found"})
        try:
            with open(full, "rb") as fh:
                body = fh.read()
        except OSError:
            return self._send(404, {"error": "not found"})
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in (
                "application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if not length:
            return {}
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except (ValueError, UnicodeDecodeError):
            return {}

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/jobs":
            jobs = self.engine.public_jobs()
            jobs.extend(self.engine.torrent_rows())
            return self._send(200, {"jobs": jobs})
        if path == "/api/status":
            return self._send(200, self.engine.status())
        if path == "/api/health":
            return self._send(200, self.engine.health())
        if path == "/api/probe":
            # The probe needs a URL; a GET cannot carry one cleanly, so
            # this only answers for a link in the query string.
            url = urlparse(self.path).query
            query = dict(pair.split("=", 1) for pair in url.split("&")
                         if "=" in pair)
            return self._send(200, self.engine.probe_url(
                query.get("url", ""), query.get("cookies")))
        if path == "/api/files":
            return self._send(200, self.engine.list_files())
        if path == "/api/clipboard":
            return self._send(200, self.engine.take_clipboard())
        if path == "/api/config":
            return self._send(200, self.engine.config_data())
        if path.startswith("/api/"):
            return self._send(404, {"error": "unknown endpoint"})
        return self._static(path.lstrip("/"))

    def do_POST(self):
        path = urlparse(self.path).path
        body = self._body()
        if path == "/api/capture":
            code, payload = self.engine.handle_capture(body)
            return self._send(code, payload)
        if path == "/api/download":
            code, payload = self.engine.start_download(body)
            return self._send(code, payload)
        if path == "/api/probe":
            url = (body.get("url") or "").strip()
            if not url:
                return self._send(400, {"error": "no url"})
            return self._send(200, self.engine.probe_url(
                url, body.get("cookies")))
        if path == "/api/pause-all":
            self.engine.pause_all()
            return self._send(200, {"ok": True})
        if path == "/api/resume-all":
            self.engine.resume_all()
            return self._send(200, {"ok": True})
        if path == "/api/jobs/clear":
            return self._send(200, {"ok": True,
                                    "removed": self.engine.clear_finished()})
        if path == "/api/files/open":
            return self._send(200, {"ok": self.engine.file_action(
                body.get("path"), body.get("action") or "reveal")})
        if path == "/api/config":
            return self._send(200, self.engine.apply_config(body))
        if path == "/api/extension-page":
            return self._send(200, self.engine.open_extension_page())
        if path == "/api/torrent/inspect":
            try:
                result = self.engine.torrent_inspect(
                    magnet=body.get("magnet"),
                    data_b64=body.get("data_b64"))
            except torrent.TorrentError as exc:
                return self._send(400, {"error": exc.message,
                                        "hint": exc.hint})
            return self._send(200, result)
        if path == "/api/torrent/select":
            job_id = body.get("id")
            if not job_id:
                return self._send(400, {"error": "no torrent id"})
            try:
                result = self.engine.torrent_select(job_id, body.get("files"))
            except torrent.TorrentError as exc:
                return self._send(400, {"error": exc.message,
                                        "hint": exc.hint})
            return self._send(200, result)
        if path == "/api/torrent/discard":
            job_id = body.get("id")
            if not job_id:
                return self._send(400, {"error": "no torrent id"})
            return self._send(200, {"ok": self.engine.torrent_discard(job_id)})
        if path == "/api/settings":
            engine = self.engine
            if "global_kbps" in body:
                engine.set_global_limit(int(body["global_kbps"] or 0))
            if "max_concurrent" in body:
                engine.set_max_concurrent(int(body["max_concurrent"] or 1))
            if "connections" in body:
                engine.set_connections(int(body["connections"] or 8))
            return self._send(200, engine.status())
        match = re.match(r"^/api/jobs/([^/]+)/(pause|resume|cancel|retry)$",
                         path)
        if match:
            job_id, action = match.group(1), match.group(2)
            if action == "pause":
                self.engine.pause(job_id)
            elif action in ("resume", "retry"):
                self.engine.resume(job_id)
            else:
                self.engine.cancel(job_id)
            return self._send(200, {"ok": True})
        return self._send(404, {"error": "unknown endpoint"})


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, engine, verbose=False):
        ThreadingHTTPServer.__init__(self, address, _Handler)
        self.engine = engine
        self.verbose = verbose


def serve(engine, port=DEFAULT_PORT, host="127.0.0.1", verbose=False,
          schedule=True):
    """
    Start the capture API.

    The host must be a loopback address. The daemon holds the user's
    cookies and headers for their downloads; that must not be reachable
    from the network.

    ``schedule`` starts the scheduler alongside the API, so the queue
    keeps moving without a second thread. Turn it off when something
    else already drives the engine.
    """
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise ValueError("the capture API only binds to the loopback "
                         "interface")
    server = _Server((host, port), engine, verbose)
    thread = threading.Thread(target=server.serve_forever,
                              kwargs={"poll_interval": 0.2})
    thread.daemon = True
    thread.start()
    if schedule:
        engine.start_scheduler()
    return server
