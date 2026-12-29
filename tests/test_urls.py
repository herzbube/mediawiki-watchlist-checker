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

from mediawiki_watchlist_checker.errors import ConfigError
from mediawiki_watchlist_checker.urls import is_safe_endpoint, parse_wiki_url


class ParseTest(unittest.TestCase):
    def test_schemes(self):
        cases = {
            "https://isfdb.org/wiki/index.php/Main_Page":
                ("https://isfdb.org/wiki/api.php", False),
            "https://example.org/index.php?title=Main_Page&action=view":
                ("https://example.org/api.php", False),
            "https://en.wikipedia.org/wiki/Main_Page":
                ("https://en.wikipedia.org/w/api.php", True),
            "http://example.org:8080/Some_Page#top":
                ("http://example.org:8080/w/api.php", True),
            "https://example.org/": ("https://example.org/w/api.php", True),
        }
        for url, (api, short) in cases.items():
            with self.subTest(url=url):
                page = parse_wiki_url(url)
                self.assertEqual((page.api_candidates[0], page.short_url), (api, short))

    def test_rejected(self):
        for url in (
            "isfdb.org/wiki/index.php/Main_Page", "ftp://example.org/Main_Page",
            "https://u:p@example.org/index.php/Main_Page",
            "https://example.org:abc/index.php/Main_Page", "https://[/Main_Page",
        ):
            with self.subTest(url=url), self.assertRaises(ConfigError):
                parse_wiki_url(url)


class SafeEndpointTest(unittest.TestCase):
    def test_rules(self):
        origin = "https://isfdb.org/x"
        self.assertTrue(is_safe_endpoint(origin, "https://www.isfdb.org/api.php"))
        self.assertTrue(is_safe_endpoint(origin, "https://isfdb.org:443/api.php"))
        self.assertTrue(is_safe_endpoint("http://a.org/", "https://a.org/api.php"))
        for target in (
            "http://isfdb.org/api.php", "https://evil.org/api.php",
            "https://isfdb.org.evil.org/api.php", "https://isfdb.org:8443/api.php",
        ):
            with self.subTest(target=target):
                self.assertFalse(is_safe_endpoint(origin, target))


if __name__ == "__main__":
    unittest.main()
