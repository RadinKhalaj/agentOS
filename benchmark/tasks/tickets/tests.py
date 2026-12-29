"""Hidden tests for the ticket shop. Each one says which sentences of SPEC.md it is about."""
import csv
import io
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from urllib.parse import quote

from hidden import same, true

ABOUT = "Web API with holds, orders, a waiting list and check-in"
KEY = "s3cret key"
START = datetime(2021, 3, 1, 12)  # long ago, so that nobody can mix it up with the computer's clock


def at(minutes: float = 0, seconds: int = 0, hours: float = 0, days: float = 0) -> str:
    """That long after the tests begin."""
    return (START + timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


SHOW = at(days=10)


class Shop:
    """The service, and the usual ways to use it."""

    def __init__(self, t):
        self.t, self.now = t, at()
        self.start()

    def start(self):
        self.server = self.t.serve("server.py", "--port", "{port}", "--data", self.t.tmp / "some" / "data", env={"ADMIN_KEY": KEY})

    def ask(self, method, path, body=None, key=False, now=None, headers=None, raw=None):
        return self.server.ask(method, path, body, {"X-Time": now or self.now, **({"Authorization": f"Bearer {KEY}"} if key else {}), **(headers or {})}, raw)

    def ok(self, method, path, body=None, status=200, **kw):
        r = self.ask(method, path, body, **kw)
        same(r.status, status, f"{method} {path.split('?')[0]} {r.body[:80].decode('utf-8', 'replace') if r.status != status else ''}")
        true(r.status == 204 or r.headers.get("content-type", "").lower().startswith("application/json"), f"{method} {path} doesn't say that it's JSON")
        return r.data if r.status != 204 else None

    def no(self, status, code, method, path, body=None, **kw):
        r = self.ask(method, path, body, **kw)
        got = r.data
        same((r.status, got.get("error")), (status, code), f"{method} {path.split('?')[0]} with {json.dumps(body)}"[:120])
        true(isinstance(got.get("message"), str), "an error has no message")
        return got

    def event(self, *cats, starts=SHOW, name="Concert"):
        return self.ok("POST", "/events", {"name": name, "starts": starts, "categories": [{"name": n, "price": p, "seats": s} for n, p, s in cats or [("Standing", 2500, 10)]]}, 201, key=True)

    def hold(self, e, count=1, cat="Standing", status=201, **kw):
        return self.ok("POST", f"/events/{e['id']}/holds", {"items": [{"category": cat, "count": count}]}, status, **kw)

    def order(self, h, name="Ada", email="ada@example.org", **kw):
        more = {k: kw.pop(k) for k in ("code",) if k in kw}
        return self.ok("POST", "/orders", {"hold": h["id"], "name": name, "email": email, **more}, 201, **kw)

    def wait(self, e, count=1, email="w@example.org", cat="Standing", **kw):
        return self.ok("POST", f"/events/{e['id']}/waitlist", {"email": email, "category": cat, "count": count}, 201, **kw)

    def waits(self, w, **kw):
        return self.ok("GET", f"/waitlist/{w['id']}", **kw)

    def free(self, e, **kw):
        return [c["free"] for c in self.ok("GET", f"/events/{e['id']}", **kw)["categories"]]

    def mail(self, o):
        return f"/orders/{o['id']}?email={quote(o['email'])}"


# ---- starting it, and what holds everywhere ----

def test_everything_is_there_after_a_kill(t):
    """The process can be killed at any moment and started again with the same `DIR`. Everything it had answered with success is still there then."""
    s = Shop(t)
    e = s.event()
    s.ok("POST", f"/events/{e['id']}/codes", {"code": "EARLY", "percent": 10, "uses": 5}, 201, key=True)
    o = s.order(s.hold(e, 2), code="EARLY")
    h = s.hold(e, 8)
    w = s.wait(e, 3)
    s.server.kill()
    s.start()
    same(s.ok("GET", s.mail(o)), o, "the order")
    same(s.ok("GET", f"/holds/{h['id']}"), h, "the hold")
    same(s.waits(w), w, "the entry on the waiting list")
    same(s.ok("GET", f"/events/{e['id']}/codes", key=True)["codes"][0]["used"], 1, "used")
    s.ok("DELETE", f"/holds/{h['id']}", status=204)
    same(s.waits(w)["status"], "offered", "the entry after the hold was released")


def test_what_was_undone_stays_undone_after_a_kill(t):
    """The process can be killed at any moment and started again with the same `DIR`. Everything it had answered with success is still there then."""
    s = Shop(t)
    e = s.event()
    o, h = s.order(s.hold(e, 2)), s.hold(e, 3)
    s.ok("DELETE", s.mail(o))
    s.server.kill()
    s.start()
    same((s.ok("GET", s.mail(o))["status"], s.free(e)), ("cancelled", [7]), "after cancelling")
    s.ok("DELETE", f"/holds/{h['id']}", status=204)
    s.server.kill()
    s.start()
    same((s.ok("GET", f"/holds/{h['id']}")["status"], s.free(e)), ("released", [10]), "after releasing")


def test_a_kill_right_after_the_answer(t):
    """The process can be killed at any moment and started again with the same `DIR`. Everything it had answered with success is still there then."""
    s = Shop(t)
    e = s.event(("Standing", 100, 500))
    for n in range(4):
        orders = [s.order(s.hold(e)) for _ in range(5)]
        s.server.kill()
        s.start()
        for o in orders:
            same(s.ok("GET", s.mail(o)), o, "an order")
    same(s.free(e), [480], "free")


def test_a_key_still_counts_after_a_kill(t):
    """If an order was made with that key, and the same body comes again with it, the answer is the same as the first time, and nothing happens twice."""
    s = Shop(t)
    e = s.event()
    body = {"hold": s.hold(e)["id"], "name": "Ada", "email": "ada@example.org"}
    first = s.ok("POST", "/orders", body, 201, headers={"Idempotency-Key": "k-1"})
    s.server.kill()
    s.start()
    same(s.ok("POST", "/orders", body, 201, headers={"Idempotency-Key": "k-1"}), first)


def test_many_at_the_same_time(t):
    """Requests can arrive at the same time, and no seat is ever sold twice."""
    s = Shop(t)
    e = s.event(("Standing", 2500, 7))
    with ThreadPoolExecutor(24) as pool:
        got = [*pool.map(lambda _: s.ask("POST", f"/events/{e['id']}/holds", {"items": [{"category": "Standing", "count": 1}]}), range(24))]
        same(sorted(r.status for r in got), [201] * 7 + [409] * 17, "holds for 7 seats")
        holds = [r.data for r in got if r.status == 201]
        orders = [*pool.map(lambda h: s.ask("POST", "/orders", {"hold": h["id"], "name": "Ada", "email": "ada@example.org"}), holds * 3)]
    same(sorted(r.status for r in orders), [201] * 7 + [409] * 14, "orders, each hold three times at once")
    same(len({x["ticket"] for r in orders if r.status == 201 for x in r.data["tickets"]}), 7, "different tickets")


def test_one_key_many_times_at_once(t):
    """If an order was made with that key, and the same body comes again with it, the answer is the same as the first time, and nothing happens twice."""
    s = Shop(t)
    e = s.event()
    body = {"hold": s.hold(e, 2)["id"], "name": "Ada", "email": "ada@example.org"}
    with ThreadPoolExecutor(8) as pool:
        got = [*pool.map(lambda _: s.ask("POST", "/orders", body, headers={"Idempotency-Key": "same"}), range(8))]
    same([r.status for r in got], [201] * 8, "the answers")
    same(len({r.data["id"] for r in got}), 1, "different orders")
    same(s.ok("GET", f"/events/{e['id']}/stats", key=True)["orders"], 1, "orders")


def test_without_the_header_the_clock_counts(t):
    """"Now" is the time in the header `X-Time` if the request has one, and otherwise the computer's clock."""
    s = Shop(t)
    ask = lambda method, path, body=None, status=200: same(s.server.ask(method, path, body, {"Authorization": f"Bearer {KEY}"}).status, status, f"{method} {path}")
    ask("POST", "/events", {"name": "Long ago", "starts": "2020-01-01T00:00:00Z", "categories": [{"name": "A", "price": 1, "seats": 1}]}, 409)
    ask("POST", "/events", {"name": "Far away", "starts": "2099-01-01T00:00:00Z", "categories": [{"name": "A", "price": 1, "seats": 1}]}, 201)


def test_the_key(t):
    """Requests marked **(key)** need the header `Authorization: Bearer KEY` with the organisers' key."""
    s = Shop(t)
    e = s.event()
    for method, path in (("POST", "/events"), ("GET", f"/events/{e['id']}/codes"), ("POST", f"/events/{e['id']}/codes"), ("GET", f"/events/{e['id']}/stats"), ("GET", f"/events/{e['id']}/orders.csv"), ("POST", "/checkin")):
        s.no(401, "not_allowed", method, path, {} if method == "POST" else None)
        s.no(401, "not_allowed", method, path, {} if method == "POST" else None, headers={"Authorization": "Bearer wrong"})
        s.no(401, "not_allowed", method, path, {} if method == "POST" else None, headers={"Authorization": KEY})


def test_the_key_comes_first(t):
    """If several things are wrong with a request, the first of these counts: 401 `not_allowed` (key missing or wrong), 404 `not_found`"""
    s = Shop(t)
    s.no(401, "not_allowed", "POST", "/events", raw=b"{nonsense")
    s.no(401, "not_allowed", "GET", "/events/nope/stats")
    s.no(404, "not_found", "GET", "/events/nope/stats", key=True)
    s.no(404, "not_found", "POST", "/events/nope/codes", key=True, raw=b"{nonsense")


def test_what_does_not_exist(t):
    """404 `not_found` (what the address names doesn't exist, or the address itself doesn't)"""
    s = Shop(t)
    e = s.event()
    for method, path in (("GET", "/"), ("GET", "/nothing"), ("GET", "/events/nope"), ("GET", "/holds/nope"), ("DELETE", "/holds/nope"), ("GET", "/orders/nope?email=a@b.c"), ("GET", "/waitlist/nope"), ("GET", f"/events/{e['id']}/nothing")):
        s.no(404, "not_found", method, path)
    for path in ("holds", "waitlist"):
        s.no(404, "not_found", "POST", f"/events/nope/{path}", {})


def test_the_wrong_method(t):
    """405 `wrong_method` (the address exists, but not with this method)"""
    s = Shop(t)
    e = s.event()
    h = s.hold(e)
    for method, path in (("PUT", "/events"), ("DELETE", f"/events/{e['id']}"), ("GET", f"/events/{e['id']}/holds"), ("POST", f"/holds/{h['id']}"), ("GET", "/orders"), ("GET", "/checkin")):
        s.no(405, "wrong_method", method, path, {} if method in ("PUT", "POST") else None, key=True)


def test_bodies_that_are_no_json(t):
    """400 `bad_request` (the body or a parameter isn't as described, or `X-Time` isn't a time)"""
    s = Shop(t)
    e = s.event()
    for raw in (b"{", b"", b"[]", b'"text"', b"null", b'{"items": "\xff"}'):
        s.no(400, "bad_request", "POST", f"/events/{e['id']}/holds", raw=raw)
    for now in ("yesterday", "2027-03-01", "2027-02-30T12:00:00Z", "2027-03-01T12:00:00"):
        s.no(400, "bad_request", "GET", "/events", now=now)


def test_unknown_fields_and_spaces(t):
    """Unknown fields in a body are ignored."""
    s = Shop(t)
    e = s.ok("POST", "/events", {"name": "  Concert \t", "starts": SHOW, "colour": 3, "categories": [{"name": " Standing ", "price": 0, "seats": 3, "x": None}]}, 201, key=True)
    same((e["name"], e["categories"]), ("Concert", [{"name": "Standing", "price": 0, "seats": 3, "free": 3}]))
    o = s.order(s.hold(e), name=" Zoë  B. ", email=" zoe@example.org ")
    same((o["name"], o["email"]), ("Zoë  B.", "zoe@example.org"))


# ---- events ----

def test_an_event(t):
    """An event is `{"id", "name", "starts", "categories": [{"name", "price", "seats", "free"}, …]}`, with the categories in the order they were given."""
    s = Shop(t)
    e = s.event(("Standing", 2500, 100), ("Balcony", 4000, 20), ("Box", 0, 1), name="Größe 🎸")
    same({k: e[k] for k in ("name", "starts", "categories")}, {"name": "Größe 🎸", "starts": SHOW, "categories": [
        {"name": "Standing", "price": 2500, "seats": 100, "free": 100}, {"name": "Balcony", "price": 4000, "seats": 20, "free": 20}, {"name": "Box", "price": 0, "seats": 1, "free": 1}]})
    true(isinstance(e["id"], str) and e["id"], "the id is a text")
    same(s.ok("GET", f"/events/{e['id']}"), e, "asked for again")


def test_events_that_are_not_right(t):
    """There are 1 to 20 categories, and no two have the same name."""
    s = Shop(t)
    cat = {"name": "A", "price": 1, "seats": 1}
    good = {"name": "Concert", "starts": SHOW, "categories": [cat]}
    for change in ({"name": ""}, {"name": "   "}, {"name": "x" * 101}, {"name": 3}, {"name": None}, {"starts": "soon"}, {"starts": "2027-05-01 18:00:00"}, {"starts": None}, {"categories": []}, {"categories": {}}, {"categories": "A"}, {"categories": [3]},
                   {"categories": [cat, cat]}, {"categories": [cat, {**cat, "name": " A "}]}, {"categories": [{**cat, "name": str(i)} for i in range(21)]}):
        s.no(400, "bad_request", "POST", "/events", {**good, **change}, key=True)
    for k in good:
        s.no(400, "bad_request", "POST", "/events", {x: v for x, v in good.items() if x != k}, key=True)
    s.ok("POST", "/events", {**good, "name": "x" * 100, "categories": [{**cat, "name": str(i)} for i in range(20)]}, 201, key=True)


def test_whole_numbers(t):
    """Whole numbers are JSON numbers without a fraction: `3` is fine, `"3"`, `3.5` and `true` are `bad_request`."""
    s = Shop(t)
    event = lambda **kw: {"name": "Concert", "starts": SHOW, "categories": [{"name": "A", "price": 1, "seats": 1, **kw}]}
    for kw in ({"price": -1}, {"price": "3"}, {"price": 3.5}, {"price": True}, {"price": None}, {"seats": 0}, {"seats": 100001}, {"seats": "3"}, {"seats": 2.5}, {"seats": True}):
        s.no(400, "bad_request", "POST", "/events", event(**kw), key=True)
    e = s.ok("POST", "/events", event(price=0, seats=100000), 201, key=True)
    for count in (0, -1, "1", 1.5, True, None):
        s.no(400, "bad_request", "POST", f"/events/{e['id']}/holds", {"items": [{"category": "A", "count": count}]})


def test_events_in_the_past(t):
    """`starts` has to be later than now, or it's 409 `in_the_past`."""
    s = Shop(t)
    for starts in (at(seconds=-1), at()):
        s.no(409, "in_the_past", "POST", "/events", {"name": "Concert", "starts": starts, "categories": [{"name": "A", "price": 1, "seats": 1}]}, key=True)
    s.event(starts=at(seconds=1))


def test_the_list_of_events(t):
    """`GET /events` answers `{"events": […]}` with those that haven't started yet, ordered by when they start, and by name if that's the same."""
    s = Shop(t)
    for name, starts in (("Late", at(days=9)), ("B same", at(days=5)), ("A same", at(days=5)), ("First", at(hours=1))):
        s.event(name=name, starts=starts)
    names = lambda path, **kw: [e["name"] for e in s.ok("GET", path, **kw)["events"]]
    same(names("/events"), ["First", "A same", "B same", "Late"])
    same(names("/events", now=at(minutes=59, seconds=59)), ["First", "A same", "B same", "Late"], "a second before the first one starts")
    same(names("/events", now=at(hours=1)), ["A same", "B same", "Late"], "once the first one has started")
    same(names("/events?all=1", now=at(hours=1)), ["First", "A same", "B same", "Late"], "with ?all=1")


# ---- holds ----

def test_a_hold(t):
    """`event` is the event's id, `items` is as in the request, `total` is what the tickets cost together."""
    s = Shop(t)
    e = s.event(("Standing", 2500, 10), ("Balcony", 4099, 5))
    items = [{"category": "Balcony", "count": 2}, {"category": "Standing", "count": 3}]
    h = s.ok("POST", f"/events/{e['id']}/holds", {"items": items}, 201)
    same({k: v for k, v in h.items() if k != "id"}, {"event": e["id"], "items": items, "total": 2 * 4099 + 3 * 2500, "expires": at(minutes=10), "status": "open"})
    same(s.ok("GET", f"/holds/{h['id']}"), h, "asked for again")
    same(s.free(e), [7, 3], "free")


def test_holds_that_are_not_right(t):
    """A category that the event doesn't have, one that's named twice, or no items at all are `bad_request`."""
    s = Shop(t)
    e = s.event(("Standing", 2500, 10), ("Balcony", 4000, 5))
    one = {"category": "Standing", "count": 1}
    for items in ([], None, {}, [{"category": "Nope", "count": 1}], [one, one], [{"count": 1}], [{"category": "Standing"}], ["Standing"], [one, {"category": "Nope", "count": 1}]):
        s.no(400, "bad_request", "POST", f"/events/{e['id']}/holds", {"items": items})
    same(s.free(e), [10, 5], "free")


def test_too_many(t):
    """More than 8 tickets in one hold are 409 `too_many`."""
    s = Shop(t)
    e = s.event(("Standing", 2500, 100), ("Balcony", 4000, 100))
    s.no(409, "too_many", "POST", f"/events/{e['id']}/holds", {"items": [{"category": "Standing", "count": 9}]})
    s.no(409, "too_many", "POST", f"/events/{e['id']}/holds", {"items": [{"category": "Standing", "count": 5}, {"category": "Balcony", "count": 4}]})
    s.hold(e, 8)


def test_all_or_nothing(t):
    """If a category doesn't have enough free seats, it's 409 `sold_out`, and nothing is held, not even in the other categories."""
    s = Shop(t)
    e = s.event(("Standing", 2500, 10), ("Balcony", 4000, 2))
    s.no(409, "sold_out", "POST", f"/events/{e['id']}/holds", {"items": [{"category": "Standing", "count": 4}, {"category": "Balcony", "count": 3}]})
    same(s.free(e), [10, 2], "free")
    s.ok("POST", f"/events/{e['id']}/holds", {"items": [{"category": "Standing", "count": 4}, {"category": "Balcony", "count": 2}]}, 201)
    same(s.free(e), [6, 0], "free")


def test_after_the_start(t):
    """Once the event has started, it's 409 `started`."""
    s = Shop(t)
    e = s.event(starts=at(hours=1))
    s.hold(e, now=at(minutes=59, seconds=59))
    s.no(409, "started", "POST", f"/events/{e['id']}/holds", {"items": [{"category": "Standing", "count": 1}]}, now=at(hours=1))


def test_what_counts_first_for_a_hold(t):
    """If several of these apply, the first one counts."""
    s = Shop(t)
    e = s.event(("Standing", 2500, 3), starts=at(hours=1))
    hold = lambda count, **kw: ("POST", f"/events/{e['id']}/holds", {"items": [{"category": "Standing", "count": count}]})
    s.no(409, "too_many", *hold(9))
    s.no(409, "too_many", *hold(9), now=at(hours=2))
    s.no(409, "started", *hold(4), now=at(hours=2))


def test_when_a_hold_expires(t):
    """A hold expires ten minutes after it was made: at that very second its seats are free again."""
    s = Shop(t)
    e = s.event(("Standing", 2500, 2))
    h = s.hold(e, 2)
    s.no(409, "sold_out", "POST", f"/events/{e['id']}/holds", {"items": [{"category": "Standing", "count": 1}]}, now=at(minutes=9, seconds=59))
    same(s.ok("GET", f"/holds/{h['id']}", now=at(minutes=9, seconds=59))["status"], "open", "a second before")
    s.now = at(minutes=10)
    same((s.ok("GET", f"/holds/{h['id']}")["status"], s.free(e)), ("expired", [2]), "at ten minutes")
    s.hold(e, 2)
    s.no(409, "not_open", "POST", "/orders", {"hold": h["id"], "name": "Ada", "email": "ada@example.org"})


def test_releasing_a_hold(t):
    """`DELETE /holds/ID` releases it and answers 204 without a body. If it isn't open, that's 409 `not_open`."""
    s = Shop(t)
    e = s.event()
    a, b, c = s.hold(e, 3), s.hold(e), s.hold(e)
    r = s.ask("DELETE", f"/holds/{a['id']}")
    same((r.status, r.body), (204, b""))
    same((s.free(e), s.ok("GET", f"/holds/{a['id']}")["status"]), ([8], "released"))
    s.order(b)
    same(s.ok("GET", f"/holds/{b['id']}")["status"], "ordered")
    for h in (a, b):
        s.no(409, "not_open", "DELETE", f"/holds/{h['id']}")
    s.no(409, "not_open", "DELETE", f"/holds/{c['id']}", now=at(minutes=10))


# ---- orders ----

def test_an_order(t):
    """There is one entry in `tickets` for every seat, in the order of the hold's items, and each `ticket` is a different text of 10 or more characters."""
    s = Shop(t)
    e = s.event(("Standing", 2500, 10), ("Balcony", 4000, 5))
    h = s.ok("POST", f"/events/{e['id']}/holds", {"items": [{"category": "Balcony", "count": 1}, {"category": "Standing", "count": 2}]}, 201)
    o = s.order(h, now=at(minutes=3))
    same({k: v for k, v in o.items() if k not in ("id", "tickets")}, {"event": e["id"], "name": "Ada", "email": "ada@example.org", "discount": 0, "total": 9000, "ordered": at(minutes=3), "status": "paid"})
    same([x["category"] for x in o["tickets"]], ["Balcony", "Standing", "Standing"])
    true(len({x["ticket"] for x in o["tickets"]}) == 3 and all(isinstance(x["ticket"], str) and len(x["ticket"]) >= 10 for x in o["tickets"]), f"the tickets are {o['tickets']}")
    s.now = at(minutes=30)  # the hold would have expired by now, but the seats are sold
    same((s.free(e), s.ok("GET", s.mail(o))), ([8, 4], o), "later")


def test_orders_that_are_not_right(t):
    """`email` has to have exactly one `@` with something before and after it, and no spaces inside."""
    s = Shop(t)
    h = s.hold(s.event())
    good = {"hold": h["id"], "name": "Ada", "email": "ada@example.org"}
    for change in ({"email": "ada"}, {"email": "@example.org"}, {"email": "ada@"}, {"email": "a@b@c"}, {"email": "a da@example.org"}, {"email": ""}, {"email": 3}, {"name": " "}, {"name": "x" * 101}, {"hold": 3}, {"code": 3}):
        s.no(400, "bad_request", "POST", "/orders", {**good, **change})
    for k in good:
        s.no(400, "bad_request", "POST", "/orders", {x: v for x, v in good.items() if x != k})
    s.ok("POST", "/orders", {**good, "email": "a@b"}, 201)


def test_orders_without_an_open_hold(t):
    """A hold that doesn't exist is 409 `no_hold`."""
    s = Shop(t)
    h = s.hold(s.event())
    body = {"hold": h["id"], "name": "Ada", "email": "ada@example.org"}
    s.no(409, "no_hold", "POST", "/orders", {**body, "hold": "nope"})
    s.order(h)
    s.no(409, "not_open", "POST", "/orders", body)


def test_an_order_and_its_email(t):
    """If the email isn't the one of the order, or it's missing, that's 404, as if there were no such order. Upper and lower case don't matter there."""
    s = Shop(t)
    o = s.order(s.hold(s.event()), email="Ada+tickets@Example.org")
    for q in ("", "?email=", "?email=bob@example.org", "?email=Ada"):
        for method in ("GET", "DELETE"):
            s.no(404, "not_found", method, f"/orders/{o['id']}{q}")
    same(s.ok("GET", f"/orders/{o['id']}?email=ada%2Btickets@example.ORG"), o)
    same(s.ok("DELETE", f"/orders/{o['id']}?email=ADA%2btickets%40example.org")["status"], "cancelled")


def test_the_same_key_again(t):
    """"The same body" means the same JSON, whatever the order of the fields or the spaces."""
    s = Shop(t)
    e = s.event()
    h = s.hold(e, 2)
    first = s.ok("POST", "/orders", {"hold": h["id"], "name": "Ada", "email": "ada@example.org"}, 201, headers={"Idempotency-Key": "abc"})
    raw = f'{{ "email" : "ada@example.org",\n "name":"\\u0041da", "hold": "{h["id"]}" }}'.encode()
    again = s.ok("POST", "/orders", raw=raw, status=201, headers={"Idempotency-Key": "abc"}, now=at(minutes=20))
    same(again, first, "the second answer")
    same((s.free(e, now=at(minutes=20)), s.ok("GET", f"/events/{e['id']}/stats", key=True, now=at(minutes=20))["orders"]), ([8], 1), "free seats and orders")


def test_another_body_with_the_key(t):
    """Another body with a key that was used is 409 `key_used`. Only orders that were made use up a key, not errors."""
    s = Shop(t)
    e = s.event()
    a, b = s.hold(e), s.hold(e)
    body, key = {"hold": a["id"], "name": "Ada", "email": "ada@example.org"}, {"headers": {"Idempotency-Key": "abc"}}
    s.no(409, "no_hold", "POST", "/orders", {**body, "hold": "nope"}, **key)
    s.no(400, "bad_request", "POST", "/orders", {**body, "name": ""}, **key)
    s.ok("POST", "/orders", body, 201, **key)
    s.no(409, "key_used", "POST", "/orders", {**body, "hold": b["id"]}, **key)
    s.no(409, "key_used", "POST", "/orders", {**body, "name": "Bob"}, **key)
    s.ok("POST", "/orders", {**body, "hold": b["id"]}, 201, headers={"Idempotency-Key": "other"})
    s.no(400, "bad_request", "POST", "/orders", body, headers={"Idempotency-Key": "x" * 101})


def test_cancelling(t):
    """`DELETE /orders/ID?email=EMAIL` cancels it, and answers 200 with the order. The seats are free again."""
    s = Shop(t)
    e = s.event()
    o = s.order(s.hold(e, 4))
    same(s.free(e), [6], "free before")
    same(s.ok("DELETE", s.mail(o)), {**o, "status": "cancelled"})
    same((s.free(e), s.ok("GET", s.mail(o))["status"]), ([10], "cancelled"), "free after")
    s.no(409, "cancelled", "DELETE", s.mail(o))


def test_until_when_one_can_cancel(t):
    """It works up to 24 hours before the event starts, and at exactly 24 hours it still does. Later it's 409 `too_late`."""
    s = Shop(t)
    e = s.event(starts=at(days=3))
    a, b = s.order(s.hold(e)), s.order(s.hold(e))
    s.ok("DELETE", s.mail(a), now=at(days=2))
    s.no(409, "too_late", "DELETE", s.mail(b), now=at(days=2, seconds=1))
    s.no(409, "cancelled", "DELETE", s.mail(a), now=at(days=2, seconds=1))
    same(s.ok("GET", s.mail(b), now=at(days=2, seconds=1))["status"], "paid")


# ---- codes ----

def test_a_code(t):
    """Upper and lower case don't matter, and it's always shown in upper case."""
    s = Shop(t)
    e = s.event(("Standing", 999, 50))
    c = s.ok("POST", f"/events/{e['id']}/codes", {"code": "early7", "percent": 15, "uses": 3}, 201, key=True)
    same(c, {"code": "EARLY7", "percent": 15, "uses": 3, "used": 0, "until": None})
    d = s.ok("POST", f"/events/{e['id']}/codes", {"code": "ABC", "percent": 100, "uses": 1, "until": at(days=2)}, 201, key=True)
    same(d["until"], at(days=2), "until")
    o = s.order(s.hold(e, 3), code="Early7")
    same((o["discount"], o["total"]), (449, 2548), "15 percent of 2997, rounded down")
    free = s.order(s.hold(e, 1), code="abc")
    same((free["discount"], free["total"]), (999, 0), "all of it")
    same(s.ok("GET", f"/events/{e['id']}/codes", key=True), {"codes": [{**c, "used": 1}, {**d, "used": 1}]})


def test_codes_that_are_not_right(t):
    """`code` is 3 to 20 letters from A to Z and digits."""
    s = Shop(t)
    e = s.event()
    good = {"code": "EARLY", "percent": 10, "uses": 5}
    for change in ({"code": "AB"}, {"code": "A" * 21}, {"code": "EAR-LY"}, {"code": "ÄÖÜ"}, {"code": 123}, {"percent": 0}, {"percent": 101}, {"percent": 9.5}, {"percent": "10"}, {"uses": 0}, {"uses": True}, {"until": "soon"}):
        s.no(400, "bad_request", "POST", f"/events/{e['id']}/codes", {**good, **change}, key=True)
    s.ok("POST", f"/events/{e['id']}/codes", good, 201, key=True)
    s.no(409, "exists", "POST", f"/events/{e['id']}/codes", {**good, "code": "early", "percent": 20}, key=True)
    s.ok("POST", f"/events/{s.event(name='Other')['id']}/codes", good, 201, key=True)


def test_codes_run_out(t):
    """A code works for at most `uses` orders. A cancelled order gives its use back."""
    s = Shop(t)
    e = s.event()
    s.ok("POST", f"/events/{e['id']}/codes", {"code": "TWICE", "percent": 50, "uses": 2}, 201, key=True)
    a, _ = s.order(s.hold(e), code="TWICE"), s.order(s.hold(e, 3), code="TWICE")
    h = s.hold(e)
    s.no(409, "bad_code", "POST", "/orders", {"hold": h["id"], "name": "Ada", "email": "ada@example.org", "code": "TWICE"})
    same(s.ok("GET", f"/holds/{h['id']}")["status"], "open", "the hold")
    s.ok("DELETE", s.mail(a))
    same(s.order(h, code="TWICE")["total"], 1250)
    same(s.ok("GET", f"/events/{e['id']}/codes", key=True)["codes"][0]["used"], 2, "used")


def test_until_when_a_code_works(t):
    """With `until`, it works up to that second and not at it."""
    s = Shop(t)
    e = s.event()
    s.ok("POST", f"/events/{e['id']}/codes", {"code": "EARLY", "percent": 10, "uses": 9, "until": at(minutes=5)}, 201, key=True)
    a, b = s.hold(e), s.hold(e)
    s.order(a, code="EARLY", now=at(minutes=4, seconds=59))
    s.no(409, "bad_code", "POST", "/orders", {"hold": b["id"], "name": "Ada", "email": "ada@example.org", "code": "EARLY"}, now=at(minutes=5))


def test_codes_of_other_events(t):
    """It can't be used for other events."""
    s = Shop(t)
    a, b = s.event(), s.event(name="Other")
    s.ok("POST", f"/events/{a['id']}/codes", {"code": "EARLY", "percent": 10, "uses": 9}, 201, key=True)
    h = s.hold(b)
    for code in ("EARLY", "NOPE"):
        s.no(409, "bad_code", "POST", "/orders", {"hold": h["id"], "name": "Ada", "email": "ada@example.org", "code": code})
    s.order(h)


# ---- the waiting list ----

def full(s, *holds, **kw):
    """An event whose seats are all held, by holds of these sizes."""
    e = s.event(("Standing", 2500, sum(holds)), ("Balcony", 4000, 5), **kw)
    return e, [s.hold(e, n) for n in holds]


def test_joining_the_waiting_list(t):
    """`position` is 1 for the first one who is still waiting for this category, 2 for the next, and `null` after an offer."""
    s = Shop(t)
    e, (h, _) = full(s, 2, 1)
    a, b = s.wait(e, 2, "a@example.org"), s.wait(e, 1, "b@example.org")
    same({k: v for k, v in a.items() if k != "id"}, {"event": e["id"], "email": "a@example.org", "category": "Standing", "count": 2, "status": "waiting", "position": 1, "hold": None})
    same(b["position"], 2, "the second")
    s.ok("DELETE", f"/holds/{h['id']}", status=204)
    a, b = s.waits(a), s.waits(b)
    same((a["status"], a["position"], b["status"], b["position"], b["hold"]), ("offered", None, "waiting", 1, None))


def test_who_cannot_join_the_waiting_list(t):
    """If there are that many free seats, it's 409 `available`. Once the event has started, it's 409 `started`, and that counts first."""
    s = Shop(t)
    e = s.event(("Standing", 2500, 5), starts=at(hours=2))
    s.hold(e, 3)
    join = lambda **kw: ("POST", f"/events/{e['id']}/waitlist", {"email": "a@example.org", "category": "Standing", "count": 2, **kw})
    s.no(409, "available", *join())
    same(s.wait(e, 3)["position"], 1, "three, when two are free")
    s.no(409, "started", *join(), now=at(hours=2))
    for kw in ({"count": 0}, {"count": 9}, {"count": "2"}, {"category": "Nope"}, {"category": None}, {"email": "nobody"}):
        s.no(400, "bad_request", *join(**kw))


def test_an_offer(t):
    """An offer is a hold for these seats, like any other, but it expires 60 minutes after the seats became free."""
    s = Shop(t)
    e, (h,) = full(s, 4)
    w = s.wait(e, 3)
    s.ok("DELETE", f"/holds/{h['id']}", status=204, now=at(minutes=5))
    s.now = at(minutes=7)
    w = s.waits(w)
    offer = s.ok("GET", f"/holds/{w['hold']}")
    same(offer, {"id": w["hold"], "event": e["id"], "items": [{"category": "Standing", "count": 3}], "total": 7500, "expires": at(minutes=65), "status": "open"})
    same(s.free(e), [1, 5], "free")
    s.now = at(minutes=64, seconds=59)
    o = s.order(offer, email="w@example.org")
    same((len(o["tickets"]), s.waits(w)["status"]), (3, "offered"))


def test_an_offer_when_a_hold_expires(t):
    """That is so even if nobody asked the service anything at that moment."""
    s = Shop(t)
    e, _ = full(s, 2)
    w = s.wait(e, 2)
    s.now = at(minutes=45)  # the hold expired at 10 minutes, and nobody has asked since
    w = s.waits(w)
    same(w["status"], "offered")
    same(s.ok("GET", f"/holds/{w['hold']}")["expires"], at(minutes=70), "expires")
    same(s.free(e), [0, 5], "free")


def test_offers_go_on_to_the_next(t):
    """If it expires or is released, the seats are free again, and go to the next ones in the same way."""
    s = Shop(t)
    e, _ = full(s, 2)
    a, b, c = (s.wait(e, 2, f"{x}@example.org") for x in "abc")
    s.now = at(minutes=75)  # offered to a at 10 minutes, and to b at 70
    a, b = s.waits(a), s.waits(b)
    same((s.ok("GET", f"/holds/{a['hold']}")["status"], b["status"], s.waits(c)["position"]), ("expired", "offered", 1))
    same(s.ok("GET", f"/holds/{b['hold']}")["expires"], at(minutes=130), "expires")
    s.ok("DELETE", f"/holds/{b['hold']}", status=204, now=at(minutes=80))
    c = s.waits(c, now=at(minutes=81))
    same(s.ok("GET", f"/holds/{c['hold']}", now=at(minutes=81))["expires"], at(minutes=140), "expires")


def test_a_long_time_without_a_request(t):
    """If it expires or is released, the seats are free again, and go to the next ones in the same way."""
    s = Shop(t)
    e, _ = full(s, 1)
    line = [s.wait(e, 1, f"w{i}@example.org") for i in range(5)]
    s.now = at(minutes=10 + 60 * 3 + 5)
    line = [s.waits(w) for w in line]
    same([w["status"] for w in line], ["offered"] * 4 + ["waiting"])
    same([s.ok("GET", f"/holds/{w['hold']}")["status"] for w in line[:4]], ["expired"] * 3 + ["open"])
    same(s.ok("GET", f"/holds/{line[3]['hold']}")["expires"], at(minutes=250), "expires")
    s.now = at(minutes=10 + 60 * 5)
    same((s.free(e), s.waits(line[4])["status"]), ([1, 5], "offered"), "in the end")


def test_who_fits_is_served(t):
    """Everyone who wants no more seats than are free then gets an offer, and the others keep waiting."""
    s = Shop(t)
    e, (one, three, _) = full(s, 1, 3, 2)
    a, b, c, d = (s.wait(e, n, f"{x}@example.org") for x, n in zip("abcd", (5, 2, 3, 1)))
    s.ok("DELETE", f"/holds/{three['id']}", status=204)
    same([(w["status"], w["position"]) for w in map(s.waits, (a, b, c, d))], [("waiting", 1), ("offered", None), ("waiting", 2), ("offered", None)])
    s.ok("DELETE", f"/holds/{one['id']}", status=204)
    same((s.free(e), s.waits(c)["status"]), ([1, 5], "waiting"), "one more seat, but nobody wants just one")


def test_a_cancelled_order_serves_the_waiting(t):
    """Whenever seats become free, whether a hold was released or has expired or an order was cancelled, the list of that category is gone through from the front."""
    s = Shop(t)
    e = s.event(("Standing", 2500, 2))
    o = s.order(s.hold(e, 2))
    w = s.wait(e, 2)
    s.ok("DELETE", s.mail(o), now=at(minutes=20))
    w = s.waits(w, now=at(minutes=20))
    same((w["status"], s.ok("GET", f"/holds/{w['hold']}", now=at(minutes=20))["expires"]), ("offered", at(minutes=80)))


def test_each_category_has_its_own_list(t):
    """the list of that category is gone through from the front"""
    s = Shop(t)
    e = s.event(("Standing", 2500, 1), ("Balcony", 4000, 1))
    a, b = s.hold(e, 1, "Standing"), s.hold(e, 1, "Balcony", now=at(minutes=1))
    x, y = s.wait(e, 1, "x@example.org", "Balcony", now=at(minutes=1)), s.wait(e, 1, "y@example.org", "Standing", now=at(minutes=1))
    same((x["position"], y["position"]), (1, 1), "positions")
    s.now = at(minutes=10)
    same((s.waits(x)["status"], s.waits(y)["status"]), ("waiting", "offered"))


def test_free_in_the_same_second(t):
    """What becomes free in the same second counts together."""
    s = Shop(t)
    e, _ = full(s, 1, 1)
    a, b = s.wait(e, 2, "a@example.org"), s.wait(e, 1, "b@example.org")
    s.now = at(minutes=10)
    same((s.waits(a)["status"], s.waits(b)["status"]), ("offered", "waiting"))


def test_no_offers_after_the_start(t):
    """Nothing is offered once the event has started."""
    s = Shop(t)
    e = s.event(("Standing", 2500, 1), starts=at(minutes=15))
    s.hold(e, now=at(minutes=5))
    w = s.wait(e, 1, now=at(minutes=5))
    s.now = at(minutes=16)
    same((s.waits(w)["status"], s.free(e)), ("waiting", [1]))


# ---- at the door, and for the organisers ----

def test_check_in(t):
    """`name` is who ordered it, and `used` is now."""
    s = Shop(t)
    e = s.event(("Standing", 2500, 5), ("Balcony", 4000, 5))
    o = s.order(s.hold(e, 1, "Balcony"), name="Ada L.")
    s.now = at(days=10, hours=-1)
    ticket = o["tickets"][0]["ticket"]
    same(s.ok("POST", "/checkin", {"ticket": ticket}, key=True), {"ticket": ticket, "category": "Balcony", "name": "Ada L.", "event": e["id"], "used": s.now})
    s.no(409, "unknown_ticket", "POST", "/checkin", {"ticket": "0123456789"}, key=True)
    s.no(400, "bad_request", "POST", "/checkin", {"ticket": 5}, key=True)


def test_used_only_once(t):
    """If it was used before, it's 409 `already_used`, and the error also has `used`, when that was."""
    s = Shop(t)
    o = s.order(s.hold(s.event(), 2))
    a, b = (x["ticket"] for x in o["tickets"])
    s.ok("POST", "/checkin", {"ticket": a}, key=True, now=at(days=10))
    same(s.no(409, "already_used", "POST", "/checkin", {"ticket": a}, key=True, now=at(days=10, minutes=5)).get("used"), at(days=10), "used")
    s.ok("POST", "/checkin", {"ticket": b}, key=True, now=at(days=10, minutes=6))


def test_when_the_doors_open(t):
    """Earlier than two hours before the event starts, it's 409 `too_early`."""
    s = Shop(t)
    e = s.event()
    a, b = s.order(s.hold(e)), s.order(s.hold(e))
    s.ok("DELETE", s.mail(b))
    s.no(409, "cancelled", "POST", "/checkin", {"ticket": b["tickets"][0]["ticket"]}, key=True)
    s.no(409, "too_early", "POST", "/checkin", {"ticket": a["tickets"][0]["ticket"]}, key=True, now=at(days=10, hours=-2, seconds=-1))
    s.ok("POST", "/checkin", {"ticket": a["tickets"][0]["ticket"]}, key=True, now=at(days=10, hours=-2))
    s.no(409, "cancelled", "POST", "/checkin", {"ticket": b["tickets"][0]["ticket"]}, key=True, now=at(days=10))


def test_statistics(t):
    """`used` is how many tickets were let in, `revenue` is what all orders that aren't cancelled have paid, and `orders` is how many of those there are."""
    s = Shop(t)
    e = s.event(("Standing", 2500, 20), ("Balcony", 4000, 5), ("Box", 9000, 1))
    s.ok("POST", f"/events/{e['id']}/codes", {"code": "HALF", "percent": 50, "uses": 9}, 201, key=True)
    s.ok("DELETE", s.mail(s.order(s.hold(e, 4))))
    a = s.order(s.hold(e, 3), code="HALF")
    s.order(s.hold(e, 1, "Balcony"))
    s.hold(s.event(name="Other"), 5)
    s.now = at(days=10, hours=-2)
    for x in a["tickets"][:2]:
        s.ok("POST", "/checkin", {"ticket": x["ticket"]}, key=True)
    s.hold(e, 2)
    same(s.ok("GET", f"/events/{e['id']}/stats", key=True), {"categories": [{"name": "Standing", "sold": 3, "held": 2, "free": 15, "used": 2}, {"name": "Balcony", "sold": 1, "held": 0, "free": 4, "used": 0},
                                                                            {"name": "Box", "sold": 0, "held": 0, "free": 1, "used": 0}], "revenue": 3750 + 4000, "orders": 2})


def table(s, e):
    r = s.ask("GET", f"/events/{e['id']}/orders.csv", key=True)
    same(r.status, 200, "orders.csv")
    same(r.headers.get("content-type", "").lower().replace(" ", ""), "text/csv;charset=utf-8", "Content-Type")
    return r.text


def test_the_table(t):
    """one line for every order, cancelled ones too, in the order they were made"""
    s = Shop(t)
    e = s.event(("Standing", 2505, 20))
    a, b, c = s.order(s.hold(e, 2)), s.order(s.hold(e), name="Bob", email="bob@example.org"), s.order(s.hold(e, 3), name="Zoë")
    s.ok("DELETE", s.mail(b))
    s.order(s.hold(s.event(name="Other")))
    text = table(s, e)
    same(text.splitlines()[0], "id,name,email,tickets,total,status", "the first line")
    true(text.count("\r\n") == 4 and text.count("\n") == 4, f"lines don't end with CR LF: {text[-60:]!r}")
    same([r[1:] for r in csv.reader(io.StringIO(text, newline=""))][1:], [["Ada", "ada@example.org", "2", "50.10", "paid"], ["Bob", "bob@example.org", "1", "25.05", "cancelled"], ["Zoë", "ada@example.org", "3", "75.15", "paid"]])


def test_awkward_names_in_the_table(t):
    """A value with a comma, a quote or a line break is put in quotes, with quotes inside it doubled."""
    s = Shop(t)
    e = s.event(("Standing", 5, 20))
    names = ['Lovelace, Ada', 'Ada "the first"', "Ada\nLovelace"]
    for n in names:
        s.order(s.hold(e), name=n)
    text = table(s, e)
    same([(r[1], r[4]) for r in csv.reader(io.StringIO(text, newline=""))][1:], [(n, "0.05") for n in names])
    true('"Ada ""the first"""' in text, "quotes inside aren't doubled")


def test_formulas_in_the_table(t):
    """Because the file is opened in spreadsheets, a value that starts with `=`, `+`, `-` or `@` gets a `'` in front."""
    s = Shop(t)
    e = s.event(("Standing", 5, 20))
    names = ["=1+1", "+49", "-x", "@me", '=HYPERLINK("http://x","y")', "a=b"]
    for n in names:
        s.order(s.hold(e), name=n, email="=a@example.org")
    rows = [*csv.reader(io.StringIO(table(s, e), newline=""))][1:]
    same([r[1] for r in rows], [f"'{n}" for n in names[:5]] + ["a=b"], "names")
    same(rows[0][2], "'=a@example.org", "the email")
