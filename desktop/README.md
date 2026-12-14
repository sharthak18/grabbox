# GrabBox Desktop (Tauri v2)

GrabBox Desktop packages the shared web interface in a native window and bundles the download engines as sidecar binaries. Users do not need to install Python or yt-dlp separately.

```text
┌──────────────────────────────────────────────────────────────────┐
│ grabbox/web — shared HTML, CSS, and JavaScript interface         │
│   └─ driver: Tauri invoke API in desktop; HTTP fetch in web mode  │
├────────────────────────────────┬─────────────────────────────────┤
│ Tauri (Rust)                   │ Python server (grabbox/)        │
│ launches yt-dlp, ffmpeg, deno  │ HTTP API, LAN mode, CLI support │
└────────────────────────────────┴─────────────────────────────────┘
```

The desktop and Python transports share the retry ladder, diagnostics, direct-file probing, and `~/.grabbox/config.json` settings where applicable.

## Build locally

Install Rust from [rustup.rs](https://rustup.rs) and the [Tauri v2 prerequisites](https://v2.tauri.app/start/prerequisites/) for your operating system. On Ubuntu, the required packages include:

```bash
sudo apt install libwebkit2gtk-4.1-dev libgtk-3-dev \
  libayatana-appindicator3-dev librsvg2-dev patchelf
cargo install tauri-cli --version "^2"
```

Stage the browser extension and sidecar binaries for the target platform, then build:

```bash
mkdir -p desktop/src-tauri/extension
cp -r extension/* desktop/src-tauri/extension/
bash desktop/fetch-sidecars.sh --target x86_64-unknown-linux-gnu

cd desktop/src-tauri
cargo tauri dev
cargo tauri build
```

Replace the target triple with the one for your platform. During development, if no sidecars are staged, the app can use `yt-dlp`, `ffmpeg`, and `deno` from `PATH` where available. Release builds include staged binaries.

## Desktop-specific features

- Native window and operating-system integration, including folder selection, opening or revealing files, and clipboard access.
- yt-dlp self-update through the app's settings.
- Browser extension files bundled with the app for easier installation.

## Continuous integration and releases

`.github/workflows/desktop.yml` compiles the desktop application for Linux, Windows, and both supported macOS architectures on pushes. `.github/workflows/release.yml` builds installers for those platforms, builds Android artifacts, and publishes a GitHub Release when manually dispatched or triggered by a version tag. Release filenames are listed in the repository's [README](../README.md#download).
