"""
Torrents.

A torrent is two things: a *description* of the files (which every
client can read) and a *swarm* of peers that carry the bytes. The
description is the easy half - it is a bencoded dictionary - and it is
enough to show the user what is in the torrent before they commit to
it. The swarm is the hard half, and it needs a real client.

So this module does the first half itself and hands the second half to
one of the standard command-line clients:

- **aria2c** - the best of them; it speaks the BitTorrent protocol
  directly and takes a magnet or a ``.torrent`` file.
- **transmission-cli** - common on desktop Linux.

If none of them is installed, the daemon still reads the description
and tells the user what to install. That is the honest answer: a
download manager that pretends to download a torrent without a client
is lying.

The JSON shapes match the desktop app exactly, so the one web UI
drives both:

    {"id": "t-3", "name": "...", "files": [{"index": 0, "path": "...",
     "length": 123}], "total_size": 456}
"""

import base64
import binascii
import hashlib
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.parse

#: The prefix every torrent job id carries, so the UI can tell a
#: torrent row from a plain download.
ID_PREFIX = "t-"

#: The command-line clients we know how to drive, best first.
BACKENDS = (
    ("aria2c", ["--continue=true", "--summary-interval=1",
                "--console-log-level=warn"]),
    ("transmission-cli", ["--continue", "--no-progress"]),
)


class TorrentError(Exception):
    """A torrent could not be read or handed over."""

    def __init__(self, message, hint=None):
        Exception.__init__(self, message)
        self.message = message
        self.hint = hint


# ------------------------------------------------------------- bencoding

def bdecode(data):
    """
    Decode a bencoded value.

    Bencoding is the format a ``.torrent`` file uses: a byte string is
    ``<length>:<bytes>``, a number is ``i<digits>e``, a list is ``l...e``
    and a dictionary is ``d...e`` with keys sorted as byte strings.

    Returns ``(value, rest)`` so a caller can read several values out
    of one buffer.
    """
    index = 0

    def fail(message):
        raise TorrentError("the torrent file is damaged: " + message)

    def parse_bytes():
        nonlocal index
        colon = data.find(b":", index)
        if colon < 0:
            fail("no length marker")
        try:
            length = int(data[index:colon])
        except ValueError:
            fail("the length is not a number")
        if length < 0:
            fail("negative length")
        start = colon + 1
        end = start + length
        if end > len(data):
            fail("the value runs past the end")
        index = end
        return data[start:end]

    def parse_int():
        nonlocal index
        end = data.find(b"e", index)
        if end < 0:
            fail("unterminated number")
        raw = data[index + 1:end]
        try:
            value = int(raw)
        except ValueError:
            fail("the number is not a number")
        index = end + 1
        return value

    def parse_list():
        nonlocal index
        index += 1
        out = []
        while True:
            if index >= len(data):
                fail("unterminated list")
            if data[index:index + 1] == b"e":
                index += 1
                return out
            out.append(parse_any())

    def parse_dict():
        nonlocal index
        index += 1
        out = {}
        while True:
            if index >= len(data):
                fail("unterminated dictionary")
            if data[index:index + 1] == b"e":
                index += 1
                return out
            key = parse_bytes()
            out[key] = parse_any()

    def parse_any():
        nonlocal index
        if index >= len(data):
            fail("nothing to read")
        char = data[index:index + 1]
        if char == b"i":
            return parse_int()
        if char == b"l":
            return parse_list()
        if char == b"d":
            return parse_dict()
        if char.isdigit():
            return parse_bytes()
        fail("unexpected character %r" % char)

    value = parse_any()
    return value, data[index:]


def bencode(value):
    """Encode a value as bencoded bytes."""
    if isinstance(value, bytes):
        return b"%d:%s" % (len(value), value)
    if isinstance(value, str):
        return bencode(value.encode("utf-8"))
    if isinstance(value, bool):
        return b"i%de" % int(value)
    if isinstance(value, int):
        return b"i%de" % value
    if isinstance(value, (list, tuple)):
        return b"l" + b"".join(bencode(item) for item in value) + b"e"
    if isinstance(value, dict):
        out = b"d"
        for key in sorted(value.keys()):
            out += bencode(key if isinstance(key, bytes)
                           else key.encode("utf-8"))
            out += bencode(value[key])
        return out + b"e"
    raise TorrentError("cannot bencode %r" % type(value))


# -------------------------------------------------------- the description

def _decode_text(value):
    """A bencoded byte string, as text."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def _info_hash(info):
    """The torrent's info hash, hex encoded."""
    return hashlib.sha1(bencode(info)).hexdigest()


def parse_torrent_file(data):
    """
    The file list of a ``.torrent``.

    ``data`` is the raw bytes of the file. Returns a dict with the
    torrent's name, its files and their total size.

    A torrent can hold one big file (``"length"`` in the info
    dictionary) or many (``"files"``, each with its own path and
    length). Both shapes end up as the same list here.
    """
    meta, _ = bdecode(data)
    if not isinstance(meta, dict):
        raise TorrentError("that is not a torrent file")
    info = meta.get(b"info")
    if not isinstance(info, dict):
        raise TorrentError("the torrent has no info dictionary")
    name = _decode_text(info.get(b"name")) or "torrent"
    files = []
    total = 0
    if b"files" in info and isinstance(info[b"files"], list):
        for index, entry in enumerate(info[b"files"]):
            if not isinstance(entry, dict):
                continue
            length = int(entry.get(b"length") or 0)
            parts = [_decode_text(p) for p in (entry.get(b"path") or [])]
            path = "/".join(p for p in parts if p)
            files.append({"index": index, "path": path or name,
                          "length": length})
            total += length
    else:
        length = int(info.get(b"length") or 0)
        files.append({"index": 0, "path": name, "length": length})
        total += length
    if not files:
        raise TorrentError("the torrent holds no files")
    return {
        "name": name,
        "files": files,
        "total_size": total,
        "info_hash": _info_hash(info),
    }


def parse_magnet(magnet):
    """
    The parts of a magnet link we care about.

    Returns a dict with the info hash and the trackers. The file list
    is not in the magnet - it has to be fetched from the swarm - so
    this is only half the answer.
    """
    magnet = (magnet or "").strip()
    if not magnet.lower().startswith("magnet:"):
        raise TorrentError("that is not a magnet link")
    parts = urllib.parse.urlparse(magnet)
    query = urllib.parse.parse_qs(parts.query)
    info_hash = (query.get("xt") or [""])[0]
    if info_hash.lower().startswith("urn:btih:"):
        info_hash = info_hash[len("urn:btih:"):]
    trackers = []
    for tracker in query.get("tr") or []:
        trackers.extend(t for t in tracker.split(",") if t)
    for tracker in query.get("x.pe") or []:
        trackers.extend(t for t in tracker.split(",") if t)
    return {
        "info_hash": info_hash.lower(),
        "name": (query.get("dn") or [""])[0],
        "trackers": trackers,
    }


# ---------------------------------------------------------- the backends

def find_backend():
    """
    The torrent client on this machine, or None.

    Returns a ``(name, arguments)`` pair.
    """
    for name, args in BACKENDS:
        if shutil.which(name):
            return name, list(args)
    return None


def backend_available():
    """True when a torrent client is installed."""
    return find_backend() is not None


def backend_hint():
    """What to tell the user when there is no torrent client."""
    return "Install aria2c or transmission-cli to download torrents."


# ------------------------------------------------------------ the manager

class TorrentManager(object):
    """
    The torrent side of the daemon.

    It reads the description of a torrent, hands the transfer to a
    client, and keeps a little state so the UI can show what is going
    on. The heavy lifting - the peer wire protocol - belongs to the
    client; this class is the bridge.
    """

    def __init__(self, download_dir=None):
        self.download_dir = download_dir or ""
        self._lock = threading.RLock()
        self._next_id = 1
        self._jobs = {}

    def _allocate(self):
        """The next torrent id."""
        with self._lock:
            value = self._next_id
            self._next_id += 1
            return "%s%d" % (ID_PREFIX, value)

    # ---------------------------------------------------------- reading

    def inspect(self, magnet=None, torrent_bytes=None):
        """
        Read a torrent's description.

        Returns the same shape the desktop app returns: the id, the
        name, the files and the total size.

        A ``.torrent`` file carries its own file list, so that is
        answered outright. A magnet does not - the list lives in the
        swarm - so the torrent client is asked for it.
        """
        if torrent_bytes is not None:
            info = parse_torrent_file(torrent_bytes)
            job_id = self._allocate()
            with self._lock:
                self._jobs[job_id] = {
                    "id": job_id,
                    "magnet": None,
                    "torrent_bytes": torrent_bytes,
                    "name": info["name"],
                    "files": info["files"],
                    "total_size": info["total_size"],
                    "info_hash": info["info_hash"],
                    "proc": None,
                    "status": "ready",
                }
            return self.describe(job_id)

        info = parse_magnet(magnet)
        backend = find_backend()
        if backend is None:
            raise TorrentError("no torrent client is installed",
                               backend_hint())
        listing = self._ask_client_for_list(backend, magnet)
        job_id = self._allocate()
        with self._lock:
            self._jobs[job_id] = {
                "id": job_id,
                "magnet": magnet,
                "torrent_bytes": None,
                "name": listing.get("name") or info.get("name") or "torrent",
                "files": listing.get("files") or [],
                "total_size": listing.get("total_size") or 0,
                "info_hash": info["info_hash"],
                "proc": None,
                "status": "ready",
            }
        return self.describe(job_id)

    def _ask_client_for_list(self, backend, magnet):
        """
        Ask the torrent client what is in a magnet.

        aria2c can fetch the metadata and print the file list without
        downloading anything; transmission-cli can list a magnet's
        files the same way.
        """
        name, args = backend
        command = [name] + list(args)
        if name == "aria2c":
            command += ["--dry-run=true", "--bt-metadata-only=true",
                        "--file-allocation=none", "--summary-interval=0",
                        "--console-log-level=warn", magnet]
        else:
            command += ["--show-files", magnet]
        try:
            proc = subprocess.run(command, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, timeout=90)
        except (OSError, subprocess.SubprocessError) as exc:
            raise TorrentError("could not ask %s about the torrent: %s"
                               % (name, exc))
        text = proc.stdout.decode("utf-8", "replace")
        if name == "aria2c":
            return self._parse_aria_listing(text)
        return self._parse_transmission_listing(text)

    def _parse_aria_listing(self, text):
        """aria2c's listing output."""
        files = []
        total = 0
        index = 0
        for line in text.splitlines():
            match = re.match(r"^\(\s*\d+\)\s*(.+?)\s+(\d+)\s*$", line.strip())
            if not match:
                continue
            path = match.group(1)
            length = int(match.group(2))
            files.append({"index": index, "path": path, "length": length})
            total += length
            index += 1
        name = ""
        for line in text.splitlines():
            if "Name" in line and ":" in line:
                name = line.split(":", 1)[1].strip()
                break
        return {"files": files, "total_size": total, "name": name}

    def _parse_transmission_listing(self, text):
        """transmission-cli's ``--show-files`` output."""
        files = []
        total = 0
        index = 0
        for line in text.splitlines():
            parts = line.split()
            if len(parts) < 3:
                continue
            try:
                length = int(parts[1])
            except ValueError:
                continue
            path = " ".join(parts[2:])
            files.append({"index": index, "path": path, "length": length})
            total += length
            index += 1
        return {"files": files, "total_size": total, "name": ""}

    def describe(self, job_id):
        """The job as the UI sees it."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise TorrentError("unknown torrent")
            return {
                "id": job["id"],
                "name": job["name"],
                "files": list(job["files"]),
                "total_size": job["total_size"],
            }

    def select(self, job_id, files=None):
        """
        Choose which files of a torrent to download.

        An empty list means everything.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise TorrentError("unknown torrent")
            wanted = set(int(i) for i in (files or []))
            if wanted:
                job["files"] = [f for f in job["files"]
                                if f["index"] in wanted]
                job["total_size"] = sum(f["length"] for f in job["files"])
        return self.describe(job_id)

    # ---------------------------------------------------------- running

    def start(self, job_id, files=None):
        """
        Hand a torrent to the client and let it run.

        Returns the job row the UI shows.
        """
        backend = find_backend()
        if backend is None:
            raise TorrentError("no torrent client is installed",
                               backend_hint())
        self.select(job_id, files)
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise TorrentError("unknown torrent")
            name, args = backend
            out_dir = os.path.join(self.download_dir, "torrents")
            try:
                os.makedirs(out_dir, exist_ok=True)
            except OSError:
                pass
            command = [name] + list(args)
            if name == "aria2c":
                command += ["--dir=" + out_dir, "--continue=true"]
                if job.get("torrent_bytes"):
                    path = os.path.join(out_dir, job["id"] + ".torrent")
                    try:
                        with open(path, "wb") as fh:
                            fh.write(job["torrent_bytes"])
                    except OSError as exc:
                        raise TorrentError("could not save the torrent: %s"
                                           % exc)
                    command.append(path)
                else:
                    command.append(job["magnet"])
            else:
                command += ["--download-dir=" + out_dir, job["magnet"]]
            try:
                proc = subprocess.Popen(command, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT)
            except OSError as exc:
                raise TorrentError("could not start %s: %s" % (name, exc))
            job["proc"] = proc
            job["status"] = "downloading"
            job["command"] = command
        return self.row(job_id)

    def row(self, job_id):
        """A torrent as a job row, in the web UI's vocabulary."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise TorrentError("unknown torrent")
            proc = job.get("proc")
            if proc is not None and proc.poll() is None:
                status = "running"
            elif proc is not None:
                status = "done" if proc.returncode == 0 else "error"
            else:
                status = "queued"
            return {
                "id": job["id"],
                "url": job.get("magnet") or "",
                "title": job["name"],
                "kind": "torrent",
                "status": status,
                "percent": -1.0,
                "filename": job["name"],
                "path": None,
                "error": None,
                "hint": None,
                "created": time.time(),
                "finished": None,
                "size": job["total_size"],
                "downloaded": 0,
                "category": "other",
                "speed": 0,
                "attempt": 1,
                "attempts": 1,
                "items_done": 0,
                "items_total": len(job["files"]),
                "segments": 0,
                "files": list(job["files"]),
            }

    def rows(self):
        """Every torrent, for the job list."""
        with self._lock:
            ids = list(self._jobs.keys())
        out = []
        for job_id in ids:
            try:
                out.append(self.row(job_id))
            except TorrentError:
                continue
        return out

    def pause(self, job_id):
        """Stop a torrent and let it be resumed later."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise TorrentError("unknown torrent")
            proc = job.get("proc")
            if proc is not None and proc.poll() is None:
                proc.terminate()
            job["status"] = "paused"
        return True

    def discard(self, job_id):
        """Forget a torrent."""
        with self._lock:
            job = self._jobs.pop(job_id, None)
            if job is None:
                return False
            proc = job.get("proc")
            if proc is not None and proc.poll() is None:
                proc.terminate()
        return True

    def stop(self):
        """Stop every torrent we started."""
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            proc = job.get("proc")
            if proc is not None and proc.poll() is None:
                proc.terminate()


def decode_torrent_b64(data_b64):
    """Decode a base64 ``.torrent`` the browser sent us."""
    if not data_b64:
        raise TorrentError("no torrent data")
    try:
        return base64.b64decode(data_b64, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise TorrentError("the torrent data is not valid base64: %s" % exc)
