# Third-party notices and design acknowledgements

GrabBox is distributed under the MIT License; see [`LICENSE`](LICENSE). The project uses and references the following third-party work. This file records both implementation dependencies and design references; those categories are distinct.

## DownloadCraft (MIT)

- Project: <https://github.com/hungry-detective/downloadcraft>
- License: MIT; Copyright © 2026 hungry-detective.
- Use: The Python direct-download engine adapts the work-stealing segmentation design from `crates/downloadcraft-engine/src/segments.rs`. GrabBox reimplements the algorithm in `grabbox/horse.py` (`_download_segmented`). A free connection can claim unassigned work or split a segment with a longer estimated completion time, using measured connection speeds. The retry behavior also follows the general approach of backing off after HTTP 429 and 503 responses.
- Verification: `tests/test_horse.py::test_work_stealing_beats_the_slow_first_connection` exercises the slow-connection case.

We thank the DownloadCraft author for publishing a clear implementation.

## User-interface design references

The desktop and web interface redesign was informed by studying the following projects. GrabBox's interface code was written for its own driver layer; no source code or artwork from these projects was copied.

- **Motrix Next** (<https://github.com/AnInsomniacy/motrix-next>, MIT): sidebar navigation, task cards, preference sections, and Material 3 color use.
- **AB Download Manager** (<https://github.com/amir1376/ab-download-manager>, Apache-2.0): status categories and actionable download rows.
- **Gopeed** (<https://github.com/GopeedLab/gopeed>, GPL-3.0): a persistent link-entry workflow. This project was used as a design reference only; no GPL code was copied.
- **Rayburst** (<https://github.com/AnInsomniacy/rayburst>, MIT): speed-oriented status presentation.

These references are acknowledgements of design research, not dependencies or claims of affiliation.

## Torrent engine: librqbit (Apache-2.0)

- Project: <https://github.com/ikatson/rqbit>; crate: `librqbit`.
- License: Apache-2.0; Copyright © 2021 Igor Katson.
- Use: `librqbit` is the BitTorrent engine in `desktop/src-tauri/src/torrent.rs`. GrabBox uses its public API for session persistence, DHT, fast resume, and peer connections. GrabBox's integration and interface are separate project code.

Mister Download Manager (GPL-3.0) was reviewed for feature research only. No MDM code or artwork is used in GrabBox. GrabBox's IDM-inspired behaviors were independently implemented; this does not imply feature parity with Internet Download Manager.
