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

"""A local web server that imitates the parts of MediaWiki the program uses."""

import json
import os
import sys
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

TOKEN = "0123456789abcdef0123456789abcdef01234567"
OWNER = "Herzbube"
BOT_USER = "Herzbube@checker"
BOT_PASSWORD = "bot-password-0123456789abcdef0123"
SESSION = "session=abc123"
CSRF_TOKEN = "csrftoken123+\\"
LOGIN_TOKEN = "logintoken123+\\"
NOW = datetime(2026, 1, 31, 12, 0, 0, tzinfo=timezone.utc)
STAMP = "%Y-%m-%dT%H:%M:%SZ"

_NAMESPACES = {"user": (2, "User"), "benutzer": (2, "User"), "user talk": (3, "User talk")}


def ago(**delta):
    return (NOW - timedelta(**delta)).strftime(STAMP)


def normalise(title):
    title = " ".join(title.replace("_", " ").split())
    prefix, colon, rest = title.partition(":")
    if colon and prefix.strip().lower() in _NAMESPACES:
        ns, name = _NAMESPACES[prefix.strip().lower()]
        rest = rest.strip()
        return ns, f"{name}:{rest[:1].upper()}{rest[1:]}"
    return 0, title[:1].upper() + title[1:]


class FakeWiki:
    def __init__(self):
        self.api_path = "/wiki/api.php"
        self.entries = []  # (title, timestamp), newest first
        self.batch_size = 500
        self.edit_uri = None
        self.redirect_api_to = None  # redirect GETs of api_path
        self.redirect_post_to = None
        self.forced_response = None  # (status, body) for every POST
        self.watchlist_response = None  # replaces the watchlist answer
        self.private = False  # reading requires a login
        self.challenge = False  # Cloudflare-style bot challenge for everything
        self.moved_from = None  # path that redirects to api_path, same host
        self.probe_response = None  # raw body for GETs of api_path
        self.delay = 0.0  # seconds to wait before answering
        self.endless = False  # a watchlist that never ends
        self.page_padding = ""  # put before the link in a wiki page
        self.session_open = False
        self.session_used = threading.Event()  # a request carried the session cookie
        self.fail_logout = False
        self.requests = []  # (method, path, parameters)
        self.user_agents = []  # one per request

        wiki = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send(self, status, body, content_type="application/json", location=None,
                     cookie=None):
                data = body if isinstance(body, bytes) else body.encode()
                self.send_response(status)
                if cookie:
                    self.send_header("Set-Cookie", cookie + "; Path=/")
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                if location:
                    self.send_header("Location", location)
                self.end_headers()
                self.wfile.write(data)

            def challenged(self):
                if not wiki.challenge:
                    return False
                data = b"<html>Just a moment...</html>"
                self.send_response(403)
                self.send_header("cf-mitigated", "challenge")
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return True

            def do_GET(self):
                time.sleep(wiki.delay)
                if self.challenged():
                    return
                url = urlsplit(self.path)
                params = dict(parse_qsl(url.query, keep_blank_values=True))
                wiki.requests.append(("GET", url.path, params))
                wiki.user_agents.append(self.headers.get("User-Agent"))
                if wiki.moved_from and url.path == wiki.moved_from:
                    return self.send(301, "", location=f"{wiki.api_path}?{url.query}")
                if url.path == wiki.api_path:
                    if wiki.redirect_api_to:
                        target = f"{wiki.redirect_api_to}?{url.query}"
                        return self.send(301, "", location=target)
                    if wiki.probe_response is not None:
                        return self.send(200, wiki.probe_response)
                    return self.send(200, json.dumps(wiki.answer(params, self.headers)))
                if url.path.endswith("api.php"):
                    return self.send(404, "not here", "text/html")
                link = (
                    f'<link rel="EditURI" type="application/rsd+xml" href="{wiki.edit_uri}"/>'
                    if wiki.edit_uri else ""
                )
                self.send(200, f"<html><head>{wiki.page_padding}{link}</head></html>", "text/html")

            def do_POST(self):
                length = int(self.headers["Content-Length"])
                time.sleep(wiki.delay)
                if self.challenged():
                    return
                params = dict(
                    parse_qsl(self.rfile.read(length).decode(), keep_blank_values=True)
                )
                path = urlsplit(self.path).path
                wiki.requests.append(("POST", path, params))
                wiki.user_agents.append(self.headers.get("User-Agent"))
                if wiki.redirect_post_to:
                    return self.send(307, "", location=wiki.redirect_post_to)
                if wiki.forced_response:
                    return self.send(*wiki.forced_response)
                if path != wiki.api_path:
                    return self.send(404, "not here", "text/html")
                answer = wiki.answer(params, self.headers)
                cookie = SESSION if answer.pop("_login_ok", False) else None
                self.send(200, json.dumps(answer), cookie=cookie)

        class Server(ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                # A client that was stopped on purpose may leave early.
                if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
                    return
                super().handle_error(request, client_address)

        self._server = Server(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self._server.server_address[1]}"

    def close(self):
        self._server.shutdown()
        self._server.server_close()

    def wiki_url(self, path="/wiki/index.php/Main_Page"):
        return self.base + path

    def answer(self, params, headers=None):
        logged_in = self.session_open and SESSION in ((headers or {}).get("Cookie") or "")
        if logged_in:
            self.session_used.set()
        if params.get("action") == "login":
            return self.login(params)
        if params.get("action") == "logout":
            if self.fail_logout:
                return {"error": {"code": "badtoken", "info": "Invalid CSRF token."}}
            if logged_in and params.get("token") == CSRF_TOKEN:
                self.session_open = False
                return {}
            return {"error": {"code": "badtoken", "info": "Invalid CSRF token."}}
        if params.get("meta") == "tokens" and params.get("type") == "csrf":
            return {"query": {"tokens": {"csrftoken": CSRF_TOKEN}}}
        if params.get("meta") == "tokens" and params.get("type") == "login":
            return {"query": {"tokens": {"logintoken": LOGIN_TOKEN}}}
        if self.private and not logged_in:
            return {"error": {"code": "readapidenied", "info": "You need read permission"}}
        if params.get("meta") == "siteinfo":
            return {"query": {"general": {"generator": "MediaWiki 1.43", "time": ago()}}}
        if "titles" in params:
            title = params["titles"]
            if "[" in title:
                return {"query": {"pages": [{"title": title, "invalid": True}]}}
            ns, name = normalise(title)
            return {"query": {"pages": [{"ns": ns, "title": name}]}}
        if params.get("list") == "watchlist":
            if self.watchlist_response is not None:
                return self.watchlist_response
            return self.watchlist(params, logged_in)
        return {"error": {"code": "badquery", "info": "unexpected request"}}

    def login(self, params):
        if (params.get("lgtoken") == LOGIN_TOKEN and params.get("lgname") == BOT_USER
                and params.get("lgpassword") == BOT_PASSWORD):
            self.session_open = True
            return {"login": {"result": "Success", "lgusername": OWNER}, "_login_ok": True}
        return {"login": {"result": "Failed", "reason": "Incorrect username or password entered."}}

    def watchlist(self, params, logged_in=False):
        if "wlowner" in params or not logged_in:
            if params.get("wlowner") != OWNER:
                return {"error": {"code": "bad_wlowner", "info": "no such user"}}
            if params.get("wltoken") != TOKEN:
                return {"error": {"code": "bad_wltoken", "info": "bad token"}}
        if self.endless:
            offset = int(params.get("wlcontinue", "0"))
            return {"query": {"watchlist": []},
                    "continue": {"wlcontinue": str(offset + 1), "continue": "-||"}}
        rows = [e for e in self.entries if e[1] >= params["wlend"]]
        offset = int(params.get("wlcontinue", "0"))
        batch = rows[offset:offset + self.batch_size]
        answer = {"query": {"watchlist": [{"title": t, "timestamp": s} for t, s in batch]}}
        if offset + self.batch_size < len(rows):
            answer["continue"] = {
                "wlcontinue": str(offset + self.batch_size), "continue": "-||",
            }
        return answer

    def watchlist_requests(self):
        return [r for r in self.requests if r[2].get("list") == "watchlist"]


class WikiTestCase(unittest.TestCase):
    def setUp(self):
        # Keep a configured HTTP proxy away from the local server.
        patcher = mock.patch.dict(os.environ, {"no_proxy": "*", "NO_PROXY": "*"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.wiki = FakeWiki()
        self.addCleanup(self.wiki.close)
