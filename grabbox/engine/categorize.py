"""
File categories and batch URL lists.

Two small jobs that the queue leans on.

**Categories.** A completed file is sorted into a subfolder under the
download root: ``archives``, ``video``, ``audio``, ``documents``,
``programs`` or ``other``. The mapping is by extension, because the
extension is what the user recognises; the content type the server
reported is the fallback for a URL with no useful name.

**Batch lists.** A user often has a list of URLs to fetch - one per
line, in a text file, or pasted into the app. The list syntax is small
on purpose:

```text
https://example.com/a.zip
https://example.com/b.zip
# a comment
[group]
https://example.com/c.zip
```

A line in square brackets names a group, which becomes the category
subfolder for the URLs under it. A line can also carry a filename and
headers after the URL, separated by tabs:

```text
https://example.com/f.zip<TAB>custom-name.zip<TAB>Referer: https://example.com/
```

That is the "manual URL/header/user-agent override" the manager needs:
a line can override the name and add request headers per download.
"""

import os
import re

from .. import spec

#: Extension -> category. This is the table that decides where a
#: finished file lands.
EXT_CATEGORIES = {
    # archives
    "zip": "archives", "rar": "archives", "7z": "archives",
    "tar": "archives", "gz": "archives", "tgz": "archives",
    "bz2": "archives", "xz": "archives", "zst": "archives",
    "iso": "archives", "cab": "archives", "arj": "archives",
    # video
    "mp4": "video", "mkv": "video", "webm": "video", "mov": "video",
    "avi": "video", "m4v": "video", "flv": "video", "ts": "video",
    "mpg": "video", "mpeg": "video", "3gp": "video", "wmv": "video",
    "m2ts": "video",
    # audio
    "mp3": "audio", "m4a": "audio", "aac": "audio", "opus": "audio",
    "ogg": "audio", "oga": "audio", "flac": "audio", "wav": "audio",
    "wma": "audio", "aiff": "audio", "m4b": "audio",
    # documents
    "pdf": "documents", "epub": "documents", "mobi": "documents",
    "txt": "documents", "md": "documents", "csv": "documents",
    "rtf": "documents", "doc": "documents", "docx": "documents",
    "xls": "documents", "xlsx": "documents", "ppt": "documents",
    "pptx": "documents", "odt": "documents", "ods": "documents",
    "json": "documents", "xml": "documents", "srt": "documents",
    "vtt": "documents",
    # programs
    "exe": "programs", "msi": "programs", "apk": "programs",
    "dmg": "programs", "pkg": "programs", "deb": "programs",
    "rpm": "programs", "appimage": "programs", "jar": "programs",
    "ipa": "programs", "snap": "programs", "flatpakref": "programs",
    "run": "programs", "bin": "programs",
}

#: Content type -> category, for a URL with no useful extension.
TYPE_CATEGORIES = {
    "video": "video",
    "audio": "audio",
    "image": "other",
    "text": "documents",
    "application/pdf": "documents",
    "application/epub": "documents",
    "application/vnd.ms-": "documents",
    "application/zip": "archives",
    "application/x-7z-compressed": "archives",
    "application/x-rar-compressed": "archives",
    "application/gzip": "archives",
    "application/x-tar": "archives",
    "application/x-iso9660-image": "archives",
    "application/vnd.android.package-archive": "programs",
    "application/x-msdownload": "programs",
    "application/x-apple-diskimage": "programs",
    "application/java-archive": "programs",
}


def of(filename=None, content_type=None):
    """
    The category a file belongs to.

    The extension wins when it is one we know. Otherwise the content
    type decides. Otherwise it is ``other``.
    """
    name = (filename or "").strip()
    ext = os.path.splitext(name)[1].lstrip(".").lower()
    if ext in EXT_CATEGORIES:
        return EXT_CATEGORIES[ext]
    ctype = (content_type or "").split(";")[0].strip().lower()
    if not ctype:
        return "other"
    if ctype in TYPE_CATEGORIES:
        return TYPE_CATEGORIES[ctype]
    for prefix, category in (("video/", "video"), ("audio/", "audio"),
                             ("text/", "documents")):
        if ctype.startswith(prefix):
            return category
    return "other"


def folder_for(root, category, group=None):
    """
    The directory a file of this category belongs in.

    A ``group`` from a batch list is a subfolder of the category, so a
    list of course downloads can land in ``video/course-name/`` without
    disturbing the rest.
    """
    base = os.path.join(root, category)
    if group:
        safe = re.sub(r'[\\/:*?"<>|]+', "_", group).strip(" .")
        if safe:
            base = os.path.join(base, safe)
    return base


# --------------------------------------------------------- batch lists

_LINE_RE = re.compile(r"^(?P<url>[^\s\t]+)(?P<rest>\t.*)?$")


def parse_list(text):
    """
    Parse a batch URL list.

    Returns a list of dicts with ``url``, ``filename``, ``headers``,
    ``group`` and ``comment``. Blank lines and ``#`` comments are
    skipped. A ``[name]`` line starts a group that applies to the URLs
    under it.
    """
    items = []
    group = None
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # A group header is the only line allowed to be bracketed.
        if line.startswith("[") and line.endswith("]"):
            group = line[1:-1].strip()
            continue
        match = _LINE_RE.match(line)
        if not match:
            continue
        url = match.group("url").strip()
        if not url.lower().startswith(("http://", "https://", "magnet:",
                                       "ftp://")):
            continue
        rest = (match.group("rest") or "").strip("\t")
        filename = None
        headers = {}
        if rest:
            parts = [p.strip() for p in rest.split("\t") if p.strip()]
            if parts and ":" not in parts[0]:
                filename = parts[0]
                parts = parts[1:]
            for part in parts:
                if ":" in part:
                    key, _, value = part.partition(":")
                    key = key.strip()
                    if key:
                        headers[key] = value.strip()
        items.append({
            "url": url,
            "filename": filename,
            "headers": headers,
            "group": group,
            "comment": None,
        })
    return items


def parse_file(path):
    """Parse a batch list from a file. Returns an empty list on error."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return parse_list(fh.read())
    except (IOError, OSError):
        return []


def category_label(category):
    """Human label for a category."""
    return spec.category_label(category)
