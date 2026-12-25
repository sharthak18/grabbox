# The Android download engine

How the Android app keeps a download alive, where it puts the file, and
what the network rules mean.

## The foreground service

Every active download runs inside `DownloadService`, a foreground
service with the `dataSync` type. That is what stops Android from
killing a long download when the app is swiped away.

The notification is the app's handle on a background download, so it
carries the three actions that matter:

- **Pause** - stops the transfer and keeps the partial file;
- **Resume** - continues from where it stopped;
- **Cancel** - stops it and removes the partial file.

Each download gets its own notification, so several can be watched at
once and acted on independently.

The service starts itself with `startForegroundService` and keeps a
notification up for as long as any job is running. When the last job
finishes it stops itself and removes the progress notification, so the
shade does not fill up with stale entries.

## Where the file goes

Scoped storage changed the rules, so there are three cases. `Storage.kt`
handles all of them.

**Android 10 and newer (API 29+).** The app cannot write to a shared
folder on its own. The user picks a folder once through the Storage
Access Framework, and the app keeps that tree URI. Downloads are written
to a working file in the app's own directory - the segmented engine
needs random-access writes, and a content URI does not offer them - and
copied into the tree when the download finishes.

If the permission is revoked while a download is running, the copy
fails with a `SecurityException`. That is caught and reported as a
failed download with a clear message, not a crash.

**Android 9 and older (API 24-28).** The app writes to the public
Downloads folder directly.

**Always.** The app's own files directory works on every version, so
there is always somewhere to write even when the user has not picked a
folder yet.

A file that already exists in the destination is not overwritten. The
copy picks a free name - `file (1).zip`, `file (2).zip` - rather than
replacing what is there.

## The network rules

Two settings decide when the network may be used:

- **Wi-Fi only** - the download waits until the phone is on an unmetered
  connection.
- **Allow metered** - whether mobile data is acceptable at all.

`NetworkPolicy.allowed()` answers the question the engine asks before
each segment and before each retry. The important detail is what happens
when the answer is *no*.

The transfer **waits**. It does not fail.

A download that errors out when the user walks out of Wi-Fi range is
broken. One that pauses and picks up where it left off when the phone is
back on Wi-Fi is what a download manager is for. The bytes already on
disk stay valid, because the file has not changed.

The rule is checked in three places:

1. before the probe, so nothing is requested at all when the network is
   not allowed;
2. in the segment loop, so a transfer that is running when the phone
   leaves Wi-Fi stops cleanly at the next block boundary;
3. in the single-stream path, for servers that cannot be ranged.

A job's own setting is combined with the global one, and the stricter of
the two applies.

## Resuming after the app is killed

The queue is persisted to `jobs.json` in the app's files directory. The
partial file and its segment map stay next to it in the download folder.

When the app starts again:

- a job that was running comes back **paused**, with its partial data
  intact;
- resuming it continues from the saved segment map;
- if the file on the server changed, the partial data is discarded and
  the download starts over.

That last point is the same rule the Python engine uses: an `ETag` or
`Last-Modified` that moved means the remote file is a different file,
and gluing the two together would produce something that is neither.

## Speed limits

The shared limit is in KB/s and is applied by the engine's rate limiter,
which is a token bucket. A download that has no limit of its own draws
from the global bucket only, so the cap is shared rather than
multiplied by the number of active downloads.

## The categories

Finished files are sorted the same way as on the other platforms:
`archives`, `video`, `audio`, `documents`, `programs`, `other`. The
extension decides; the content type is the fallback.

The table lives in `Categorize.kt` and is checked against the Python and
Rust tables by `tests/test_spec.py`, so the three cannot drift apart.

## Sharing a link into the app

The manifest registers two intent filters:

- `ACTION_SEND` with `text/plain` - share a link from any app and it
  opens here;
- `ACTION_VIEW` for `http` and `https` - "open with" from a browser.

Both land in the normal probe-and-pick flow, so the app picks the
format the same way it always does.
