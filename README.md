<h1 align="center">GrabBox</h1>

<p align="center">
  <b>Paste a link. Choose a format. Download.</b><br>
  Download videos, audio, playlists, and other supported media from YouTube and sites supported by yt-dlp.<br>
  Prebuilt desktop and Android apps include their download engines.
</p>

<p align="center">
  <a href="https://github.com/sharthak18/grabbox/releases/latest/download/GrabBox-Windows-Setup.exe"><img alt="Download for Windows" src="https://img.shields.io/badge/Windows-Download-0078D6?style=for-the-badge&logoColor=white&logo=data%3Aimage%2Fsvg%2Bxml%3Bbase64%2CPHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCI%2BPHBhdGggZmlsbD0iI2ZmZiIgZD0iTTAgMGgxMXYxMUgwem0xMyAwaDExdjExSDEzek0wIDEzaDExdjExSDB6bTEzIDBoMTF2MTFIMTN6Ii8%2BPC9zdmc%2B"></a>
  &nbsp;
  <a href="https://github.com/sharthak18/grabbox/releases/latest/download/GrabBox-macOS-AppleSilicon.dmg"><img alt="Download for macOS" src="https://img.shields.io/badge/macOS-Download-000000?style=for-the-badge&logo=apple&logoColor=white"></a>
  &nbsp;
  <a href="https://github.com/sharthak18/grabbox/releases/latest/download/GrabBox-Linux.AppImage"><img alt="Download for Linux" src="https://img.shields.io/badge/Linux-Download-FCC624?style=for-the-badge&logo=linux&logoColor=black"></a>
  &nbsp;
  <a href="https://github.com/sharthak18/grabbox/releases/latest/download/GrabBox-Android.apk"><img alt="Download for Android" src="https://img.shields.io/badge/Android-Download-3DDC84?style=for-the-badge&logo=android&logoColor=black"></a>
</p>

<p align="center">
  <a href="https://github.com/sharthak18/grabbox/releases/latest"><img alt="Latest version" src="https://img.shields.io/github/v/release/sharthak18/grabbox?label=latest&style=flat-square"></a>
  <img alt="Downloads" src="https://img.shields.io/github/downloads/sharthak18/grabbox/total?style=flat-square">
  <a href="https://github.com/sharthak18/grabbox/releases"><img alt="All releases" src="https://img.shields.io/badge/all%20downloads-Releases%20page-555?style=flat-square"></a>
</p>

---

## Download

All published installers are available from the **[Releases page](https://github.com/sharthak18/grabbox/releases/latest)**.
The links below point to the latest GitHub release.

| Your device | Download | Notes |
|---|---|---|
| **Windows** 10 / 11 | [GrabBox-Windows-Setup.exe](https://github.com/sharthak18/grabbox/releases/latest/download/GrabBox-Windows-Setup.exe) | Prefer an MSI? [GrabBox-Windows.msi](https://github.com/sharthak18/grabbox/releases/latest/download/GrabBox-Windows.msi) |
| **Mac** — Apple Silicon (M1 · M2 · M3 · M4) | [GrabBox-macOS-AppleSilicon.dmg](https://github.com/sharthak18/grabbox/releases/latest/download/GrabBox-macOS-AppleSilicon.dmg) | Any Mac sold since late 2020 |
| **Mac** — Intel | [GrabBox-macOS-Intel.dmg](https://github.com/sharthak18/grabbox/releases/latest/download/GrabBox-macOS-Intel.dmg) | Check Apple menu → *About This Mac* → *Chip* |
| **Linux** | [GrabBox-Linux.AppImage](https://github.com/sharthak18/grabbox/releases/latest/download/GrabBox-Linux.AppImage) | No install needed. Ubuntu / Debian / Mint can use the [.deb](https://github.com/sharthak18/grabbox/releases/latest/download/GrabBox-Linux.deb) instead |
| **Android** 7.0 or newer | [GrabBox-Android.apk](https://github.com/sharthak18/grabbox/releases/latest/download/GrabBox-Android.apk) | Very old 32-bit phone? [GrabBox-Android-32bit.apk](https://github.com/sharthak18/grabbox/releases/latest/download/GrabBox-Android-32bit.apk) |

**yt-dlp, ffmpeg, and a JavaScript runtime are bundled** in the prebuilt apps. The source-based Python installation has separate prerequisites.
Use *Settings → Update yt-dlp* to update the bundled downloader when supported by your app build.

### First launch

Some distributed builds are not code-signed. Your operating system may display a security warning during installation:

* **Windows:** If SmartScreen displays “Windows protected your PC,” verify that the installer came from the official Releases page before choosing **More info → Run anyway**.
* **macOS:** If Gatekeeper blocks the app, verify the download source, then use **System Settings → Privacy & Security → Open Anyway** if you choose to proceed.
* **Android:** Sideloading requires permission for the app used to open the APK. Enable this only if you intentionally obtained the APK from the official Releases page.
* **Linux:** Make the AppImage executable (`chmod +x GrabBox-Linux.AppImage`, or use the file manager’s permissions dialog).

## How to use it

1. **Open GrabBox** and **paste a link** — a video, a song, a playlist, an album.
   On Android you can also use **Share → GrabBox** from YouTube or your browser.
2. GrabBox reads the link and shows what it is. **Pick what you want**: video (MP4), or audio as
   MP3 / M4A / Opus / FLAC, and the quality. Rename it if you like.
3. Select **Download**. Progress appears in the queue. The destination is configurable in Settings. Supported audio downloads can include metadata and cover art.

Playlists work the same way — paste the playlist link and every track is numbered in order.

## Features

<details>
<summary><b>Torrents</b> — magnet links and .torrent files in the same queue</summary>

Paste a `magnet:` link into the grab bar or choose a `.torrent` file. Desktop torrent jobs appear in the shared queue with pause, resume, retry, speed, and progress controls. Session state persists across restarts. **Clear finished** removes completed rows but does not delete downloaded files.

*Desktop only* (powered by [librqbit](https://github.com/ikatson/rqbit), Apache-2.0). The Python server and Android app do not currently support torrents. Details: [docs/TORRENTS.md](docs/TORRENTS.md).
</details>

<details>
<summary><b>Browser extension</b> — download from the page you are on</summary>

The extension detects supported media and links, provides a context-menu action, and offers a hover control on selected elements. It sends links to the desktop app, which must be installed and running.

In the desktop app open *Settings → Add the browser extension*; it shows the folder to
load. Or manually: `chrome://extensions` → *Developer mode* → *Load unpacked* → the
`extension/` folder of this repo. Firefox: `about:debugging#/runtime/this-firefox` →
*Load Temporary Add-on*. Details in [docs/APP.md](docs/APP.md#2-browser-extension-chrome-edge-brave-and-firefox).
</details>

<details>
<summary><b>Run it from source</b> — Python, no installer</summary>

```bash
python3 -m pip install -U yt-dlp        # plus ffmpeg from your package manager
python3 -m grabbox                      # opens the same UI in your browser
```

`python3 -m grabbox --host 0.0.0.0` makes the server reachable by devices on your local network. Use this only on a trusted network. Double-click launchers for Windows / macOS / Linux are in
[`scripts/`](scripts/). Full guide: [docs/APP.md](docs/APP.md).
</details>

<details>
<summary><b>Terminal tools</b> — <code>ytgrab.py</code> menu and raw <code>yt-dlp</code> commands</summary>

`python3 scripts/ytgrab.py` provides a terminal interface that checks dependencies and retries selected YouTube errors. The original step-by-step `yt-dlp` guide is available in **[docs/MANUAL.md](docs/MANUAL.md)**; common commands are collected in
[docs/CHEATSHEET.md](docs/CHEATSHEET.md).
</details>

<details>
<summary><b>For developers</b> — building it yourself</summary>

* Desktop app: [desktop/README.md](desktop/README.md) (Tauri v2, Rust).
* Android app: `android/` (Kotlin + Jetpack Compose, `gradle assembleDebug`).
* Why it is built the way it is: [docs/RESEARCH.md](docs/RESEARCH.md).
* Repo layout: [docs/README.md](docs/README.md).
* Cutting a release: **Actions → release → Run workflow** → type a version such as `0.2.1`.
  CI builds every installer, stamps the version into them, and publishes a GitHub Release
  with the file names used on this page. Pushing a tag `v0.2.1` does the same.
</details>

## Troubleshooting and support

* **`HTTP Error 403: Forbidden`** on YouTube almost always means the engine is outdated:
  *Settings → Update yt-dlp*, then retry. GrabBox also retries other player clients on its own.
* Every other error, explained in plain English: **[docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)**.
* Need help or have a suggestion? Email **feedit18@gmail.com** or use the in-app feedback button.

## Privacy & legality

GrabBox does not operate a service that receives your download history. The app does make network requests to the sites and services needed to resolve, download, or update content. Use it only for content you own or are authorized to download. Site terms and copyright laws may restrict downloading or retaining other material.
