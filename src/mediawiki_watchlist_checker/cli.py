# encoding=utf-8

# Copyright 2026 Patrick Näf (herzbube@herzbube.ch)
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Command line front end: the "main executable" part of the program."""

from __future__ import annotations

import argparse
import os
import signal
import sys
from typing import Sequence

from . import __version__, config
from .checker import check_watchlist
from .errors import WatchlistCheckerError

EXIT_NOT_FOUND = 0
EXIT_FOUND = 1
EXIT_ERROR = 2  # also used by argparse for usage errors
EXIT_INTERRUPTED = 130
# A process killed by signal N conventionally exits with 128 + N.
_EXIT_SIGNAL_BASE = 128
_TERMINATION_SIGNALS = ("SIGTERM", "SIGHUP")

_PROG = "mediawiki-watchlist-checker"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse quotes a value given to a flag (--quiet=VALUE); it could be
        # a secret.
        head, found, _ = message.partition("ignored explicit argument")
        super().error(head + "this option takes no value" if found else message)


class _Terminated(BaseException):
    """Raised by the signal handler. Not an Exception, so that no ``except
    Exception`` swallows it, yet ``finally`` blocks (the logout) run."""

    def __init__(self, signal_number: int):
        super().__init__(signal_number)
        self.signal_number = signal_number


def _raise_terminated(signal_number, frame) -> None:
    raise _Terminated(signal_number)


def _catch_termination_signals() -> dict:
    """Turn SIGTERM and SIGHUP into an exception; returns the old handlers.

    Without this the process would end at once and leave the wiki session
    (bot login) open until the wiki expires it.
    """
    previous = {}
    for name in _TERMINATION_SIGNALS:
        number = getattr(signal, name, None)
        if number is None:
            continue
        try:
            previous[number] = signal.signal(number, _raise_terminated)
        except (ValueError, OSError):  # not in the main thread
            pass
    return previous


def _discard_stdout() -> None:
    """Point a broken stdout at nothing, so that exiting cannot fail on it."""
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        os.close(devnull)
    except (OSError, ValueError):
        pass


def _warn(message: str) -> None:
    """Security warnings go to stderr even with --quiet, like errors."""
    try:
        print(f"{_PROG}: warning: {message}", file=sys.stderr)
    except OSError:
        pass


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog=_PROG,
        allow_abbrev=False,
        description="Check whether a wiki page appears on a MediaWiki watchlist.",
        epilog=(
            "Authenticate with a watchlist token "
            f"({config.WATCHLIST_TOKEN} and {config.USER}) or, for wikis that do not "
            f"allow anonymous reading, with a bot password ({config.BOT_USER} "
            f"and {config.BOT_PASSWORD}); not both. These secrets and user "
            "names cannot be given on the command line; set them in the config "
            "file or environment. Every option can also be set there. Precedence: command line, "
            "environment, config file. Exit status: 0 page not on the "
            "watchlist, 1 page on the watchlist, 2 error."
        ),
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}",
        help="print the version and exit",
    )
    parser.add_argument(
        "-w", "--wiki-url", metavar="URL",
        help=f"URL of the wiki's main page ({config.WIKI_URL})",
    )
    parser.add_argument(
        "-p", "--page", metavar="NAME",
        help=f"wiki page to look for ({config.PAGE})",
    )
    parser.add_argument(
        "-t", "--timeframe", metavar="SECONDS",
        help=f"how far to look back, in seconds ({config.TIMEFRAME})",
    )
    parser.add_argument(
        "-c", "--config", metavar="FILE",
        help=f"file with KEY=VALUE lines ({config.CONFIG_FILE})",
    )
    parser.add_argument(
        "-q", "--quiet", action="store_true", default=None,
        help=f"print no diagnostics ({config.QUIET})",
    )
    parser.add_argument(
        "--user-agent", metavar="TEXT",
        help="contact details etc. to append to the User-Agent header, "
        f"e.g. 'https://example.org, me@example.org' ({config.USER_AGENT})",
    )
    parser.add_argument(
        "--allow-plain-http", action="store_true", default=None,
        help="send credentials even over unencrypted http, which is dangerous "
        f"({config.ALLOW_PLAIN_HTTP})",
    )
    parser.add_argument(
        "--no-quiet", dest="quiet", action="store_false",
        help="print diagnostics even if the config file or environment say quiet",
    )
    return parser


def _run(argv: Sequence[str] | None) -> int:
    parser = _build_parser()
    args, unknown = parser.parse_known_args(argv)
    if unknown:
        # Never echo values: someone may have tried to pass a secret.
        names = [a.split("=", 1)[0] for a in unknown if a.startswith("--")]
        parser.error(
            "unrecognized arguments"
            + (f": {', '.join(names)}" if names else "")
            + " (note: secrets and user names cannot be given on the command line)"
        )

    command_line = {
        config.WIKI_URL: args.wiki_url,
        config.PAGE: args.page,
        config.TIMEFRAME: args.timeframe,
        config.QUIET: None if args.quiet is None else str(args.quiet),
        config.USER_AGENT: args.user_agent,
        config.ALLOW_PLAIN_HTTP: None if args.allow_plain_http is None else "true",
    }
    settings = config.load_settings(command_line, os.environ, args.config, _warn)

    quiet = settings.quiet

    def log(message: str) -> None:
        nonlocal quiet
        if not quiet:
            # Losing diagnostics (closed pipe, full disk) must not lose the answer.
            try:
                print(message, flush=True)
            except (OSError, ValueError):
                quiet = True
                _discard_stdout()

    result = check_watchlist(settings, log)
    return EXIT_FOUND if result.found else EXIT_NOT_FOUND


def main(argv: Sequence[str] | None = None) -> int:
    # Page titles may not be representable in the console's encoding.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    previous_handlers = _catch_termination_signals()
    # Exit status 1 means "found", so no failure may ever end with it.
    try:
        return _run(argv)
    except WatchlistCheckerError as exc:
        message = f"error: {exc}"
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED
    except _Terminated as terminated:
        return _EXIT_SIGNAL_BASE + terminated.signal_number
    except Exception as exc:
        # Only the type: the text of an unforeseen error might hold a secret.
        message = f"unexpected error: {type(exc).__name__}"
    finally:
        for number, handler in previous_handlers.items():
            signal.signal(number, handler)
    try:
        print(f"{_PROG}: {message}", file=sys.stderr)
    except OSError:
        pass
    return EXIT_ERROR
