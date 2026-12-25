# GrabBox on Linux

The Linux surface is a command line and a background daemon. The daemon
owns the download queue and serves a small API on the loopback
interface; the command line talks to it.

## Install

GrabBox runs from the source tree with Python 3.8 or newer:

```sh
git clone <repository> grabbox
cd grabbox
python3 -m pip install -U yt-dlp
python3 -m grabbox.cli --help
```

There is nothing to compile. The engine is pure Python, so a source
checkout is the whole installation.

## Where things go

The daemon follows the XDG Base Directory specification:

| What | Where |
|---|---|
| Settings | `$XDG_CONFIG_HOME/grabbox/config.json` (default `~/.config/grabbox`) |
| Job database | `$XDG_STATE_HOME/grabbox/jobs.db` (default `~/.local/state/grabbox`) |
| Downloads | `~/Downloads/GrabBox`, or whatever you choose |

The XDG variables are honoured on every platform when they are set, so
you can point the paths somewhere else without changing the code.

Files are sorted into subfolders as they finish: `video/`, `audio/`,
`archives/`, `documents/`, `programs/`, `other/`.

## The command line

```sh
grabbox add https://example.com/file.zip     # queue a download
grabbox add-list urls.txt                    # queue a batch list
grabbox list                                 # show the queue
grabbox status                               # a one-line summary
grabbox pause <id>                           # pause one
grabbox resume <id>                          # resume one
grabbox cancel <id>                          # cancel one
grabbox pause-all                            # pause everything
grabbox resume-all                           # resume everything
grabbox open                                 # open the download folder
```

`add` and `add-list` work with or without a running daemon. The other
commands need the daemon, because the daemon is what holds the running
transfers.

## The daemon

```sh
grabbox daemon
```

It listens on `127.0.0.1:8770` and prints where the downloads are
going. Press Ctrl+C to stop it.

The API refuses to bind to anything but the loopback interface. It holds
the cookies and request headers for your downloads, and that must not be
reachable from the network.

## Running it at login

```sh
grabbox install-service
systemctl --user enable --now grabbox.service
```

The unit is written to `~/.config/systemd/user/grabbox.service`. It is
optional - the daemon runs fine without it.

To stop it:

```sh
systemctl --user disable --now grabbox.service
```

## The capture API

A browser extension or a helper script can hand a download to the
manager. The API is on the loopback interface and needs no
authentication, because only programs on this machine can reach it.

```sh
curl -X POST http://127.0.0.1:8770/api/capture \
  -H 'Content-Type: application/json' \
  -d '{"url": "https://example.com/file.zip",
       "referrer": "https://example.com/page",
       "cookies": "session=..."}'
```

Every field in the request is an override. What the browser sends wins
over what the URL alone would suggest, which is what makes "download
this exact request, with my cookies" work.

| Endpoint | What it does |
|---|---|
| `POST /api/capture` | add a download |
| `GET /api/jobs` | the job list |
| `GET /api/status` | counts and the current settings |
| `POST /api/jobs/<id>/pause` | pause one |
| `POST /api/jobs/<id>/resume` | resume one |
| `POST /api/jobs/<id>/cancel` | cancel one |
| `POST /api/pause-all` | pause everything |
| `POST /api/resume-all` | resume everything |
| `POST /api/settings` | change the limits |
| `POST /api/extension-page` | open the browser's extension page (the tour's guided redirect) |

`POST /api/settings` takes `global_kbps` (the shared speed limit),
`max_concurrent` (how many run at once) and `connections` (how many
connections each download uses).

## Batch lists

A batch list is a text file, one URL per line:

```text
# comments are ignored
https://example.com/a.zip
[course videos]
https://example.com/lesson-1.mp4
https://example.com/lesson-2.mp4
```

A line in square brackets names a group, which becomes a subfolder
under the category. A line can also carry a filename and extra request
headers, separated by tabs:

```text
https://example.com/f.zip<TAB>custom-name.zip<TAB>Referer: https://example.com/
```

That is how you download a file with a particular name, or with the
headers a server insists on, without touching the URL.

## Speed limits and schedules

The global limit is set through the API or the settings file:

```sh
curl -X POST http://127.0.0.1:8770/api/settings \
  -H 'Content-Type: application/json' \
  -d '{"global_kbps": 512, "max_concurrent": 3}'
```

Per-download limits and schedule windows are set when the job is added,
through the capture API's `speed_limit_kbps` and `schedule_id` fields.

## Surviving a reboot

The job database is in `$XDG_STATE_HOME`, and the partial data is in the
download folder next to the finished files. After a crash or a reboot:

- a job that was downloading comes back **paused**, not running. Resume
  it when you want it to continue;
- if the file on the server changed (its `ETag` or `Last-Modified`
  moved), the partial data is thrown away and the download starts over,
  because gluing two different files together would be worse than
  starting again.
