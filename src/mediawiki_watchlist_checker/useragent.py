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

"""The User-Agent header the program sends."""

from __future__ import annotations

from ._version import __version__
from .errors import ConfigError

USER_AGENT = f"mediawiki-watchlist-checker/{__version__}"
_MAX_USER_AGENT_ADDITION = 200


def build_user_agent(addition: str | None = None) -> str:
    """The User-Agent to send, optionally with contact details appended.

    Wikimedia, for example, asks API clients to say who they are and how to
    reach them: ``mediawiki-watchlist-checker/1.0.0 (https://example.org, me@example.org)``.
    """
    if not addition:
        return USER_AGENT
    if len(addition) > _MAX_USER_AGENT_ADDITION or any(
        ord(char) < 32 or ord(char) == 127 for char in addition
    ):
        raise ConfigError(
            "the user agent text must be at most "
            f"{_MAX_USER_AGENT_ADDITION} characters without control characters"
        )
    return f"{USER_AGENT} ({addition})"
