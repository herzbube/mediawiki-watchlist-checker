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

"""End-to-end tests: run the executable in a child process."""

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from .fake_wiki import BOT_PASSWORD, BOT_USER, OWNER, TOKEN, WikiTestCase, ago

SCRIPT = Path(__file__).resolve().parent.parent / "mediawiki-watchlist-checker"


class CliTest(WikiTestCase):
    def run_cli(self, *args, token=TOKEN, **env):
        environment = {k: v for k, v in os.environ.items() if not k.startswith("MWC_")}
        if token:
            environment.update(MWC_WATCHLIST_TOKEN=token, MWC_USER=OWNER)
        # The fake wiki speaks plain http.
        environment.update(MWC_ALLOW_PLAIN_HTTP="1")
        environment.update(**env)
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            env=environment, capture_output=True, text=True, timeout=60,
        )

    def args(self):
        return ["-w", self.wiki.wiki_url(), "-p", "Main_Page", "-t", "3600"]

    def test_found_exits_1(self):
        self.wiki.entries = [("Main Page", ago(minutes=5))]
        done = self.run_cli(*self.args())
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("Found: Main Page", done.stdout)
        self.assertNotIn(TOKEN, done.stdout + done.stderr)

    def test_not_found_exits_0(self):
        done = self.run_cli(*self.args())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Not found", done.stdout)

    def test_quiet(self):
        for done in (self.run_cli(*self.args(), "--quiet"),
                     self.run_cli(*self.args(), MWC_QUIET="1")):
            self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        done = self.run_cli(*self.args(), "--no-quiet", MWC_QUIET="1")
        self.assertIn("Not found", done.stdout)

    def test_errors_exit_2(self):
        for done in (self.run_cli(*self.args(), "-q", token="wrong"),
                     self.run_cli("-q"),
                     self.run_cli("--bogus"),
                     self.run_cli("-w", "http://127.0.0.1:1/index.php/Main_Page",
                                  "-p", "A", "-t", "1", "-q")):
            self.assertEqual(done.returncode, 2, done.stderr)
            self.assertTrue(done.stderr)
            self.assertNotIn("Traceback", done.stderr)

    def test_broken_stdout_keeps_the_exit_status(self):
        self.wiki.entries = [("Main Page", ago(minutes=5))]
        environment = {k: v for k, v in os.environ.items() if not k.startswith("MWC_")}
        read_end, write_end = os.pipe()
        os.close(read_end)
        try:
            done = subprocess.run(
                [sys.executable, str(SCRIPT), *self.args()],
                env={**environment, "MWC_WATCHLIST_TOKEN": TOKEN, "MWC_USER": OWNER,
                     "MWC_ALLOW_PLAIN_HTTP": "1"},
                stdout=write_end, stderr=subprocess.PIPE, text=True, timeout=60,
            )
        finally:
            os.close(write_end)
        self.assertEqual((done.returncode, done.stderr), (1, ""))

    def test_misplaced_key_is_not_echoed(self):
        for done in (self.run_cli(*self.args(), "--no-quiet=" + TOKEN),
                     self.run_cli(*self.args()[:-2], MWC_TIMEFRAME_SECONDS=TOKEN)):
            self.assertEqual(done.returncode, 2)
            self.assertNotIn(TOKEN, done.stdout + done.stderr)

    def test_bot_login_on_private_wiki(self):
        self.wiki.private = True
        self.wiki.entries = [("Main Page", ago(minutes=5))]
        done = self.run_cli(
            *self.args(), token=None, MWC_BOT_USER=BOT_USER, MWC_BOT_PASSWORD=BOT_PASSWORD
        )
        self.assertEqual(done.returncode, 1, done.stderr)
        output = done.stdout + done.stderr
        self.assertNotIn(BOT_PASSWORD, output)
        self.assertNotIn(BOT_USER, output)

    def test_plain_http_needs_an_opt_in(self):
        refused = self.run_cli(*self.args(), MWC_ALLOW_PLAIN_HTTP="0")
        self.assertEqual(refused.returncode, 2)
        self.assertIn("plain http", refused.stderr)
        self.assertNotIn(TOKEN, refused.stdout + refused.stderr)
        # The command line flag opts in as well.
        allowed = self.run_cli(*self.args(), "--allow-plain-http", MWC_ALLOW_PLAIN_HTTP="0")
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertIn("Warning: plain http", allowed.stdout)

    @unittest.skipUnless(os.name == "posix", "needs POSIX permissions")
    def test_warning_about_a_readable_config_file_goes_to_stderr_even_when_quiet(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "mwc.conf"
        path.write_text(
            f"MWC_WIKI_URL={self.wiki.wiki_url()}\nMWC_WATCHLIST_TOKEN={TOKEN}\nMWC_USER={OWNER}\n",
            encoding="utf-8",
        )
        args = ["-c", str(path), "-p", "Main_Page", "-t", "3600", "--quiet"]
        path.chmod(0o644)
        warned = self.run_cli(*args, token=None)
        self.assertEqual(warned.returncode, 0, warned.stderr)
        self.assertIn("chmod 600", warned.stderr)
        self.assertNotIn(TOKEN, warned.stdout + warned.stderr)
        path.chmod(0o600)
        quiet = self.run_cli(*args, token=None)
        self.assertEqual((quiet.returncode, quiet.stdout, quiet.stderr), (0, "", ""))

    def test_user_agent_option(self):
        done = self.run_cli(*self.args(), "--user-agent", "me@example.org", "-q")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("(me@example.org)", self.wiki.user_agents[-1])
        done = self.run_cli(*self.args(), "--user-agent", "bad\x1btext", "-q")
        self.assertEqual(done.returncode, 2)

    def interrupted_run(self, signal_number):
        """Start a bot-login run, stop it with a signal once it is logged in."""
        self.wiki.private = True
        self.wiki.delay = 0.2
        environment = {k: v for k, v in os.environ.items() if not k.startswith("MWC_")}
        environment.update(
            MWC_BOT_USER=BOT_USER, MWC_BOT_PASSWORD=BOT_PASSWORD, MWC_ALLOW_PLAIN_HTTP="1"
        )
        process = subprocess.Popen(
            [sys.executable, str(SCRIPT), *self.args(), "-q"],
            env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        self.addCleanup(process.kill)
        # Wait until the program has the session cookie; before that it could
        # not end the session, however hard it tried.
        self.assertTrue(self.wiki.session_used.wait(30), "the program never logged in")
        process.send_signal(signal_number)
        _, stderr = process.communicate(timeout=30)
        return process.returncode, stderr

    @unittest.skipUnless(os.name == "posix", "needs POSIX signals")
    def test_sigterm_and_sighup_end_the_session_and_exit_with_128_plus_n(self):
        for number in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=number.name):
                self.wiki.session_open = False
                self.wiki.session_used.clear()
                code, stderr = self.interrupted_run(number)
                self.assertEqual(code, 128 + number)
                self.assertEqual(stderr, "")
                self.assertFalse(self.wiki.session_open, "the session was left open")
                logouts = [r for r in self.wiki.requests if r[2].get("action") == "logout"]
                self.assertTrue(logouts)

    @unittest.skipUnless(os.name == "posix", "needs POSIX signals")
    def test_ctrl_c_ends_the_session_too(self):
        code, _ = self.interrupted_run(signal.SIGINT)
        self.assertEqual(code, 130)
        self.assertFalse(self.wiki.session_open, "the session was left open")

    def test_version(self):
        from mediawiki_watchlist_checker import __version__
        done = self.run_cli("--version", token=None)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), f"mediawiki-watchlist-checker {__version__}")

    def test_both_authentication_modes_are_an_error(self):
        done = self.run_cli(
            *self.args(), MWC_BOT_USER=BOT_USER, MWC_BOT_PASSWORD=BOT_PASSWORD
        )
        self.assertEqual(done.returncode, 2)
        self.assertIn("mutually exclusive", done.stderr)

    def test_key_on_command_line_is_refused_and_not_echoed(self):
        extras = (
            ["--watchlist-token", "s3cret"], ["--watchlist-token=s3cret"], ["s3cret"],
            ["--user", "s3cret"], ["-u", "s3cret"], ["--bot-password=s3cret"],
        )
        for extra in extras:
            done = self.run_cli(*self.args(), *extra)
            self.assertEqual(done.returncode, 2)
            self.assertNotIn("s3cret", done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
