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

"""Check whether a wiki page appears on a MediaWiki user's watchlist."""

from ._version import __version__
from .checker import CheckResult, check_watchlist
from .config import Settings, load_settings
from .errors import ApiError, ConfigError, WatchlistCheckerError

__all__ = [
    "ApiError",
    "CheckResult",
    "ConfigError",
    "Settings",
    "WatchlistCheckerError",
    "check_watchlist",
    "load_settings",
]
