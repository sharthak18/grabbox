# GrabBox shared spec

One contract, four implementations. The Python server, the Rust desktop
engine, the Kotlin Android app and the browser extension all speak the
shapes below, so the same UI drives all of them.

The canonical machine-readable lists live in `grabbox/spec.py` and are
mirrored in `desktop/src-tauri/src/spec.rs` and
`android/.../work/Spec.kt`. `tests/test_spec.py` checks the three copies
agree, so a rename in one layer cannot silently drift from the others.

---

## 1. Kinds

What a link *is*. Set on a probe result and on a job.

| kind | meaning | typical sources |
|---|---|---|
| `video` | has a video stream | YouTube, reels, shorts, shows, anime |
| `audio` | audio only | songs, podcasts, albums |
| `image` | still picture | photos, artwork, wallpapers |
| `app` | installable software | `.exe`, `.msi`, `.apk`, `.dmg`, `.deb` |
| `archive` | container of files | `.zip`, `.rar`, `.7z`, `.tar` |
| `document` | readable document | `.pdf`, `.epub`, `.txt`, `.csv` |
| `file` | anything else | the catch-all |
| `other` | could not classify | a plain web page |

`other` and `file` are interchangeable to the user; the UI collapses them.
The engine never invents a kind - it reports what it can prove.

## 2. Statuses

A job moves through exactly these. A job is in exactly one at a time.

| status | meaning |
|---|---|
| `queued` | accepted, waiting for a slot |
| `running` | bytes are moving |
| `paused` | stopped on purpose, resumable |
| `done` | finished successfully |
| `error` | failed; `error` and `hint` explain why |
| `canceled` | abandoned by the user |

Torrent rows use the same six plus `seeding` while uploading.

## 3. Qualities

The `quality` string a job carries. `best` always means "no ceiling".

### Video
`best`, `2160`, `1440`, `1080`, `720`, `480`, `360`

### Audio
`best` (keep the original stream, never re-encode), `m4a`, `mp3`, `opus`,
`flac`, `aac`, `wav`, `ogg`

### File
`original` - the file exactly as the server serves it.

The same string means the same thing in every layer. `best` is not a format;
`mp3` is.

## 4. Probe result

`POST /api/probe` and the `grabbox_probe` Tauri command both return:

```json
{
  "ok": true,
  "url": "https://example.com/video",
  "kind": "video",
  "title": "A video",
  "thumb": "https://example.com/thumb.jpg",
  "duration": 213.0,
  "uploader": "Someone",
  "is_playlist": false,
  "playlist_count": 0,
  "formats": [
    {"format_id": "137", "ext": "mp4", "kind": "video", "height": 1080,
     "note": "1080p", "size": 52428800, "vcodec": "avc1", "acodec": "none",
     "abr": null, "tbr": 2500}
  ],
  "entries": [{"title": "Track 1", "url": "https://example.com/t1", "duration": 190.0}],
  "direct": {
    "ok": true, "kind": "archive", "filename": "pack.zip", "size": 10485760,
    "mime": "application/zip", "supports_range": true,
    "etag": "\"abc\"", "last_modified": "Wed, 01 Jan 2025 00:00:00 GMT",
    "url": "https://example.com/pack.zip"
  },
  "archive_entries": [{"name": "a.txt", "size": 10, "compressed": 4}],
  "subtitles": [{"lang": "en", "ext": "vtt", "url": "https://example.com/en.vtt"}],
  "error": null,
  "hint": null,
  "note": null
}
```

`direct` is present only when a plain HTTP probe succeeded; it describes the
bytes themselves rather than the page. `formats` is present only when an
extractor understood the URL.

## 5. Job

A job row, as returned by `GET /api/jobs` and `grabbox_jobs`:

```json
{
  "id": "j1-a1b2c3",
  "url": "https://example.com/v",
  "title": "A video",
  "kind": "video",
  "status": "running",
  "percent": 42.5,
  "speed": 1048576.0,
  "eta": 12.0,
  "filename": "A video.mp4",
  "path": "/home/me/Downloads/GrabBox/A video.mp4",
  "error": null,
  "hint": null,
  "attempt": 1,
  "attempts_total": 5,
  "created": 1735689600.0,
  "finished": null,
  "playlist": false,
  "items_done": 0,
  "items_total": 0,
  "thumb": "https://example.com/thumb.jpg",
  "size": 52428800,
  "direct": null,
  "quality": "1080",
  "directory": null,
  "cookies": null,
  "filename_req": null,
  "downloaded": 22282240,
  "segments": 8,
  "log": ["12:00:01  starting"]
}
```

Field names never change meaning between layers. Where a platform cannot
produce a field (Android has no desktop "open in folder"), it sends `null`
rather than renaming it.

## 6. Endpoints

| method | path | body | returns |
|---|---|---|---|
| GET | `/api/health` | - | engine status, see section 7 |
| POST | `/api/probe` | `{url, cookies?}` | probe result, section 4 |
| POST | `/api/download` | `{url, kind?, quality?, playlist?, dir?, cookies?, filename?, urls?}` | `{job}` or `{jobs}` |
| GET | `/api/jobs` | - | `{jobs: [...]}` |
| POST | `/api/jobs/<id>/cancel` | - | `{ok}` |
| POST | `/api/jobs/<id>/pause` | - | `{ok}` |
| POST | `/api/jobs/<id>/resume` | - | `{ok}` |
| POST | `/api/jobs/<id>/retry` | - | `{ok}` |
| POST | `/api/jobs/clear` | - | `{ok}` |
| GET | `/api/files` | - | `{dir, files}` |
| POST | `/api/files/open` | `{path, action}` | `{ok}` |
| GET | `/api/clipboard` | - | `{item, watching}` |
| GET/POST | `/api/config` | settings | settings dict |

The Tauri commands `grabbox_health`, `grabbox_probe`, `grabbox_download`,
`grabbox_jobs`, `grabbox_cancel`, `grabbox_pause`, `grabbox_resume`,
`grabbox_retry`, `grabbox_clear`, `grabbox_files`, `grabbox_open_file`,
`grabbox_clipboard` and `grabbox_config` mirror these one for one.

## 7. Health

```json
{
  "app": "0.4.0", "platform": "linux", "ytdlp": "2026.08.19",
  "ytdlp_age": 12, "ffmpeg": "/usr/bin/ffmpeg", "js_runtime": "deno",
  "pot_provider": "bgutil", "download_dir": "/home/me/Downloads/GrabBox",
  "problems": [], "update_hint": "python3 -m pip install -U yt-dlp"
}
```

`problems` holds machine-readable slugs: `ytdlp-missing`, `ytdlp-stale`,
`ffmpeg-missing`, `js-missing`.

## 8. Settings

Stored in `~/.grabbox/config.json` (desktop: the same file).

| key | default | meaning |
|---|---|---|
| `download_dir` | `~/Downloads/GrabBox` | where files land |
| `concurrency` | `2` | jobs at once |
| `connections` | `8` | segments per direct download, 1-16 |
| `speed_limit_kbps` | `0` | aggregate cap, 0 = unlimited |
| `turbo` | `true` | segmented direct downloads |
| `cookies_browser` | `""` | chrome / firefox / edge / brave / safari |
| `watch_clipboard` | `false` | grab URLs copied to the clipboard |
| `port` | `8765` | local server port |
| `open_browser` | `true` | open the UI on launch |
| `torrent_download_kbps` | `0` | torrent cap |
| `torrent_upload_kbps` | `0` | seeding cap |
| `torrent_seed_when_done` | `false` | keep seeding after completion |

## 9. The rules that keep the layers honest

1. **One meaning per field.** A field means the same thing in Python, Rust,
   Kotlin and JS. Renaming one is a breaking change to all four.
2. **Null, never absent.** A field a platform cannot fill is `null`.
3. **The UI is the only formatter.** Layers send raw numbers (bytes, seconds);
   the UI turns them into "1.2 GB" and "3:20".
4. **Errors carry a hint.** Any failure a user could act on sets `hint` to
   one plain sentence. `diagnose()` in the Python core and `Engine.diagnose`
   in Kotlin exist for exactly this.
5. **Kinds are proved, not guessed.** If nothing proves what a URL is, the
   kind is `other` and the UI says "File".
