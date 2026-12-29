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

import unittest

from mediawiki_watchlist_checker.text import clean


class CleanTest(unittest.TestCase):
    def test_plain_text_is_unchanged(self):
        self.assertEqual(clean("Main Page: \u00fcber \u65e5\u672c"), "Main Page: \u00fcber \u65e5\u672c")

    def test_control_characters_are_made_visible(self):
        self.assertEqual(clean("a\x1b[2Jb\x07"), "a\\x1b[2Jb\\x07")
        self.assertEqual(clean("a\x9bb\x7f"), "a\\x9bb\\x7f")
        self.assertEqual(clean("a\u202eb\u2028"), "a\\u202eb\\u2028")

    def test_newlines(self):
        self.assertEqual(clean("a\nb\r\tc"), "a\\x0ab\\x0d\\x09c")
        self.assertEqual(clean("a\nb\x1b", keep_newlines=True), "a\nb\\x1b")

    def test_not_only_strings(self):
        self.assertEqual(clean(["x\x1b"]), "['x\\x1b']")


if __name__ == "__main__":
    unittest.main()
