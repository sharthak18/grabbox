"""
XDG directories, for the Linux surface.

The XDG Base Directory specification says:

- configuration in ``$XDG_CONFIG_HOME`` (default ``~/.config``);
- state that should persist in ``$XDG_STATE_HOME`` (default
  ``~/.local/state``);
- cached, regenerable data in ``$XDG_CACHE_HOME`` (default
  ``~/.cache``);
- user data in ``$XDG_DATA_HOME`` (default ``~/.local/share``).

GrabBox uses the first two, plus the downloads directory the user
chooses. On Windows and macOS the same functions fall back to the
platform's own conventions, so the rest of the code does not need to
branch.

The environment variable wins over the default, because that is the
whole point of the specification - and because a test needs to point the
paths somewhere temporary.
"""

import os
import sys

APP = "grabbox"


def _home():
    return os.path.expanduser("~")


def _env_path(name, fallback):
    """``$name`` if it is set and absolute, else the fallback."""
    value = os.environ.get(name)
    if value and os.path.isabs(value):
        return value
    return fallback


def is_linux():
    """True when we are running on Linux."""
    return sys.platform.startswith("linux")


def config_home():
    """
    Where settings live.

    The XDG variable wins on every platform when it is set, because
    that is how the specification defines it, because it lets a user
    keep the settings where they expect on any system, and because a
    test needs to point the paths somewhere temporary. Without it, each
    platform uses its own convention.
    """
    xdg = _env_path("XDG_CONFIG_HOME", None)
    if xdg:
        return xdg
    if is_linux():
        return os.path.join(_home(), ".config")
    if sys.platform == "darwin":
        return os.path.join(_home(), "Library", "Application Support")
    return os.environ.get("APPDATA") or os.path.join(_home(), "AppData",
                                                       "Roaming")


def state_home():
    """
    Where state that must survive a reboot lives.

    The job database goes here: it is not a cache, and wiping it should
    be a deliberate act.
    """
    xdg = _env_path("XDG_STATE_HOME", None)
    if xdg:
        return xdg
    if is_linux():
        return os.path.join(_home(), ".local", "state")
    if sys.platform == "darwin":
        return os.path.join(_home(), "Library", "Application Support")
    return os.environ.get("LOCALAPPDATA") or os.path.join(
        _home(), "AppData", "Local")


def data_home():
    """Where user data lives."""
    xdg = _env_path("XDG_DATA_HOME", None)
    if xdg:
        return xdg
    if is_linux():
        return os.path.join(_home(), ".local", "share")
    if sys.platform == "darwin":
        return os.path.join(_home(), "Library", "Application Support")
    return os.environ.get("APPDATA") or os.path.join(_home(), "AppData",
                                                       "Roaming")


def cache_home():
    """Where regenerable data lives."""
    xdg = _env_path("XDG_CACHE_HOME", None)
    if xdg:
        return xdg
    if is_linux():
        return os.path.join(_home(), ".cache")
    if sys.platform == "darwin":
        return os.path.join(_home(), "Library", "Caches")
    return os.environ.get("LOCALAPPDATA") or os.path.join(
        _home(), "AppData", "Local")


def config_dir():
    """GrabBox's configuration directory."""
    return os.path.join(config_home(), APP)


def state_dir():
    """GrabBox's state directory."""
    return os.path.join(state_home(), APP)


def data_dir():
    """GrabBox's data directory."""
    return os.path.join(data_home(), APP)


def cache_dir():
    """GrabBox's cache directory."""
    return os.path.join(cache_home(), APP)


def database_path():
    """Where the job database lives."""
    return os.path.join(state_dir(), "jobs.db")


def config_file():
    """Where the settings file lives."""
    return os.path.join(config_dir(), "config.json")


def runtime_dir():
    """Where the daemon's socket and pid file live."""
    if is_linux():
        return os.path.join(cache_home(), APP)
    return state_dir()


def default_download_dir():
    """
    Where downloads go when the user has not chosen somewhere else.

    The XDG user dirs file is the polite answer on Linux; the fallback
    is ``~/Downloads``, which is what everybody uses anyway.
    """
    if is_linux():
        path = _xdg_user_dir("XDG_DOWNLOAD_DIR")
        if path:
            return path
    return os.path.join(_home(), "Downloads", "GrabBox")


def _xdg_user_dir(name):
    """
    Read one entry out of ``~/.config/user-dirs.dirs``.

    The file looks like ``XDG_DOWNLOAD_DIR="$HOME/Downloads"``, so the
    value has to be unquoted and ``$HOME`` expanded.
    """
    path = os.path.join(config_home(), "user-dirs.dirs")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line.startswith(name + "="):
                    continue
                value = line.split("=", 1)[1].strip().strip('"')
                value = value.replace("$HOME", _home())
                value = os.path.expandvars(value)
                if value and os.path.isabs(value):
                    return value
    except (IOError, OSError):
        pass
    return None


def ensure_dirs():
    """Create the directories GrabBox needs. Returns the paths it made."""
    made = []
    for path in (config_dir(), state_dir(), cache_dir()):
        if not os.path.isdir(path):
            try:
                os.makedirs(path, exist_ok=True)
                made.append(path)
            except OSError:
                continue
    return made


def systemd_user_unit():
    """The path of the systemd user unit file."""
    return os.path.join(config_home(), "systemd", "user", "grabbox.service")


def systemd_user_dir():
    """The directory the systemd user unit lives in."""
    return os.path.join(config_home(), "systemd", "user")
