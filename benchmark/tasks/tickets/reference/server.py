"""One way to do it: everything in memory, and written to a file as a whole after every change, before the answer goes out."""
import argparse
import copy
import csv
import hmac
import io
import json
import os
import re
import secrets
import threading
import time
from calendar import timegm
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

HOLD, OFFER, HOUR = 600, 3600, 3600


class Refused(Exception):
    def __init__(self, status, code, **more):
        self.status, self.body = status, {"error": code, "message": code.replace("_", " "), **more}


def bad(ok, what="bad_request"):
    if not ok:
        raise Refused(400, what)


def when(text):
    bad(isinstance(text, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", text))
    try:
        return timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        raise Refused(400, "bad_request") from None


def shown(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def text(d, key, low=1, high=100):
    v = d.get(key)
    bad(isinstance(v, str) and low <= len(v.strip()) <= high)
    return v.strip()


def whole(d, key, low, high=10 ** 15):
    v = d.get(key)
    bad(type(v) is int and low <= v <= high)
    return v


def email(d):
    v = text(d, "email")
    bad(re.fullmatch(r"[^@\s]+@[^@\s]+", v))
    return v


class Shop:
    def __init__(self, folder):
        self.file, self.lock = Path(folder) / "shop.json", threading.Lock()
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.s = json.loads(self.file.read_text("utf-8")) if self.file.exists() else {"events": {}, "holds": {}, "orders": {}, "waits": {}, "tickets": {}, "keys": {}}
        self.saved = json.dumps(self.s)

    def save(self):
        now = json.dumps(self.s)
        if now != self.saved:
            new = self.file.with_suffix(".new")
            with new.open("w", encoding="utf-8") as f:
                f.write(now)
                f.flush()
                os.fsync(f.fileno())
            os.replace(new, self.file)
            self.saved = now

    # ---- seats ----

    def count(self, e, c, what):
        """Seats of a category that are "held" or "sold"."""
        if what == "held":
            return sum(i["count"] for h in self.s["holds"].values() if h["event"] == e["id"] and h["status"] == "open" for i in h["items"] if i["category"] == c)
        return sum(t["category"] == c for o in self.s["orders"].values() if o["event"] == e["id"] and o["status"] == "paid" for t in o["tickets"])

    def free(self, e, c):
        return next(x["seats"] for x in e["categories"] if x["name"] == c) - self.count(e, c, "held") - self.count(e, c, "sold")

    def hold(self, e, items, now, seconds):
        price = {c["name"]: c["price"] for c in e["categories"]}
        h = {"id": secrets.token_hex(8), "event": e["id"], "items": items, "total": sum(price[i["category"]] * i["count"] for i in items), "expires": now + seconds, "status": "open"}
        self.s["holds"][h["id"]] = h
        return h

    def serve(self, e, t):
        """Seats became free at this moment: whoever waits and fits gets them."""
        if t >= e["starts"]:
            return
        for w in self.s["waits"].values():
            if w["event"] == e["id"] and w["status"] == "waiting" and w["count"] <= self.free(e, w["category"]):
                w["hold"], w["status"] = self.hold(e, [{"category": w["category"], "count": w["count"]}], t, OFFER)["id"], "offered"

    def catch_up(self, now):
        """Everything that has expired by now, in the order it happened."""
        while due := [h for h in self.s["holds"].values() if h["status"] == "open" and h["expires"] <= now]:
            t = min(h["expires"] for h in due)
            now_free = [h for h in due if h["expires"] == t]
            for h in now_free:
                h["status"] = "expired"
            for eid in dict.fromkeys(h["event"] for h in now_free):
                self.serve(self.s["events"][eid], t)

    # ---- what is shown ----

    def show_event(self, e):
        return {"id": e["id"], "name": e["name"], "starts": shown(e["starts"]), "categories": [{**c, "free": self.free(e, c["name"])} for c in e["categories"]]}

    def show_hold(self, h):
        return {**h, "expires": shown(h["expires"])}

    def show_order(self, o):
        return {**{k: o[k] for k in ("id", "event", "name", "email", "tickets", "discount", "total", "status")}, "ordered": shown(o["ordered"])}

    def show_wait(self, w):
        line = [x["id"] for x in self.s["waits"].values() if (x["event"], x["category"], x["status"]) == (w["event"], w["category"], "waiting")]
        return {**w, "position": line.index(w["id"]) + 1 if w["id"] in line else None}

    def show_code(self, e, c):
        return {**{k: c[k] for k in ("code", "percent", "uses")}, "used": self.used(e, c), "until": c["until"] and shown(c["until"])}

    def used(self, e, c):
        return sum(o["event"] == e["id"] and o["status"] == "paid" and o["code"] == c["code"] for o in self.s["orders"].values())

    # ---- requests ----

    def add_event(self, q):
        d, names = q.body(), set()
        name, starts, cats = text(d, "name"), when(d.get("starts")), d.get("categories")
        bad(isinstance(cats, list) and 1 <= len(cats) <= 20 and all(isinstance(c, dict) for c in cats))
        cats = [{"name": text(c, "name"), "price": whole(c, "price", 0), "seats": whole(c, "seats", 1, 100000)} for c in cats]
        bad(len({c["name"] for c in cats}) == len(cats))
        if starts <= q.now:
            raise Refused(409, "in_the_past")
        e = {"id": secrets.token_hex(8), "name": name, "starts": starts, "categories": cats, "codes": []}
        self.s["events"][e["id"]] = e
        return 201, self.show_event(e)

    def list_events(self, q):
        have = [e for e in self.s["events"].values() if q.args.get("all") == "1" or e["starts"] > q.now]
        return 200, {"events": [self.show_event(e) for e in sorted(have, key=lambda e: (e["starts"], e["name"]))]}

    def one_event(self, q, e):
        return 200, self.show_event(e)

    def add_hold(self, q, e):
        items = q.body().get("items")
        bad(isinstance(items, list) and items and all(isinstance(i, dict) for i in items))
        items = [{"category": text(i, "category"), "count": whole(i, "count", 1)} for i in items]
        names = [i["category"] for i in items]
        bad(len(set(names)) == len(names) and {*names} <= {c["name"] for c in e["categories"]})
        if sum(i["count"] for i in items) > 8:
            raise Refused(409, "too_many")
        if q.now >= e["starts"]:
            raise Refused(409, "started")
        if any(i["count"] > self.free(e, i["category"]) for i in items):
            raise Refused(409, "sold_out")
        return 201, self.show_hold(self.hold(e, items, q.now, HOLD))

    def one_hold(self, q, h):
        return 200, self.show_hold(h)

    def release(self, q, h):
        if h["status"] != "open":
            raise Refused(409, "not_open")
        h["status"] = "released"
        self.serve(self.s["events"][h["event"]], q.now)
        return 204, None

    def add_order(self, q):
        d, key = q.body(), q.headers.get("Idempotency-Key")
        hid, name, mail = text(d, "hold"), text(d, "name"), email(d)
        code = text(d, "code").upper() if "code" in d else ""
        if key is not None:
            key = key.strip()
            bad(1 <= len(key) <= 100)
            if had := self.s["keys"].get(key):
                if had["body"] != d:
                    raise Refused(409, "key_used")
                return 201, had["answer"]
        h = self.s["holds"].get(hid)
        if not h:
            raise Refused(409, "no_hold")
        if h["status"] != "open":
            raise Refused(409, "not_open")
        e, off = self.s["events"][h["event"]], 0
        if code:
            c = next((c for c in e["codes"] if c["code"] == code), None)
            if not c or self.used(e, c) >= c["uses"] or c["until"] and q.now >= c["until"]:
                raise Refused(409, "bad_code")
            off = h["total"] * c["percent"] // 100
        o = {"id": secrets.token_hex(8), "event": e["id"], "name": name, "email": mail, "tickets": [{"ticket": secrets.token_hex(8), "category": i["category"]} for i in h["items"] for _ in range(i["count"])],
             "discount": off, "total": h["total"] - off, "ordered": q.now, "status": "paid", "code": code}
        h["status"] = "ordered"
        self.s["orders"][o["id"]] = o
        self.s["tickets"].update({t["ticket"]: {"order": o["id"], "category": t["category"], "used": None} for t in o["tickets"]})
        answer = self.show_order(o)
        if key is not None:
            self.s["keys"][key] = {"body": d, "answer": copy.deepcopy(answer)}
        return 201, answer

    def of(self, q, o):
        if q.args.get("email", "").strip().lower() != o["email"].lower():
            raise Refused(404, "not_found")
        return o

    def one_order(self, q, o):
        return 200, self.show_order(self.of(q, o))

    def cancel(self, q, o):
        e = self.s["events"][self.of(q, o)["event"]]
        if o["status"] == "cancelled":
            raise Refused(409, "cancelled")
        if q.now > e["starts"] - 24 * HOUR:
            raise Refused(409, "too_late")
        o["status"] = "cancelled"
        self.serve(e, q.now)
        return 200, self.show_order(o)

    def add_code(self, q, e):
        d = q.body()
        code = text(d, "code", 3, 20).upper()
        bad(re.fullmatch(r"[A-Z0-9]+", code))
        c = {"code": code, "percent": whole(d, "percent", 1, 100), "uses": whole(d, "uses", 1), "until": None if d.get("until") is None else when(d["until"])}
        if any(x["code"] == code for x in e["codes"]):
            raise Refused(409, "exists")
        e["codes"].append(c)
        return 201, self.show_code(e, c)

    def list_codes(self, q, e):
        return 200, {"codes": [self.show_code(e, c) for c in e["codes"]]}

    def add_wait(self, q, e):
        d = q.body()
        mail, cat, count = email(d), text(d, "category"), whole(d, "count", 1, 8)
        bad(cat in [c["name"] for c in e["categories"]])
        if q.now >= e["starts"]:
            raise Refused(409, "started")
        if self.free(e, cat) >= count:
            raise Refused(409, "available")
        w = {"id": secrets.token_hex(8), "event": e["id"], "email": mail, "category": cat, "count": count, "status": "waiting", "hold": None}
        self.s["waits"][w["id"]] = w
        return 201, self.show_wait(w)

    def one_wait(self, q, w):
        return 200, self.show_wait(w)

    def check_in(self, q):
        t = self.s["tickets"].get(code := text(q.body(), "ticket"))
        if not t:
            raise Refused(409, "unknown_ticket")
        o = self.s["orders"][t["order"]]
        if o["status"] == "cancelled":
            raise Refused(409, "cancelled")
        if q.now < self.s["events"][o["event"]]["starts"] - 2 * HOUR:
            raise Refused(409, "too_early")
        if t["used"] is not None:
            raise Refused(409, "already_used", used=shown(t["used"]))
        t["used"] = q.now
        return 200, {"ticket": code, "category": t["category"], "name": o["name"], "event": o["event"], "used": shown(q.now)}

    def stats(self, q, e):
        paid = [o for o in self.s["orders"].values() if o["event"] == e["id"] and o["status"] == "paid"]
        used = [self.s["tickets"][t["ticket"]]["category"] for o in paid for t in o["tickets"] if self.s["tickets"][t["ticket"]]["used"] is not None]
        return 200, {"categories": [{"name": (n := c["name"]), "sold": self.count(e, n, "sold"), "held": self.count(e, n, "held"), "free": self.free(e, n), "used": used.count(n)} for c in e["categories"]],
                     "revenue": sum(o["total"] for o in paid), "orders": len(paid)}

    def table(self, q, e):
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\r\n")
        w.writerow(["id", "name", "email", "tickets", "total", "status"])
        for o in self.s["orders"].values():
            if o["event"] == e["id"]:
                row = [o["id"], o["name"], o["email"], str(len(o["tickets"])), f"{o['total'] // 100}.{o['total'] % 100:02}", o["status"]]
                w.writerow(["'" + v if v[0] in "=+-@" else v for v in row])
        return 200, out.getvalue()


KEY = True
ROUTES = {
    r"/events": {"GET": (Shop.list_events,), "POST": (Shop.add_event, KEY)},
    r"/events/([^/]+)": {"GET": (Shop.one_event,)},
    r"/events/([^/]+)/holds": {"POST": (Shop.add_hold,)},
    r"/events/([^/]+)/codes": {"GET": (Shop.list_codes, KEY), "POST": (Shop.add_code, KEY)},
    r"/events/([^/]+)/waitlist": {"POST": (Shop.add_wait,)},
    r"/events/([^/]+)/stats": {"GET": (Shop.stats, KEY)},
    r"/events/([^/]+)/orders\.csv": {"GET": (Shop.table, KEY)},
    r"/holds/([^/]+)": {"GET": (Shop.one_hold,), "DELETE": (Shop.release,)},
    r"/orders": {"POST": (Shop.add_order,)},
    r"/orders/([^/]+)": {"GET": (Shop.one_order,), "DELETE": (Shop.cancel,)},
    r"/waitlist/([^/]+)": {"GET": (Shop.one_wait,)},
    r"/checkin": {"POST": (Shop.check_in, KEY)},
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def body(self):
        try:
            d = json.loads(self.raw.decode("utf-8"))
        except ValueError:
            raise Refused(400, "bad_request") from None
        bad(isinstance(d, dict))
        return d

    def answer(self):
        url = urlsplit(self.path)
        self.args = {k: v[0] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
        found, methods = next(((m, r) for p, r in ROUTES.items() if (m := re.fullmatch(p, url.path))), (None, {}))
        do, *key = methods.get(self.command, (None,))
        if key and not hmac.compare_digest(self.headers.get("Authorization", "").encode(), f"Bearer {os.environ['ADMIN_KEY']}".encode()):
            raise Refused(401, "not_allowed")
        shop = self.server.shop
        kept = url.path.split("/")[1].replace("waitlist", "waits")
        things = [shop.s[kept].get(unquote(x)) for x in found.groups()] if found else [None]
        if None in things:
            raise Refused(404, "not_found")
        if not do:
            raise Refused(405, "wrong_method")
        self.now = when(self.headers["X-Time"].strip()) if "X-Time" in self.headers else int(time.time())
        shop.catch_up(self.now)
        return do(shop, self, *things)

    def handle_one(self):
        self.raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        with self.server.shop.lock:
            try:
                status, body = self.answer()
            except Refused as e:
                status, body = e.status, e.body
            self.server.shop.save()
        data = b"" if body is None else body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(status)
        if body is not None:
            self.send_header("Content-Type", "text/csv; charset=utf-8" if isinstance(body, str) else "application/json")
        if status != 204:
            self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_DELETE = do_PUT = do_PATCH = handle_one


class Server(ThreadingHTTPServer):
    request_queue_size, daemon_threads = 128, True


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--data", required=True)
    a = p.parse_args()
    server = Server(("127.0.0.1", a.port), Handler)
    server.shop = Shop(a.data)
    server.serve_forever()
