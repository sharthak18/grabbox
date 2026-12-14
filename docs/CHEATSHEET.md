# `yt-dlp` command reference

This page collects common terminal commands for audio, video, playlists, and updates. The GrabBox application does not require users to run these commands. See the [main README](../README.md) for installation and application usage.

## Audio downloads

### Single item

Extract audio, convert it to M4A, add metadata and embed the available thumbnail. Conversion may re-encode the source audio; it does not increase source quality.

```bat
yt-dlp -x --audio-format m4a --add-metadata --embed-thumbnail -o "%(title)s.%(ext)s" "PASTE_LINK_HERE"
```

### Playlist or album

Download all playlist items and include the playlist index in each filename to preserve ordering.

```bat
yt-dlp -x --audio-format m4a --add-metadata --embed-thumbnail -o "%(playlist_index)s - %(title)s.%(ext)s" "PASTE_PLAYLIST_LINK_HERE"
```

## Video downloads

### Best available video and audio, merged to MP4

yt-dlp selects the best available separate video and audio streams and merges them into an MP4 container when compatible formats are available. MP4 playback compatibility depends on the selected codecs and device.

```bat
yt-dlp -f "bv+ba/b" --merge-output-format mp4 -o "%(title)s.%(ext)s" "PASTE_LINK_HERE"
```

### Embed subtitles

This embeds available subtitles as subtitle tracks; it does not burn them permanently into the picture.

```bat
yt-dlp -f "bv+ba/b" --merge-output-format mp4 --embed-subs -o "%(title)s.%(ext)s" "PASTE_LINK_HERE"
```

## Update yt-dlp

For a standalone executable, use its updater. Package-manager installations should be updated with the same package manager; pip installations can use the command below.

```bat
yt-dlp -U
python -m pip install -U yt-dlp
```

## Optional Windows batch files

The following examples prompt for a URL and run a predefined download command. Save each block as a `.bat` file using **Save as type: All Files** in Notepad. Ensure `yt-dlp` and `ffmpeg` are installed and available on `PATH`, or place the executables in the working folder.

### `Download_Music.bat`

```bat
@echo off
set /p url="Paste YouTube Link: "
echo Downloading audio...
yt-dlp -x --audio-format m4a --add-metadata --embed-thumbnail -o "%%(title)s.%%(ext)s" "%url%"
echo Download complete. Check the output folder.
pause
```

### `Download_Video.bat`

```bat
@echo off
set /p url="Paste YouTube Video Link: "
echo Downloading the best available video and audio...
yt-dlp -f "bv+ba/b" --merge-output-format mp4 --add-metadata --embed-thumbnail -o "%%(title)s.%%(ext)s" "%url%"
echo.
echo ---------------------------------------------------
echo Download complete. Check the output folder.
echo ---------------------------------------------------
pause
```

## If a download returns HTTP 403

Update yt-dlp and retry before changing formats or cookies. The detailed troubleshooting guide covers player clients, JavaScript runtimes, cookies, and network-related failures: [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
