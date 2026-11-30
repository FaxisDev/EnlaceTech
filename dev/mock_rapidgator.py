#!/usr/bin/env python3
"""A stand-in for Rapidgator's API, to try EnlaceTech without a real account.

It behaves like a free account: every download link it hands out counts
against an hourly limit, whether or not the file is then downloaded, and once
the limit is reached it answers with Rapidgator's own message.

    python3 dev/mock_rapidgator.py --limit 1
    ENLACETECH_API_BASE=http://127.0.0.1:8787/api/v2 npm run tauri dev

Only development builds of the app read ENLACETECH_API_BASE. Any email and
password are accepted; do not type real ones.

Extra endpoints, for whoever is testing:

    GET  /stats   how many times each API call was made
    POST /hour    a new hour starts: the limit is lifted
    POST /set     change options while it runs, e.g. /set?speed=300&reject=2

Options that make downloads go wrong, to see how the app copes:

    --speed 300   send files at 300 KB/s, so there is time to cancel one
    --reject 2    the next 2 downloads get a web page instead of the file
    --cut 1       the next download is cut off half way
"""

import argparse
import json
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOURLY_LIMIT = (
    "Error. You have reached your hourly downloads limit. Please, try again later. "
    "Don`t want to wait? Upgrade to Premium and forget about delays!"
)


class Account:
    # What POST /set may change.
    OPTIONS = ("limit", "size", "speed", "reject", "cut")

    def __init__(self, limit: int, size: int, speed: int = 0, reject: int = 0, cut: int = 0):
        self.lock = threading.Lock()
        self.limit = limit
        self.size = size
        self.speed = speed  # KB/s; 0 = as fast as it goes
        self.reject = reject  # downloads still to be turned down with a web page
        self.cut = cut  # downloads still to be cut off half way
        self.granted_this_hour = 0
        self.sessions = {}  # download session -> file id
        self.stats = {
            "login": 0,
            "user_info": 0,
            "check_link": 0,
            "download_requests": 0,
            "download_granted": 0,
            "download_refused": 0,
            "transfers": 0,
            "transfers_rejected": 0,
            "transfers_cut": 0,
        }

    def count(self, key: str) -> None:
        with self.lock:
            self.stats[key] += 1


def user(email: str) -> dict:
    return {
        "email": email,
        "is_premium": False,
        "premium_end_time": None,
        "state": 1,
        "state_label": "Activated",
        "traffic": {"total": None, "left": None},
    }


def ok(response) -> dict:
    return {"response": response, "status": 200, "details": None}


def refused(status: int, details: str) -> dict:
    return {"response": None, "status": status, "details": details}


class Handler(BaseHTTPRequestHandler):
    account: Account  # set in main()
    email = "prueba@example.test"

    def log_message(self, *_):  # keep the terminal quiet
        pass

    def send_json(self, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(200)  # like Rapidgator: errors travel in the JSON
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_page(self, status: int, page: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)

    def params(self) -> dict:
        query = urllib.parse.urlparse(self.path).query
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode() if length else ""
        merged = urllib.parse.parse_qs(query)
        merged.update(urllib.parse.parse_qs(body))
        return {key: values[0] for key, values in merged.items()}

    def do_POST(self):
        account = self.account
        path = urllib.parse.urlparse(self.path).path
        params = self.params()

        if path == "/hour":
            with account.lock:
                account.granted_this_hour = 0
            return self.send_json({"ok": True})

        if path == "/set":
            with account.lock:
                for name in Account.OPTIONS:
                    if name in params:
                        setattr(account, name, int(params[name]))
                return self.send_json({name: getattr(account, name) for name in Account.OPTIONS})

        if path == "/api/v2/user/login":
            account.count("login")
            if not params.get("login") or not params.get("password"):
                return self.send_json(refused(401, "Error: Login or password is wrong"))
            Handler.email = params["login"]
            return self.send_json(ok({"token": secrets.token_hex(13), "user": user(Handler.email)}))

        if not params.get("token"):
            return self.send_json(refused(401, "Error. Session doesn't exist"))

        if path == "/api/v2/user/info":
            account.count("user_info")
            return self.send_json(ok({"user": user(Handler.email)}))

        if path == "/api/v2/file/check_link":
            account.count("check_link")
            rows = []
            for url in filter(None, params.get("url", "").split(",")):
                file_id = url.rstrip("/").split("/file/")[-1].split("/")[0]
                rows.append(
                    {"url": url, "filename": f"{file_id}.bin", "size": account.size, "status": "ACCESS"}
                )
            return self.send_json(ok(rows))

        if path == "/api/v2/file/download":
            with account.lock:
                account.stats["download_requests"] += 1
                if account.granted_this_hour >= account.limit:
                    account.stats["download_refused"] += 1
                    return self.send_json(refused(403, HOURLY_LIMIT))
                account.granted_this_hour += 1
                account.stats["download_granted"] += 1
                session = secrets.token_urlsafe(24)
                account.sessions[session] = params.get("file_id", "")
            host = self.headers.get("Host")
            return self.send_json(ok({"download_url": f"http://{host}/dl/{session}", "delay": 0}))

        self.send_json(refused(404, "Error: Not found"))

    def do_GET(self):
        account = self.account
        path = urllib.parse.urlparse(self.path).path

        if path == "/stats":
            with account.lock:
                return self.send_json(dict(account.stats))

        if path.startswith("/dl/"):
            file_id = account.sessions.get(path[len("/dl/"):])
            if file_id is None:
                return self.send_page(404, b"<html><body>Link expired</body></html>")

            with account.lock:
                reject = account.reject > 0
                cut = not reject and account.cut > 0
                if reject:
                    account.reject -= 1
                    account.stats["transfers_rejected"] += 1
                elif cut:
                    account.cut -= 1
                    account.stats["transfers_cut"] += 1
                else:
                    account.stats["transfers"] += 1
                size, speed = account.size, account.speed
            if reject:
                return self.send_page(200, b"<html><body>Please wait</body></html>")

            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Disposition", f'attachment; filename="{file_id}.bin"')
            self.end_headers()
            chunk = bytes(range(256)) * 64  # 16 KB
            left = size // 2 if cut else size
            try:
                while left > 0:
                    piece = chunk[: min(len(chunk), left)]
                    self.wfile.write(piece)
                    left -= len(piece)
                    if speed > 0:
                        time.sleep(len(piece) / (speed * 1024))
            except (BrokenPipeError, ConnectionResetError):
                pass  # the app cancelled the download
            return

        self.send_response(404)
        self.end_headers()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--limit", type=int, default=1, help="download links allowed per hour")
    parser.add_argument("--size", type=int, default=3 * 1024 * 1024, help="size of every file, in bytes")
    parser.add_argument("--speed", type=int, default=0, help="download speed in KB/s (0: no limit)")
    parser.add_argument("--reject", type=int, default=0, help="downloads to turn down with a web page")
    parser.add_argument("--cut", type=int, default=0, help="downloads to cut off half way")
    args = parser.parse_args()

    Handler.account = Account(args.limit, args.size, args.speed, args.reject, args.cut)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Rapidgator simulado en http://127.0.0.1:{args.port}/api/v2 (límite: {args.limit} por hora)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
