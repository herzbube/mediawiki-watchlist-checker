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

"""Make text from the wiki safe to show on a terminal or in a log."""

import re

# C0 and C1 control characters (among them ESC, which starts terminal escape
# sequences), DEL, line and paragraph separators, and the invisible
# characters that reorder displayed text.
_UNSAFE = re.compile(
    "[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]"
)
_UNSAFE_EXCEPT_NEWLINE = re.compile(
    "[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]"
)


def _escape(match: "re.Match[str]") -> str:
    code = ord(match.group())
    return f"\\x{code:02x}" if code < 0x100 else f"\\u{code:04x}"


def clean(value: object, keep_newlines: bool = False) -> str:
    """Return ``value`` as text with unsafe characters made visible.

    Each unsafe character is replaced by an escape such as ``\\x1b``. Newlines
    are escaped too unless ``keep_newlines`` is set; that is for text written
    by this program itself, which has deliberate line breaks.
    """
    pattern = _UNSAFE_EXCEPT_NEWLINE if keep_newlines else _UNSAFE
    return pattern.sub(_escape, str(value))
