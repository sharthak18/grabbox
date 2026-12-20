"""Entry point for ``python3 -m grabbox``.

With no arguments this starts the server, as it always has. With a
subcommand it goes to the command line instead:

    python3 -m grabbox              the server
    python3 -m grabbox add <url>    the command line
    python3 -m grabbox --help       the command line's help
"""

import sys

from .server import main as server_main

#: The subcommands the command line owns. Anything else is a server
#: argument, so ``python3 -m grabbox --port 9000`` still works.
CLI_COMMANDS = (
    "add", "add-list", "list", "status", "pause", "resume", "cancel",
    "pause-all", "resume-all", "daemon", "serve", "install-service", "open",
)


def main(argv=None):
    """Dispatch to the command line or the server."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in CLI_COMMANDS:
        from .cli import main as cli_main
        return cli_main(argv)
    if argv and argv[0] in ("-h", "--help", "help") and "grabbox" in sys.argv[0]:
        from .cli import main as cli_main
        return cli_main(argv)
    return server_main(argv)


if __name__ == "__main__":
    sys.exit(main())
