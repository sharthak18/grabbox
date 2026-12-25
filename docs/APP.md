# GrabBox installation and usage guide

GrabBox downloads supported HTTP files and content from sites supported by yt-dlp, including playlists. It can be used in four ways:

1. **Desktop application** (Windows, macOS, Linux): a packaged app with its download engines included. See Section 1a.
2. **Browser extension:** detects supported links and offers context-menu and in-page actions. See Section 2.
3. **Android application** (Android 7.0 / API 24 or later): a native app with the engine bundled and Android share support. See Section 4.
4. **Python server and web interface:** the source-based option and backend for supported integrations. See Section 1b.

GrabBox has no cloud account or service that stores users’ download history. It makes network requests to the source websites and services required to resolve, download, or update content.

For details about segmented transfers and resumable downloads, see the [download-engine specification](HORSE.md).

---

## 1a. Desktop application

Download an installer from the [GitHub Releases page](https://github.com/sharthak18/grabbox/releases/latest). Stable asset names are used for the latest release:

| OS | File | Install |
|---|---|---|
| Windows | `GrabBox-Windows-Setup.exe` (or `GrabBox-Windows.msi`) | run it |
| macOS (Apple Silicon) | `GrabBox-macOS-AppleSilicon.dmg` | open, drag GrabBox to Applications |
| macOS (Intel) | `GrabBox-macOS-Intel.dmg` | same |
| Linux | `GrabBox-Linux.AppImage` (no install) or `GrabBox-Linux.deb` | `chmod +x` the AppImage, or `sudo apt install ./GrabBox-Linux.deb` |

(Unreleased CI artifacts are available from **Actions → desktop (Tauri) → Artifacts**. A GitHub account is required, and artifacts expire after 90 days.)

The packaged app includes yt-dlp, ffmpeg, and a JavaScript runtime. GrabBox runs as a single instance; launching it again focuses the existing window.

Typical workflow: paste or share a URL, review the detected content, choose a format and quality, then start the download. The destination folder is configurable in Settings. The feedback control opens an email to **feedit18@gmail.com**.

---

## 1b. Python server and web interface

You need **Python 3**, **yt-dlp**, and (for merging/converting) **ffmpeg**.

```bash
python3 -m pip install -U yt-dlp      # Windows:  py -m pip install -U yt-dlp
# ffmpeg:
#   Windows: winget install Gyan.FFmpeg
#   macOS:   brew install ffmpeg deno
#   Linux:   sudo apt install ffmpeg
#   Android: see section 4
```

Then start the app:

```bash
python3 -m grabbox            # or double-click the launcher below
```

The web interface is available at `http://127.0.0.1:8765`.

| Platform | Launcher |
|---|---|
| Windows | double-click `scripts\grabbox.bat` |
| Linux | `./scripts/grabbox.sh` |
| macOS | double-click `scripts/grabbox.command` |
| Anywhere | `python3 -m grabbox` from the repo root |

Common options include `--dir FOLDER`, `--port 8765`, `--host 0.0.0.0` (to allow access from other devices on the local network), and `--watch-clipboard` (to monitor copied links).

Paste a link to inspect its content type and available formats, select an option, and start the download. The Queue displays progress; Downloads provides file-management actions.

> For HTTP 403 errors and other common failures, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

---

## 2. Browser extension (Chrome, Edge, Brave, and Firefox)

1. Open `chrome://extensions` (or `brave://extensions`, `edge://extensions`).
   Firefox: `about:debugging#/runtime/this-firefox` → Load Temporary Add-on.
2. Enable **Developer mode**.
3. **Load unpacked** → select the `extension/` folder.

After installation, the extension can indicate detected media, provide a context-menu action, and show an in-page dialog for selecting download options. A popup lists detected downloadable items.

The extension requires either the desktop application (Section 1a) or the Python server (Section 1b) to be running on the same computer. It communicates with the local server at `http://127.0.0.1:8765`; the download request then goes to the relevant source website.

### The onboarding tour

The first time the app starts, a short tour walks through what GrabBox does:
paste a link, then add the browser extension, then the queue.

The extension step is a **guided redirect**: its button opens your browser's
own extension page — `chrome://extensions` for Chromium browsers,
`about:debugging#/runtime/this-firefox` for Firefox — so the only thing left
to do is pick the `extension/` folder. GrabBox works out which browser you
use (on Windows it reads the shell's own browser setting), and falls back to
the Chromium page when it cannot tell.

The browser opens in the background, so the tour carries on while it does.
On the plain browser build, where GrabBox cannot open another window — or
where the desktop shell cannot open a page — the button shows the
step-by-step guide instead. The tour steps aside for that guide rather than
sitting behind it.

The tour is remembered per browser profile, so it appears once. To see it
again, clear the `grabbox:tour-done` key in the browser's local storage, or
use **Settings → Add the browser extension**.

---

## 3. Build and release workflows

Three workflows in `.github/workflows/`:

* **release:** Run **Actions → release → Run workflow** and enter a version (for example, `0.2.1`), or push a tag such as `v0.2.1`. The workflow stamps the version into the desktop and Android builds, creates installers, and publishes a GitHub Release with stable filenames and `SHA256SUMS.txt`.
* **desktop (Tauri):** Compiles desktop targets on pushes. Artifacts are available through Actions, require a GitHub account, and expire after 90 days.
* **build:** Builds Android APKs and a single-folder PyInstaller package for each desktop operating system. To build the Python package locally from the repository root:

```bash
pip install pyinstaller yt-dlp
pyinstaller packaging/grabbox.spec --noconfirm     # -> dist/GrabBox/
```

### Changing the logo

Every icon — Android launcher, notification shade, desktop app, browser
extension, web favicon, the logo inside the web app's own header — is generated
from one description of the mark in `tools/brand.py`: an isometric box with a
download arrow cut into the front corner, plus three speed sparks off the
top-right edge. Edit the geometry or palette there, then:

```bash
python3 tools/make_android_icons.py   # mipmaps, adaptive + vector layers
python3 tools/make_app_icon.py        # desktop PNGs, icon.ico, icon.icns
python3 tools/make_icons.py           # extension toolbar icons, both states
python3 tools/make_web_icons.py       # web favicon + the logo in the app header
```

The icon tools use Python without Pillow. Run the relevant generators after changing the brand definition so assets remain consistent. Generated files are marked as generated; edit `brand.py` rather than editing those files directly.

`drawable/ic_stat_grabbox.xml` is intentionally separate from the launcher icon. Android renders notification small icons as monochrome silhouettes; using the launcher foreground asset can produce an incorrect notification icon.

---

## 4. Android application

The native Kotlin application bundles the yt-dlp engine and does not require the Python server or Termux. It requires Android 7.0 (API 24) or later.

1. Download the appropriate APK for your device from the
   [Releases page](https://github.com/sharthak18/grabbox/releases/latest):
   `GrabBox-Android.apk` is intended for most 64-bit phones; `GrabBox-Android-32bit.apk` supports older 32-bit devices; `GrabBox-Android-x86_64.apk` is intended primarily for emulators.
2. Install the APK. Android may ask you to allow the app used to open it to install unknown apps. Only enable this for APKs you trust and obtained from the official release source.
3. Open **GrabBox**. The bundled engine initializes on first launch.

Basic workflow:

- **Share a link with GrabBox** from a supported app. The app opens and inspects the link; choose a format and tap **Download**.
- Alternatively, paste a link into GrabBox and tap **Grab**.
- Audio formats include M4A, MP3, Vorbis, and Opus where supported. Video and audio streams are merged using the bundled ffmpeg when required.

Permissions:

- **Notifications (Android 13 and later):** Requested to show download progress and completion. You can deny this permission; downloads can still run, but notifications will be unavailable.
- **All-files access (Android 11 and later):** The current app requests this special access to write downloads to shared storage. It is a sensitive permission and a Play Store policy risk; see [ANDROID_PLAY_STORE.md](ANDROID_PLAY_STORE.md).
- **Legacy write access:** Requested on older Android versions where required for shared Downloads storage.

The app does not require an account. It sends requests to the sites and services needed to resolve and download content, and to update the bundled downloader.

Settings:

- **Update yt-dlp engine:** Downloads an engine update when one is available. Website changes may require updates to yt-dlp.
- **Download folder:** Selects a preset or custom shared-storage destination.

<details>
<summary><b>Termux installation (advanced)</b></summary>

To run the server-based interface through Termux, for example to access it from another device on your local network:

```bash
bash android/termux-install.sh     # from the repo root
```

The script installs Python, ffmpeg, yt-dlp, and deno, starts the server, and opens the interface. Downloads are saved to `Download/GrabBox` on internal storage.
</details>

---

## 5. Reach it from other devices

```bash
python3 -m grabbox --host 0.0.0.0
```

A phone or tablet on the same Wi-Fi network can then open `http://<your-laptop-ip>:8765`. Use this mode only on a trusted network.

---

## Privacy and lawful use

* GrabBox does not operate a cloud service that stores download history. The app makes network requests to the websites and services needed to resolve, download, or update content.
* Download only content you own or are authorized to retain. Website terms and copyright laws may restrict downloading or keeping other material.
