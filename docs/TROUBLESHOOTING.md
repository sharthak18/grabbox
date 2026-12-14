# Troubleshooting guide

## `ERROR: unable to download video data: HTTP Error 403: Forbidden`

This section describes a common YouTube extraction failure. The sample output below is illustrative:

```
WARNING: Your yt-dlp version (2026.03.13) is older than 90 days!
[youtube] OfS1jFck8YQ: Downloading webpage
[youtube] OfS1jFck8YQ: Downloading android vr player API JSON
[info] OfS1jFck8YQ: Downloading 1 format(s): 251
ERROR: unable to download video data: HTTP Error 403: Forbidden
```

### Likely cause

The example points to two possible contributing factors:

1. **The installed yt-dlp version is outdated.** The example uses `2026.03.13`; yt-dlp releases change over time, so check the project’s current release before troubleshooting further.
2. **The selected YouTube player client may be rejected.** The line `Downloading android vr player API JSON` indicates that yt-dlp selected the `android_vr` player client. Source-side behavior and client availability can change. This issue was reported as
   [yt-dlp issue #17456](https://github.com/yt-dlp/yt-dlp/issues/17456) and
   addressed by removing `android_vr` from the default clients in
   [PR #17461](https://github.com/yt-dlp/yt-dlp/pull/17461), which shipped in
   release **2026.08.19**, whose release notes state: *“youtube: Remove `android_vr` from default clients.”*

The documented defaults changed in that release. This may resolve the specific failure, but it does not guarantee that every URL will work; source-site behavior changes over time.

### Step 1 — update yt-dlp

If the warning indicates that yt-dlp was installed with pip, update it with:

```bash
python -m pip install -U yt-dlp        # Windows: py -m pip install -U yt-dlp
yt-dlp --version                       # confirm the installed version
```

If you installed the standalone `yt-dlp.exe` instead, use its own updater:

```bash
yt-dlp -U
```

If your operating system reports `externally-managed-environment`, avoid overriding the system Python environment. Use a virtual environment or install yt-dlp with pipx, for example:

```bash
python -m pip install --user pipx
python -m pipx install yt-dlp
```

Package-manager versions may lag behind upstream releases. If the reported version does not change after updating, check which executable is first on `PATH`.

`ytgrab.py` can perform this update. Select **u** in its menu, or run
`python3 scripts/ytgrab.py --update`.

### Step 2 — install or configure a JavaScript runtime

yt-dlp may use a JavaScript runtime to support some YouTube extraction paths. If it reports that no supported runtime is available, install a supported runtime such as deno or configure an installed runtime.

```bash
# Windows (PowerShell)
irm https://deno.land/install.ps1 | iex
# macOS
brew install deno
# Linux / macOS
curl -fsSL https://deno.land/install.sh | sh
```

If you already have **node** or **bun**, configure yt-dlp to use it. `ytgrab.py` detects supported runtimes and can pass the appropriate option:

```bash
yt-dlp --js-runtimes node:/usr/bin/node "URL"
```

### Step 3 — check player-client and PO-token requirements

Some YouTube extraction paths may require a **PO token** (proof-of-origin token). Missing or invalid tokens can limit available formats or cause HTTP errors. Client support and token requirements change frequently. The following are diagnostic examples, not guaranteed fixes:

```bash
# 1. Try the TV client; availability and authentication requirements can vary.
yt-dlp --extractor-args "youtube:player_client=tv" -f "bv*+ba/b" "URL"
# 2. Try removing android_vr and adding web_safari. Do not add "default," here;
#    a leading "-name" removes that client from the default set.
yt-dlp --extractor-args "youtube:player_client=-android_vr,web_safari" "URL"
# 3. Test an embedded/web/TV combination if appropriate for the installed version.
yt-dlp --extractor-args "youtube:player_client=web_embedded,web,tv" "URL"
```

In the client-list syntax shown above, a leading hyphen removes a client from the default set. Refer to the documentation for the installed yt-dlp version before using extractor arguments; valid client names and syntax can change.

A PO-token provider may be required for some web-client formats. GrabBox packages `bgutil-ytdlp-pot-provider` in supported builds; provider behavior and source-site requirements may change. The command examples above are manual diagnostics and do not necessarily match GrabBox’s internal retry sequence.

This sample client list was checked against yt-dlp 2026.08.19 and may be outdated:
`tv, tv_downgraded, tv_simply, web, web_safari, web_embedded, web_music,
web_creator, mweb, android, android_vr, ios, visionos`.

> Some older guides refer to `player_client=default,-android_sdkless`. Verify client names against your installed yt-dlp version; unsupported clients may be ignored or reported as warnings.

`ytgrab.py` retries selected client combinations and may also try IPv4. Its behavior can change with future releases.

### Step 4 — use browser cookies when authentication is required

Some age-restricted, members-only, or session-gated content requires an authenticated browser session:

```bash
yt-dlp --cookies-from-browser chrome  "URL"   # or firefox / edge / brave / safari
```

Close the browser before cookie extraction if the browser database is locked. Confirm that the content is accessible in that browser. In `ytgrab.py`, this is menu option **c**.

### Step 5 — allow yt-dlp to select a format

If an error occurs only for a forced format, allow yt-dlp to choose an available format or inspect the formats first:

```bash
yt-dlp -F "URL"        # list formats
yt-dlp    "URL"        # no -f: let yt-dlp pick
```

### Step 6 — check network conditions

If a download works over a mobile hotspot but not over Wi-Fi, the network route or public IP may be contributing:

```bash
yt-dlp -4 "URL"        # force IPv4
```

Temporarily disable a VPN or proxy if appropriate, or wait before retrying. HTTP 429 means the service is rate-limiting requests; repeated retries may make the limit last longer.

### Still broken?

For a persistent yt-dlp extraction issue, collect a verbose log and consult the upstream issue tracker:

```bash
yt-dlp -vU "URL"
```

Paste the whole output into <https://github.com/yt-dlp/yt-dlp/issues>.
A nightly build may contain a fix before it reaches a stable release, but it can be less stable. Use it only if you understand the trade-off.

---

## Other common errors

| Message | Cause | Fix |
|---|---|---|
| `'yt-dlp' is not recognized` / `command not found` | Not on PATH | `pip install -U yt-dlp`, or run `python -m yt_dlp` |
| `ffmpeg not found` / `ffprobe not found` | ffmpeg missing | Windows: `winget install Gyan.FFmpeg`; macOS: `brew install ffmpeg`; Linux: `sudo apt install ffmpeg` |
| `Requested format is not available` | You forced a format the video does not have | `yt-dlp -F "URL"`, then pick a real one |
| `Sign in to confirm you're not a bot` | IP/session flagged | `--cookies-from-browser chrome` |
| `HTTP Error 429` | Rate limited | Wait 15+ min, download fewer items per run |
| `WARNING: Your yt-dlp version is older than 90 days` | Stale build | `python -m pip install -U yt-dlp` |
| File does not play on a particular device | Container or codec incompatibility | Choose a format supported by the target player; the `ytgrab.py` menu offers common presets |

`python3 scripts/ytgrab.py --doctor` checks yt-dlp, ffmpeg, and the JavaScript runtime and reports detected issues.

---

## Android: “Engine failed to start — failed to initialize”

If the app shows an engine-initialization error and disables **Grab**, the bundled yt-dlp/Python runtime may not have initialized correctly. The engine is distributed in native libraries that Android must extract before use.

### Likely cause

`youtubedl-android` expects the Python runtime and ffmpeg native libraries (including `libpython.zip.so` and `libffmpeg.so`) to be available in the installed native-library directory. Incorrect APK packaging can prevent extraction and cause initialization to fail. GrabBox configures legacy native-library packaging and verifies the payload in CI; if this error appears, check that the installed APK came from a successful build and inspect the full application log.

### Build configuration

`android/app/build.gradle.kts`:

```kotlin
android {
    packaging {
        jniLibs {
            useLegacyPackaging = true
        }
    }
}
```

The manifest also declares extraction explicitly:
`android/app/src/main/AndroidManifest.xml`:

```xml
<application
    android:extractNativeLibs="true"
    ... >
```

The Gradle packaging option and manifest attribute are kept in sync. The build workflow verifies that the required native libraries are present in each APK.

### Checking it worked

```bash
# inside the APK: the payload is there either way
unzip -l app-arm64-v8a-debug.apk | grep libpython

# on the device, after install: this is what actually matters
adb shell run-as app.grabbox ls /data/app/*/app.grabbox*/lib/arm64
```

If the library directory is empty, verify the installed APK and packaging configuration. The application error banner includes additional cause details; **Retry** attempts initialization again.

---

## Audio quality and responsible use

**MP3 and FLAC may involve conversion.** If the source is lossy, converting it to another format cannot restore quality that is not present in the source. Lossless output can use more storage without adding detail. Choose a format supported by your device and appropriate for your use.

**Use authorized content.** Download only material you own or are authorized to retain. Website terms and applicable copyright laws may restrict downloading or storing other content.
