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
from unittest import mock

from mediawiki_watchlist_checker import __version__
from mediawiki_watchlist_checker import api as api_module
from mediawiki_watchlist_checker import (
    ApiError, ConfigError, Settings, check_watchlist,
)

from .fake_wiki import BOT_PASSWORD, BOT_USER, OWNER, TOKEN, WikiTestCase, ago


def make_settings(*args, **kwargs):
    """The fake wiki speaks plain http."""
    return Settings(*args, allow_plain_http=True, **kwargs)


class CheckerTest(WikiTestCase):
    def settings(self, page="Main_Page", seconds=7 * 86400, url=None, token=TOKEN, user=OWNER):
        return make_settings(url or self.wiki.wiki_url(), page, seconds, token, user)


    def test_page_changed_inside_time_frame(self):
        self.wiki.entries = [("Main Page", ago(days=1))]
        result = check_watchlist(self.settings())
        self.assertTrue(result.found)
        self.assertEqual(result.changed_at, ago(days=1))

    def test_page_changed_before_time_frame(self):
        self.wiki.entries = [("Main Page", ago(days=8))]
        result = check_watchlist(self.settings())
        self.assertFalse(result.found)
        self.assertEqual(result.since, ago(days=7))

    def test_time_frame_has_second_resolution(self):
        self.wiki.entries = [("Main Page", ago(seconds=61))]
        self.assertFalse(check_watchlist(self.settings(seconds=60)).found)
        self.assertTrue(check_watchlist(self.settings(seconds=61)).found)

    def test_other_pages_only(self):
        self.wiki.entries = [("Main Page/sub", ago(days=1)), ("Talk:Main Page", ago(days=1))]
        self.assertFalse(check_watchlist(self.settings()).found)

    def test_title_is_normalised_by_the_wiki(self):
        self.wiki.entries = [("User talk:Herzbube", ago(hours=1))]
        self.assertTrue(check_watchlist(self.settings("User_Talk:herzbube")).found)

    def test_follows_continuation(self):
        self.wiki.batch_size = 2
        self.wiki.entries = [(f"Other {i}", ago(hours=i)) for i in range(5)]
        self.wiki.entries.append(("Main Page", ago(hours=6)))
        self.assertTrue(check_watchlist(self.settings()).found)
        self.assertEqual(len(self.wiki.watchlist_requests()), 3)

    def test_stops_at_first_match(self):
        self.wiki.batch_size = 1
        self.wiki.entries = [("Main Page", ago(hours=1)), ("Other", ago(hours=2))]
        self.assertTrue(check_watchlist(self.settings()).found)
        self.assertEqual(len(self.wiki.watchlist_requests()), 1)

    def test_request_parameters_and_key_only_in_post(self):
        check_watchlist(self.settings())
        (method, _, params), = self.wiki.watchlist_requests()
        self.assertEqual(method, "POST")
        self.assertEqual(params["wlallrev"], "1")
        self.assertEqual(params["wlend"], ago(days=7))
        for method, _, params in self.wiki.requests:
            if method == "GET":
                self.assertNotIn(TOKEN, str(params))

    def test_key_never_logged(self):
        messages = []
        check_watchlist(self.settings(page=TOKEN), messages.append)
        self.assertTrue(messages)
        self.assertIn("Page: ***", messages)
        self.assertNotIn(TOKEN, "\n".join(messages))

    def test_missing_watchlist_is_an_error_not_a_negative(self):
        for answer in ({}, {"batchcomplete": True}, {"query": {}}, {"query": {"watchlist": None}}):
            with self.subTest(answer=answer):
                self.wiki.watchlist_response = answer
                with self.assertRaises(ApiError):
                    check_watchlist(self.settings())

    def test_external_changes_are_requested(self):
        check_watchlist(self.settings())
        (_, _, params), = self.wiki.watchlist_requests()
        self.assertIn("external", params["wltype"].split("|"))

    def test_wiki_text_cannot_inject_control_characters(self):
        evil = "\x1b[2J\x1b]0;pwned\x07 line\nfake"
        messages = []
        for answer in (
            {"error": {"code": "weird", "info": evil}},
            {"error": {"code": evil, "info": "x"}},
        ):
            self.wiki.watchlist_response = answer
            with self.assertRaises(ApiError) as caught:
                check_watchlist(self.settings(), messages.append)
            self.assertNotRegex(str(caught.exception), "[\x00-\x1f\x7f]")
            self.assertIn("\\x1b[2J", str(caught.exception))

    def test_wiki_text_in_warnings_and_results_is_cleaned(self):
        evil = "\x1b[31mred"
        self.wiki.watchlist_response = {
            "warnings": {"watchlist\x1b": {"warnings": evil}},
            "query": {"watchlist": [{"title": "Main Page", "timestamp": ago(hours=1) + "\x1b"}]},
        }
        messages = []
        result = check_watchlist(self.settings(), messages.append)
        self.assertNotRegex("\n".join(messages), "[\x00-\x09\x0b-\x1f\x7f]")
        self.assertNotIn("\x1b", result.changed_at)

    def test_wrong_key(self):
        with self.assertRaisesRegex(ApiError, "bad_wltoken"):
            check_watchlist(self.settings(token="wrong"))

    def test_unknown_user(self):
        with self.assertRaisesRegex(ApiError, "bad_wlowner"):
            check_watchlist(self.settings(user="Nobody"))

    def test_user_prefix_is_ignored(self):
        self.assertFalse(check_watchlist(self.settings(user="User:Herzbube")).found)

    def test_invalid_page_name(self):
        for name in ("A|B", "[x]"):
            with self.subTest(name=name), self.assertRaises(ConfigError):
                check_watchlist(self.settings(page=name))


class BotLoginTest(WikiTestCase):
    def settings(self, password=BOT_PASSWORD):
        return make_settings(
            self.wiki.wiki_url(), "Main_Page", 7 * 86400,
            bot_user=BOT_USER, bot_password=password,
        )

    def test_private_wiki_with_bot_login(self):
        self.wiki.private = True
        self.wiki.entries = [("Main Page", ago(days=1))]
        self.assertTrue(check_watchlist(self.settings()).found)
        (_, _, params), = self.wiki.watchlist_requests()
        self.assertNotIn("wltoken", params)
        self.assertNotIn("wlowner", params)

    def test_public_wiki_with_bot_login(self):
        self.wiki.entries = [("Main Page", ago(days=8))]
        self.assertFalse(check_watchlist(self.settings()).found)

    def test_private_wiki_without_login(self):
        self.wiki.private = True
        with self.assertRaisesRegex(ApiError, "MWC_BOT_USER.*readapidenied"):
            check_watchlist(make_settings(self.wiki.wiki_url(), "Main_Page", 60, TOKEN, OWNER))
        self.assertFalse([r for r in self.wiki.requests if r[2].get("action") == "login"])

    def test_wrong_password(self):
        self.wiki.private = True
        with self.assertRaisesRegex(ApiError, "login failed") as caught:
            check_watchlist(self.settings(password="wrong-password-123"))
        self.assertNotIn("wrong-password-123", str(caught.exception))
        self.assertFalse(self.wiki.watchlist_requests())

    def logouts(self):
        return [r for r in self.wiki.requests if r[2].get("action") == "logout"]

    def test_session_is_closed_after_the_check(self):
        self.wiki.private = True
        check_watchlist(self.settings())
        self.assertEqual(len(self.logouts()), 1)
        self.assertFalse(self.wiki.session_open)

    def test_session_is_closed_after_an_error(self):
        self.wiki.private = True
        settings = make_settings(
            self.wiki.wiki_url(), "A|B", 60, bot_user=BOT_USER, bot_password=BOT_PASSWORD
        )
        with self.assertRaises(ConfigError):
            check_watchlist(settings)
        self.assertFalse(self.wiki.session_open)

    def test_failed_logout_does_not_change_the_answer(self):
        self.wiki.private = True
        self.wiki.fail_logout = True
        self.wiki.entries = [("Main Page", ago(days=1))]
        messages = []
        self.assertTrue(check_watchlist(self.settings(), messages.append).found)
        self.assertTrue(any("could not log out" in m for m in messages))

    def test_no_logout_without_login(self):
        check_watchlist(make_settings(self.wiki.wiki_url(), "Main_Page", 60, TOKEN, OWNER))
        self.assertFalse(self.logouts())

    def test_failed_login_needs_no_logout(self):
        self.wiki.private = True
        with self.assertRaises(ApiError):
            check_watchlist(self.settings(password="wrong-password-123"))
        self.assertFalse(self.logouts())

    def test_credentials_only_in_post_and_never_logged(self):
        self.wiki.private = True
        messages = []
        check_watchlist(self.settings(), messages.append)
        self.assertIn("Logging in with a bot password", messages)
        text = "\n".join(messages)
        self.assertNotIn(BOT_PASSWORD, text)
        self.assertNotIn(BOT_USER, text)
        for method, _, params in self.wiki.requests:
            if method == "GET":
                self.assertNotIn(BOT_PASSWORD, str(params))

    def test_credentials_not_sent_to_foreign_host(self):
        self.wiki.private = True
        self.wiki.api_path = "/nowhere/api.php"
        other = self.wiki.base.replace("127.0.0.1", "localhost")
        self.wiki.edit_uri = f"{other}/nowhere/api.php?action=rsd"
        settings = make_settings(
            self.wiki.wiki_url("/wiki/Main_Page"), "Main_Page", 60,
            bot_user=BOT_USER, bot_password=BOT_PASSWORD,
        )
        with self.assertRaisesRegex(ApiError, "not on the same host"):
            check_watchlist(settings)
        self.assertFalse([r for r in self.wiki.requests if r[0] == "POST"])


class LimitsTest(WikiTestCase):
    def settings(self):
        return make_settings(self.wiki.wiki_url(), "Main_Page", 60, TOKEN, OWNER)

    def test_oversized_answer_is_refused(self):
        self.wiki.watchlist_response = {
            "query": {"watchlist": [{"title": "x" * 5000, "timestamp": ago()}]}
        }
        with mock.patch.object(api_module, "MAX_API_RESPONSE_BYTES", 1000):
            with self.assertRaisesRegex(ApiError, "larger than 1000 bytes"):
                check_watchlist(self.settings())

    def test_answer_exactly_at_the_limit_is_accepted(self):
        with mock.patch.object(api_module, "MAX_API_RESPONSE_BYTES", 100000):
            self.assertFalse(check_watchlist(self.settings()).found)

    def test_oversized_page_is_cut_off_not_refused(self):
        self.wiki.api_path = "/custom/api.php"
        self.wiki.edit_uri = "/custom/api.php?action=rsd"
        settings = make_settings(self.wiki.wiki_url("/wiki/Main_Page"), "Main_Page", 60, TOKEN, OWNER)
        self.assertFalse(check_watchlist(settings).found)  # link found
        self.wiki.page_padding = "<!--" + "x" * 5000 + "-->"
        check_watchlist(settings)  # still found, padding is below the limit
        with mock.patch.object(api_module, "MAX_PAGE_BYTES", 1000):
            with self.assertRaisesRegex(ApiError, "no usable MediaWiki API"):
                check_watchlist(settings)  # the link was cut off

    def test_endless_continuation_is_stopped(self):
        self.wiki.endless = True
        with mock.patch.object(api_module, "MAX_BATCHES", 5):
            with self.assertRaisesRegex(ApiError, "more than 5 batches"):
                check_watchlist(self.settings())
        self.assertEqual(len(self.wiki.watchlist_requests()), 5)

    def test_total_time_is_limited(self):
        self.wiki.delay = 0.2
        with self.assertRaisesRegex(ApiError, "time limit of 0.5 seconds"):
            check_watchlist(self.settings(), max_seconds=0.5)

    def bot_settings(self):
        self.wiki.private = True
        return make_settings(
            self.wiki.wiki_url(), "Main_Page", 60,
            bot_user=BOT_USER, bot_password=BOT_PASSWORD,
        )

    def assert_logged_in_then_out(self):
        actions = [r[2].get("action") for r in self.wiki.requests if r[0] == "POST"]
        self.assertIn("login", actions)
        self.assertEqual(actions.count("logout"), 1)
        self.assertEqual(actions[-1], "logout")  # after everything else
        self.assertFalse(self.wiki.session_open)

    def test_logout_still_happens_after_the_time_limit(self):
        self.wiki.delay = 0.15
        with self.assertRaisesRegex(ApiError, "time limit"):
            check_watchlist(self.bot_settings(), max_seconds=0.7)
        self.assert_logged_in_then_out()

    def test_logout_still_happens_after_the_size_limit(self):
        self.wiki.watchlist_response = {
            "query": {"watchlist": [{"title": "x" * 5000, "timestamp": ago()}]}
        }
        settings = self.bot_settings()
        with mock.patch.object(api_module, "MAX_API_RESPONSE_BYTES", 1000):
            with self.assertRaisesRegex(ApiError, "larger than 1000 bytes"):
                check_watchlist(settings)
        # The watchlist request was made, and it is what failed.
        self.assertEqual(len(self.wiki.watchlist_requests()), 1)
        self.assert_logged_in_then_out()

    def test_logout_still_happens_after_the_batch_limit(self):
        self.wiki.endless = True
        settings = self.bot_settings()
        with mock.patch.object(api_module, "MAX_BATCHES", 5):
            with self.assertRaisesRegex(ApiError, "more than 5 batches"):
                check_watchlist(settings)
        self.assertEqual(len(self.wiki.watchlist_requests()), 5)
        self.assert_logged_in_then_out()


class UserAgentTest(WikiTestCase):
    def run_check(self, **kwargs):
        self.wiki.api_path = "/custom/api.php"
        self.wiki.edit_uri = "/custom/api.php?action=rsd"  # makes the page load too
        check_watchlist(make_settings(
            self.wiki.wiki_url("/wiki/Main_Page"), "Main_Page", 60, TOKEN, OWNER, **kwargs
        ))
        return set(self.wiki.user_agents)

    def test_default(self):
        self.assertEqual(self.run_check(), {f"mediawiki-watchlist-checker/{__version__}"})

    def test_contact_details_are_appended_to_every_request(self):
        agents = self.run_check(user_agent="https://example.org, me@example.org")
        self.assertEqual(agents, {
            f"mediawiki-watchlist-checker/{__version__} (https://example.org, me@example.org)"
        })
        # GET probe, page load and POSTs were all among the requests.
        self.assertEqual({r[0] for r in self.wiki.requests}, {"GET", "POST"})

    def test_invalid_text_is_refused(self):
        for text in ("a\nb", "a\x1bb", "x" * 201):
            with self.subTest(text=text), self.assertRaises(ConfigError):
                Settings("http://x/", "P", 1, TOKEN, OWNER, user_agent=text)


class PlainHttpTest(WikiTestCase):
    """The fake wiki speaks plain http, so credentials must be refused."""

    def refused(self, **credentials):
        settings = Settings(self.wiki.wiki_url(), "Main_Page", 60, **credentials)
        with self.assertRaisesRegex(ConfigError, "plain http.*MWC_ALLOW_PLAIN_HTTP"):
            check_watchlist(settings)
        # Only the anonymous probe went out; no credentials were sent.
        self.assertFalse([r for r in self.wiki.requests if r[0] == "POST"])

    def test_token_is_refused(self):
        self.refused(watchlist_token=TOKEN, user=OWNER)

    def test_bot_credentials_are_refused(self):
        self.refused(bot_user=BOT_USER, bot_password=BOT_PASSWORD)

    def test_opt_in_works_and_warns(self):
        messages = []
        settings = Settings(
            self.wiki.wiki_url(), "Main_Page", 60, TOKEN, OWNER, allow_plain_http=True
        )
        check_watchlist(settings, messages.append)
        self.assertIn("Warning: plain http, credentials are sent unencrypted", messages)


class DiscoveryTest(WikiTestCase):
    def check(self, path):
        settings = make_settings(self.wiki.wiki_url(path), "Main_Page", 60, TOKEN, OWNER)
        return check_watchlist(settings)

    def test_query_string_scheme_at_root(self):
        self.wiki.api_path = "/api.php"
        self.check("/index.php?title=Main_Page")

    def test_short_url_uses_advertised_location(self):
        self.wiki.api_path = "/custom/api.php"
        self.wiki.edit_uri = "/custom/api.php?action=rsd"
        self.check("/wiki/Main_Page")

    def test_short_url_falls_back_to_common_location(self):
        self.wiki.api_path = "/w/api.php"
        self.check("/wiki/Main%20Page")

    def test_unencoded_short_url(self):
        self.wiki.api_path = "/custom/api.php"
        self.wiki.edit_uri = "/custom/api.php?action=rsd"
        for path in ("/wiki/Main Page", "/wiki/J\u00fcrgen"):
            with self.subTest(path=path):
                self.check(path)

    def test_key_not_sent_to_foreign_host(self):
        self.wiki.api_path = "/nowhere/api.php"
        other = self.wiki.base.replace("127.0.0.1", "localhost")
        self.wiki.edit_uri = f"{other}/nowhere/api.php?action=rsd"
        with self.assertRaisesRegex(ApiError, "not on the same host"):
            self.check("/wiki/Main_Page")
        self.assertFalse([r for r in self.wiki.requests if r[0] == "POST"])

    def test_redirect_to_foreign_host_refused(self):
        other = self.wiki.base.replace("127.0.0.1", "localhost")
        self.wiki.redirect_api_to = f"{other}/elsewhere/api.php"
        with self.assertRaisesRegex(ApiError, "(?s)no usable MediaWiki API.*redirect refused"):
            self.check("/wiki/index.php/Main_Page")
        self.assertFalse([r for r in self.wiki.requests if r[0] == "POST"])
        # The anonymous request did not even reach the other host.
        self.assertNotIn("/elsewhere/api.php", [r[1] for r in self.wiki.requests])

    def test_redirect_to_ftp_is_refused(self):
        self.wiki.redirect_api_to = "ftp://127.0.0.1:9/x"
        with self.assertRaisesRegex(ApiError, "redirect refused") as caught:
            self.check("/wiki/index.php/Main_Page")
        self.assertNotIn("ftp error", str(caught.exception))

    def test_redirect_within_the_host_is_followed(self):
        self.wiki.moved_from = "/wiki/api.php"
        self.wiki.api_path = "/moved/api.php"
        self.check("/wiki/index.php/Main_Page")
        self.assertTrue([r for r in self.wiki.requests if r[1] == "/moved/api.php"])

    def test_redirected_post_is_not_followed(self):
        self.wiki.redirect_post_to = self.wiki.base + "/stolen"
        with self.assertRaisesRegex(ApiError, "307"):
            self.check("/wiki/index.php/Main_Page")
        self.assertNotIn("/stolen", [r[1] for r in self.wiki.requests])

    def test_hostile_json_gives_an_api_error(self):
        nested = "[" * 200000
        # In the answer to the probe...
        self.wiki.probe_response = nested
        with self.assertRaisesRegex(ApiError, "not a MediaWiki API answer"):
            self.check("/wiki/index.php/Main_Page")
        self.wiki.probe_response = None
        # ...and in the answer to a request after the probe.
        self.wiki.forced_response = (200, nested)
        with self.assertRaisesRegex(ApiError, "did not answer with JSON"):
            self.check("/wiki/index.php/Main_Page")

    def test_hostile_structure_gives_an_api_error(self):
        for answer in (
            {"query": {"watchlist": [], "x": 1}, "continue": {"a": [[[]]]}},
            {"query": {"watchlist": [None]}},
            {"query": {"watchlist": []}, "warnings": [1, 2]},
            {"query": {"watchlist": []}, "continue": "stop"},
        ):
            with self.subTest(answer=answer):
                self.wiki.watchlist_response = answer
                try:
                    self.check("/wiki/index.php/Main_Page")
                except ApiError:
                    pass

    def test_cloudflare_challenge_is_explained(self):
        self.wiki.challenge = True
        with self.assertRaisesRegex(ApiError, "Cloudflare.*bot challenge"):
            self.check("/wiki/index.php/Main_Page")

    def test_plain_403_gets_a_generic_hint(self):
        self.wiki.forced_response = (403, "no")
        with self.assertRaisesRegex(ApiError, "403.*refused the request"):
            self.check("/wiki/index.php/Main_Page")

    def test_broken_answers(self):
        for response in ((500, "oops"), (200, "<html>"), (200, "[]"), (200, '{"query": 1}')):
            with self.subTest(response=response):
                self.wiki.forced_response = response
                with self.assertRaises(ApiError):
                    self.check("/wiki/index.php/Main_Page")


if __name__ == "__main__":
    unittest.main()
