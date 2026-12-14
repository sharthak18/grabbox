# Product and interface research

**Research snapshot:** September 2026. This document records the design references and decisions that informed GrabBox. It is not a live roadmap; use the current README and issue/PR state for current capabilities. No source code or artwork was copied from the interface references listed here.

## Decisions recorded on 2026-09-25

1. **Desktop:** Use Tauri v2 with a Rust backend and bundled yt-dlp, ffmpeg, and deno sidecars. Build native installers through GitHub Actions.
2. **Android:** Build a native Kotlin application with Jetpack Compose and Material 3. Bundle the yt-dlp engine, provide Android share-sheet support, and keep the Termux script as an alternative for technical users.
3. **Shared web interface:** Keep the HTML/CSS/JavaScript interface usable through both the Tauri desktop driver and Python HTTP server.
4. **Python server:** Retain it for source-based use, local-network access, and integrations that need the HTTP API.

These choices superseded earlier exploration of pywebview and a server-dependent Android WebView application.

## Current implementation status

| Component | Current implementation | Remaining limitations |
|---|---|---|
| Shared web interface | Used by the Python server and Tauri desktop app; includes download queue, settings, and file views. | Browser-based mode does not include the desktop torrent engine. |
| Desktop application | Native Tauri v2 app with platform installers, bundled engine binaries, and browser-extension integration. | Installers are not runtime-tested on every supported operating system in this environment. |
| Browser extension | Context-menu and in-page actions can hand supported links to the desktop app. | Requires the local desktop app/server; it is not a standalone downloader. |
| Android application | Native Kotlin/Compose app with bundled yt-dlp engine, share support, in-app browser, queue, and download settings. | Google Play release preparation remains incomplete; see [ANDROID_PLAY_STORE.md](ANDROID_PLAY_STORE.md). |
| Download engines | Direct-file segmentation, resumable jobs, retry handling, and yt-dlp integration across supported clients. | Website extraction can change as source sites and yt-dlp change. |
| Torrents | Desktop-only support using librqbit. | No Python-server or Android torrent engine. See [TORRENTS.md](TORRENTS.md). |

## Projects reviewed

These projects informed product research. The notes below describe observed product patterns, not code reuse or affiliation.

### Seal (Android)

[Seal](https://github.com/JunkFood02/Seal) is a native yt-dlp client built on `youtubedl-android`. The research focused on its share-sheet workflow, saved defaults, bundled engine, and in-app updater. Its feature set and implementation may change independently of GrabBox.

### YTDLnis (Android)

[YTDLnis](https://github.com/deniscerri/ytdlnis) demonstrates a richer Android interface, including format selection, scheduling, and batch-oriented workflows.

### Stacher (desktop)

[Stacher](https://stacher.io/) is a desktop yt-dlp client. Research focused on the desktop wrapper pattern and engine updates.

### Parabolic (desktop)

[Parabolic](https://github.com/NickvisionApps/Parabolic) demonstrates a focused paste–select–download workflow and bundled dependencies.

### VidBee (desktop)

VidBee was reviewed for its queue, playlist, and history patterns in a packaged desktop application.

### Internet Download Manager

IDM was consulted as a reference for download-manager interaction patterns, including media detection, context menus, and a compact download-options dialog. GrabBox implements its own behavior and code; it does not include IDM source code, artwork, or assets and does not claim full feature parity.

## Product principles

1. **Keep the primary task short.** Users should be able to paste or share a link, review options, and start a download without navigating a complex settings flow.
2. **Use understandable format labels.** Prefer labels such as “Best,” “1080p,” or “M4A” over internal format identifiers. Keep advanced controls separate from the common flow.
3. **Bundle dependencies for release builds.** Packaged applications should avoid requiring users to install a separate runtime where licensing and distribution terms allow it.
4. **Make errors actionable.** Explain likely causes and recommended next steps; retain diagnostics for cases the app cannot resolve automatically.
5. **Show useful progress.** Present progress and state in the queue and use platform notifications where permission is granted.
6. **Reuse behavior across clients where practical.** Keep the Python server and shared interface available, while respecting the integration needs of desktop and Android clients.
7. **Follow platform conventions.** Use native dialogs and notifications on desktop, and Android-compatible navigation, permissions, and storage APIs on mobile.

## Architecture options considered

The initial desktop evaluation compared pywebview, Tauri, Electron, and Qt. Tauri v2 was selected and implemented because it provides a native shell and a compact Rust integration while retaining the shared web interface. The comparison is historical; it is not a recommendation to replace the current desktop architecture.

The Android evaluation compared a Termux/server workflow with a self-contained native app. GrabBox now ships a native Compose application and retains the Termux script as an optional source-based workflow. Minimum supported Android version is API 24 (Android 7), based on the bundled engine dependency.

## Future product work

Potential improvements include localization, additional Android queue controls, broader device testing, signed Play distribution, and improved accessibility. Prioritize them based on user feedback, platform requirements, and project capacity. Android publication prerequisites and known policy risks are tracked in [ANDROID_PLAY_STORE.md](ANDROID_PLAY_STORE.md).
