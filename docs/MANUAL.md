# Command-line guide: `ytgrab.py` and `yt-dlp`

The GrabBox desktop and Android applications include their download engines. This guide is for users who prefer the terminal or want to understand the underlying workflow. The examples require Python 3, yt-dlp, and ffmpeg when conversion or stream merging is needed.

## Use the `ytgrab.py` helper

The repository includes an interactive helper that checks dependencies and provides common download options:

```bash
python3 scripts/ytgrab.py   # Linux / macOS; on Windows, run scripts\ytgrab.bat
```

The menu includes options for video, audio, playlists, browser cookies, format inspection, updating yt-dlp, and checking the local setup. Exact labels may change between versions.

The helper can also be used non-interactively:

```bash
python3 scripts/ytgrab.py --doctor
python3 scripts/ytgrab.py --update
python3 scripts/ytgrab.py "URL" --format 5
python3 scripts/ytgrab.py "PLAYLIST_URL" --format 4 --playlist
python3 scripts/ytgrab.py --list "URL"
python3 scripts/ytgrab.py "URL" --format 5 --cookies chrome
```

The available format numbers are shown by the helper. In the current menu, format 5 selects MP3 and format 4 selects M4A.

The helper checks for yt-dlp, ffmpeg, and a JavaScript runtime; can update yt-dlp; retries selected YouTube errors with alternate player-client settings; and provides clearer diagnostic messages. Network conditions and upstream website changes can still prevent a download.

## Install dependencies manually on Windows

The steps below use PowerShell and File Explorer. Download executables only from their official project sources.

1. Create a working folder, for example `C:\youtube-dl`.
2. Download `yt-dlp.exe` from the [yt-dlp releases page](https://github.com/yt-dlp/yt-dlp/releases) and save it in that folder.
3. Download an ffmpeg build from a trusted source. Extract `ffmpeg.exe` from its `bin` directory into the same folder, or add the directory containing ffmpeg to `PATH`.
4. Open the working folder in File Explorer. Select the address bar, type `cmd`, and press Enter. This opens Command Prompt with the folder as the current directory.

To extract audio as M4A, run:

```bat
yt-dlp -x --audio-format m4a "PASTE_YOUR_LINK_HERE"
```

`-x` extracts audio. `--audio-format m4a` requests M4A output and may convert the source. A conversion cannot improve the quality of the original stream; converting lossy audio can reduce quality.

To add metadata and embed an available thumbnail:

```bat
yt-dlp -x --audio-format m4a --add-metadata --embed-thumbnail -o "%(title)s.%(ext)s" "PASTE_YOUR_LINK_HERE"
```

The output template uses the media title as the filename. To choose a custom base name, replace the template, for example:

```bat
yt-dlp -x --audio-format m4a -o "My Audio.%(ext)s" "PASTE_YOUR_LINK_HERE"
```

To download a playlist and prefix each file with its playlist position:

```bat
yt-dlp -x --audio-format m4a --add-metadata --embed-thumbnail -o "%(playlist_index)s - %(title)s.%(ext)s" "PASTE_PLAYLIST_LINK_HERE"
```

To merge the best available video and audio into an MP4 container where compatible formats are available:

```bat
yt-dlp -f "bv+ba/b" --merge-output-format mp4 --add-metadata --embed-thumbnail -o "%(title)s.%(ext)s" "PASTE_VIDEO_LINK_HERE"
```

`ffmpeg` must be available for extraction, conversion, or merging. Output container and codec compatibility depend on the source formats.

## Update yt-dlp

YouTube and other services change over time. Keep yt-dlp current when a site begins returning extraction or HTTP errors.

For standalone builds, run:

```bat
yt-dlp -U
```

For pip installations, use:

```bat
python -m pip install -U yt-dlp
```

Then verify the installed version:

```bat
yt-dlp --version
```

If yt-dlp was installed by a package manager, update it with that package manager. If multiple copies are installed, check which executable is first on `PATH`.

## HTTP 403 errors

A 403 can result from an outdated yt-dlp version, a source-side restriction, a rate limit, a missing browser session, or a network/IP issue. Start by updating yt-dlp. For additional diagnosis and safe next steps, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Responsible use

Use yt-dlp only for content you own or are authorized to download. Review the source website's terms and the laws applicable to you before downloading or retaining content.
