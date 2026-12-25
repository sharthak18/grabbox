# GrabBox engine architecture

This document is the blueprint for the shared download engine: the package
layout, where each platform boundary sits, and the core interfaces every
layer agrees on.

It is a proposal that the code follows. When the code and this document
disagree, the code is wrong and this document is the ticket.

## 1. Shape of the system

GrabBox is one engine wearing four coats.

```text
                       ┌──────────────────────────────────────────┐
                       │            shared contract               │
                       │  kinds · states · segments · categories  │
                       │      (grabbox/spec.py  ≡  spec.rs  ≡  Spec.kt) │
                       └──────────────────────────────────────────┘
                            ▲              ▲              ▲
              ┌─────────────┘              │              └──────────────┐
              │                            │                             │
      ┌───────┴────────┐        ┌──────────┴─────────┐        ┌────────┴────────┐
      │  Linux surface │        │  Desktop surface   │        │  Android surface│
      │  CLI + daemon  │        │  Tauri v2 (Rust)   │        │  Kotlin/Compose │
      │  tray, systemd │        │  web UI            │        │  foreground svc │
      └───────┬────────┘        └──────────┬─────────┘        └────────┬────────┘
              │                            │                             │
              └──────────────┬─────────────┴─────────────┬───────────────┘
                             │                           │
                   ┌─────────┴─────────┐        ┌────────┴────────┐
                   │  core engine     │        │  media extractor │
                   │  (the horse)     │        │  (yt-dlp)        │
                   │  range · resume  │        │  formats · subs  │
                   │  segments · queue│        └─────────────────┘
                   └─────────┬─────────┘
                             │
                   ┌─────────┴─────────┐
                   │  persistence      │
                   │  SQLite: jobs,    │
                   │  segments, queues │
                   └───────────────────┘
```

The engine is deliberately boring: it moves bytes and records where it
got to. It does not know what a video is. That job belongs to the
extractor, which is a separate concern with its own failure modes.

### Why the engine is language-neutral by contract, not by code

GrabBox already carries the same download engine three times — `horse.py`,
`horse.rs` and `Horse.kt`. That is duplication, and the honest reason for
it is that the platforms want the engine in their own runtime:

- Linux wants a single static binary with no runtime dependencies, so the
  daemon and CLI cannot depend on a Python or JVM install.
- Android needs the engine inside the app process so a foreground
  service can hold it alive and report progress without a socket.
- The desktop app already ships Rust.

Rather than replace that with a FFI boundary (which would make the Linux
CLI depend on a JNI or C-ABI shim and complicate release packaging), the
shared layer is a **contract**: the same names, the same JSON shapes, the
same state machine, the same resume rules, verified by a test that parses
all three implementations and fails when they drift.

That is what `grabbox/spec.py`, `desktop/src-tauri/src/spec.rs` and
`android/.../work/Spec.kt` are for, and `tests/test_spec.py` enforces it.

### Where a FFI boundary *would* make sense

If the Rust engine grew features that Python could not reasonably
reimplement — for example a full torrent client with DHT — the right move
would be a C ABI in `prism-core` style: a small `extern "C"` surface over
the Rust engine, loaded through `ctypes` on Linux and through the NDK on
Android. The seam to keep in mind is that the Rust crate must not depend
on Tauri, so it can be built for `aarch64-linux-android` and
`x86_64-unknown-linux-gnu` as a plain `cdylib`.

## 2. Package layout

The repository keeps its existing four front ends and grows a shared
engine package under each language.

```text
grabbox/                         Python: server, CLI, daemon, engine
  grabbox/
    spec.py                      the contract (kinds, states, segments)
    engine/                      the shared core engine
      __init__.py
      probe.py                   HEAD / ranged-GET probing
      segments.py                segment math and work-stealing
      transfer.py                the transfer loop (range, resume, backoff)
      limiter.py                 bandwidth limiting
      store.py                   SQLite persistence
      queue.py                   queue manager, priorities, schedules
      categorize.py              file categories and batch URL lists
    horse.py                     legacy engine, kept as the reference impl
    server.py                    HTTP API (loopback) and static UI
    cli.py                       the Linux CLI
    daemon.py                    background daemon + tray
    web/                         the shared web interface
  tests/
    test_engine_segments.py
    test_engine_resume.py
    test_engine_limiter.py
    test_engine_queue.py
    test_engine_categorize.py
    test_testserver.py
  tools/
    testserver.py                the local HTTP server used by tests

desktop/src-tauri/src/           Rust: Tauri desktop
  spec.rs                        the contract, Rust side
  engine/                        the shared core engine, Rust side
    mod.rs
    probe.rs
    segments.rs
    transfer.rs
    limiter.rs
    store.rs
    queue.rs
    categorize.rs
  horse.rs                       legacy engine, kept as the reference impl

android/app/src/main/java/app/grabbox/
  work/                          Kotlin: the shared core engine
    Spec.kt                      the contract, Kotlin side
    engine/
      Probe.kt
      Segments.kt
      Transfer.kt
      Limiter.kt
      Store.kt
      Queue.kt
      Categorize.kt
    Horse.kt                     legacy engine, kept as the reference impl
  service/
    DownloadService.kt           the foreground service
    Notification.kt              progress notification + actions
  ui/
    ...
```

The names match one-for-one across the three languages. When a feature
lands in `segments.rs`, the same feature lands in `segments.py` and
`Segments.kt` in the same change. That is the rule that keeps the three
honest.

## 3. Platform boundaries

The engine never imports platform code. Anything that needs the platform
goes through a small interface the platform layer implements.

| Concern | Engine asks for | Linux provides | Android provides |
|---|---|---|---|
| Where files land | a directory | XDG: `~/Downloads/GrabBox` | SAF tree the user picked |
| Where state lives | a directory | `~/.local/state/grabbox` | app-private files dir |
| Where settings live | a directory | `~/.config/grabbox` | app-private files dir |
| Wake on progress | a callback | a poll on the HTTP API | a foreground notification |
| Long-lived execution | a supervisor | systemd user unit | foreground service |
| Network policy | a predicate | connect to the network | Wi-Fi only / metered rules |
| Open a file | a command | `xdg-open` | `ACTION_VIEW` intent |

The engine's own view of these is narrow:

- **Storage** is "give me a path I can write to, and tell me if you
  cannot". On Android that path comes from SAF, so writes go through a
  content URI and the engine asks the platform layer to open a stream.
- **Network policy** is "may I use the network right now?". The engine
  checks it before starting a segment and before retrying one, so a
  Wi-Fi-only rule pauses a transfer instead of failing it.

## 4. Core interfaces

These are the contracts the three implementations share. The JSON shapes
are the ones the HTTP API returns, so the web UI, the extension and the
Android app all read the same thing.

### 4.1 Probe

```python
probe(url, headers=None) -> dict
```

Answers: what is this URL, how big is it, and can we range it?

```json
{
  "ok": true,
  "url": "https://example.com/big.iso",
  "final_url": "https://cdn.example.com/big.iso",
  "status": 206,
  "method": "range",
  "kind": "archive",
  "filename": "big.iso",
  "size": 104857600,
  "supports_range": true,
  "content_type": "application/octet-stream",
  "etag": "\"abc123\"",
  "last_modified": "Wed, 21 Oct 2026 07:28:00 GMT",
  "accept_ranges": "bytes",
  "error": null
}
```

Rules, identical everywhere:

1. Try `HEAD` first. It is cheap and most servers answer it.
2. If `HEAD` fails with 403, 405 or 501, or the connection drops,
   retry with `GET` and `Range: bytes=0-0`. Read exactly one byte.
3. `supports_range` is true only when the answer was `206` or carried a
   `Content-Range`. A `200` to a ranged request means the server ignored
   the range, and we must not pretend otherwise.
4. `size` comes from `Content-Length`, or from the total in
   `Content-Range` when the server answered `206`.
5. `filename` prefers `Content-Disposition` (including the RFC 5987
   `filename*=` form), then the last path segment, then a guess from the
   content type.
6. A `200` on the range probe means the file is *not* seekable. The
   engine must fall back to a single sequential stream.

### 4.2 Transfer

```python
transfer(job, store, limiter, policy) -> dict
```

The heart of the engine. Given a probed job it:

1. Opens the `.part` file and reads the segment map from the store.
2. Validates the resume: if the stored `etag`/`last_modified` differ from
   what the probe reports now, the remote file changed, so the partial
   data is discarded rather than glued onto a different file.
3. Computes the segment plan from the size and the segment count.
4. Runs workers that claim segments, request `Range: bytes=start-end`,
   and write into the `.part` file at the right offset with `pwrite`.
5. When a worker finishes early it returns its unused range to the pool,
   and a later worker picks it up — work-stealing, so no connection sits
   idle while another one grinds through a slow chunk.
6. On a `4xx`/`5xx` or a dropped connection, retries with exponential
   backoff and jitter. A `416` means the file shrank: the job fails and
   asks for a re-probe.
7. Writes progress through the limiter so the global and per-download
   speed limits are honoured.

Segments are the unit of persistence. Each row is:

```json
{
  "index": 3,
  "start": 31457280,
  "end": 41943039,
  "downloaded": 10485760,
  "status": "running"
}
```

`status` is one of `pending`, `running`, `done`. The sum of
`downloaded` across segments is the byte count already on disk, and
`start + downloaded` is where that segment resumes from.

### 4.3 Store

```python
store.jobs() -> list[dict]
store.segments(job_id) -> list[dict]
store.put_segment(job_id, row) -> None
store.finish(job_id) -> None
```

SQLite, WAL mode, three tables: `jobs`, `segments`, `queues`. The store
is written on every meaningful state change (a segment completed, a job
paused, a retry scheduled), so a crash loses at most the bytes in flight
— which the next resume re-fetches.

The critical property is that the store is the source of truth for
progress, not the in-memory counters. A resume reads the store, asks the
filesystem how much of the `.part` file really exists, and takes the
smaller of the two. That way a crash between "wrote bytes" and "wrote
the database row" costs a re-fetch, never a corrupt file.

### 4.4 Queue

```python
queue.add(job) -> dict
queue.next() -> dict | None
queue.pause(job_id) -> bool
queue.resume(job_id) -> bool
queue.cancel(job_id) -> bool
```

States are exactly: `queued`, `downloading`, `paused`, `completed`,
`failed`. The queue admits jobs while the number of `downloading` jobs is
below the concurrency limit, in priority order (lower number first, then
oldest first). A schedule window can hold the whole queue: outside the
window, nothing starts; inside it, everything may.

### 4.5 Limits and schedules

```python
limiter.global_limit() -> int      # bytes per second, 0 = unlimited
limiter.set_global(kbps) -> None
limiter.set_for(job_id, kbps) -> None
```

The limiter is a token bucket with a per-download bucket over a global
bucket. A download that has no per-download limit draws from the global
bucket only. This is the standard arrangement and it is what makes a
global cap fair: the cap is shared, not multiplied by the number of
active downloads.

Schedules are windows in local time:

```json
{"id": "night", "days": [0, 1, 2, 3, 4], "start": "01:00", "end": "07:00"}
```

A job may name a schedule. Outside the window the job sits `paused` with
the reason "outside schedule"; inside it, it runs.

### 4.6 Categories

```python
categorize.of(path_or_ext) -> str
```

Categories are `archives`, `video`, `audio`, `documents`, `programs`,
`other`. The mapping is by extension, with a fallback on the content type
the probe reported. The category decides the subfolder under the
download root, so `~/Downloads/GrabBox/video/` and
`~/Downloads/GrabBox/archives/` fill themselves.

### 4.7 Capture API

A loopback HTTP API on `127.0.0.1` that a browser extension or a helper
script posts to:

```http
POST /api/capture
Content-Type: application/json

{"url": "https://example.com/file.zip",
 "referrer": "https://example.com/page",
 "cookies": "session=...",
 "user_agent": "Mozilla/5.0 ...",
 "filename": "file.zip",
 "headers": {"X-Custom": "1"}}
```

The response is the created job. Overrides in the request win over the
values derived from the URL, which is what makes "download this exact
request, with my cookies" possible.

## 5. Linux surface

- **CLI** — `grabbox add <url>`, `grabbox list`, `grabbox pause <id>`,
  `grabbox resume <id>`, `grabbox rm <id>`, `grabbox watch`. It talks to
  the daemon over the loopback API, so it works whether or not the daemon
  is running.
- **Daemon** — owns the engine, serves the loopback API, and (when a
  tray is available) shows a tray icon with progress.
- **XDG paths** — `~/.config/grabbox` for settings,
  `~/.local/state/grabbox` for the database, `~/Downloads/GrabBox` for
  downloads. The desktop app's Windows and macOS paths stay as they are.
- **systemd** — a user unit that starts the daemon at login. It is
  optional: the daemon runs fine without it.

## 6. Android surface

- **Foreground service** — every active download runs inside a
  foreground service with a progress notification. The notification has
  Pause, Resume and Cancel actions, so a download survives the app
  being swiped away and the user can act on it from the shade.
- **Storage** — SAF. The user picks a folder once; the engine writes
  through the tree URI. A permission that has been revoked shows a clear
  message instead of a crash.
- **Network rules** — "Wi-Fi only" and "allow metered" options. The
  engine consults them before starting and before retrying, so a
  transfer on cellular waits rather than fails.
- **Share intent** — `ACTION_SEND` with a URL opens the downloader
  directly; `ACTION_VIEW` on a `.torrent` opens the torrent sheet.

## 7. Testing

A local HTTP server (`tools/testserver.py`) that can:

- serve `Range` requests properly, answering `206` with the right slice;
- deliberately ignore `Range` and answer `200` (the non-range fallback);
- drop the connection after N bytes (the retry path);
- throttle to a given number of bytes per second (the limiter path);
- serve a body that changes between requests (the invalid-resume path);
- answer `429` and `503` with `Retry-After` (the backoff path).

The tests use it to prove:

| Test | What it proves |
|---|---|
| `test_engine_segments` | eight segments assemble into a byte-identical file |
| `test_engine_resume` | a paused job resumes after a restart, and a changed `ETag` restarts cleanly |
| `test_engine_limiter` | the observed rate stays under the cap |
| `test_engine_queue` | priority and concurrency limits are honoured |
| `test_engine_categorize` | extensions land in the right category folder |
