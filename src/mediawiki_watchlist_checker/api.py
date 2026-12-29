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

"""A small client for the parts of the MediaWiki Action API that are needed."""

from __future__ import annotations

import http.client
import http.cookiejar
import json
import time
import urllib.error
import urllib.request
from typing import Callable, Iterator, Mapping
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

from .errors import ApiError
from .text import clean
from .urls import WikiUrl, find_edit_uri, is_safe_endpoint
from .useragent import USER_AGENT

_COMMON = {"action": "query", "format": "json", "formatversion": "2"}
_NETWORK_ERRORS = (OSError, http.client.HTTPException, ValueError)
# Raised for hostile input, such as JSON nested thousands of levels deep.
_HOSTILE_INPUT_ERRORS = (RecursionError, MemoryError)

Log = Callable[[str], None]

# Limits against a wiki that never stops talking.
MAX_API_RESPONSE_BYTES = 16 * 1024 * 1024
# Only the head of a page is needed to find the API address.
MAX_PAGE_BYTES = 1024 * 1024
# 500 changes per batch, so this covers 500,000 changes.
MAX_BATCHES = 1000
DEFAULT_MAX_SECONDS = 300.0
_CHUNK_BYTES = 64 * 1024


class Deadline:
    """A time limit for a whole run. The socket timeout only limits one wait."""

    def __init__(self, seconds: float):
        self._end = time.monotonic() + seconds
        self._seconds = seconds

    def check(self) -> None:
        if time.monotonic() >= self._end:
            raise ApiError(f"time limit of {self._seconds:g} seconds exceeded")

    def timeout(self, per_request: float) -> float:
        """The socket timeout to use now; raises if time is up."""
        self.check()
        return max(0.001, min(per_request, self._end - time.monotonic()))

READ_DENIED = "readapidenied"
READ_DENIED_MESSAGE = (
    "this wiki does not allow anonymous read access; log in with a bot "
    "password (MWC_BOT_USER and MWC_BOT_PASSWORD)"
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class _SameHostRedirect(urllib.request.HTTPRedirectHandler):
    """Follow redirects only where credentials could safely be sent as well.

    The anonymous requests carry no secrets, but they must not be steered to
    other hosts (or to ftp:// and the like) either.
    """

    def __init__(self, origin: str):
        self._origin = origin

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_safe_endpoint(self._origin, newurl):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class MediaWikiApi:
    def __init__(
        self, endpoint: str, siteinfo: dict | None, timeout: float, log: Log,
        deadline: Deadline | None = None, user_agent: str = USER_AGENT,
    ):
        self.endpoint = endpoint
        # None if the wiki refused to tell before logging in.
        self.siteinfo = siteinfo
        self._timeout = timeout
        self._log = log
        self._deadline = deadline or Deadline(DEFAULT_MAX_SECONDS)
        self._user_agent = user_agent
        # Requests carrying secrets must not be redirected elsewhere. The
        # cookies of a login stay in this object.
        self._opener = urllib.request.build_opener(
            _NoRedirect, urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

    @classmethod
    def discover(
        cls, wiki: WikiUrl, timeout: float, log: Log,
        deadline: Deadline | None = None, user_agent: str = USER_AGENT,
    ) -> "MediaWikiApi":
        """Find api.php. No secrets are sent while doing so.

        On a wiki that requires logging in to read, the endpoint is accepted
        although its site information is still unknown (``siteinfo`` is None).
        """
        deadline = deadline or Deadline(DEFAULT_MAX_SECONDS)
        failures: list[str] = []
        for candidate in _candidates(wiki, timeout, log, deadline, user_agent):
            deadline.check()
            shown = clean(candidate)
            if not is_safe_endpoint(wiki.url, candidate):
                failures.append(f"{shown}: not on the same host or less secure")
                continue
            log(f"Probing API endpoint {shown}")
            query = urlencode({**_COMMON, "meta": "siteinfo", "siprop": "general"})
            try:
                body, final_url = _get(
                    f"{candidate}?{query}", timeout, deadline, wiki.url, user_agent
                )
                data = json.loads(body)
                error = data.get("error") if isinstance(data, dict) else None
                if error and _error_code(error) == READ_DENIED:
                    siteinfo = None
                elif error:
                    raise ApiError(_describe_error(error))
                else:
                    siteinfo = data["query"]["general"]
            except ApiError as exc:
                failures.append(f"{shown}: {exc}")
                continue
            except (*_NETWORK_ERRORS, *_HOSTILE_INPUT_ERRORS, KeyError, TypeError) as exc:
                failures.append(f"{shown}: {_describe_exception(exc)}")
                continue

            parts = urlsplit(final_url)
            endpoint = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
            if not is_safe_endpoint(wiki.url, endpoint):
                failures.append(
                    f"{shown}: redirects to {clean(endpoint)}, which is another host "
                    "or less secure; use that wiki's URL if you trust it"
                )
                continue
            return cls(endpoint, siteinfo, timeout, log, deadline, user_agent)

        raise ApiError(
            "no usable MediaWiki API found:\n  " + "\n  ".join(failures)
        )

    def fetch_siteinfo(self) -> dict:
        data = self.post({"meta": "siteinfo", "siprop": "general"})
        self.siteinfo = data["query"]["general"]
        return self.siteinfo

    def login(self, user: str, password: str) -> None:
        """Log in with a bot password. The session lives in this object."""
        data = self.post({"meta": "tokens", "type": "login"})
        token = data["query"]["tokens"]["logintoken"]
        result = self.post(
            {"action": "login", "lgname": user, "lgpassword": password,
             "lgtoken": token}
        ).get("login")
        if not isinstance(result, dict) or result.get("result") != "Success":
            reason = result.get("reason") if isinstance(result, dict) else None
            raise ApiError(
                "login failed" + (f": {clean(reason)}" if isinstance(reason, str) else "")
                + " (check MWC_BOT_USER, which has the form User@botname, "
                "and MWC_BOT_PASSWORD)"
            )

    def logout(self) -> None:
        """End the session on the wiki."""
        # Ending the session is wanted even if the time limit is used up.
        self._deadline = Deadline(self._timeout)
        token = self.post({"meta": "tokens", "type": "csrf"})["query"]["tokens"]["csrftoken"]
        self.post({"action": "logout", "token": token})

    def post(self, params: Mapping[str, str]) -> dict:
        """Run one query. POST keeps secrets out of web server logs."""
        request = urllib.request.Request(
            self.endpoint,
            data=urlencode({**_COMMON, **params}).encode("utf-8"),
            headers={"User-Agent": self._user_agent},
        )
        try:
            timeout = self._deadline.timeout(self._timeout)
            with self._opener.open(request, timeout=timeout) as response:
                body = _read_limited(response, MAX_API_RESPONSE_BYTES, self._deadline)
        except urllib.error.HTTPError as exc:
            with exc:  # an HTTPError holds the response; close it
                raise ApiError(
                    f"the API answered with {_describe_http_error(exc)}"
                ) from None
        except _NETWORK_ERRORS as exc:
            self._deadline.check()  # a timeout may just be the time limit
            raise ApiError(f"request failed: {_describe_exception(exc)}") from None
        try:
            data = json.loads(body)
        except (ValueError, *_HOSTILE_INPUT_ERRORS):
            raise ApiError("the API did not answer with JSON") from None
        if not isinstance(data, dict):
            raise ApiError("unexpected answer from the API")
        if "error" in data:
            raise ApiError(_describe_error(data["error"]))
        for module, warning in (data.get("warnings") or {}).items():
            text = warning.get("warnings", warning) if isinstance(warning, dict) else warning
            self._log(f"API warning ({clean(module)}): {clean(text)}")
        return data

    def query_all(self, params: Mapping[str, str]) -> Iterator[dict]:
        """Yield one answer per result batch, following API continuation."""
        continuation: dict = {"continue": ""}
        seen: set[str] = set()
        for _ in range(MAX_BATCHES):
            data = self.post({**params, **continuation})
            yield data
            if "continue" not in data:
                return
            continuation = data["continue"]
            try:
                marker = json.dumps(continuation, sort_keys=True)
            except (TypeError, ValueError, *_HOSTILE_INPUT_ERRORS):
                raise ApiError("unexpected continuation data from the API") from None
            if marker in seen:
                raise ApiError("the API repeated a continuation marker")
            seen.add(marker)
        raise ApiError(f"the result has more than {MAX_BATCHES} batches; giving up")


def _candidates(
    wiki: WikiUrl, timeout: float, log: Log, deadline: Deadline, user_agent: str
) -> Iterator[str]:
    """Endpoints to try, best first. The page is only loaded when needed."""
    tried: set[str] = set()
    if not wiki.short_url:
        for candidate in wiki.api_candidates:
            tried.add(candidate)
            yield candidate

    log("Looking up the API location advertised by the wiki page")
    try:
        body, final_url = _get(
            wiki.url, timeout, deadline, wiki.url, user_agent, allow_http_error=True,
            limit=MAX_PAGE_BYTES, truncate=True,
        )
        advertised = find_edit_uri(body.decode("utf-8", "replace"), final_url)
    except _NETWORK_ERRORS as exc:
        log(f"Could not load the wiki page: {_describe_exception(exc)}")
        advertised = None

    for candidate in (advertised, *wiki.api_candidates):
        if candidate and candidate not in tried:
            tried.add(candidate)
            yield candidate


def _read_limited(
    response, limit: int, deadline: Deadline, truncate: bool = False
) -> bytes:
    """Read at most ``limit`` bytes, and never past the deadline.

    A longer answer is an error, or with ``truncate`` just cut off.
    """
    chunks: list[bytes] = []
    total = 0
    while True:
        deadline.check()
        # One byte more than allowed shows that there is too much.
        chunk = response.read(min(_CHUNK_BYTES, limit - total + 1))
        if not chunk:
            return b"".join(chunks)
        total += len(chunk)
        if total > limit:
            if truncate:
                chunks.append(chunk[: len(chunk) - (total - limit)])
                return b"".join(chunks)
            raise ApiError(f"the answer is larger than {limit} bytes; giving up")
        chunks.append(chunk)


def _get(
    url: str, timeout: float, deadline: Deadline, origin: str, user_agent: str,
    allow_http_error: bool = False, limit: int | None = None, truncate: bool = False,
):
    """GET without secrets. Returns (body, URL after redirects).

    Redirects are followed only within the host (and security level) of
    ``origin``.
    """
    limit = MAX_API_RESPONSE_BYTES if limit is None else limit
    # Browsers show spaces and non-ASCII characters unencoded; encode them.
    url = quote(url.split("#", 1)[0], safe=":/?&=%@!$'()*+,;[]~-._")
    request = urllib.request.Request(url, headers={"User-Agent": user_agent})
    try:
        timeout = deadline.timeout(timeout)
        opener = urllib.request.build_opener(_SameHostRedirect(origin))
        with opener.open(request, timeout=timeout) as response:
            return _read_limited(response, limit, deadline, truncate), response.geturl()
    except urllib.error.HTTPError as exc:
        with exc:  # an HTTPError holds the response; close it
            # A page that was never created answers 404 but still is a
            # complete MediaWiki page.
            if allow_http_error:
                return _read_limited(exc, limit, deadline, truncate), exc.geturl()
            raise ApiError(_describe_http_error(exc)) from None


def _describe_exception(exc: BaseException) -> str:
    if isinstance(exc, urllib.error.URLError):
        return str(exc.reason)
    if isinstance(exc, (KeyError, TypeError, ValueError, *_HOSTILE_INPUT_ERRORS)):
        return "not a MediaWiki API answer"
    return str(exc) or type(exc).__name__


def _describe_http_error(exc: urllib.error.HTTPError) -> str:
    text = f"HTTP status {exc.code}"
    headers = exc.headers
    if headers is not None and (headers.get("cf-mitigated") or "").lower() == "challenge":
        return (
            f"{text}: Cloudflare, which protects this site, demanded a bot "
            "challenge that this program cannot answer. The wiki itself was "
            "not reached. Try again later, or ask the site operators to allow "
            "API clients"
        )
    if 300 <= exc.code < 400:
        return (
            f"{text}: redirect refused, it would leave the wiki's host or be "
            "less secure; use the wiki's real URL"
        )
    if exc.code == 403:
        return (
            f"{text}: the server refused the request (some sites block "
            "automated clients)"
        )
    if exc.code == 429:
        return f"{text}: too many requests; try again later"
    return text


def _describe_error(error) -> str:
    if not isinstance(error, dict):
        return "the API reported an error"
    code = _error_code(error)
    hints = {
        "bad_wltoken": "the watchlist token was rejected; see "
        "Special:Preferences, 'Watchlist', 'Manage tokens'",
        "bad_wlowner": "the wiki does not know this user",
        READ_DENIED: READ_DENIED_MESSAGE,
    }
    info = clean(error.get("info", "API error"))
    return f"{hints.get(code, info)} (code: {clean(code)})"


def _error_code(error) -> str:
    code = error.get("code") if isinstance(error, dict) else None
    return code if isinstance(code, str) else "unknown"
