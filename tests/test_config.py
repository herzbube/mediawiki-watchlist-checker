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

import os
import tempfile
import unittest
from pathlib import Path

from mediawiki_watchlist_checker import ConfigError, load_settings
from mediawiki_watchlist_checker import config as c

ENV = {
    c.WIKI_URL: "env-url", c.PAGE: "env-page",
    c.TIMEFRAME: "1", c.WATCHLIST_TOKEN: "env-token", c.USER: "env-user",
}
BOT = {c.BOT_USER: "Env@bot", c.BOT_PASSWORD: "env-bot-password"}
BASE = {c.WIKI_URL: "env-url", c.PAGE: "env-page", c.TIMEFRAME: "1"}


class ConfigTest(unittest.TestCase):
    def write(self, text):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "test.conf"
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_environment_only(self):
        settings = load_settings({}, ENV)
        self.assertEqual((settings.page, settings.watchlist_token, settings.quiet), ("env-page", "env-token", False))
        self.assertNotIn("env-token", repr(settings))

    def test_precedence(self):
        path = self.write("# comment\n\nMWC_PAGE = file page\nMWC_WATCHLIST_TOKEN=file=token\nMWC_QUIET=yes\n")
        settings = load_settings({c.PAGE: "cli page", c.WATCHLIST_TOKEN: "ignored"}, ENV, path)
        self.assertEqual(settings.page, "cli page")
        self.assertEqual(settings.watchlist_token, "env-token")
        self.assertEqual(settings.wiki_url, "env-url")
        self.assertTrue(settings.quiet)
        self.assertEqual(load_settings({}, ENV, path).page, "env-page")

    def test_secrets_and_users_are_not_taken_from_the_command_line(self):
        command_line = {
            c.WATCHLIST_TOKEN: "cli-token", c.USER: "cli-user",
            c.BOT_USER: "cli@bot", c.BOT_PASSWORD: "cli-password",
        }
        settings = load_settings(command_line, ENV)
        self.assertEqual((settings.watchlist_token, settings.user), ("env-token", "env-user"))
        self.assertEqual((settings.bot_user, settings.bot_password), (None, None))
        settings = load_settings(command_line, {**BASE, **BOT})
        self.assertEqual((settings.bot_user, settings.watchlist_token), ("Env@bot", None))
        self.assertTrue(settings.uses_bot_login)

    def test_secrets_are_not_in_repr(self):
        for env in (ENV, {**BASE, **BOT}):
            text = repr(load_settings({}, env))
            for secret in ("env-token", "env-user", "Env@bot", "env-bot-password"):
                self.assertNotIn(secret, text)

    def test_user_prefix_is_removed(self):
        self.assertEqual(load_settings({}, {**ENV, c.USER: "User: Foo"}).user, "Foo")

    def test_credential_combinations(self):
        wrong = [
            {**ENV, **BOT},                                    # both modes
            {**ENV, c.BOT_USER: "Env@bot"},                    # both, incomplete
            {**BASE, c.WATCHLIST_TOKEN: "k"},                          # token without user
            {**BASE, c.USER: "u"},                             # user only
            {**BASE, **BOT, c.USER: "u"},                      # user with bot login
            {**BASE, c.BOT_USER: "Env@bot"},                   # half a bot login
            {**BASE, c.BOT_PASSWORD: "p"},
            BASE,                                              # nothing
        ]
        for env in wrong:
            with self.subTest(env=sorted(env)), self.assertRaises(ConfigError):
                load_settings({}, env)

    def test_config_file_may_hold_the_bot_login(self):
        path = self.write(f"{c.BOT_USER}=File@bot\n{c.BOT_PASSWORD}=file-password\n")
        settings = load_settings({}, BASE, path)
        self.assertEqual(settings.bot_user, "File@bot")

    def test_plain_http_is_refused_by_default_and_can_be_allowed(self):
        self.assertFalse(load_settings({}, ENV).allow_plain_http)
        for value, expected in (("true", True), ("0", False), ("yes", True)):
            env = {**ENV, c.ALLOW_PLAIN_HTTP: value}
            self.assertEqual(load_settings({}, env).allow_plain_http, expected)
        self.assertTrue(load_settings({c.ALLOW_PLAIN_HTTP: "true"}, ENV).allow_plain_http)
        with self.assertRaisesRegex(ConfigError, "MWC_ALLOW_PLAIN_HTTP"):
            load_settings({}, {**ENV, c.ALLOW_PLAIN_HTTP: "maybe"})

    @unittest.skipUnless(os.name == "posix", "needs POSIX permissions")
    def test_warning_about_a_config_file_that_others_can_read(self):
        secret = self.write(f"{c.BOT_USER}=File@bot\n{c.BOT_PASSWORD}=file-password\n")
        harmless = self.write("MWC_PAGE=file page\n")
        for mode, path, expected in (
            (0o644, secret, True), (0o640, secret, True), (0o604, secret, True),
            (0o600, secret, False), (0o400, secret, False),
            (0o644, harmless, False),
        ):
            with self.subTest(mode=oct(mode), path=path == secret):
                os.chmod(path, mode)
                warnings = []
                env = BASE if path == secret else ENV
                load_settings({}, env, path, warnings.append)
                self.assertEqual(len(warnings), 1 if expected else 0)
                for text in warnings:
                    self.assertNotIn("file-password", text)
                    self.assertIn("chmod 600", text)

    def test_user_agent(self):
        self.assertIsNone(load_settings({}, ENV).user_agent)
        self.assertEqual(load_settings({c.USER_AGENT: "cli"}, ENV).user_agent, "cli")
        env = {**ENV, c.USER_AGENT: "env"}
        self.assertEqual(load_settings({}, env).user_agent, "env")
        self.assertEqual(load_settings({c.USER_AGENT: "cli"}, env).user_agent, "cli")
        with self.assertRaises(ConfigError):
            load_settings({}, {**ENV, c.USER_AGENT: "x" * 201})

    def test_config_file_from_environment(self):
        path = self.write("MWC_PAGE=file page\n")
        self.assertEqual(load_settings({}, {**ENV, c.CONFIG_FILE: path}).page, "env-page")
        env = {k: v for k, v in ENV.items() if k != c.PAGE}
        self.assertEqual(load_settings({}, {**env, c.CONFIG_FILE: path}).page, "file page")

    def test_empty_value_counts_as_unset(self):
        self.assertEqual(load_settings({}, ENV, self.write("MWC_PAGE=\n")).page, "env-page")

    def test_errors_do_not_leak_lines(self):
        for text in ("secret123\n", "MWC_WATCHLISTTOKEN=secret123\n"):
            with self.assertRaises(ConfigError) as caught:
                load_settings({}, ENV, self.write(text))
            self.assertNotIn("secret123", str(caught.exception))

    def test_invalid_values(self):
        for override in ({c.TIMEFRAME: "0"}, {c.TIMEFRAME: "-5"}, {c.TIMEFRAME: "7d"},
                         {c.TIMEFRAME: "9" * 5000}, {c.QUIET: "maybe"}, {c.PAGE: ""}):
            with self.subTest(override=override), self.assertRaises(ConfigError):
                load_settings({}, {**ENV, **override})

    def test_missing_file(self):
        with self.assertRaisesRegex(ConfigError, "cannot read"):
            load_settings({}, ENV, "/nonexistent/x.conf")


if __name__ == "__main__":
    unittest.main()
