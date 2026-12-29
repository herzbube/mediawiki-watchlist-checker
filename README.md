# mediawiki-watchlist-checker

Checks whether a given wiki page appears on a MediaWiki user's watchlist within a given
time frame. For example: "has `Main_Page` been changed in the last 7 days?".

`mediawiki-watchlist-checker` is mainly intended to be used as a CLI tool (see the
[Usage examples](#usage-examples) section below), but its functionality is also
available as a software library (see the [CLI / library separation](#cli-library-separation) section below).

As CLI tool, `mediawiki-watchlist-checker` is mainly meant to be used by scripts and
cron jobs. The exit status indicates the result of the query.

| Exit status | Meaning |
|---|---|
| `0` | The page does **not** appear on the watchlist. |
| `1` | The page **appears** on the watchlist. |
| `2` | Error (bad parameters, network, rejected credentials, ...). An error message is printed on `stderr`. |
| `129` | Terminated by `SIGHUP`. |
| `130` | Interrupted with Ctrl-C. |
| `143` | Terminated by `SIGTERM`. |

## AI use

`mediawiki-watchlist-checker` was 100% vibe coded with the help of Claude Code. This README was also started by Claude Code, but then substantially edited to (hopefully) make it more palateable for human readers.

## Requirements

* Python 3.9 or newer, no third-party packages
* A wiki running MediaWiki 1.27 or newer if you authenticate via bot credentials,
  or 1.25 or newer if you authenticate via watchlist token.

## Installation

Run it straight from the checkout:

    ./mediawiki-watchlist-checker --help

or install it (preferably in a virtual environment):

    pip install .
    mediawiki-watchlist-checker --help

## Authentication

There are two ways to authenticate. Choose one and specify the parameters needed for that selection only. Mixing parameters for different authentication methods is an error.

**1. Watchlist token** (parameters `MWC_WATCHLIST_TOKEN` and `MWC_USER`), for wikis that
allow anonymous reading. The token is on your wiki under *Special:Preferences*, tab
*Watchlist*, then *Manage tokens*. It gives read access to your watchlist, so
keep it secret. `MWC_USER` is your plain user name (a leading `User:` is
ignored).

**2. Bot credentials** (`MWC_BOT_USER` and `MWC_BOT_PASSWORD`), which is required
for wikis that do not allow anonymous reading (error `readapidenied`). Create one at
*Special:BotPasswords* on the wiki and grant at least "Basic rights" and "View your
watchlist". `MWC_BOT_USER` has the form `User@botname`, exactly as the wiki shows it
after creation. `mediawiki-watchlist-checker` logs in with the credentials, reads the
watchlist of that account, and then logs out.

Authentication parameter values are sensitive data. `mediawiki-watchlist-checker`
does not support specifying these parameter values on the command line because other
users on the same system could see the values in the list of running processes. You
must put the values in a config file or specify them via environment variables.
The values are masked in diagnostics output.

## Parameters

| Command line | Config file / environment | Meaning |
|---|---|---|
| `-w`, `--wiki-url URL` | `MWC_WIKI_URL` | URL of any page of the wiki, by convention its main page |
| `-p`, `--page NAME` | `MWC_PAGE` | Page to look for in the watchlist |
| `-t`, `--timeframe SECONDS` | `MWC_TIMEFRAME_SECONDS` | How far to look back, in seconds |
| (not available) | `MWC_WATCHLIST_TOKEN` | Watchlist token (authentication method 1) |
| (not available) | `MWC_USER` | User name (authentication method 1) |
| (not available) | `MWC_BOT_USER` | Bot user name `User@botname` (authentication method 2) |
| (not available) | `MWC_BOT_PASSWORD` | Bot password (authentication method 2) |
| `-q`, `--quiet` / `--no-quiet` | `MWC_QUIET` | Print no diagnostics (`true`/`false`, `yes`/`no`, `on`/`off`, `1`/`0`) |
| `--allow-plain-http` | `MWC_ALLOW_PLAIN_HTTP` | Send credentials even over unencrypted `http://` (same value syntax as `MWC_QUIET`; default: refuse) |
| `--user-agent TEXT` | `MWC_USER_AGENT` | Contact details to append to the `User-Agent` header, e.g. `https://example.org, me@example.org` (at most 200 characters, no control characters) |
| `-c`, `--config FILE` | `MWC_CONFIG` (environment only) | Config file to read |
| `--version` | (not available) | Print the version and exit |

The wiki URL, the page and the time frame are required, plus the credentials
of one of the two methods. Precedence, highest first:
**command line, environment, config file**. So an environment variable
overrides the config file. An empty value counts as not set.

**User-Agent:** `mediawiki-watchlist-checker` identifies itself to the wiki as
`mediawiki-watchlist-checker/<version>`. Some wikis ask API clients to say who is
behind them. For instance, the Wikimedia wikis (such as Wikipedia) require contact
information, and may block clients that don't provide it. Set `MWC_USER_AGENT` to
a URL or an e-mail address, and `mediawiki-watchlist-checker` appends it in parentheses:
`mediawiki-watchlist-checker/1.0.0 (https://example.org, me@example.org)`.
The text is sent to the wiki with every request, so only put in what you are willing
to share with the wiki's operators.

Handy time frames: 1 hour = `3600`, 1 day = `86400`, 7 days = `604800`,
30 days = `2592000`.

**Page names** may be written with spaces or underscores. The wiki itself
normalises them, so `User_Talk:foo` finds `User talk:Foo`, and
namespace aliases and translated namespace names work.

**Wiki URL**: the page named is only used to find the wiki's `api.php`. These
URL schemes are understood.

    https://example.org/wiki/index.php/Main_Page
    https://example.org/w/index.php?title=Main_Page
    https://example.org/wiki/Main_Page

### Config file

Lines in the config file have the format

    KEY=VALUE

where `KEY` must be one of the environment variable names. Unknown keys are an error.
Values are taken literally. Lines starting with`#` are comments.

Example:

    # ~/.config/mwc.conf
    MWC_WIKI_URL=https://example.org/wiki/index.php/Main_Page
    MWC_BOT_USER=User@botname
    MWC_BOT_PASSWORD=0123456789abcdef
    MWC_TIMEFRAME_SECONDS=604800

**Important:** If you place sensitive authentication parameter values into the config file, make sure to protect the file so only you can read it (e.g. `chmod 600`). If the config file holds such values and other users can access it, `mediawiki-watchlist-checker` prints a warning on `stderr` (even with `--quiet`) and carries on. The check does not exist on Windows.

<a id="usage-examples"></a>
## Usage examples

Was the main page changed in the last 7 days?

    $ mediawiki-watchlist-checker -c ~/.config/mwc.conf -p MediaWiki
    Looking up the API location advertised by the wiki page
    Probing API endpoint https://en.wikipedia.org/w/api.php
    Using https://en.wikipedia.org/w/api.php (MediaWiki 1.48.0-wmf.9)
    Page: MediaWiki
    Time frame: the last 432000 seconds (since 2026-12-20T01:35:22Z)
    Found: MediaWiki changed at 2026-12-23T17:12:31Z
    $ echo $?
    1

In a script, telling all three outcomes apart:

    status=0
    mediawiki-watchlist-checker -c ~/.config/mwc.conf -q \
        -p "Talk:MediaWiki" -t 86400 || status=$?
    case $status in
        0) ;;                                   # nothing new
        1) echo "MediaWiki talk page has changed" ;;
        *) echo "Check failed" >&2 ;;
    esac

Using only environment variables:

    export MWC_WIKI_URL=https://en.wikipedia.org/wiki/Main_Page
    export MWC_BOT_USER=User@mediawiki-watchlist-checker
    export MWC_BOT_PASSWORD=...   # better set by your secret manager
    export MWC_PAGE=MediaWiki
    export MWC_TIMEFRAME_SECONDS=86400
    ./mediawiki-watchlist-checker

Notes on the output:

- Diagnostics output goes to `stdout`.
- `--quiet` suppresses diagnostics output.
- Error messages go to `stderr`, even when `--quiet` is specified.

## What "appears on the watchlist" means

`mediawiki-watchlist-checker` asks the wiki for the changes on your watchlist:

- A watched page that did not change in the time frame is **not** found.
- Every kind of change counts: edits (also minor, and your own), new pages,
  log entries such as deletion or protection, and category membership changes
  where the wiki records them. Your display preferences for
  `Special:Watchlist` do not apply, so `mediawiki-watchlist-checker` can find more
  than you see there.
- A **moved** page is listed under its **old** name only.
- Wikis discard old entries, by default after 90 days (`$wgRCMaxAge`), so what
  `mediawiki-watchlist-checker` can detect is bound by the wiki configuration.
- The time frame is measured with the wiki's clock, not yours.

## How it works

`mediawiki-watchlist-checker` uses [API:Watchlist](https://www.mediawiki.org/wiki/API:Watchlist) to perform its task.

1. `mediawiki-watchlist-checker` locates `api.php` by trying candidates in order and
   accepting the first one that answers a `meta=siteinfo` request like a MediaWiki API.
   For URLs containing `index.php`, it first tries the `api.php` in the same directory
   as `index.php`, then the address the page advertises in its HTML (the `EditURI`
   link). For other URLs (assumed to be "short URLs"), it first tries the address the
   page advertises in its HTML, then `/w/api.php` and `/api.php`.
2. `mediawiki-watchlist-checker` authenticates.
   - With bot credentials: `mediawiki-watchlist-checker` sends the credentials once to
     log in. It receives a session cookie from the wiki and then uses that session
     cookie for all further requests that query the watchlist (see next step). When
     it finishes, `mediawiki-watchlist-checker` logs out, thus invalidating the session
     cookie. It also logs out when it is interrupted with Ctrl-C or terminated by the
     signals `SIGTERM` or `SIGHUP` (but not by `SIGKILL`, which cannot be caught).
   - With a Watchlist token: `mediawiki-watchlist-checker` does not perform a login.
     Instead it sends the Watchlist token on every request that queries the watchlist
     (see next step). `mediawiki-watchlist-checker` also sends your user name on every
     request, to identify the watchlist to query. `mediawiki-watchlist-checker` does
     not perform a logout because there was no login, and there is no session cookie to
     invalidate.
3. `mediawiki-watchlist-checker` reads the watchlist, newest first. Several requests may
   be necessary if the watchlist is long. `mediawiki-watchlist-checker` submits requests
   until the page `mediawiki-watchlist-checker` is looking for turns up, or the start of
   the time frame is reached.

`mediawiki-watchlist-checker` sends bot credentials, or the Watchlist token and your
user name, only in the body of POST requests, i.e. never in a URL, so that these sensitive pieces of information stay out of web server logs.

`mediawiki-watchlist-checker` never follows a redirect of a request that carries
credentials. The anonymous requests that look for `api.php` follow redirects only
within the wiki's host (except for the leading `www.`), and never to a less secure
address (HTTPS to HTTP) or to another protocol such as FTP. Nothing is ever sent
to another host.

`mediawiki-watchlist-checker` refuses to transmit bot credentials, or the Watchlist
token and your user name, via HTTP, because they would travel unencrypted. Use an
HTTPS wiki URL. If you really must use plain HTTP, opt in with `--allow-plain-http` or
`MWC_ALLOW_PLAIN_HTTP=true`. `mediawiki-watchlist-checker` then warns about it on every
run. A wiki URL that starts with `http://` but whose API address turns out to be
`https://` (the wiki upgrades the connection) needs no opt-in.

`mediawiki-watchlist-checker` honors the usual `http_proxy` / `https_proxy` environment
variables.

`mediawiki-watchlist-checker` limits what a misbehaving wiki can make it do: responses
to API requests may not be larger than 16 MiB; the HTML of a wiki page is only read up
to 1 MiB; a watchlist may not span more than 1000 result batches; a run may not take
longer than 5 minutes altogether; network operations may take at most 30 seconds. When
any of these limits is hit, or any other error occurs, `mediawiki-watchlist-checker`
still logs out.

`mediawiki-watchlist-checker` shows text that the wiki sends, such as error messages,
with control characters escaped (for example `\x1b`), so that a hostile wiki cannot
manipulate your terminal.

## Troubleshooting

- `bad_wltoken`: copy the token again from *Manage tokens*.
- `readapidenied`: the wiki does not allow anonymous reading. Use bot credentials
  (authentication method 2).
- `login failed`: check `MWC_BOT_USER` (`User@botname`) and `MWC_BOT_PASSWORD`,
  and that the bot password has the "View your watchlist" grant.
- `no usable MediaWiki API found`: the message lists each address tried and
  why it failed. If the wiki redirects to another host, use that host in
  the wiki URL.
- Cloudflare's bot challenge: `mediawiki-watchlist-checker` detects when Cloudflare blocks requests with its bot challenge, and provides an explanatory error message.

## Development

<a id="cli-library-separation"></a>
### CLI / library separation

The code lives in `src/mediawiki_watchlist_checker/`.

`cli.py` is the
executable part (arguments, output, exit status); the other modules are the
library, usable on its own:

```python
from mediawiki_watchlist_checker import Settings, check_watchlist

result = check_watchlist(Settings(
    wiki_url="https://en.wikipedia.org/wiki/Main_Page",
    page="MediaWiki",
    timeframe_seconds=86400,
    bot_user="User@botname",   # or: watchlist_token=token, user="Foo"
    bot_password=password,
))
print(result.found, result.changed_at)
```

### Security notes for library users

* **`wiki_url` must come from a trusted source.** `check_watchlist` contacts the
  host named in the URL, whatever it is, including addresses of your internal
  network, and some error messages reveal what answered. Redirects away from that
  host are refused, but the first request is not restricted. If the URL could come
  from an untrusted party (for example from users of your web service), validate it
  yourself first, for example against a list of allowed wikis. The library does not
  do that because it cannot know what is allowed.
* **Errors:** `check_watchlist` raises only subclasses of `WatchlistCheckerError`
  (`ConfigError`, `ApiError`) when the answer cannot be determined. Never treat an
  exception as "not found". The messages are free of secrets and of control
  characters.
* **Limits:** each network operation is limited by `timeout` (default 30 seconds), the
  whole check by `max_seconds` (default 300). Answers and result batches are
  capped as well (see "How it works").
* **Plain http:** `Settings(allow_plain_http=True)` is the opt-in for plain, unencrypted
  HTTP connections. Without it, credentials are never sent over HTTP.
* **Secrets in memory:** `Settings` keeps the token and the password as ordinary
  strings. `repr()` hides them, but `dataclasses.asdict()`, `vars()`, `pickle` and
  the like do not. Error tracking tools that record local variables (such as
  Sentry's) can capture them too. Do not serialize or log `Settings` objects.
* **`log` callback:** it only receives messages with secrets masked and control
  characters escaped.
* Each call uses its own HTTP session, so calls do not share cookies or state, and
  can run concurrently.

### Testing

The test code lives in `tests/`.

Run the tests with:

    python3 -m unittest

They start a small imitation of MediaWiki on `127.0.0.1`, so they need neither
network access nor a real wiki.

