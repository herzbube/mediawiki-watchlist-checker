# mediawiki-watchlist-checker

Checks whether a wiki page appears on your MediaWiki watchlist within a given
time frame, for example "has `Main_Page` been changed in the last 7 days?".
It is meant for scripts and cron jobs: the answer is the exit status.

| Exit status | Meaning |
|---|---|
| `0` | The page does **not** appear on the watchlist |
| `1` | The page **appears** on the watchlist |
| `2` | Error (bad parameters, network, rejected key, ...). The answer is unknown |
| `130` | Interrupted with Ctrl-C |

Note that "found" is `1`, so in a shell `if` the *success* branch means
"nothing there". Under `set -e`, capture the status explicitly (see below).

## Requirements

* Python 3.9 or newer, no third-party packages
* A wiki running MediaWiki 1.27 or newer (tested against 1.35.6 and 1.39.7).
  Wikis that do not allow anonymous reading need a bot password.

## Installation

Run it straight from the checkout:

    ./mediawiki-watchlist-checker --help

or install it (preferably in a virtual environment):

    pip install .
    mediawiki-watchlist-checker --help

## Authentication

There are two ways to authenticate. Use exactly one; setting both is an error.

**1. Watchlist token** (`MWC_API_KEY` and `MWC_USER`), for wikis that allow
anonymous reading. The token is on your wiki under *Special:Preferences*, tab
*Watchlist*, then *Manage tokens*. It gives read access to your watchlist, so
keep it secret. `MWC_USER` is your plain user name (a leading `User:` is
ignored).

**2. Bot password** (`MWC_BOT_USER` and `MWC_BOT_PASSWORD`), which is required
for wikis that do not allow anonymous reading (error `readapidenied`; ISFDB is
one of them). Create one at *Special:BotPasswords* on the wiki and grant at
least "Basic rights" and "View your watchlist". `MWC_BOT_USER` has the form
`User@botname`, exactly as the wiki shows it after creation. The program logs
in with it and reads the watchlist of that account. The session is used only
for this one run.

The secrets (`MWC_API_KEY`, `MWC_BOT_PASSWORD`) and the user names (`MWC_USER`,
`MWC_BOT_USER`) cannot be passed on the command line, where other users could
see them in the process list. Put them in a config file or environment
variables. They are masked in diagnostics.

## Parameters

| Command line | Config file / environment | Meaning |
|---|---|---|
| `-w`, `--wiki-url URL` | `MWC_WIKI_URL` | URL of any page of the wiki, by convention its main page |
| `-p`, `--page NAME` | `MWC_PAGE` | Page to look for |
| `-t`, `--timeframe SECONDS` | `MWC_TIMEFRAME_SECONDS` | How far to look back, in seconds |
| (not available) | `MWC_API_KEY` | Watchlist token (method 1) |
| (not available) | `MWC_USER` | User name (method 1) |
| (not available) | `MWC_BOT_USER` | Bot password user name `User@botname` (method 2) |
| (not available) | `MWC_BOT_PASSWORD` | Bot password (method 2) |
| `-q`, `--quiet` / `--no-quiet` | `MWC_QUIET` | Print no diagnostics (`true`/`false`, `yes`/`no`, `on`/`off`, `1`/`0`) |
| `-c`, `--config FILE` | `MWC_CONFIG` (environment only) | Config file to read |

The wiki URL, the page and the time frame are required, plus the credentials
of one of the two methods. Precedence, highest first:
**command line, environment, config file**. So an environment variable
overrides the config file. An empty value counts as not set.

Handy time frames: 1 hour = `3600`, 1 day = `86400`, 7 days = `604800`,
30 days = `2592000`.

**Page names** may be written with spaces or underscores. The wiki itself
normalises them, so `User_Talk:herzbube` finds `User talk:Herzbube`, and
namespace aliases and translated namespace names work.

**Wiki URL**: the page named is only used to find the wiki's `api.php`. These
URL schemes are understood.

    https://isfdb.org/wiki/index.php/Main_Page
    https://example.org/w/index.php?title=Main_Page
    https://example.org/wiki/Main_Page                (short URLs)

### Config file

`KEY=VALUE` lines, using the environment variable names. Lines starting with
`#` are comments. Values are taken literally: no quotes, no comments after a
value. Unknown keys are an error. No file is read unless you name one.

    # ~/.config/mwc.conf   (chmod 600, it contains secrets)
    MWC_WIKI_URL=https://isfdb.org/wiki/index.php/Main_Page
    MWC_BOT_USER=Herzbube@checker
    MWC_BOT_PASSWORD=0123456789abcdef0123456789abcdef
    MWC_TIMEFRAME_SECONDS=604800

## Usage examples

Was the main page changed in the last 7 days?

    $ mediawiki-watchlist-checker -c ~/.config/mwc.conf -p Main_Page
    Probing API endpoint https://isfdb.org/wiki/api.php
    Logging in with a bot password
    Using https://isfdb.org/wiki/api.php (MediaWiki x.y.z)
    Page: Main Page
    Time frame: the last 604800 seconds (since 2026-12-17T12:00:00Z)
    Found: Main Page changed at 2026-12-20T08:15:42Z
    $ echo $?
    1

(Illustrative output.)

In a script, telling all three outcomes apart:

    status=0
    mediawiki-watchlist-checker -c ~/.config/mwc.conf -q \
        -p "User_Talk:Herzbube" -t 86400 || status=$?
    case $status in
        0) ;;                                   # nothing new
        1) echo "Your talk page has changed" ;;
        *) echo "Check failed" >&2 ;;
    esac

Using only environment variables:

    export MWC_WIKI_URL=https://isfdb.org/wiki/index.php/Main_Page
    export MWC_BOT_USER=Herzbube@checker
    export MWC_BOT_PASSWORD=...   # better set by your secret manager
    export MWC_PAGE=Main_Page
    export MWC_TIMEFRAME_SECONDS=86400
    ./mediawiki-watchlist-checker

Diagnostics go to standard output; `--quiet` suppresses them. Error messages go
to standard error even with `--quiet`.

## What "appears on the watchlist" means

The program asks for the changes on your watchlist
([`list=watchlist`](https://www.mediawiki.org/wiki/API:Watchlist)), not for the
list of pages you watch.

* A watched page that did not change in the time frame is **not** found.
* Every kind of change counts: edits (also minor, bot and your own), new pages,
  log entries such as deletion or protection, and category membership changes
  where the wiki records them. Your display preferences for
  Special:Watchlist do not apply, so this can find more than you see there.
* A **moved** page is listed under its **old** name only.
* Wikis discard old entries, by default after 90 days
  (`$wgRCMaxAge`). Longer time frames cannot be fully checked.
* The time frame is measured with the wiki's clock, not yours.

## How it works, and security

1. `api.php` is located. For URLs containing `index.php` it sits next to it;
   for short URLs the address advertised by the page is used, then
   `/w/api.php` and `/api.php`.
2. With a bot password, the program logs in.
3. The wiki normalises the page name.
4. The watchlist is read newest first, following continuation, until the page
   turns up or the start of the time frame is reached.

The token, the user names and the password are sent only in the body of POST
requests, only to the same host as the wiki URL (with or without `www.`), never
downgraded from HTTPS to HTTP, and redirects of those requests are refused.
They are masked in diagnostics. With an `http://` URL they may travel
unencrypted, and the program warns about that.

The usual `http_proxy` / `https_proxy` variables are honoured.

## Troubleshooting

* `bad_wltoken`: copy the token again from *Manage tokens*.
* `readapidenied`: the wiki does not allow anonymous reading. Use a bot
  password (method 2).
* `login failed`: check `MWC_BOT_USER` (`User@botname`) and `MWC_BOT_PASSWORD`,
  and that the bot password has the "View your watchlist" grant.
* `no usable MediaWiki API found`: the message lists each address tried and
  why it failed. If the wiki redirects to another host, use that host in
  the wiki URL.

## Development

The code lives in `src/mediawiki_watchlist_checker/`. `cli.py` is the
executable part (arguments, output, exit status); the other modules are the
library, usable on its own:

```python
from mediawiki_watchlist_checker import Settings, check_watchlist

result = check_watchlist(Settings(
    wiki_url="https://isfdb.org/wiki/index.php/Main_Page",
    page="Main_Page",
    timeframe_seconds=86400,
    bot_user="Herzbube@checker",   # or: api_key=token, user="Herzbube"
    bot_password=password,
))
print(result.found, result.changed_at)
```

Run the tests with:

    python3 -m unittest

They start a small imitation of MediaWiki on `127.0.0.1`, so they need neither
network access nor a real wiki.
