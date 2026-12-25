"""
The universal resolver: one answer for *any* URL.

Everything else in GrabBox asks a narrow question. The extension asks
"what is this one element?". The web UI asks "what is this link?". The
mobile browser asks "what is on this page?". This module answers the
broad question: *given this URL, what can be downloaded from it, and what
should the user be offered?*

The answer has three layers, tried in this order:

1. **Torrent** - a magnet link or a ``.torrent`` file. These are not
   media; they are collections. Detected by shape, not by asking a server.
2. **Direct file** - the URL points at bytes. A HEAD (or a ranged GET)
   settles the size, the type and whether ranges work. This is the fast
   path for images, installers, archives and documents.
3. **Extractor** - the URL points at a *page* that holds media. yt-dlp
   reads it and hands back real formats.

Each layer can fail, and failure is normal: a server may refuse HEAD, a
page may need cookies, a site may be down. So the resolver never raises.
It returns a dict with every field present (see ``spec.RESOLVE_FIELDS``)
and the UI renders whatever it gets.

The other half of the job is *candidates*: when a link turns out to be a
web page, the extension and the mobile browser can hand us the media
elements they found in the DOM, and we fold them into the answer as
alternatives the user can pick from. That is what lets one screen offer
"download this video / audio / image / the installer" instead of guessing.
"""

import os
import re
import urllib.parse

from . import downloader, spec, sniff, zipeek

#: A magnet link. The BTIH hash is what makes it a torrent.
MAGNET_RE = re.compile(r"^magnet:\?", re.I)

#: A ``.torrent`` file - a BitTorrent metainfo file.
TORRENT_EXT = "torrent"

#: Hosts that serve BitTorrent metainfo even without a ``.torrent`` path.
#: Not exhaustive on purpose; the extension check below is the real test.
TORRENT_HOSTS = ("academictorrents.com", "bt4gprx.com", "eztv.re",
                 "nyaa.si", "sukebei.nyaa.si", "rarbg.to", "thepiratebay.org",
                 "1337x.to", "solidtorrents.to")


def is_magnet(url):
    """True when the URL is a magnet link."""
    return bool(url) and bool(MAGNET_RE.match(url.strip()))


def is_torrent_url(url):
    """
    True when the URL looks like a torrent.

    Two shapes count: a magnet link, and a URL that ends in ``.torrent``.
    A path hint alone is not proof - the server may serve HTML - so the
    caller still checks the content type when it matters.
    """
    if not url:
        return False
    url = url.strip()
    if is_magnet(url):
        return True
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return False
    path = (parsed.path or "").lower()
    if path.endswith("." + TORRENT_EXT):
        return True
    host = (parsed.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return any(host == h or host.endswith("." + h) for h in TORRENT_HOSTS)


def magnet_info(url):
    """
    Pull the interesting fields out of a magnet link.

    A magnet URI carries the info hash and, usually, the display name.
    We read them so the UI can show "SomeMovie.2024.1080p" instead of a
    90-character magnet string.
    """
    out = {"name": None, "hash": None, "trackers": []}
    try:
        query = urllib.parse.urlparse(url.strip()).query
    except ValueError:
        return out
    for part in query.split("&"):
        if not part:
            continue
        key, _, value = part.partition("=")
        value = urllib.parse.unquote(value)
        if key == "dn" and value:
            out["name"] = value
        elif key in ("xt", "xt.1", "xt.2") and value:
            if value.startswith("urn:btih:"):
                out["hash"] = value[9:]
            elif value.startswith("urn:btmh:"):
                out["hash"] = value[9:]
        elif key == "tr" and value:
            out["trackers"].append(value)
    return out


def _candidate_from_url(url, kind=None, label=None, size=None,
                        content_type=None, from_dom=False):
    """Build a candidate row, filling in whatever the URL alone can tell."""
    row = spec.empty_candidate(url=url, kind=kind or "other", label=label)
    row["from_dom"] = bool(from_dom)
    row["content_type"] = content_type
    row["size"] = size
    if not row["label"]:
        row["label"] = sniff.filename_from(url) or url
    if kind is None:
        row["kind"] = sniff.kind_of(sniff.filename_from(url), content_type)
    return row


def _dedupe_candidates(rows):
    """Drop repeats, keeping the first row for each URL."""
    seen = set()
    out = []
    for row in rows:
        url = row.get("url")
        if not url or url in seen:
            continue
        seen.add(url)
        out.append(row)
    return out


def _actions_for(url, kind, candidates):
    """
    The concrete things the user can do with this link.

    The extension shows these as buttons; the mobile app shows them as a
    list. The first one is the action the UI should make primary.
    """
    actions = []
    if is_torrent_url(url):
        info = magnet_info(url) if is_magnet(url) else {}
        name = info.get("name") or sniff.filename_from(url)
        actions.append(spec.empty_action(
            "torrent", "Download torrent", "other", url, primary=True))
        actions.append(spec.empty_action(
            "torrent-info", "Torrent details (%s)" % (name or "magnet"), "other",
            url))
        return actions

    actions.append(spec.empty_action(
        "download", "Download as %s" % spec.label_for(kind), kind, url,
        primary=True))
    for index, row in enumerate(candidates[:5]):
        actions.append(spec.empty_action(
            "candidate-%d" % index, "Download %s" % (row.get("label") or
                                                     row.get("url")),
            row.get("kind") or "file", row.get("url")))
    return actions


def _apply_candidates(result, candidates):
    """
    Fold DOM candidates into the result.

    When the link itself is a page with several media on it, the first
    candidate becomes the thing the UI offers by default - that is what
    the user meant when they clicked the icon on a video element.
    """
    rows = _dedupe_candidates(candidates)
    result["candidates"] = rows
    if not rows:
        return result
    best = rows[0]
    if not result.get("ok"):
        result.update(
            ok=True,
            kind=best.get("kind") or "file",
            title=best.get("label") or best.get("url"),
            source="page",
        )
    return result


def resolve(url, cookies=None, candidates=None):
    """
    Work out what a URL is and what can be downloaded from it.

    ``candidates`` is an optional list of DOM findings (dicts with at
    least ``url``) collected by the browser extension or the mobile
    in-app browser. They become alternatives in the answer.

    Never raises. Returns a dict with every field of
    ``spec.RESOLVE_FIELDS`` present.
    """
    url = (url or "").strip()
    result = spec.empty_resolve(url)
    if not url:
        result["error"] = "no url"
        result["hint"] = "Paste or share a link to download."
        return result

    # ------------------------------------------------------- 1. torrents
    if is_torrent_url(url):
        info = magnet_info(url) if is_magnet(url) else {}
        name = info.get("name") or sniff.filename_from(url)
        result.update(
            ok=True,
            kind="other",
            source="torrent",
            title=name or url,
            filename=name,
            suggested_kind="other",
            suggested_quality=spec.default_quality("file"),
        )
        if info.get("hash"):
            result["note"] = ("Magnet link - %s." % info["hash"][:16])
        result["actions"] = _actions_for(url, "other", [])
        return result

    # --------------------------------------------------- 2. direct file
    direct = sniff.probe(url)
    if direct.get("ok") and direct.get("kind") in spec.DIRECT_KINDS:
        result.update(
            ok=True,
            kind=direct["kind"],
            source="direct",
            title=direct.get("filename") or url,
            filename=direct.get("filename"),
            size=direct.get("size"),
            supports_range=bool(direct.get("supports_range")),
            direct=direct,
            suggested_kind=direct["kind"],
            suggested_quality=spec.default_quality(direct["kind"]),
        )
        if direct["kind"] == "archive":
            # Peek inside a remote ZIP so the user can see what is in it
            # before committing to the download. Best effort.
            try:
                entries = zipeek.list_remote(url)
            except Exception:
                entries = []
            if entries:
                result["archive_entries"] = entries
        # A page can still hold media we know about; keep those as
        # alternatives even though the file itself is settled.
        if candidates:
            _apply_candidates(result, [
                _candidate_from_url(
                    c.get("url"), c.get("kind"), c.get("label"), c.get("size"),
                    c.get("content_type"), c.get("from_dom", True))
                for c in candidates if c.get("url")])
        result["actions"] = _actions_for(url, result["kind"],
                                         result.get("candidates") or [])
        return result

    # ----------------------------------------------------- 3. extractor
    if downloader.yt_dlp is None:
        result["error"] = "yt-dlp is not installed"
        result["hint"] = "python3 -m pip install -U yt-dlp"
        if direct.get("ok"):
            result.update(
                ok=True, kind=direct["kind"], source="direct",
                title=direct.get("filename") or url, direct=direct,
                suggested_kind=direct["kind"],
                suggested_quality=spec.default_quality(direct["kind"]))
        return result

    probe = downloader.probe_url(url, cookies=cookies)
    result.update(probe)
    if probe.get("ok"):
        result["source"] = "extractor"
        result["suggested_kind"] = probe.get("kind") or "file"
        result["suggested_quality"] = spec.default_quality(
            result["suggested_kind"])
        if probe.get("direct"):
            result["size"] = probe["direct"].get("size")
            result["filename"] = probe["direct"].get("filename")
            result["supports_range"] = bool(
                probe["direct"].get("supports_range"))
    elif direct.get("ok"):
        # yt-dlp could not read it, but the bytes are there.
        result.update(
            ok=True, kind=direct["kind"], source="direct",
            title=direct.get("filename") or url, direct=direct,
            suggested_kind=direct["kind"],
            suggested_quality=spec.default_quality(direct["kind"]))

    if candidates:
        _apply_candidates(result, [
            _candidate_from_url(
                c.get("url"), c.get("kind"), c.get("label"), c.get("size"),
                c.get("content_type"), c.get("from_dom", True))
            for c in candidates if c.get("url")])

    result["actions"] = _actions_for(url, result.get("kind") or "file",
                                     result.get("candidates") or [])
    return result
