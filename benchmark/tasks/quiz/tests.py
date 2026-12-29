"""Hidden tests for the live quiz. Each one says which sentences of SPEC.md it is about."""
import http.client
import json
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from hidden import Wrong, same, true

ABOUT = "Live quiz with players, points by speed and an event stream"
T0 = 1_700_000_000_000  # long ago, so that nobody can mix it up with the computer's clock
SKY = {"text": "What colour is the sky?", "answers": ["Red", "Blue", "Green"], "correct": [1], "seconds": 20, "points": 1000}


class Stream:
    """The events of a game, read in the background as they come."""

    def __init__(self, server, pin, headers):
        self.c = http.client.HTTPConnection("127.0.0.1", server.port, timeout=30)
        self.c.request("GET", f"/games/{pin}/events", headers=headers)
        self.r = self.c.getresponse()
        self.said: queue.Queue = queue.Queue()
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        one = {}
        try:
            while line := self.r.readline():
                line = line.decode("utf-8").rstrip("\r\n")
                if line:
                    k, _, v = line.partition(":")
                    one[k] = v.removeprefix(" ")
                elif one:
                    self.said.put(one)
                    one = {}
        except Exception:
            pass
        self.said.put(None)

    def next(self, name=None, wait=3.0):
        try:
            e = self.said.get(timeout=wait)
        except queue.Empty:
            raise Wrong(f"no event{f' {name}' if name else ''} within {wait:g} s") from None
        if e is None:
            raise Wrong(f"the event stream ended{f' before {name}' if name else ''}")
        if name:
            same(e.get("event"), name, "the event")
        return int(e["id"]), e["event"], json.loads(e["data"])

    def take(self, n):
        return [self.next() for _ in range(n)]

    def quiet(self, seconds=0.4):
        try:
            e = self.said.get(timeout=seconds)
        except queue.Empty:
            return
        raise Wrong(f"another event: {e}" if e else "the event stream ended")

    def ended(self, wait=3.0):
        try:
            e = self.said.get(timeout=wait)
        except queue.Empty:
            raise Wrong("the connection isn't closed after the last event") from None
        true(e is None, f"another event after the last one: {e}")


class Quiz:
    """The service, and the usual ways to use it."""

    def __init__(self, t, clock=True):
        self.server, self.now, self.clock = t.serve("server.py", "--port", "{port}"), T0, clock

    def ask(self, method, path, body=None, token=None, raw=None, **headers):
        return self.server.ask(method, path, body, {**({"X-Time": str(self.now)} if self.clock else {}), **({"Authorization": f"Bearer {token}"} if token else {}), **headers}, raw)

    def ok(self, method, path, body=None, status=200, **kw):
        r = self.ask(method, path, body, **kw)
        same(r.status, status, f"{method} {path} {r.body[:80].decode('utf-8', 'replace') if r.status != status else ''}")
        true(status == 204 or r.headers.get("content-type", "").lower().startswith("application/json"), f"{method} {path} doesn't say that it's JSON")
        return r.data if status != 204 else None

    def no(self, status, code, method, path, body=None, **kw):
        r = self.ask(method, path, body, **kw)
        same((r.status, r.data.get("error")), (status, code), f"{method} {path} with {json.dumps(body)}"[:120])
        true(isinstance(r.data.get("message"), str), "an error has no message")

    def game(self, *questions, title="Pub quiz"):
        """(pin, the host's token) of a new game."""
        q = self.ok("POST", "/quizzes", {"title": title, "questions": [{**SKY, **q} for q in questions or [{}]]}, 201)
        g = self.ok("POST", "/games", {"quiz": q["id"]}, 201)
        return g["pin"], g["host"]

    def join(self, pin, *names):
        got = [self.ok("POST", f"/games/{pin}/players", {"name": n}, 201) for n in names]
        return got if len(got) > 1 else got[0]

    def next(self, pin, host):
        return self.ok("POST", f"/games/{pin}/next", token=host)

    def pick(self, pin, player, *numbers):
        return self.ok("POST", f"/games/{pin}/answers", {"answer": [*numbers]}, 201, token=player["token"])

    def look(self, pin, token=None):
        return self.ok("GET", f"/games/{pin}", token=token["token"] if isinstance(token, dict) else token)

    def scores(self, pin):
        return [(x["rank"], x["name"], x["score"]) for x in self.look(pin)["leaderboard"]]

    def stream(self, pin, **headers):
        return Stream(self.server, pin, {**({"X-Time": str(self.now)} if self.clock else {}), **headers})


# ---- what holds everywhere ----

def test_what_does_not_exist(t):
    """404 `not_found` (what the address names doesn't exist, or the address itself doesn't)"""
    s = Quiz(t)
    pin, host = s.game()
    for method, path in (("GET", "/"), ("GET", "/games/nope"), ("GET", "/games/nope/events"), ("POST", "/games/nope/next"), ("POST", "/games/nope/players"), ("GET", f"/games/{pin}/nothing"), ("GET", "/games/nope/report")):
        s.no(404, "not_found", method, path, {} if method == "POST" else None)
    s.no(404, "not_found", "DELETE", f"/games/{pin}/players/nope", token=host)
    s.no(404, "not_found", "DELETE", f"/games/{pin}/players/nope")


def test_the_wrong_method(t):
    """405 `wrong_method` (the address exists, but not with this method)"""
    s = Quiz(t)
    pin, host = s.game()
    for method, path in (("PUT", "/quizzes"), ("GET", "/games"), ("DELETE", f"/games/{pin}"), ("GET", f"/games/{pin}/next"), ("GET", f"/games/{pin}/answers"), ("POST", f"/games/{pin}/events"), ("POST", f"/games/{pin}/report")):
        s.no(405, "wrong_method", method, path, {} if method in ("PUT", "POST") else None)


def test_who_may_do_what(t):
    """It's 401 `not_allowed` if a request needs a token and doesn't have the right one."""
    s = Quiz(t)
    pin, host = s.game()
    ada, bob = s.join(pin, "Ada", "Bob")
    other = s.game()[1]
    for token in (None, "nope", ada["token"], other):
        s.no(401, "not_allowed", "POST", f"/games/{pin}/next", token=token)
        s.no(401, "not_allowed", "GET", f"/games/{pin}/report", token=token)
    for token in (None, "nope", host):
        s.no(401, "not_allowed", "POST", f"/games/{pin}/answers", {"answer": [1]}, token=token)
    for token in (None, "nope", bob["token"], other):
        s.no(401, "not_allowed", "DELETE", f"/games/{pin}/players/{ada['id']}", token=token)
    same(s.look(pin)["players"], ["Ada", "Bob"], "players")


def test_unknown_tokens(t):
    """A token that this game doesn't know is also 401 where none is needed."""
    s = Quiz(t)
    pin, _ = s.game()
    other, host = s.game()
    ada = s.join(other, "Ada")
    for token in ("nope", host, ada["token"]):
        s.no(401, "not_allowed", "GET", f"/games/{pin}", token=token)


def test_what_is_wrong_first(t):
    """401 `not_allowed`, 400 `bad_request` (the body or `X-Time` isn't as described), and then what the section says"""
    s = Quiz(t)
    pin, host = s.game()
    ada = s.join(pin, "Ada")
    s.no(401, "not_allowed", "POST", f"/games/{pin}/answers", raw=b"{nonsense")
    s.no(400, "bad_request", "POST", f"/games/{pin}/answers", raw=b"{nonsense", token=ada["token"])
    s.no(400, "bad_request", "POST", f"/games/{pin}/answers", {"answer": []}, token=ada["token"])
    s.no(409, "no_question", "POST", f"/games/{pin}/answers", {"answer": [0]}, token=ada["token"])


def test_bodies_that_are_no_json(t):
    """400 `bad_request` (the body or `X-Time` isn't as described)"""
    s = Quiz(t)
    pin, _ = s.game()
    for raw in (b"{", b"", b"[]", b"3", b"null", b'{"name": "\xff"}'):
        s.no(400, "bad_request", "POST", f"/games/{pin}/players", raw=raw)
    for now in ("soon", "1.5", "2027-05-01T18:00:00Z"):
        s.no(400, "bad_request", "GET", f"/games/{pin}", **{"X-Time": now})


# ---- quizzes and games ----

def test_a_quiz(t):
    """`POST /quizzes` with `{"title", "questions": [{"text", "answers", "correct", "seconds", "points"}, …]}` adds a quiz and answers 201 with `{"id", "title", "questions"}`, where `questions` is how many there are."""
    s = Quiz(t)
    q = s.ok("POST", "/quizzes", {"title": "  Größe 🎸 ", "extra": 1, "questions": [SKY, {"text": " A? ", "answers": [" x ", "y"], "correct": [1, 0], "nothing": None}]}, 201)
    same({k: v for k, v in q.items() if k != "id"}, {"title": "Größe 🎸", "questions": 2})
    true(isinstance(q["id"], str) and q["id"], "the id is no text")
    g = s.ok("POST", "/games", {"quiz": q["id"]}, 201)
    s.join(g["pin"], "Ada")
    s.next(g["pin"], g["host"])
    s.next(g["pin"], g["host"])
    now = s.next(g["pin"], g["host"])["current"]
    same({k: now[k] for k in ("text", "answers", "correct", "seconds", "points")}, {"text": "A?", "answers": ["x", "y"], "correct": [0, 1], "seconds": 20, "points": 1000}, "the second question, without seconds and points")


def test_quizzes_that_are_not_right(t):
    """`answers` is a list of 2 to 6 texts with 1 to 100 characters, and no two are the same."""
    s = Quiz(t)
    for q in ({"text": ""}, {"text": "x" * 201}, {"text": 3}, {"answers": ["one"]}, {"answers": [*"abcdefg"]}, {"answers": ["a", "a"]}, {"answers": ["a", " a "]}, {"answers": ["a", ""]}, {"answers": ["a", "b" * 101]}, {"answers": "ab"},
              {"correct": []}, {"correct": [1, 1]}, {"correct": [3]}, {"correct": [-1]}, {"correct": ["1"]}, {"correct": [True]}, {"correct": 1}, {"seconds": 0}, {"seconds": 301}, {"seconds": 2.5}, {"seconds": "20"}, {"points": 500}, {"points": -1000}, {"points": True}):
        s.no(400, "bad_request", "POST", "/quizzes", {"title": "Pub quiz", "questions": [SKY, {**SKY, **q}]})
    for d in ({"title": " "}, {"title": "x" * 101}, {"title": None}, {"questions": []}, {"questions": [SKY] * 101}, {"questions": [3]}, {"questions": {}}):
        s.no(400, "bad_request", "POST", "/quizzes", {"title": "Pub quiz", "questions": [SKY], **d})
    for k in ("text", "answers", "correct"):
        s.no(400, "bad_request", "POST", "/quizzes", {"title": "Pub quiz", "questions": [{x: v for x, v in SKY.items() if x != k}]})
    s.ok("POST", "/quizzes", {"title": "x" * 100, "questions": [{**SKY, "text": "x" * 200, "answers": [*"abcdef"], "seconds": 300, "points": 0}] * 100}, 201)


def test_opening_games(t):
    """`pin` is a text of six digits, and no two games have the same one."""
    s = Quiz(t)
    q = s.ok("POST", "/quizzes", {"title": "Pub quiz", "questions": [SKY]}, 201)
    games = [s.ok("POST", "/games", {"quiz": q["id"]}, 201) for _ in range(40)]
    true(all(isinstance(g["pin"], str) and len(g["pin"]) == 6 and g["pin"].isdigit() for g in games), f"a pin is {games[0]['pin']!r}")
    same((len({g["pin"] for g in games}), len({g["host"] for g in games})), (40, 40), "different pins and tokens")
    s.no(409, "no_quiz", "POST", "/games", {"quiz": "nope"})
    s.no(400, "bad_request", "POST", "/games", {"quiz": 3})
    s.no(400, "bad_request", "POST", "/games", {})


def test_one_quiz_in_two_games(t):
    """The same quiz can be played in several games at the same time."""
    s = Quiz(t)
    q = s.ok("POST", "/quizzes", {"title": "Pub quiz", "questions": [SKY]}, 201)
    a, b = (s.ok("POST", "/games", {"quiz": q["id"]}, 201) for _ in range(2))
    s.join(a["pin"], "Ada")
    bob = s.join(b["pin"], "Ada")
    s.next(a["pin"], a["host"])
    same((s.look(a["pin"])["state"], s.look(b["pin"])["state"]), ("question", "lobby"))
    s.next(b["pin"], b["host"])
    s.pick(b["pin"], bob, 1)
    same((s.look(a["pin"])["current"]["answered"], s.scores(a["pin"]), s.scores(b["pin"])), (0, [(1, "Ada", 0)], [(1, "Ada", 1000)]))


def test_the_lobby(t):
    """`current` is `null` in the lobby and when it's over."""
    s = Quiz(t)
    pin, host = s.game({}, {})
    empty = {"pin": pin, "title": "Pub quiz", "state": "lobby", "question": None, "questions": 2, "players": [], "current": None, "leaderboard": []}
    same(s.look(pin), empty)
    same(s.look(pin, host), empty, "for the host")
    s.no(409, "no_players", "POST", f"/games/{pin}/next", token=host)


def test_from_beginning_to_end(t):
    """from the `results` to the next `question`, and after the last one to `over`"""
    s = Quiz(t)
    pin, host = s.game({}, {"text": "Second?"})
    s.join(pin, "Ada")
    seen = [(g["state"], g["question"], g["current"] and g["current"]["text"]) for g in (s.next(pin, host) for _ in range(5))]
    same(seen, [("question", 1, SKY["text"]), ("results", 1, SKY["text"]), ("question", 2, "Second?"), ("results", 2, "Second?"), ("over", 2, None)])
    s.no(409, "over", "POST", f"/games/{pin}/next", token=host)
    same(s.look(pin)["state"], "over")


# ---- players ----

def test_joining(t):
    """Several spaces in a row inside of it become one."""
    s = Quiz(t)
    pin, _ = s.game()
    a, b = s.join(pin, "  Ada   the \t first ", "Zoë 🎸")
    same((a["name"], b["name"], s.look(pin)["players"]), ("Ada the first", "Zoë 🎸", ["Ada the first", "Zoë 🎸"]))
    true(all(isinstance(x[k], str) and x[k] for x in (a, b) for k in ("id", "token")) and len({a["id"], b["id"], a["token"], b["token"]}) == 4, f"ids and tokens aren't different texts: {a}, {b}")


def test_names_that_are_not_right(t):
    """A name has 1 to 20 characters."""
    s = Quiz(t)
    pin, _ = s.game()
    for name in ("", "   ", "x" * 21, 3, None, ["Ada"]):
        s.no(400, "bad_request", "POST", f"/games/{pin}/players", {"name": name})
    s.no(400, "bad_request", "POST", f"/games/{pin}/players", {})
    s.join(pin, "x" * 20, f"a{' ' * 30}b")


def test_names_that_are_taken(t):
    """If someone in the game has the same name, it's 409 `name_taken`. Upper and lower case make no difference there."""
    s = Quiz(t)
    pin, _ = s.game()
    s.join(pin, "Zoë Quinn")
    for name in ("Zoë Quinn", "zoë quinn", " ZOË   QUINN "):
        s.no(409, "name_taken", "POST", f"/games/{pin}/players", {"name": name})
    s.join(pin, "ZoëQuinn")
    s.join(s.game()[0], "Zoë Quinn")


def test_the_same_name_at_the_same_time(t):
    """Requests can arrive at the same time"""
    s = Quiz(t)
    pin, _ = s.game()
    with ThreadPoolExecutor(20) as pool:
        got = [*pool.map(lambda i: s.ask("POST", f"/games/{pin}/players", {"name": f"Ada {i % 4}"}).status, range(40))]
    same(sorted(got), [201] * 4 + [409] * 36, "40 requests with 4 names")
    same(len(s.look(pin)["players"]), 4, "players")


def test_joining_later(t):
    """Until then one can always join, and whoever joins during a question can still answer it."""
    s = Quiz(t)
    pin, host = s.game({}, {})
    ada = s.join(pin, "Ada")
    s.next(pin, host)
    s.now += 10_000
    bob = s.join(pin, "Bob")
    s.pick(pin, bob, 1)
    s.pick(pin, ada, 1)
    same(s.scores(pin), [(1, "Ada", 750), (1, "Bob", 750)])
    s.join(pin, "Cy")
    same(s.look(pin)["leaderboard"][-1], {"rank": 3, "name": "Cy", "score": 0})
    for _ in range(3):
        s.next(pin, host)
    s.no(409, "over", "POST", f"/games/{pin}/players", {"name": "Dan"})


def test_leaving(t):
    """From then on their token is unknown, their name is free, and they and their answers are gone from everything the game shows and counts."""
    s = Quiz(t)
    pin, host = s.game()
    ada, bob, cy = s.join(pin, "Ada", "Bob", "Cy")
    s.next(pin, host)
    s.pick(pin, ada, 1)
    s.pick(pin, bob, 0)
    r = s.ask("DELETE", f"/games/{pin}/players/{ada['id']}", token=ada["token"])
    same((r.status, r.body), (204, b""), "leaving")
    now = s.look(pin)
    same((now["players"], now["current"]["answered"], [x["name"] for x in now["leaderboard"]]), (["Bob", "Cy"], 1, ["Bob", "Cy"]))
    s.no(401, "not_allowed", "GET", f"/games/{pin}", token=ada["token"])
    s.no(404, "not_found", "DELETE", f"/games/{pin}/players/{ada['id']}", token=host)
    s.join(pin, "ada")
    s.ok("DELETE", f"/games/{pin}/players/{bob['id']}", status=204, token=host)
    now = s.next(pin, host)
    same((now["players"], now["current"]["counts"]), (["Cy", "ada"], [0, 0, 0]), "in the results")


def test_leaving_ends_a_question(t):
    """as soon as all players in the game have answered it"""
    s = Quiz(t)
    pin, host = s.game()
    ada, bob = s.join(pin, "Ada", "Bob")
    s.next(pin, host)
    s.pick(pin, ada, 1)
    s.ok("DELETE", f"/games/{pin}/players/{bob['id']}", status=204, token=host)
    same((s.look(pin)["state"], s.scores(pin)), ("results", [(1, "Ada", 1000)]))


def test_when_the_only_player_leaves(t):
    """A question also ends by itself, and the game goes on to its `results`: when its time is up, at that very millisecond"""
    s = Quiz(t)
    pin, host = s.game()
    ada = s.join(pin, "Ada")
    s.next(pin, host)
    s.ok("DELETE", f"/games/{pin}/players/{ada['id']}", status=204, token=host)
    now = s.look(pin)
    true(now["players"] == [] and now["leaderboard"] == [], f"someone is still there: {now}")
    s.now += 20_000
    same(s.look(pin)["state"], "results", "when the time is up")


def test_nobody_leaves_when_it_is_over(t):
    """When the game is over, it's 409 `over`."""
    s = Quiz(t)
    pin, host = s.game()
    ada = s.join(pin, "Ada")
    for _ in range(3):
        s.next(pin, host)
    s.no(409, "over", "DELETE", f"/games/{pin}/players/{ada['id']}", token=host)
    same(s.look(pin)["players"], ["Ada"])


# ---- answering ----

def test_an_answer(t):
    """It answers 201 with `{"question", "answer"}`: the number of the question, and the numbers that were picked from the lowest to the highest."""
    s = Quiz(t)
    pin, host = s.game({"correct": [0, 2]})
    ada, bob = s.join(pin, "Ada", "Bob")
    s.next(pin, host)
    same(s.pick(pin, ada, 2, 0), {"question": 1, "answer": [0, 2]})
    same(s.pick(pin, bob, 1), {"question": 1, "answer": [1]})


def test_answers_that_are_not_right(t):
    """If there are no numbers, one is there twice, or one doesn't belong to an answer of the question, it's `bad_request`."""
    s = Quiz(t)
    pin, host = s.game()
    ada = s.join(pin, "Ada", "Bob")[0]
    s.next(pin, host)
    for a in ([], [0, 0], [3], [-1], ["1"], [1.5], [True], 1, None):
        s.no(400, "bad_request", "POST", f"/games/{pin}/answers", {"answer": a}, token=ada["token"])
    s.no(400, "bad_request", "POST", f"/games/{pin}/answers", {}, token=ada["token"])
    same(s.look(pin)["current"]["answered"], 0, "answered")
    s.pick(pin, ada, 1)


def test_a_second_answer(t):
    """A second answer to the same question is 409 `answered`, and the first one stays."""
    s = Quiz(t)
    pin, host = s.game()
    ada, _ = s.join(pin, "Ada", "Bob")
    s.next(pin, host)
    s.pick(pin, ada, 0)
    for n in (0, 1):
        s.no(409, "answered", "POST", f"/games/{pin}/answers", {"answer": [n]}, token=ada["token"])
    same(s.look(pin, ada)["you"]["answer"], [0])
    s.next(pin, host)
    same(s.scores(pin), [(1, "Ada", 0), (1, "Bob", 0)])


def test_answers_at_the_wrong_time(t):
    """If no question is running, it's 409 `no_question`."""
    s = Quiz(t)
    pin, host = s.game()
    ada = s.join(pin, "Ada", "Bob")[0]
    late = lambda: s.no(409, "no_question", "POST", f"/games/{pin}/answers", {"answer": [1]}, token=ada["token"])
    late()
    s.next(pin, host)
    s.now += 20_000
    late()
    same(s.look(pin)["state"], "results")
    s.next(pin, host)
    late()


def test_when_the_time_is_up(t):
    """when its time is up, at that very millisecond"""
    s = Quiz(t)
    pin, host = s.game({"seconds": 5})
    ada = s.join(pin, "Ada", "Bob")[0]
    same(s.next(pin, host)["current"]["ends"], T0 + 5000, "ends")
    s.now = T0 + 4999
    same(s.look(pin)["state"], "question", "a millisecond before")
    s.pick(pin, ada, 1)
    s.now = T0 + 5000
    same((s.look(pin)["state"], s.scores(pin)), ("results", [(1, "Ada", 500), (2, "Bob", 0)]))


def test_the_host_comes_after_the_end(t):
    """from the `results` to the next `question`, and after the last one to `over`"""
    s = Quiz(t)
    pin, host = s.game({"seconds": 5}, {"text": "Second?"})
    s.join(pin, "Ada")
    s.next(pin, host)
    s.now += 7000  # the time was up two seconds ago, and nobody has asked since
    now = s.next(pin, host)
    same((now["state"], now["question"], now["current"]["ends"]), ("question", 2, T0 + 27_000))


def test_all_have_answered(t):
    """as soon as all players in the game have answered it"""
    s = Quiz(t)
    pin, host = s.game()
    ada, bob = s.join(pin, "Ada", "Bob")
    s.next(pin, host)
    s.pick(pin, ada, 1)
    same(s.look(pin)["state"], "question")
    s.pick(pin, bob, 1)
    same(s.look(pin)["state"], "results")


def test_many_answers_at_the_same_time(t):
    """Requests can arrive at the same time"""
    s = Quiz(t)
    pin, host = s.game()
    players = [s.join(pin, f"Player {i}") for i in range(30)]
    s.next(pin, host)
    with ThreadPoolExecutor(30) as pool:
        got = [*pool.map(lambda p: s.ask("POST", f"/games/{pin}/answers", {"answer": [1]}, token=p["token"]).status, players[:29] * 2)]
    same(sorted(got), [201] * 29 + [409] * 29, "29 players who all answer twice")
    same(s.look(pin)["current"]["answered"], 29, "answered")
    s.pick(pin, players[29], 0)
    same(s.look(pin)["current"]["counts"], [1, 29, 0], "counts")


# ---- points ----

def test_points_by_speed(t):
    """points × (1 − t / (2 × T)), rounded down to a whole number"""
    s = Quiz(t)
    pin, host = s.game({"seconds": 20}, {"seconds": 7, "points": 2000})
    a, b, c, d = s.join(pin, "A", "B", "C", "D")
    s.next(pin, host)
    for p, after in ((a, 0), (b, 40), (c, 13_333), (d, 19_999)):
        s.now = T0 + after
        s.pick(pin, p, 1)
    same(s.scores(pin), [(1, "A", 1000), (2, "B", 999), (3, "C", 666), (4, "D", 500)])
    s.now = begin = T0 + 60_000
    s.next(pin, host)
    for p, after in ((a, 1), (b, 7), (c, 3500), (d, 6999)):
        s.now = begin + after
        s.pick(pin, p, 1)
    same([(p["name"], s.look(pin, p)["you"]["gained"]) for p in (a, b, c, d)], [("A", 2099), ("B", 2099), ("C", 1600), ("D", 1100)], "with 2000 points, 7 seconds and 100 on top")


def test_points_that_come_out_even(t):
    """points × (1 − t / (2 × T)), rounded down to a whole number"""
    s = Quiz(t)
    pin, host = s.game({"seconds": 50})
    less = [1, 13, 66, 68, 70, 191, 193, 195, 250, 333, 400, 499]
    players = [s.join(pin, f"P{n}") for n in less]
    s.next(pin, host)
    for n, p in zip(less, players):
        s.now = T0 + 100 * n
        s.pick(pin, p, 1)
    same([x["score"] for x in s.look(pin)["leaderboard"]], [1000 - n for n in less])


def test_all_of_the_right_ones(t):
    """An answer is right if it has the numbers of all right answers and no others."""
    s = Quiz(t)
    pin, host = s.game({"correct": [2, 0]})
    players = s.join(pin, "All", "One", "Too many", "Wrong")
    s.next(pin, host)
    for p, a in zip(players, ([0, 2], [0], [0, 1, 2], [1])):
        s.pick(pin, p, *a)
    same([(x["name"], x["score"]) for x in s.look(pin)["leaderboard"]], [("All", 1000), ("One", 0), ("Too many", 0), ("Wrong", 0)])


def play(s, pin, host, *answers):
    """One question in which each of these players picks a number, or None for no answer, all at once."""
    s.next(pin, host)
    for p, n in answers:
        if n is not None:
            s.pick(pin, p, n)
    if s.look(pin)["state"] == "question":
        s.next(pin, host)


def test_several_in_a_row(t):
    """100 on top for the second one, 200 for the third, and so on, up to 500"""
    s = Quiz(t)
    pin, host = s.game(*[{}] * 8)
    ada = s.join(pin, "Ada")
    gained = []
    for _ in range(8):
        play(s, pin, host, (ada, 1))
        you = s.look(pin, ada)["you"]
        gained.append((you["gained"], you["row"]))
    same(gained, [(1000, 1), (1100, 2), (1200, 3), (1300, 4), (1400, 5), (1500, 6), (1500, 7), (1500, 8)])
    same(s.scores(pin), [(1, "Ada", 10_500)])


def test_what_ends_a_row(t):
    """A wrong answer or none ends the row."""
    s = Quiz(t)
    pin, host = s.game(*[{}] * 4)
    ada, bob = s.join(pin, "Ada", "Bob")
    play(s, pin, host, (ada, 1), (bob, 1))
    play(s, pin, host, (ada, 0), (bob, None))
    same([s.look(pin, p)["you"]["row"] for p in (ada, bob)], [0, 0], "after a wrong answer, and after none")
    play(s, pin, host, (ada, 1), (bob, 1))
    play(s, pin, host, (ada, 1), (bob, 0))
    same(s.scores(pin), [(1, "Ada", 3100), (2, "Bob", 2000)])


def test_questions_just_for_fun(t):
    """they give nothing, not even that extra, and the row goes on after them as if they hadn't been there"""
    s = Quiz(t)
    pin, host = s.game({}, {"points": 0}, {})
    ada, bob, cy = s.join(pin, "Ada", "Bob", "Cy")
    play(s, pin, host, (ada, 1), (bob, 1), (cy, 1))
    play(s, pin, host, (ada, 1), (bob, 0), (cy, None))
    same([(you["row"], you["right"], you["gained"]) for you in (s.look(pin, p)["you"] for p in (ada, bob, cy))], [(1, True, 0), (1, False, 0), (1, False, 0)])
    play(s, pin, host, (ada, 1), (bob, 1), (cy, 1))
    same(s.scores(pin), [(1, "Ada", 2100), (1, "Bob", 2100), (1, "Cy", 2100)])


def test_points_are_added_at_the_end(t):
    """The points are added when the question ends, and not earlier."""
    s = Quiz(t)
    pin, host = s.game({}, {})
    ada, bob = s.join(pin, "Ada", "Bob")
    play(s, pin, host, (ada, 1), (bob, 0))
    s.next(pin, host)
    s.pick(pin, ada, 1)
    same(s.scores(pin), [(1, "Ada", 1000), (2, "Bob", 0)], "while the question is running")
    you = s.look(pin, ada)["you"]
    same({k: you[k] for k in ("score", "rank", "row", "answer", "right", "gained")}, {"score": 1000, "rank": 1, "row": 1, "answer": [1], "right": None, "gained": None})
    s.next(pin, host)
    same(s.scores(pin), [(1, "Ada", 2100), (2, "Bob", 0)], "in the results")


# ---- looking at a game ----

def test_during_a_question(t):
    """While the question is running, `correct` is only there for the host. Nobody else can find out in any way."""
    s = Quiz(t)
    pin, host = s.game()
    ada, _ = s.join(pin, "Ada", "Bob")
    now = {"text": SKY["text"], "answers": SKY["answers"], "seconds": 20, "points": 1000, "ends": T0 + 20_000, "answered": 0}
    same(s.next(pin, host)["current"], {**now, "correct": [1]}, "what the host sees")
    s.pick(pin, ada, 1)
    same(s.look(pin, host)["current"], {**now, "answered": 1, "correct": [1]}, "what the host sees after an answer")
    same(s.look(pin)["current"], {**now, "answered": 1}, "what everyone sees")
    same(s.look(pin, ada)["current"], {**now, "answered": 1}, "what a player sees")
    events = json.dumps(s.stream(pin).take(4))
    true("correct" not in events and "counts" not in events, f"the events tell what's right: {events}")


def test_in_the_results(t):
    """In the results it also has `correct`, from the lowest number to the highest, and `counts`, a list with how many players picked each answer."""
    s = Quiz(t)
    pin, host = s.game({"correct": [2, 1], "answers": [*"abcd"]})
    a, b, c, _ = s.join(pin, "A", "B", "C", "D")
    s.next(pin, host)
    for p, picks in ((a, [1, 2]), (b, [2]), (c, [2, 0])):
        s.pick(pin, p, *picks)
    s.next(pin, host)
    same(s.look(pin)["current"], {"text": SKY["text"], "answers": [*"abcd"], "seconds": 20, "points": 1000, "ends": T0 + 20_000, "answered": 3, "correct": [1, 2], "counts": [1, 1, 3, 0]})


def test_what_a_player_sees(t):
    """In the results, whoever hasn't answered has `false` and 0 there."""
    s = Quiz(t)
    pin, host = s.game()
    ada, bob, cy = s.join(pin, "Ada", "Bob", "Cy")
    blank = {"score": 0, "rank": 1, "row": 0, "answer": None, "right": None, "gained": None}
    same(s.look(pin, ada)["you"], {"id": ada["id"], "name": "Ada", **blank}, "in the lobby")
    s.next(pin, host)
    s.now += 4000
    s.pick(pin, ada, 1)
    s.pick(pin, bob, 2)
    s.next(pin, host)
    you = [{k: v for k, v in s.look(pin, p)["you"].items() if k not in ("id", "name")} for p in (ada, bob, cy)]
    same(you, [{"score": 900, "rank": 1, "row": 1, "answer": [1], "right": True, "gained": 900}, {"score": 0, "rank": 2, "row": 0, "answer": [2], "right": False, "gained": 0}, {"score": 0, "rank": 2, "row": 0, "answer": None, "right": False, "gained": 0}])
    s.next(pin, host)
    same(s.look(pin, ada)["you"], {"id": ada["id"], "name": "Ada", **blank, "score": 900, "row": 1}, "when it's over")
    true("you" not in s.look(pin) and "you" not in s.look(pin, host), "`you` is there without a player's token")


def test_the_leaderboard(t):
    """Those with the same score have the same rank and are in the order they joined, and the next one's rank is one more than how many are ahead of them: 1, 2, 2, 4."""
    s = Quiz(t)
    pin, host = s.game()
    a, b, c, d, e = s.join(pin, "Last", "Zed", "Best", "Abe", "Never")
    s.next(pin, host)
    s.pick(pin, c, 1)
    s.now += 2000
    for p in (d, b):
        s.pick(pin, p, 1)
    s.now += 8000
    s.pick(pin, a, 1)
    s.next(pin, host)
    same(s.scores(pin), [(1, "Best", 1000), (2, "Zed", 950), (2, "Abe", 950), (4, "Last", 750), (5, "Never", 0)])
    same(s.look(pin, d)["you"]["rank"], 2, "Abe's rank")
    s.next(pin, host)
    same(s.scores(pin)[0], (1, "Best", 1000), "when it's over")


# ---- the events ----

def test_the_events(t):
    """First come all events that the game has had so far, and then the new ones, each within half a second."""
    s = Quiz(t)
    pin, host = s.game({"seconds": 10})
    ada = s.join(pin, "Ada")
    e = s.stream(pin)
    same((e.r.status, e.r.headers["Content-Type"].split(";")[0]), (200, "text/event-stream"))
    same(e.next(), (1, "joined", {"name": "Ada", "players": 1}))
    e.quiet()
    bob = s.join(pin, "Bob")
    same(e.next(wait=1), (2, "joined", {"name": "Bob", "players": 2}))
    s.next(pin, host)
    same(e.next(wait=1), (3, "question", {"question": 1, "text": SKY["text"], "answers": SKY["answers"], "seconds": 10, "points": 1000, "ends": T0 + 10_000}))
    s.pick(pin, ada, 1)
    same(e.next(wait=1), (4, "answered", {"answered": 1, "players": 2}))
    s.pick(pin, bob, 0)
    same(e.next(wait=1), (5, "answered", {"answered": 2, "players": 2}))
    table = [{"rank": 1, "name": "Ada", "score": 1000}, {"rank": 2, "name": "Bob", "score": 0}]
    same(e.next(wait=1), (6, "results", {"question": 1, "correct": [1], "counts": [1, 1, 0], "leaderboard": table}))
    s.next(pin, host)
    same(e.next(wait=1), (7, "over", {"leaderboard": table}))
    e.ended()


def test_events_when_someone_leaves(t):
    """`results` with `{"question", "correct", "counts", "leaderboard"}` when a question ends, after the `answered` or `left` that ended it."""
    s = Quiz(t)
    pin, host = s.game()
    ada, bob = s.join(pin, "Ada", "Bob")
    s.next(pin, host)
    s.pick(pin, ada, 1)
    e = s.stream(pin)
    e.take(4)
    s.ok("DELETE", f"/games/{pin}/players/{bob['id']}", status=204, token=bob["token"])
    same(e.next(), (5, "left", {"name": "Bob", "players": 1}))
    same(e.next("results")[2]["leaderboard"], [{"rank": 1, "name": "Ada", "score": 1000}])


def test_going_on_after_a_lost_connection(t):
    """With the header `Last-Event-ID: N`, only those with an id above N come."""
    s = Quiz(t)
    pin, host = s.game()
    s.join(pin, *"ABCDE")
    e = s.stream(pin, **{"Last-Event-ID": "3"})
    same([x[0] for x in e.take(2)], [4, 5], "ids")
    s.join(pin, "F")
    same(e.next(), (6, "joined", {"name": "F", "players": 6}))
    e = s.stream(pin, **{"Last-Event-ID": "6"})
    e.quiet()
    s.next(pin, host)
    same(e.next("question")[0], 7, "id")


def test_events_after_it_is_over(t):
    """`over` with `{"leaderboard"}`. After that the connection ends."""
    s = Quiz(t)
    pin, host = s.game()
    s.join(pin, "Ada")
    for _ in range(3):
        s.next(pin, host)
    e = s.stream(pin)
    same([x[:2] for x in e.take(4)], [(1, "joined"), (2, "question"), (3, "results"), (4, "over")])
    e.ended()


def test_time_that_passes_with_requests(t):
    """If it was begun with `X-Time`, its time only passes with the requests for this game."""
    s = Quiz(t)
    pin, host = s.game({"seconds": 1})
    s.join(pin, "Ada")
    s.next(pin, host)
    e = s.stream(pin)
    e.take(2)
    e.quiet(1.5)
    s.now += 1000
    s.look(pin)
    same(e.next("results")[0], 3, "id")


def test_time_that_passes_by_itself(t):
    """If a question was begun by a request without `X-Time`, its `results` come when the time is up, even if nobody asks for anything."""
    s = Quiz(t, clock=False)
    pin, host = s.game({"seconds": 1})
    ada = s.join(pin, "Ada", "Bob")[0]
    began = time.time() * 1000
    now = s.next(pin, host)
    true(abs(now["current"]["ends"] - began - 1000) < 900, f"the question began at {began:.0f} and ends at {now['current']['ends']}")
    s.pick(pin, ada, 1)
    e = s.stream(pin)
    e.take(4)
    e.quiet(0.4)
    e.next("results", wait=2)
    true(time.time() * 1000 >= now["current"]["ends"] - 50, "the results came too early")
    score = s.scores(pin)[0][2]
    true(500 <= score <= 1000, f"Ada has {score} points for an answer that came at once")


def test_many_who_follow(t):
    """at least 100 connections can stay open while others are served"""
    s = Quiz(t)
    pin, host = s.game()
    with ThreadPoolExecutor(20) as pool:
        streams = [*pool.map(lambda _: s.stream(pin), range(100))]
    s.join(pin, "Ada")
    s.next(pin, host)
    for e in streams:
        same([x[1] for x in e.take(2)], ["joined", "question"], "events")
    for e in streams:
        e.c.close()
    same(s.look(pin)["state"], "question", "after all have gone")


# ---- looking back ----

def test_the_report(t):
    """`answers` are in the order they came, and `after` is how many milliseconds after the beginning of the question that was"""
    s = Quiz(t)
    pin, host = s.game({}, {"text": "Second?", "correct": [0, 2]}, {})
    ada, bob, cy = s.join(pin, "Ada", "Bob", "Cy")
    same(s.ok("GET", f"/games/{pin}/report", token=host), {"questions": []}, "in the lobby")
    s.next(pin, host)
    s.now += 1000
    s.pick(pin, bob, 1)
    s.now += 1000
    s.pick(pin, ada, 0)
    same(s.ok("GET", f"/games/{pin}/report", token=host), {"questions": []}, "during the first question")
    s.next(pin, host)
    s.next(pin, host)
    for p in (cy, ada, bob):
        s.pick(pin, p, 2, 0)
    s.next(pin, host)
    same(s.ok("GET", f"/games/{pin}/report", token=host), {"questions": [
        {"text": SKY["text"], "right": 1, "answers": [{"name": "Bob", "answer": [1], "after": 1000, "gained": 975}, {"name": "Ada", "answer": [0], "after": 2000, "gained": 0}]},
        {"text": "Second?", "right": 3, "answers": [{"name": "Cy", "answer": [0, 2], "after": 0, "gained": 1000}, {"name": "Ada", "answer": [0, 2], "after": 0, "gained": 1000}, {"name": "Bob", "answer": [0, 2], "after": 0, "gained": 1100}]}]})


def test_the_report_without_those_who_left(t):
    """they and their answers are gone from everything the game shows and counts"""
    s = Quiz(t)
    pin, host = s.game()
    ada, bob = s.join(pin, "Ada", "Bob")
    play(s, pin, host, (ada, 1), (bob, 1))
    s.ok("DELETE", f"/games/{pin}/players/{ada['id']}", status=204, token=ada["token"])
    r = s.ok("GET", f"/games/{pin}/report", token=host)["questions"][0]
    same((r["right"], [a["name"] for a in r["answers"]], s.look(pin)["current"]["counts"]), (1, ["Bob"], [0, 1, 0]))
