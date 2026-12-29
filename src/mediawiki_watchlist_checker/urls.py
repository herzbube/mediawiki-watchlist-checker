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

"""Derive the API location from the URL of a wiki page."""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

from .errors import ConfigError

_DEFAULT_PORTS = {"http": 80, "https": 443}


@dataclass(frozen=True)
class WikiUrl:
    url: str
    # Script paths of api.php that follow directly from the URL.
    api_candidates: tuple[str, ...]
    # True if the URL does not name index.php ("short URL"), so the location
    # of api.php has to be discovered from the page itself.
    short_url: bool


def parse_wiki_url(url: str) -> WikiUrl:
    """Understand the usual MediaWiki URL schemes of any page of the wiki.

    * ``.../index.php/Main_Page``        (path info)
    * ``.../index.php?title=Main_Page``  (query string)
    * ``.../wiki/Main_Page``             (short URL)
    """
    try:
        parts = urlsplit(url)
        parts.port  # raises ValueError for a malformed port
    except ValueError:
        raise ConfigError("the wiki URL is malformed") from None
    if parts.scheme not in _DEFAULT_PORTS or not parts.hostname:
        raise ConfigError("the wiki URL must start with http:// or https://")
    if parts.username is not None or parts.password is not None:
        raise ConfigError("the wiki URL must not contain credentials")

    def build(path: str) -> str:
        return urlunsplit((parts.scheme, parts.netloc, path, "", ""))

    match = re.match(r"^(.*?)/index\.php(?:/.*)?$", parts.path)
    if match:
        return WikiUrl(url, (build(match.group(1) + "/api.php"),), False)
    return WikiUrl(url, (build("/w/api.php"), build("/api.php")), True)


class _EditUriParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.href: str | None = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "link" and attributes.get("rel") == "EditURI" and self.href is None:
            self.href = attributes.get("href")


def find_edit_uri(html: str, page_url: str) -> str | None:
    """Return the api.php URL a MediaWiki page advertises, if any."""
    parser = _EditUriParser()
    parser.feed(html)
    if not parser.href:
        return None
    try:
        parts = urlsplit(urljoin(page_url, parser.href))
    except ValueError:
        return None
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def is_safe_endpoint(wiki_url: str, api_url: str) -> bool:
    """May credentials be sent to ``api_url``?

    Only to the same host (give or take a leading "www.") as the wiki URL, and
    never downgraded from https to http. The port must match, except for an
    upgrade from the default http port to the default https port.
    """
    try:
        origin, target = urlsplit(wiki_url), urlsplit(api_url)
        origin_port = origin.port or _DEFAULT_PORTS[origin.scheme]
        target_port = target.port or _DEFAULT_PORTS[target.scheme]
    except (ValueError, KeyError):
        return False

    def host(parts):
        return (parts.hostname or "").removeprefix("www.")

    if host(origin) != host(target) or target.username is not None:
        return False
    if origin.scheme == target.scheme:
        return origin_port == target_port
    return (
        origin.scheme == "http"
        and target.scheme == "https"
        and (origin_port, target_port) == (80, 443)
    )
