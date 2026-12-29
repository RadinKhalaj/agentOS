"""The service."""
import argparse
import json
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from store import Bad, Store

STATUS = {"not_found": 404, "taken": 409, "used_up": 410}
PAGE = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Short links</title></head>
<body>
<h1>Short links</h1>
<table>
<tr><th>Name</th><th>Title</th><th>Leads to</th><th>Clicks</th></tr>
%s</table>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def answer(self, status, body=b"", kind="application/json", **headers):
        self.send_response(status)
        if status != 204:
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def data(self, status, data):
        self.answer(status, json.dumps(data, ensure_ascii=False).encode())

    def body(self):
        try:
            body = json.loads(self.sent)
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise Bad("bad_json")
        return body

    def handle_any(self):
        self.sent = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        path, _, query = self.path.partition("?")
        parts = [unquote(p) for p in path.split("/")[1:]]
        try:
            if parts[0] == "api":
                self.api(parts[1:], {k: v[0] for k, v in parse_qs(query).items()})
            elif self.command not in ("GET", "HEAD"):
                raise Bad("not_found")
            elif parts == [""]:
                rows = "".join(f'<tr><td><a href="/{x["name"]}">{x["name"]}</a></td><td>{escape(x["title"])}</td><td>{escape(x["url"])}</td><td>{x["clicks"]}</td></tr>\n' for x in STORE.all(by_clicks=True))
                self.answer(200, (PAGE % rows).encode(), "text/html; charset=utf-8")
            elif len(parts) == 1:
                self.follow(parts[0], query)
            else:
                raise Bad("not_found")
        except Bad as e:
            self.data(STATUS.get(str(e), 400), {"error": str(e)})

    do_GET = do_HEAD = do_POST = do_PATCH = do_DELETE = do_PUT = handle_any

    def follow(self, name, query):
        try:
            host = urlsplit(self.headers.get("Referer") or "").hostname or ""
        except ValueError:
            host = ""
        url, mark, end = STORE.use(name, host, self.command == "GET").partition("#")
        if query:
            url += ("&" if "?" in url else "?") + query
        self.answer(302, Location=(url + mark + end).encode().decode("latin-1"))

    def api(self, parts, query):
        what = self.command, len(parts)
        if parts[:1] != ["links"] or parts[2:] not in ([], ["sources"]):
            raise Bad("not_found")
        if what == ("POST", 1):
            self.data(201, STORE.add(self.body()))
        elif what == ("GET", 1):
            self.data(200, {"links": STORE.all(query.get("q", ""), query.get("sort") == "clicks")})
        elif what == ("GET", 2):
            self.data(200, STORE.get(parts[1]))
        elif what == ("PATCH", 2):
            STORE.get(parts[1])
            self.data(200, STORE.change(parts[1], self.body()))
        elif what == ("DELETE", 2):
            STORE.delete(parts[1])
            self.answer(204)
        elif what == ("GET", 3):
            self.data(200, {"sources": STORE.sources(parts[1])})
        else:
            raise Bad("not_found")


class Server(ThreadingHTTPServer):
    request_queue_size, daemon_threads = 256, True


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--data", required=True)
    args = p.parse_args()
    STORE = Store(args.data)
    Server(("127.0.0.1", args.port), Handler).serve_forever()
