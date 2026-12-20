"""
The Linux command line.

    grabbox add <url> [...]      queue a download
    grabbox add-list <file>     queue every URL in a batch list
    grabbox list                show the queue
    grabbox status              a one-line summary
    grabbox pause <id>          pause a download
    grabbox resume <id>         resume a download
    grabbox cancel <id>         cancel a download
    grabbox pause-all           pause everything
    grabbox resume-all          resume everything
    grabbox daemon              run the manager in the foreground
    grabbox serve               run the capture API only
    grabbox install-service     write the systemd user unit
    grabbox open <folder>       open the download folder

The CLI talks to the capture API when a daemon is running, and falls
back to running the engine in-process when it is not. That way
``grabbox add`` works on a machine that has never seen the daemon.
"""

import json
import os
import sys
import urllib.error
import urllib.request

from . import xdg
from .engine import categorize

DEFAULT_PORT = 8770

#: The API port the CLI talks to.
PORT = int(os.environ.get("GRABBOX_PORT") or DEFAULT_PORT)

BASE = "http://127.0.0.1:%d" % PORT


# ------------------------------------------------------------------- api

def _post(path, payload=None, base=None, timeout=10):
    """POST to the capture API."""
    url = (base or BASE) + path
    body = json.dumps(payload or {}).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _get(path, base=None, timeout=10):
    """GET from the capture API."""
    url = (base or BASE) + path
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def daemon_running(base=None):
    """True when a daemon is answering on the API port."""
    try:
        _get("/api/health", base=base, timeout=2)
        return True
    except Exception:
        return False


# --------------------------------------------------------------- output

def _human_size(value):
    """A size in bytes, for people."""
    if not value:
        return "-"
    number = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if number < 1024 or unit == "TB":
            return ("%.1f %s" % (number, unit)) if unit != "B" \
                else ("%d B" % number)
        number /= 1024.0
    return "-"


def _print_jobs(jobs):
    """Print the job list as a table."""
    if not jobs:
        print("No downloads yet.")
        return
    print("%-16s %-12s %-9s %-10s %s" % ("ID", "STATE", "SIZE", "PERCENT",
                                          "FILE"))
    for job in jobs:
        percent = job.get("percent")
        if percent is None and job.get("size"):
            percent = 100.0 * (job.get("downloaded") or 0) / job["size"]
        if job.get("state") == "completed":
            percent = 100.0
        print("%-16s %-12s %-9s %-10s %s" % (
            job.get("id", "")[:16],
            job.get("state", "?"),
            _human_size(job.get("size")),
            ("%.0f%%" % percent) if percent is not None else "-",
            job.get("filename") or job.get("url", "")[:40]))


# --------------------------------------------------------------- commands

def cmd_add(args):
    """Queue one or more downloads."""
    if not args:
        print("grabbox add <url> [...]", file=sys.stderr)
        return 2
    payload = {"urls": list(args)}
    if daemon_running():
        for url in args:
            _post("/api/capture", {"url": url})
        print("Queued %d download(s)." % len(args))
        return 0
    return _local_add(args)


def _local_add(urls):
    """Queue downloads without a running daemon."""
    from .daemon import Engine
    xdg.ensure_dirs()
    engine = Engine()
    added = 0
    for url in urls:
        try:
            engine.add(url)
            added += 1
        except Exception as exc:
            print("Could not add %s: %s" % (url, exc), file=sys.stderr)
    engine.tick()
    print("Queued %d download(s)." % added)
    engine.stop()
    return 0 if added else 1


def cmd_add_list(args):
    """Queue every URL in a batch list file."""
    if not args:
        print("grabbox add-list <file>", file=sys.stderr)
        return 2
    items = categorize.parse_file(args[0])
    if not items:
        print("No usable URLs in %s." % args[0], file=sys.stderr)
        return 1
    if daemon_running():
        for item in items:
            _post("/api/capture", {
                "url": item.get("url"),
                "filename": item.get("filename"),
                "headers": item.get("headers"),
                "group": item.get("group"),
            })
    else:
        return _local_add([i["url"] for i in items])
    print("Queued %d download(s)." % len(items))
    return 0


def cmd_list(args):
    """Show the queue."""
    if daemon_running():
        _print_jobs(_get("/api/jobs").get("jobs", []))
        return 0
    from .daemon import Engine
    xdg.ensure_dirs()
    engine = Engine()
    _print_jobs(engine.jobs())
    engine.stop()
    return 0


def cmd_status(args):
    """Show a one-line summary."""
    if daemon_running():
        status = _get("/api/status")
    else:
        from .daemon import Engine
        xdg.ensure_dirs()
        engine = Engine()
        status = engine.status()
        engine.stop()
    print("%d job(s)  running %d  limit %d KB/s  max %d at once"
          % (status["jobs"], status["running"], status["global_kbps"],
             status["max_concurrent"]))
    for state, count in sorted(status.get("states", {}).items()):
        print("  %-12s %d" % (state, count))
    return 0


def cmd_pause(args):
    """Pause a download."""
    if not args:
        print("grabbox pause <id>", file=sys.stderr)
        return 2
    for job_id in args:
        if daemon_running():
            _post("/api/jobs/%s/pause" % job_id)
        else:
            print("Start the daemon to pause a running download.",
                  file=sys.stderr)
            return 1
    return 0


def cmd_resume(args):
    """Resume a download."""
    if not args:
        print("grabbox resume <id>", file=sys.stderr)
        return 2
    for job_id in args:
        if daemon_running():
            _post("/api/jobs/%s/resume" % job_id)
        else:
            print("Start the daemon to resume a download.", file=sys.stderr)
            return 1
    return 0


def cmd_cancel(args):
    """Cancel a download."""
    if not args:
        print("grabbox cancel <id>", file=sys.stderr)
        return 2
    for job_id in args:
        if daemon_running():
            _post("/api/jobs/%s/cancel" % job_id)
        else:
            print("Start the daemon to cancel a download.", file=sys.stderr)
            return 1
    return 0


def cmd_pause_all(args):
    """Pause everything."""
    if daemon_running():
        _post("/api/pause-all")
        return 0
    print("Start the daemon first.", file=sys.stderr)
    return 1


def cmd_resume_all(args):
    """Resume everything."""
    if daemon_running():
        _post("/api/resume-all")
        return 0
    print("Start the daemon first.", file=sys.stderr)
    return 1


def cmd_daemon(args):
    """Run the manager in the foreground."""
    from .daemon import Engine, serve
    xdg.ensure_dirs()
    engine = Engine()
    server = serve(engine, port=PORT, verbose=True)
    print("GrabBox daemon listening on http://127.0.0.1:%d" % PORT)
    print("Downloads go to %s" % engine.download_dir)
    print("Press Ctrl+C to stop.")
    try:
        engine.run_forever()
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        engine.stop()
        try:
            server.shutdown()
        except Exception:
            pass
    return 0


def cmd_serve(args):
    """Run only the capture API."""
    from .daemon import Engine, serve
    xdg.ensure_dirs()
    engine = Engine()
    serve(engine, port=PORT, verbose=True)
    print("GrabBox capture API on http://127.0.0.1:%d" % PORT)
    try:
        while True:
            import time
            time.sleep(1)
    except KeyboardInterrupt:
        engine.stop()
    return 0


def cmd_install_service(args):
    """Write the systemd user unit."""
    unit = """[Unit]
Description=GrabBox download manager
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=%s -m grabbox.cli daemon
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
""" % sys.executable
    directory = xdg.systemd_user_dir()
    try:
        os.makedirs(directory, exist_ok=True)
        with open(xdg.systemd_user_unit(), "w", encoding="utf-8") as fh:
            fh.write(unit)
    except (IOError, OSError) as exc:
        print("Could not write the unit: %s" % exc, file=sys.stderr)
        return 1
    print("Wrote %s" % xdg.systemd_user_unit())
    print("Enable it with:  systemctl --user enable --now grabbox.service")
    return 0


def cmd_open(args):
    """Open the download folder."""
    target = args[0] if args else xdg.default_download_dir()
    if not os.path.isdir(target):
        print("No such folder: %s" % target, file=sys.stderr)
        return 1
    try:
        import subprocess
        subprocess.Popen(["xdg-open", target])
    except Exception:
        print("Open %s yourself." % target)
    return 0


COMMANDS = {
    "add": cmd_add,
    "add-list": cmd_add_list,
    "list": cmd_list,
    "status": cmd_status,
    "pause": cmd_pause,
    "resume": cmd_resume,
    "cancel": cmd_cancel,
    "pause-all": cmd_pause_all,
    "resume-all": cmd_resume_all,
    "daemon": cmd_daemon,
    "serve": cmd_serve,
    "install-service": cmd_install_service,
    "open": cmd_open,
}

USAGE = """grabbox - the download manager

  add <url> [...]      queue a download
  add-list <file>     queue every URL in a batch list
  list                show the queue
  status              a one-line summary
  pause <id>          pause a download
  resume <id>         resume a download
  cancel <id>         cancel a download
  pause-all           pause everything
  resume-all          resume everything
  daemon              run the manager in the foreground
  serve               run the capture API only
  install-service     write the systemd user unit
  open [folder]       open the download folder
"""


def main(argv=None):
    """The CLI entry point."""
    argv = list(argv if argv is not None else sys.argv[1:])
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    command = argv[0]
    handler = COMMANDS.get(command)
    if handler is None:
        print("Unknown command: %s" % command, file=sys.stderr)
        print(USAGE, file=sys.stderr)
        return 2
    try:
        return handler(argv[1:]) or 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print("Error: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
