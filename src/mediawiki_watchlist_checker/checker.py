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

"""The watchlist check itself."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .api import DEFAULT_MAX_SECONDS, READ_DENIED, READ_DENIED_MESSAGE, Deadline, Log, MediaWikiApi
from .config import ALLOW_PLAIN_HTTP, Settings
from .errors import ApiError, ConfigError
from .text import clean
from .urls import parse_wiki_url
from .useragent import build_user_agent

_TIMESTAMP = "%Y-%m-%dT%H:%M:%SZ"
# MediaWiki's default for $wgRCMaxAge.
_DEFAULT_RETENTION_SECONDS = 90 * 24 * 3600


@dataclass(frozen=True)
class CheckResult:
    found: bool
    page: str  # title as the wiki spells it
    since: str  # start of the time frame, UTC
    changed_at: str | None = None  # newest matching change, if found


def _secrets(settings: Settings) -> list[str]:
    # Real tokens and passwords are long. Masking very short (mistyped) values
    # would only mangle unrelated words; user names may be shorter.
    candidates = [
        (settings.watchlist_token, 8), (settings.bot_password, 8),
        (settings.user, 3), (settings.bot_user, 3),
    ]
    return [value for value, minimum in candidates if value and len(value) >= minimum]


def _redact(text: str, secrets: list[str]) -> str:
    for secret in secrets:
        text = text.replace(secret, "***")
    return text


def check_watchlist(
    settings: Settings, log: Log = lambda message: None, timeout: float = 30.0,
    max_seconds: float = DEFAULT_MAX_SECONDS,
) -> CheckResult:
    """Does ``settings.page`` show up on the user's watchlist in the time frame?

    ``timeout`` limits each network operation, ``max_seconds`` the whole check.
    Raises a WatchlistCheckerError if the answer cannot be determined.

    ``settings.wiki_url`` must be trusted: the host it names is contacted
    whatever it is, internal addresses included. Validate a URL that comes
    from an untrusted party before passing it on.
    """

    secrets = _secrets(settings)

    def safe_log(message: str) -> None:
        # Whatever the wiki sent must not be able to steer the terminal.
        log(_redact(clean(message), secrets))

    try:
        return _check(settings, safe_log, timeout, Deadline(max_seconds))
    except ApiError as exc:
        raise ApiError(_redact(clean(exc, keep_newlines=True), secrets)) from None
    except (KeyError, TypeError, AttributeError, RecursionError, MemoryError):
        # Whatever else the wiki's answer provokes, the caller gets the
        # documented exception type.
        raise ApiError("unexpected structure in the API answer") from None


def _check(
    settings: Settings, log: Log, timeout: float, deadline: Deadline
) -> CheckResult:
    wiki = parse_wiki_url(settings.wiki_url)

    api = MediaWikiApi.discover(
        wiki, timeout, log, deadline, build_user_agent(settings.user_agent)
    )
    if api.endpoint.lower().startswith("http://"):
        # Everything so far was anonymous. Credentials are only sent from here.
        if not settings.allow_plain_http:
            raise ConfigError(
                f"{api.endpoint} uses plain http, which would send your "
                "credentials unencrypted; use an https:// wiki URL, or set "
                f"{ALLOW_PLAIN_HTTP} (--allow-plain-http) if you accept the risk"
            )
        log("Warning: plain http, credentials are sent unencrypted")
    if not settings.uses_bot_login:
        if api.siteinfo is None:
            raise ApiError(f"{READ_DENIED_MESSAGE} (code: {READ_DENIED})")
        return _search(api, settings, log)

    log("Logging in with a bot password")
    assert settings.bot_user and settings.bot_password  # checked by Settings
    login_failed = False
    try:
        try:
            api.login(settings.bot_user, settings.bot_password)
        except ApiError:
            login_failed = True  # no session, so nothing to end
            raise
        return _search(api, settings, log)
    finally:
        # End the session on the wiki, whatever happened, including an
        # interruption (Ctrl-C, SIGTERM) at any point after the login was sent.
        # A failing logout must neither hide the answer nor replace an error.
        if not login_failed:
            try:
                api.logout()
                log("Logged out")
            except (ApiError, KeyError, TypeError, AttributeError) as exc:
                log(f"Warning: could not log out ({type(exc).__name__}); the "
                    "session ends when the wiki expires it")


def _search(api: MediaWikiApi, settings: Settings, log: Log) -> CheckResult:
    siteinfo = api.siteinfo if api.siteinfo is not None else api.fetch_siteinfo()
    log(
        f"Using {api.endpoint} "
        f"({clean(siteinfo.get('generator', 'unknown MediaWiki version'))})"
    )

    page = clean(_canonical_title(api, settings.page)["title"])
    log(f"Page: {page}")

    # Use the wiki's clock, so that a wrong local clock does no harm.
    now = _server_time(siteinfo)
    since = (now - timedelta(seconds=settings.timeframe_seconds)).strftime(_TIMESTAMP)
    log(f"Time frame: the last {settings.timeframe_seconds} seconds (since {since})")
    if settings.timeframe_seconds > _DEFAULT_RETENTION_SECONDS:
        log(
            "Warning: wikis forget old changes (by default after 90 days), "
            "so the whole time frame may not be covered"
        )

    params = {
        "list": "watchlist",
        # Newest first; stop at the start of the time frame.
        "wldir": "older",
        "wlend": since,
        # Without this only a page's latest revision is considered.
        "wlallrev": "1",
        "wlprop": "title|timestamp",
        # The API leaves out "external" (e.g. Wikidata changes) by default.
        "wltype": "edit|new|log|categorize|external",
        "wllimit": "max",
    }
    if not settings.uses_bot_login:
        assert settings.user and settings.watchlist_token  # checked by Settings
        params["wlowner"] = settings.user
        params["wltoken"] = settings.watchlist_token
    examined = 0
    for data in api.query_all(params):
        # A missing list is an error, never "nothing changed".
        entries = data["query"]["watchlist"]
        if not isinstance(entries, list):
            raise ApiError("unexpected structure in the API answer")
        for entry in entries:
            examined += 1
            if entry.get("title") == page:
                changed_at = clean(entry.get("timestamp"))
                log(f"Found: {page} changed at {changed_at}")
                return CheckResult(True, page, since, changed_at)
        log(f"Examined {examined} watchlist entries so far")

    log(f"Not found: {page} is not on the watchlist within the time frame")
    return CheckResult(False, page, since)


def _canonical_title(api: MediaWikiApi, title: str) -> dict:
    """Let the wiki normalise a title (underscores, case, namespace aliases)."""
    if "|" in title or any(ord(char) < 32 for char in title):
        raise ConfigError(f"invalid page name: {title!r}")
    pages = api.post({"titles": title}).get("query", {}).get("pages", [])
    if len(pages) != 1 or pages[0].get("invalid") or "title" not in pages[0]:
        raise ConfigError(f"the wiki does not accept the page name {title!r}")
    return pages[0]


def _server_time(siteinfo: dict) -> datetime:
    try:
        parsed = datetime.strptime(siteinfo["time"], _TIMESTAMP)
    except (KeyError, TypeError, ValueError):
        return datetime.now(timezone.utc)
    return parsed.replace(tzinfo=timezone.utc)
