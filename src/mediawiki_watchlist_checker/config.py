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

"""Merge parameters from the command line, a config file and the environment.

Precedence, highest first: command line, environment variables, config file.

Two ways to authenticate, mutually exclusive:

* a watchlist token (``MWC_WATCHLIST_TOKEN``) together with the user name (``MWC_USER``);
* a bot password (``MWC_BOT_USER`` and ``MWC_BOT_PASSWORD``), which is needed
  for wikis that do not allow anonymous reading.

The secrets and the user names are never taken from the command line.
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass, field
from typing import Callable, Mapping

from .errors import ConfigError
from .useragent import build_user_agent

WIKI_URL = "MWC_WIKI_URL"
PAGE = "MWC_PAGE"
TIMEFRAME = "MWC_TIMEFRAME_SECONDS"
WATCHLIST_TOKEN = "MWC_WATCHLIST_TOKEN"
USER = "MWC_USER"
BOT_USER = "MWC_BOT_USER"
BOT_PASSWORD = "MWC_BOT_PASSWORD"
QUIET = "MWC_QUIET"
ALLOW_PLAIN_HTTP = "MWC_ALLOW_PLAIN_HTTP"
USER_AGENT = "MWC_USER_AGENT"
CONFIG_FILE = "MWC_CONFIG"

KEYS = (
    WIKI_URL, PAGE, TIMEFRAME, WATCHLIST_TOKEN, USER, BOT_USER, BOT_PASSWORD,
    QUIET, ALLOW_PLAIN_HTTP, USER_AGENT,
)
# Never accepted from the command line.
SECRET_KEYS = (WATCHLIST_TOKEN, USER, BOT_USER, BOT_PASSWORD)

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}

# A hundred years. Larger values would overflow date arithmetic.
MAX_TIMEFRAME_SECONDS = 100 * 366 * 24 * 3600


@dataclass(frozen=True)
class Settings:
    """What to check, and how to authenticate.

    Give either ``watchlist_token`` and ``user``, or ``bot_user`` and ``bot_password``.

    The secrets are plain strings: ``repr()`` hides them, but ``asdict()``,
    ``vars()`` or pickling do not. Do not serialize or log this object.
    """

    wiki_url: str
    page: str
    timeframe_seconds: int
    watchlist_token: str | None = field(default=None, repr=False)
    user: str | None = field(default=None, repr=False)
    bot_user: str | None = field(default=None, repr=False)
    bot_password: str | None = field(default=None, repr=False)
    quiet: bool = False
    # Credentials are refused over plain http unless this is set.
    allow_plain_http: bool = False
    # Contact details etc., appended to the User-Agent the program sends.
    user_agent: str | None = None

    def __post_init__(self) -> None:
        build_user_agent(self.user_agent)  # validates the text
        user = (self.user or "").strip()
        if user[:5].lower() == "user:":
            user = user[5:].strip()
        object.__setattr__(self, "user", user or None)
        bot = (self.bot_user, self.bot_password)
        if self.watchlist_token and any(bot):
            raise ConfigError(
                f"{WATCHLIST_TOKEN} and {BOT_USER}/{BOT_PASSWORD} are mutually exclusive"
            )
        if self.watchlist_token:
            if not self.user:
                raise ConfigError(f"{USER} is required together with {WATCHLIST_TOKEN}")
        elif all(bot):
            if self.user:
                raise ConfigError(f"{USER} cannot be combined with {BOT_USER}")
        elif any(bot):
            raise ConfigError(f"{BOT_USER} and {BOT_PASSWORD} are needed together")
        else:
            raise ConfigError(
                f"missing credentials: set {WATCHLIST_TOKEN} and {USER}, "
                f"or {BOT_USER} and {BOT_PASSWORD}"
            )

    @property
    def uses_bot_login(self) -> bool:
        return not self.watchlist_token


def read_config_file(path: str) -> dict[str, str]:
    """Parse a file of KEY=VALUE lines. Blank lines and # comments are ignored.

    Values are taken literally (no quoting, no inline comments). Error messages
    never include the content of a line, because it may hold a secret.
    """
    try:
        with open(path, encoding="utf-8-sig") as handle:
            lines = handle.read().split("\n")
    except (OSError, UnicodeError) as exc:
        raise ConfigError(f"cannot read config file {path!r}: {exc}") from None

    values: dict[str, str] = {}
    for number, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        key = key.strip()
        if not separator:
            raise ConfigError(f"{path}:{number}: expected KEY=VALUE")
        if key not in KEYS:
            raise ConfigError(
                f"{path}:{number}: unknown key (allowed: {', '.join(KEYS)})"
            )
        values[key] = value.strip()
    return values


def _warn_if_readable_by_others(
    path: str, file_values: Mapping[str, str], warn: Callable[[str], None]
) -> None:
    """Warn about a config file with secrets that other users can open."""
    if os.name != "posix" or not any(key in file_values for key in SECRET_KEYS):
        return
    try:
        mode = os.stat(path).st_mode
    except OSError:
        return
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        warn(
            f"config file {path!r} holds secrets but can be accessed by other "
            f"users (mode {stat.S_IMODE(mode):04o}); restrict it, e.g. with "
            f"chmod 600"
        )


def load_settings(
    command_line: Mapping[str, str | None],
    environ: Mapping[str, str],
    config_path: str | None = None,
    warn: Callable[[str], None] | None = None,
) -> Settings:
    """Build the effective settings.

    ``command_line`` is keyed by the environment variable names; ``None`` means
    "not given". Secrets and user names are never taken from it. ``config_path`` is the
    file named on the command line; without it MWC_CONFIG is consulted.
    Empty values count as "not given". ``warn`` is called with a message if
    the config file holds secrets and other users can access it.
    """
    path = config_path or environ.get(CONFIG_FILE)
    file_values = read_config_file(path) if path else {}
    if path and warn:
        _warn_if_readable_by_others(path, file_values, warn)

    def lookup(key: str) -> str | None:
        sources: list[Mapping[str, str | None]] = [environ, file_values]
        if key not in SECRET_KEYS:
            sources.insert(0, command_line)
        for source in sources:
            value = source.get(key)
            if value is not None and value.strip():
                return value.strip()
        return None

    values = {key: lookup(key) for key in KEYS}
    wiki_url, page, timeframe = values[WIKI_URL], values[PAGE], values[TIMEFRAME]
    missing = [k for k in (WIKI_URL, PAGE, TIMEFRAME) if not values[k]]
    if missing or not (wiki_url and page and timeframe):
        raise ConfigError("missing required parameter(s): " + ", ".join(missing))

    return Settings(
        wiki_url=wiki_url,
        page=page,
        timeframe_seconds=_parse_timeframe(timeframe),
        watchlist_token=values[WATCHLIST_TOKEN],
        user=values[USER],
        bot_user=values[BOT_USER],
        bot_password=values[BOT_PASSWORD],
        quiet=_parse_bool(values[QUIET], QUIET),
        allow_plain_http=_parse_bool(values[ALLOW_PLAIN_HTTP], ALLOW_PLAIN_HTTP),
        user_agent=values[USER_AGENT],
    )


def _parse_timeframe(text: str) -> int:
    if not (text.isascii() and text.isdigit() and len(text) <= 12):
        seconds = 0
    else:
        seconds = int(text)
    if not 0 < seconds <= MAX_TIMEFRAME_SECONDS:
        raise ConfigError(
            f"{TIMEFRAME} must be a whole number of seconds between 1 and "
            f"{MAX_TIMEFRAME_SECONDS}"
        )
    return seconds


def _parse_bool(text: str | None, key: str) -> bool:
    if text is None or text.lower() in _FALSE:
        return False
    if text.lower() in _TRUE:
        return True
    raise ConfigError(f"{key} must be one of true/false, yes/no, on/off, 1/0")
