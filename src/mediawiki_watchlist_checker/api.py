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
import urllib.error
import urllib.request
from typing import Callable, Iterator, Mapping
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

from .errors import ApiError
from .text import clean
from .urls import WikiUrl, find_edit_uri, is_safe_endpoint

USER_AGENT = "mediawiki-watchlist-checker/1.0"
_COMMON = {"action": "query", "format": "json", "formatversion": "2"}
_NETWORK_ERRORS = (OSError, http.client.HTTPException, ValueError)

Log = Callable[[str], None]

READ_DENIED = "readapidenied"
READ_DENIED_MESSAGE = (
    "this wiki does not allow anonymous read access; log in with a bot "
    "password (MWC_BOT_USER and MWC_BOT_PASSWORD)"
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class MediaWikiApi:
    def __init__(
        self, endpoint: str, siteinfo: dict | None, timeout: float, log: Log
    ):
        self.endpoint = endpoint
        # None if the wiki refused to tell before logging in.
        self.siteinfo = siteinfo
        self._timeout = timeout
        self._log = log
        # Requests carrying secrets must not be redirected elsewhere. The
        # cookies of a login stay in this object.
        self._opener = urllib.request.build_opener(
            _NoRedirect, urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

    @classmethod
    def discover(
        cls, wiki: WikiUrl, timeout: float, log: Log
    ) -> "MediaWikiApi":
        """Find api.php. No secrets are sent while doing so.

        On a wiki that requires logging in to read, the endpoint is accepted
        although its site information is still unknown (``siteinfo`` is None).
        """
        failures: list[str] = []
        for candidate in _candidates(wiki, timeout, log):
            shown = clean(candidate)
            if not is_safe_endpoint(wiki.url, candidate):
                failures.append(f"{shown}: not on the same host or less secure")
                continue
            log(f"Probing API endpoint {shown}")
            query = urlencode({**_COMMON, "meta": "siteinfo", "siprop": "general"})
            try:
                body, final_url = _get(f"{candidate}?{query}", timeout)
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
            except (*_NETWORK_ERRORS, KeyError, TypeError) as exc:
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
            return cls(endpoint, siteinfo, timeout, log)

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
        token = self.post({"meta": "tokens", "type": "csrf"})["query"]["tokens"]["csrftoken"]
        self.post({"action": "logout", "token": token})

    def post(self, params: Mapping[str, str]) -> dict:
        """Run one query. POST keeps secrets out of web server logs."""
        request = urllib.request.Request(
            self.endpoint,
            data=urlencode({**_COMMON, **params}).encode("utf-8"),
            headers={"User-Agent": USER_AGENT},
        )
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                body = response.read()
        except urllib.error.HTTPError as exc:
            with exc:  # an HTTPError holds the response; close it
                raise ApiError(
                    f"the API answered with {_describe_http_error(exc)}"
                ) from None
        except _NETWORK_ERRORS as exc:
            raise ApiError(f"request failed: {_describe_exception(exc)}") from None
        try:
            data = json.loads(body)
        except ValueError:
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
        while True:
            data = self.post({**params, **continuation})
            yield data
            if "continue" not in data:
                return
            continuation = data["continue"]
            marker = json.dumps(continuation, sort_keys=True)
            if marker in seen:
                raise ApiError("the API repeated a continuation marker")
            seen.add(marker)


def _candidates(wiki: WikiUrl, timeout: float, log: Log) -> Iterator[str]:
    """Endpoints to try, best first. The page is only loaded when needed."""
    tried: set[str] = set()
    if not wiki.short_url:
        for candidate in wiki.api_candidates:
            tried.add(candidate)
            yield candidate

    log("Looking up the API location advertised by the wiki page")
    try:
        body, final_url = _get(wiki.url, timeout, allow_http_error=True)
        advertised = find_edit_uri(body.decode("utf-8", "replace"), final_url)
    except _NETWORK_ERRORS as exc:
        log(f"Could not load the wiki page: {_describe_exception(exc)}")
        advertised = None

    for candidate in (advertised, *wiki.api_candidates):
        if candidate and candidate not in tried:
            tried.add(candidate)
            yield candidate


def _get(url: str, timeout: float, allow_http_error: bool = False):
    """GET without secrets. Returns (body, URL after redirects)."""
    # Browsers show spaces and non-ASCII characters unencoded; encode them.
    url = quote(url.split("#", 1)[0], safe=":/?&=%@!$'()*+,;[]~-._")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read(), response.geturl()
    except urllib.error.HTTPError as exc:
        with exc:  # an HTTPError holds the response; close it
            # A page that was never created answers 404 but still is a
            # complete MediaWiki page.
            if allow_http_error:
                return exc.read(), exc.geturl()
            raise ApiError(_describe_http_error(exc)) from None


def _describe_exception(exc: BaseException) -> str:
    if isinstance(exc, urllib.error.URLError):
        return str(exc.reason)
    if isinstance(exc, (KeyError, TypeError, ValueError)):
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
