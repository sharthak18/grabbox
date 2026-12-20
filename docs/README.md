# Documentation index

| Document | Purpose |
|---|---|
| [APP.md](APP.md) | Installation and usage instructions for desktop, browser extension, Android, and the Python server. |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Diagnosis and remedies for common download and Android startup errors. |
| [MANUAL.md](MANUAL.md) | Command-line guide for `ytgrab.py` and `yt-dlp`. |
| [CHEATSHEET.md](CHEATSHEET.md) | Common `yt-dlp` commands and Windows batch-file examples. |
| [HORSE.md](HORSE.md) | Design and behavior of GrabBox's segmented download engine. |
| [ARCHITECTURE.md](ARCHITECTURE.md) | The shared core engine: package layout, platform boundaries, and core interfaces. |
| [LINUX.md](LINUX.md) | The Linux command line, the daemon, XDG paths, and the capture API. |
| [ANDROID_ENGINE.md](ANDROID_ENGINE.md) | The Android foreground service, scoped storage, and the network rules. |
| [TORRENTS.md](TORRENTS.md) | Desktop torrent support, settings, and known limitations. |
| [ANDROID_PLAY_STORE.md](ANDROID_PLAY_STORE.md) | Android Play Store readiness status and pre-release checklist. |
| [RESEARCH.md](RESEARCH.md) | Product research, design references, and the status of the original roadmap. |

## Repository layout

```text
.github/workflows/   Continuous integration and release workflows
android/             Native Android application (Kotlin and Jetpack Compose)
desktop/             Tauri v2 desktop application (Rust)
extension/           Browser extension for Chromium-based browsers and Firefox
grabbox/             Python server, shared engine, CLI and daemon
  grabbox/engine/    The shared core engine (probe, segments, store, queue)
scripts/             Source launchers and command-line tools
packaging/           PyInstaller configuration for portable desktop builds
tools/               Brand assets, version stamping, test server, release utilities
docs/                Product and developer documentation
```
