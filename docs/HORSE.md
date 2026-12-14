# GrabBox download engine: design and behavior

This document describes GrabBox's direct-file transfer engine and its integration with yt-dlp across the Python server, Tauri desktop application, and Android application. The design draws on established download-manager patterns, including segmented transfers and resumable queues. GrabBox does not use IDM source code or artwork; see [`NOTICE.md`](../NOTICE.md) for implementation credits and design references.

## 1. Segmented downloads

| Capability | Scope | Behavior |
|---|---|---|
| Multiple connections | Direct files in Python, Tauri, and Android | Up to 16 connections request byte ranges and write to a preallocated partial file. The configured limit defaults to 8. Servers without reliable range support fall back to a single stream. If the native direct-file path cannot handle a URL, yt-dlp is used where applicable. |
| Work stealing | Direct files | Segmentation is dynamic. An idle connection claims unassigned work or splits a segment with a longer estimated completion time. The algorithm is based on the work-stealing design credited to DownloadCraft in [`NOTICE.md`](../NOTICE.md). |
| Response validation | Direct files | The engine validates content and range responses before writing them. It rejects HTML error pages and invalid `Content-Range` responses rather than saving them as media or writing bytes at an incorrect offset. |
| Expired-link refresh | Direct files | If a signed URL expires during a transfer, the engine can resolve the original URL again, compare file identity using size and validators such as ETag or Last-Modified, and continue the saved segment map. Up to two refresh attempts are supported. |
| Connection recovery | Direct files | An inactive connection can be reopened after a timeout. HTTP 429 and 503 responses trigger backoff and reduce the active-connection limit. |
| Remote ZIP inspection | Probing | The engine can inspect a ZIP central directory with one or two range requests. ZIP64 and multi-disk archives are not supported by this fast-inspection path. |
| Concurrent media fragments | yt-dlp downloads | yt-dlp receives concurrent-fragment and HTTP chunk-size options for supported HLS/DASH formats. Actual behavior depends on the extractor and source server. |
| Retry backoff | yt-dlp downloads | Transient failures use retries with exponential backoff to avoid repeatedly overloading a rate-limited service. |

### Benchmark results

In a local test server configured to throttle each connection independently, the Python benchmark completed a test file in 3.97 seconds with one connection and 1.29 seconds with six connections (about 3.1× faster). A work-stealing test with one slow connection completed in approximately six seconds; the fixed-split comparison took at least 26 seconds. These are controlled test results, not a guarantee of the same speed on public networks.

Run the benchmark with:

```bash
python3 -m unittest tests.test_horse -v
```

### Settings

Shared configuration is stored in `~/.grabbox/config.json` for desktop and Python builds. Android stores preferences locally.

- `connections`: per-file connections or concurrent fragments, from 1 to 16; default 8.
- `speed_limit_kbps`: optional rate limit; `0` means unlimited.
- `turbo`: enables the segmented direct-file path; enabled by default.
- `concurrency`: number of download jobs allowed to run at once.

## 2. Pause, resume, and queue persistence

- **Pause and resume:** yt-dlp retains its partial-download files. The direct-file engine stores a segment map in `<file>.horse.json`, guarded by file size and validators such as ETag or Last-Modified. If the source file changes, the engine restarts rather than combining bytes from different versions.
- **Retry:** A retry resumes a partial download when the engine can validate it; otherwise, it starts a new transfer.
- **Persistent queue:** Job state is saved to `jobs.json` (beside the configuration for desktop/Python, and in application storage on Android). Jobs that were active when the app stopped are restored as paused; they do not resume without user action.
- **Android concurrency:** The Android service runs at most two downloads simultaneously. Additional jobs wait for a slot.

## 3. Batch links

The desktop and web interfaces can enqueue multiple links with shared defaults. `POST /api/download` accepts a `{"urls": [...]}` payload. Playlists and individual links continue to use the probe-and-select workflow.

## 4. Android in-app browser

The Android application includes a Browse tab implemented with WebView. It can detect selected media requests and inspect the page's active `<video>` element. A Grab control sends the selected URL through the normal probe, format-selection, and queue flow. Detection depends on the page and source; it does not guarantee that protected or unsupported media can be downloaded.

## 5. Verification

Run the Python test suite and local application with:

```bash
python3 -m unittest discover -s tests -v
python3 -m grabbox
```

CI compiles the Rust and Kotlin implementations. The Python engine has the broader automated test coverage and serves as the behavioral reference. Matching settings and queue concepts do not mean every platform has identical implementation details or can resume the same partial files across engines.
