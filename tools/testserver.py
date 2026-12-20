"""
A local HTTP server for the engine tests.

It can behave badly in every way a real server does, on purpose:

- **Range**: serves ``Range: bytes=start-end`` properly, answering
  ``206`` with the right slice and a ``Content-Range`` header.
- **no-range**: ignores ``Range`` and answers ``200`` with the whole
  body. This is how the engine discovers it must fall back to a single
  stream.
- **drop**: closes the connection after N bytes. The engine must retry.
- **throttle**: sends at most N bytes per second.
- **flaky**: answers ``429`` or ``503`` with ``Retry-After`` for the
  first few requests.
- **mutate**: serves different bytes on each request, so a resume
  against a changed ``ETag`` can be tested.

Start it in a thread and point the engine at ``server.base_url``.
"""

import hashlib
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    # The behaviour switches live on the server object.
    @property
    def cfg(self):
        return self.server.cfg

    def do_HEAD(self):
        self._serve(head_only=True)

    def do_GET(self):
        self._serve(head_only=False)

    def _serve(self, head_only):
        cfg = self.cfg
        path = self.path.split("?")[0]
        name = path.lstrip("/") or "file.bin"

        if name not in cfg.files:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        body = cfg.files[name]
        total = len(body)

        # A flaky server refuses the first few requests.
        cfg.requests += 1
        if cfg.flaky_remaining > 0:
            cfg.flaky_remaining -= 1
            status = cfg.flaky_status
            self.send_response(status)
            self.send_header("Retry-After", "1")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        etag = cfg.etags.get(name) or _etag(body)
        rng = self.headers.get("Range")

        # A mutating server serves different bytes each time.
        if name in cfg.mutating:
            cfg.mutation_count += 1
            body = bytes((b + 1) % 256 for b in body)
            etag = _etag(body)

        headers = {
            "Content-Type": cfg.content_types.get(name, "application/octet-stream"),
            "ETag": etag,
            "Last-Modified": "Wed, 21 Oct 2026 07:28:00 GMT",
            "Accept-Ranges": "bytes",
        }

        if rng and not cfg.no_range:
            try:
                start, end = _parse_range(rng, total)
            except ValueError:
                start, end = 0, total - 1
            chunk = body[start:end + 1]
            self.send_response(206)
            headers["Content-Range"] = "bytes %d-%d/%d" % (start, end, total)
            headers["Content-Length"] = str(len(chunk))
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            if not head_only:
                self._write(chunk)
            return

        # No range, or the server is ignoring it.
        self.send_response(200)
        headers["Content-Length"] = str(total)
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        if not head_only:
            self._write(body)

    def _write(self, data):
        """Write the body, honouring the drop and throttle switches."""
        cfg = self.cfg
        limit = cfg.drop_after
        throttle = cfg.throttle_bps
        written = 0
        try:
            if throttle:
                # Send in small pieces with a sleep, so the limiter has
                # something to throttle.
                piece = max(1, throttle // 10)
                started = time.monotonic()
                while written < len(data):
                    chunk = data[written:written + piece]
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    written += len(chunk)
                    expected = written / float(throttle)
                    elapsed = time.monotonic() - started
                    if expected > elapsed:
                        time.sleep(expected - elapsed)
            else:
                self.wfile.write(data)
                self.wfile.flush()
            if limit and len(data) > limit:
                # Cut the connection mid-body. The client sees a
                # truncated response.
                self.wfile.flush()
                self.close_connection = True
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass


def _parse_range(header, total):
    """``bytes=10-20`` -> ``(10, 20)``. Raises ValueError when invalid."""
    text = header.strip()
    if not text.lower().startswith("bytes="):
        raise ValueError("unsupported range unit")
    spec = text[6:].split(",")[0].strip()
    if "-" not in spec:
        raise ValueError("malformed range")
    lo, _, hi = spec.partition("-")
    if lo == "":
        length = int(hi)
        start = max(0, total - length)
        return start, total - 1
    start = int(lo)
    end = int(hi) if hi else total - 1
    if start >= total:
        raise ValueError("range starts past the end")
    return start, min(end, total - 1)


def _etag(body):
    """A stable ETag for a body."""
    return '"%s"' % hashlib.sha256(body).hexdigest()[:16]


class TestServer(object):
    """
    A test HTTP server running in a background thread.

    ``files`` maps a path name to its bytes. The switches below change
    how the server behaves.
    """

    def __init__(self, files=None, host="127.0.0.1"):
        self.cfg = _Config(files or {})
        self._server = ThreadingHTTPServer((host, 0), _Handler)
        self._server.cfg = self.cfg
        self._thread = None

    # ------------------------------------------------------------- life

    def start(self):
        """Start serving in a background thread."""
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        kwargs={"poll_interval": 0.05})
        self._thread.daemon = True
        self._thread.start()
        return self

    def stop(self):
        """Stop the server and release the port."""
        try:
            self._server.shutdown()
        except Exception:
            pass
        try:
            self._server.server_close()
        except Exception:
            pass
        if self._thread is not None:
            self._thread.join(2.0)

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()
        return False

    # ----------------------------------------------------------- access

    @property
    def base_url(self):
        """The server's root URL."""
        host, port = self._server.server_address[:2]
        return "http://%s:%d" % (host, port)

    def url(self, name):
        """The URL of one file."""
        return "%s/%s" % (self.base_url, name)

    # --------------------------------------------------------- switches

    def add_file(self, name, data, content_type=None):
        """Serve a file under ``name``."""
        self.cfg.files[name] = data
        if content_type:
            self.cfg.content_types[name] = content_type
        return self.url(name)

    def set_no_range(self, enabled=True):
        """Make the server ignore ``Range`` headers."""
        self.cfg.no_range = enabled

    def set_drop_after(self, count):
        """Cut the connection after ``count`` bytes."""
        self.cfg.drop_after = count

    def set_throttle(self, bytes_per_second):
        """Serve at most ``bytes_per_second`` bytes per second."""
        self.cfg.throttle_bps = bytes_per_second

    def set_flaky(self, count, status=503):
        """Refuse the first ``count`` requests with ``status``."""
        self.cfg.flaky_remaining = count
        self.cfg.flaky_status = status

    def set_mutating(self, name):
        """Serve different bytes on every request for ``name``."""
        self.cfg.mutating.add(name)

    @property
    def requests(self):
        """How many requests the server has answered."""
        return self.cfg.requests


class _Config(object):
    """The behaviour switches."""

    def __init__(self, files):
        self.files = dict(files)
        self.content_types = {}
        self.etags = {}
        self.no_range = False
        self.drop_after = 0
        self.throttle_bps = 0
        self.flaky_remaining = 0
        self.flaky_status = 503
        self.mutating = set()
        self.requests = 0
        self.mutation_count = 0
