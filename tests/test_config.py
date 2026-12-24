import tempfile
import unittest
from pathlib import Path

from mediawiki_watchlist_checker import ConfigError, load_settings
from mediawiki_watchlist_checker import config as c

ENV = {
    c.WIKI_URL: "env-url", c.PAGE: "env-page",
    c.TIMEFRAME: "1", c.API_KEY: "env-key", c.USER: "env-user",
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
        self.assertEqual((settings.page, settings.api_key, settings.quiet), ("env-page", "env-key", False))
        self.assertNotIn("env-key", repr(settings))

    def test_precedence(self):
        path = self.write("# comment\n\nMWC_PAGE = file page\nMWC_API_KEY=file=key\nMWC_QUIET=yes\n")
        settings = load_settings({c.PAGE: "cli page", c.API_KEY: "ignored"}, ENV, path)
        self.assertEqual(settings.page, "cli page")
        self.assertEqual(settings.api_key, "env-key")
        self.assertEqual(settings.wiki_url, "env-url")
        self.assertTrue(settings.quiet)
        self.assertEqual(load_settings({}, ENV, path).page, "env-page")

    def test_secrets_and_users_are_not_taken_from_the_command_line(self):
        command_line = {
            c.API_KEY: "cli-key", c.USER: "cli-user",
            c.BOT_USER: "cli@bot", c.BOT_PASSWORD: "cli-password",
        }
        settings = load_settings(command_line, ENV)
        self.assertEqual((settings.api_key, settings.user), ("env-key", "env-user"))
        self.assertEqual((settings.bot_user, settings.bot_password), (None, None))
        settings = load_settings(command_line, {**BASE, **BOT})
        self.assertEqual((settings.bot_user, settings.api_key), ("Env@bot", None))
        self.assertTrue(settings.uses_bot_login)

    def test_secrets_are_not_in_repr(self):
        for env in (ENV, {**BASE, **BOT}):
            text = repr(load_settings({}, env))
            for secret in ("env-key", "env-user", "Env@bot", "env-bot-password"):
                self.assertNotIn(secret, text)

    def test_user_prefix_is_removed(self):
        self.assertEqual(load_settings({}, {**ENV, c.USER: "User: Foo"}).user, "Foo")

    def test_credential_combinations(self):
        wrong = [
            {**ENV, **BOT},                                    # both modes
            {**ENV, c.BOT_USER: "Env@bot"},                    # both, incomplete
            {**BASE, c.API_KEY: "k"},                          # token without user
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

    def test_config_file_from_environment(self):
        path = self.write("MWC_PAGE=file page\n")
        self.assertEqual(load_settings({}, {**ENV, c.CONFIG_FILE: path}).page, "env-page")
        env = {k: v for k, v in ENV.items() if k != c.PAGE}
        self.assertEqual(load_settings({}, {**env, c.CONFIG_FILE: path}).page, "file page")

    def test_empty_value_counts_as_unset(self):
        self.assertEqual(load_settings({}, ENV, self.write("MWC_PAGE=\n")).page, "env-page")

    def test_errors_do_not_leak_lines(self):
        for text in ("secret123\n", "MWC_APIKEY=secret123\n"):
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
