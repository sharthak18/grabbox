"""
Probing: what is this URL, and can we range it?

The probe is the first thing the engine does with a URL and the answer
decides everything downstream. If it is wrong, the download is wrong: a
server that silently ignores ``Range`` and answers ``200`` will happily
hand us the whole file for every segment, and eight workers would write
the same bytes over each other.

So the rules are strict, and the same on every platform:

1. ``HEAD`` first. It is cheap and most servers answer it.
2. If ``HEAD`` is refused (403, 405, 501) or the connection drops, fall
   back to ``GET`` with ``Range: bytes=0-0`` and read exactly one byte.
3. ``supports_range`` is true only when the answer was ``206`` or carried
   a ``Content-Range``. A ``200`` to a ranged request means the range was
   ignored, and we must say so.
4. ``size`` comes from ``Content-Length``, or from the total in
   ``Content-Range`` when the server answered ``206``.
5. ``filename`` prefers ``Content-Disposition`` (including the RFC 5987
   ``filename*=`` form), then the last path segment, then a guess from
   the content type.

Nothing here raises. A probe that cannot reach the server returns a dict
with ``ok: False`` and a human-readable ``error``.
"""

import mimetypes
import os
import posixpath
import re
import urllib.error
import urllib.parse
import urllib.request

from .. import spec

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

#: How long to wait for a probe, in seconds. A probe is a handshake, not
#: a download, so it should be quick.
DEFAULT_TIMEOUT = 15

#: HTTP status codes that mean "this method is not allowed here", which
#: is our cue to retry with a ranged GET.
METHOD_REFUSED = (403, 405, 501)


def _headers(extra=None):
    """The request headers a probe sends."""
    out = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if extra:
        out.update(extra)
    return out


def _open(url, method, timeout, headers=None):
    """
    Open a request and return ``(status, headers, final_url)``.

    Raises on a network failure; HTTP error statuses come back as
    exceptions too, but carry their own headers, which is exactly what we
    need when a server answers 403 *and* sets ``Content-Type``.
    """
    hdrs = _headers(headers)
    if method == "RANGE":
        req = urllib.request.Request(url, headers=dict(hdrs, Range="bytes=0-0"))
    else:
        req = urllib.request.Request(url, method=method, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        try:
            resp.read(1)
        except Exception:
            pass
        return resp.status, resp.headers, resp.geturl()


def filename_from(url, content_disposition=None, content_type=None):
    """
    The best guess at a filename for a direct link.

    ``Content-Disposition`` wins, because it is the server telling us the
    real name. The URL path is next. Failing that we use the path with an
    extension guessed from the content type.
    """
    if content_disposition:
        # RFC 5987: filename*=UTF-8''name%20with%20spaces
        match = re.search(r"filename\*=(?:UTF-8'')?\"?([^\";]+)", content_disposition,
                          re.I)
        if match:
            return urllib.parse.unquote(match.group(1).strip())
        match = re.search(r'filename="?([^";]+)"?', content_disposition, re.I)
        if match:
            return match.group(1).strip()
    try:
        path = urllib.parse.urlparse(url).path
    except ValueError:
        path = ""
    name = posixpath.basename(path or "")
    if name:
        stem, ext = os.path.splitext(name)
        if ext:
            return urllib.parse.unquote(name)
        guess = mimetypes.guess_extension((content_type or "").split(";")[0])
        return urllib.parse.unquote(name) + (guess or "")
    return "download"


def _size_from(headers, status):
    """
    The total file size.

    For a ``206`` the ``Content-Range`` total is authoritative: the
    ``Content-Length`` of a ranged response is the length of the *slice*
    we asked for, not of the file. For a ``200`` the ``Content-Length``
    is the file length.
    """
    crange = headers.get("Content-Range")
    if crange:
        match = re.search(r"/(\d+)", crange)
        if match:
            try:
                return int(match.group(1))
            except ValueError:
                pass
    length = headers.get("Content-Length")
    try:
        if length:
            return int(length)
    except (TypeError, ValueError):
        pass
    # A 206 without a usable total means we genuinely do not know.
    return None


def probe(url, headers=None, timeout=DEFAULT_TIMEOUT, method=None):
    """
    Ask the server about a URL. Returns a dict; never raises.

    ``method`` forces a strategy ("head" or "range"); by default we try
    ``HEAD`` and fall back to a ranged ``GET``.

    The result carries: ``ok``, ``url``, ``final_url``, ``status``,
    ``method``, ``kind``, ``filename``, ``size``, ``supports_range``,
    ``content_type``, ``etag``, ``last_modified``, ``accept_ranges`` and
    ``error``.
    """
    url = (url or "").strip()
    out = {
        "ok": False,
        "url": url,
        "final_url": url,
        "status": None,
        "method": None,
        "kind": "other",
        "filename": None,
        "size": None,
        "supports_range": False,
        "content_type": None,
        "etag": None,
        "last_modified": None,
        "accept_ranges": None,
        "error": None,
    }
    if not url:
        out["error"] = "no url"
        return out
    if not url.lower().startswith(("http://", "https://")):
        out["error"] = "only http and https links can be probed"
        return out

    order = [method] if method else ["head", "range"]
    last_error = None
    for attempt in order:
        verb = "HEAD" if attempt == "head" else "RANGE"
        try:
            status, response_headers, final_url = _open(url, verb, timeout,
                                                        headers)
        except urllib.error.HTTPError as exc:
            # The error response still carries headers we care about.
            response_headers = exc.headers
            out.update(status=exc.code, final_url=exc.url or url)
            if exc.code in METHOD_REFUSED and attempt == "head":
                # HEAD refused; a ranged GET often works and costs one byte.
                last_error = "HTTP %s" % exc.code
                continue
            out["error"] = "HTTP %s" % exc.code
            return out
        except Exception as exc:
            last_error = str(exc)
            if attempt == "head":
                continue
            out["error"] = last_error
            return out

        out.update(status=status, final_url=final_url, method=attempt.lower())
        content_type = response_headers.get("Content-Type")
        disposition = response_headers.get("Content-Disposition")
        out["content_type"] = content_type
        out["filename"] = filename_from(out["final_url"], disposition,
                                        content_type)
        out["kind"] = spec.kind_for_extension(
            os.path.splitext(out["filename"])[1].lstrip(".").lower()) or "other"
        out["size"] = _size_from(response_headers, status)
        # A 206 answer proves the server honours byte ranges. So does an
        # ``Accept-Ranges: bytes`` header on a plain 200, which is how a
        # server advertises the capability on a HEAD. A 200 to a *ranged*
        # request proves the opposite: the range was ignored.
        crange = response_headers.get("Content-Range")
        accept_ranges = response_headers.get("Accept-Ranges")
        if status == 206 or crange:
            out["supports_range"] = True
        elif attempt == "range":
            # We asked for a range and got the whole file: not supported.
            out["supports_range"] = False
        else:
            out["supports_range"] = (accept_ranges or "").lower() == "bytes"
        out["accept_ranges"] = accept_ranges
        out["etag"] = response_headers.get("ETag")
        out["last_modified"] = response_headers.get("Last-Modified")
        out["ok"] = status < 400
        if not out["ok"]:
            out["error"] = "HTTP %s" % status
        return out

    out["error"] = out["error"] or last_error or "no response"
    return out
