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

"""Exceptions raised by the library."""


class WatchlistCheckerError(Exception):
    """Base class for all expected errors."""


class ConfigError(WatchlistCheckerError):
    """A parameter is missing or invalid."""


class ApiError(WatchlistCheckerError):
    """The wiki could not be reached or returned an unusable answer."""
