"""
The shared core engine.

This package is the part of GrabBox that knows how to move bytes and how
to remember where it got to. It is deliberately free of platform code:
it writes to paths it is given, it reports progress through callbacks,
and it never touches a notification, a tray icon or an Android service.

The modules are:

``probe``      what is this URL, and can we range it?
``segments``   segment math and the work-stealing pool
``limiter``    bandwidth limiting (global and per download)
``store``      SQLite persistence for jobs and segment offsets
``queue``      queueing, priority, concurrency limits and schedules
``categorize`` file categories and batch URL lists
``transfer``   the transfer loop: range, resume, retry, verify
``torrent``    reading a torrent and driving the torrent client

The same package exists in Rust (``desktop/src-tauri/src/engine/``) and
Kotlin (``android/.../work/engine/``) with the same names and the same
contracts. See ``docs/ARCHITECTURE.md``.
"""

from . import (categorize, limiter, probe, queue, segments, store, torrent,
               transfer)

__all__ = ["probe", "segments", "limiter", "store", "queue", "categorize",
           "transfer", "torrent"]
