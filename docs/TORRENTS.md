# Torrent support

GrabBox Desktop accepts magnet links and `.torrent` files and presents torrent jobs in the shared download queue. The Python server shares the same inspection API, so the browser UI can show a torrent's file list there too.

## Supported behavior

- **Magnet links and `.torrent` files:** `.torrent` files are limited to 64 MiB. Adding a magnet resolves metadata and creates a paused torrent. The file-selection sheet lists names and sizes; downloading starts only after the user confirms. Canceling the sheet removes the paused inspection torrent.
- **File selection:** The engine inspects the torrent while paused. On confirmation, it applies the selected file indices and resumes the torrent.
- **Shared queue controls:** Torrent jobs use the same queue and expose pause, resume, retry, speed, progress, and status information.
- **Session persistence:** librqbit stores session state and fast-resume data under `~/.grabbox/torrents/`. GrabBox initializes the torrent session lazily; users who do not use torrents do not start a torrent session or its network services.
- **Global speed limits:** Settings → Torrents provides session-wide download and upload limits. Limits apply to all torrents and take effect live as well as when the session starts.
- **Seeding policy:** By default, completed torrents are paused to stop seeding. The optional “Keep seeding after a torrent finishes” setting changes this behavior for the session. Files are not removed by the seeding policy. This setting is global, not per torrent.
- **Per-file progress:** Multi-file torrents expose a file list with each file's size and bytes received.
- **Cancel and cleanup:** Cancel pauses a torrent and marks its queue row. “Clear finished” removes completed or canceled rows from the queue; it does not delete downloaded files.
- **Networking:** DHT is enabled when the torrent session starts. The engine uses an ephemeral TCP listening port; UPnP is not enabled by default.
- **Python server:** `grabbox/engine/torrent.py` reads `.torrent` files (bencode and the info dictionary) in pure Python and resolves magnets through the metadata extension over HTTP. It serves the same `inspect` / `select` / `discard` shape the web UI expects, so the browser build can show the file picker. The actual transfer is delegated to an external client — `aria2c`, `transmission-cli` or `qbittorrent` — when one is on the path.

## Not currently supported

- The Android application has no torrent engine. Its interfaces indicate that torrents require the desktop app.
- The Python server's torrent transfer needs an external BitTorrent client to be installed. Without one, inspection still works (the file list is shown) and starting a transfer reports that honestly rather than failing silently.
- Bandwidth limits are session-wide; per-torrent limits and per-torrent ratio/seed controls are not available.
- RSS-based torrent automation and debrid-service integration are not implemented.
- rqbit uses sequential download behavior by default; GrabBox does not expose a separate sequential-mode switch.

## Engine and licensing

GrabBox uses `librqbit`, the Apache-2.0-licensed Rust BitTorrent library from [ikatson/rqbit](https://github.com/ikatson/rqbit). The integration uses its public API. See [`NOTICE.md`](../NOTICE.md) for third-party notices. Mister Download Manager was consulted for feature research only; no MDM code or artwork is included.

## Architecture overview

```text
magnet link ───────► grabbox_torrent_inspect ────────────────┐
.torrent selection ─► inspect_file (base64 input) ───────────┤
                                                             ▼
                                Paused torrent and file list
                                                             │
                 Confirm ─► select files and unpause         │
                 Cancel  ─► discard paused inspection torrent
                                                             ▼
                          TorrentManager (torrent.rs)
                          ├─ lazily initialized librqbit session
                          ├─ fast-resume and JSON persistence
                          └─ ~/.grabbox/torrents/session
                                                             │
                              grabbox_jobs ◄─ merged snapshot
                              job ID: bt-<n>
                                                             │
                              pause / resume / cancel ───────┘
```

Torrent job records include `kind: "torrent"`, a status (`running`, `done`, `paused`, `queued`, `canceled`, or `error`), `upload_speed`, and—when the torrent has multiple files—`files: [{path, length, have}]`. A canceled torrent is paused in the engine and represented by a queue-row tombstone; Retry resumes it. Completed torrents retain `done` status when the seeding policy pauses them, because the engine still reports them as finished.
