#!/usr/bin/env bash
# Fetch the standalone engine binaries GrabBox bundles as Tauri sidecars.
#
#   bash desktop/fetch-sidecars.sh                 # every supported target
#   bash desktop/fetch-sidecars.sh --target aarch64-apple-darwin
#
# Output: desktop/src-tauri/binaries/<name>-<triple>[.exe]  (gitignored)
set -euo pipefail

BIN_DIR="$(cd "$(dirname "$0")" && pwd)/src-tauri/binaries"
mkdir -p "$BIN_DIR"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

TARGETS=(x86_64-pc-windows-msvc x86_64-apple-darwin aarch64-apple-darwin \
         x86_64-unknown-linux-gnu aarch64-unknown-linux-gnu)
if [[ "${1:-}" == "--target" && -n "${2:-}" ]]; then
  TARGETS=("$2")
fi

dl() {  # dl <url> <out>
  echo "  -> $2"
  curl -fL --retry 3 --connect-timeout 20 -o "$2" "$1"
}

extract_zip() {  # extract_zip <archive> <destination> [member basename]
  local archive="$1"
  local destination="$2"
  local member="${3:-}"
  mkdir -p "$destination"

  if command -v unzip >/dev/null 2>&1; then
    if [[ -n "$member" ]]; then
      unzip -o -q "$archive" "$member" -d "$destination" \
        || unzip -o -q "$archive" -d "$destination"
    else
      unzip -o -q "$archive" -d "$destination"
    fi
    return
  fi

  local python_cmd
  if command -v python3 >/dev/null 2>&1; then
    python_cmd=python3
  elif command -v python >/dev/null 2>&1; then
    python_cmd=python
  else
    echo "unzip or Python is required to extract $archive" >&2
    return 1
  fi

  "$python_cmd" - "$archive" "$destination" "$member" <<'PY'
import os
import sys
import zipfile

archive, destination, member = sys.argv[1:]
with zipfile.ZipFile(archive) as source:
    if member:
        matches = [
            item for item in source.infolist()
            if os.path.basename(item.filename.replace("\\", "/")) == member
        ]
    else:
        matches = []
    if matches:
        for item in matches:
            source.extract(item, destination)
    else:
        source.extractall(destination)
PY
}

for triple in "${TARGETS[@]}"; do
  echo "== $triple =="
  case "$triple" in
    x86_64-pc-windows-msvc)   os=windows; arch=amd64; suffix=.exe; ytdlp=yt-dlp.exe ;;
    x86_64-apple-darwin)      os=macos;   arch=amd64; suffix=;     ytdlp=yt-dlp_macos ;;
    aarch64-apple-darwin)     os=macos;   arch=arm64; suffix=;     ytdlp=yt-dlp_macos ;;
    x86_64-unknown-linux-gnu) os=linux;   arch=amd64; suffix=;     ytdlp=yt-dlp_linux ;;
    aarch64-unknown-linux-gnu) os=linux;  arch=arm64; suffix=;     ytdlp=yt-dlp_linux_aarch64 ;;
    *) echo "unknown target: $triple" >&2; exit 1 ;;
  esac

  # --- yt-dlp (official standalone builds; embed Python, nothing to install)
  dl "https://github.com/yt-dlp/yt-dlp/releases/latest/download/${ytdlp}" \
     "$BIN_DIR/yt-dlp-${triple}${suffix}"

  # --- ffmpeg (Martin Riedl provides macOS/Linux builds; Windows uses the
  #     maintained static BtbN release because Martin Riedl does not publish
  #     Windows artifacts.)
  if [[ "$os" == "windows" ]]; then
    ffmpeg_url="https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
  else
    ffmpeg_url="https://ffmpeg.martin-riedl.de/redirect/latest/${os}/${arch}/release/ffmpeg.zip"
  fi
  dl "$ffmpeg_url" "$WORK/ffmpeg-${triple}.zip"
  extract_zip "$WORK/ffmpeg-${triple}.zip" "$WORK/$triple" "ffmpeg${suffix}"
  ff="$(find "$WORK/$triple" -name "ffmpeg${suffix}" -type f | head -1)"
  cp "$ff" "$BIN_DIR/ffmpeg-${triple}${suffix}"

  # --- deno (JavaScript runtime yt-dlp uses for YouTube n-signatures)
  dl "https://github.com/denoland/deno/releases/latest/download/deno-${triple}.zip" \
     "$WORK/deno-${triple}.zip"
  extract_zip "$WORK/deno-${triple}.zip" "$WORK/$triple-deno" "deno${suffix}"
  cp "$WORK/$triple-deno/deno${suffix}" "$BIN_DIR/deno-${triple}${suffix}"

  chmod +x "$BIN_DIR/yt-dlp-${triple}${suffix}" \
            "$BIN_DIR/ffmpeg-${triple}${suffix}" \
            "$BIN_DIR/deno-${triple}${suffix}" 2>/dev/null || true
done

ls -lh "$BIN_DIR"
echo "Sidecars staged in $BIN_DIR"
