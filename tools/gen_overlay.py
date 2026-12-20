"""
Extract the Android overlay script into a plain JavaScript file.

The floating download icon is written once, inside the Kotlin source,
as a raw string. This pulls it out into ``tools/overlay.js`` so the
Node test can exercise it without a Kotlin compiler.

    python tools/gen_overlay.py

The extracted file is a build artifact. It is regenerated whenever the
Android sources change; the test runner uses it as it is.
"""

import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

SOURCE = os.path.join(
    ROOT, "android", "app", "src", "main", "java", "app", "grabbox",
    "ui", "BrowserScreen.kt")
TARGET = os.path.join(HERE, "overlay.js")

MARKER = "private const val GRAB_OVERLAY_JS = "


def extract(text):
    """The JavaScript between the raw-string delimiters."""
    start = text.find(MARKER)
    if start < 0:
        raise SystemExit("GRAB_OVERLAY_JS not found in " + SOURCE)
    start = text.index('"""', start) + 3
    end = text.index('"""', start)
    return text[start:end]


def main():
    if not os.path.isfile(SOURCE):
        raise SystemExit("missing: " + SOURCE)
    text = io.open(SOURCE, encoding="utf-8", newline="").read()
    script = extract(text)
    # A raw Kotlin string cannot hold a bare "$" - it would start a
    # template. The one place we needed it, the regex anchor, is
    # written as String.fromCharCode(36) instead, so nothing has to
    # be unescaped here.
    if "$" in script:
        bad = [line for line in script.split("\n") if "$" in line]
        raise SystemExit("the overlay script has a bare $:\n" + "\n".join(bad))
    io.open(TARGET, "w", encoding="utf-8", newline="\n").write(script)
    print("wrote %s (%d bytes)" % (TARGET, len(script)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
