"""One way to do it: a lock around everything, a list of events for every game, and a clock that looks for questions whose time is up."""
import argparse
import json
import random
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit


class Refused(Exception):
    def __init__(self, status, code):
        self.status, self.body = status, {"error": code, "message": code.replace("_", " ")}


def bad(ok):
    if not ok:
        raise Refused(400, "bad_request")


def text(v, high):
    bad(isinstance(v, str) and 1 <= len(v.strip()) <= high)
    return v.strip()


def whole(v, low, high):
    bad(type(v) is int and low <= v <= high)
    return v


def listed(v, low, high):
    bad(isinstance(v, list) and low <= len(v) <= high)
    return v


def numbers(v, count):
    v = [whole(n, 0, count - 1) for n in listed(v, 1, 1000)]
    bad(len({*v}) == len(v))
    return sorted(v)


class Game:
    def __init__(self, pin, quiz):
        self.pin, self.quiz, self.host = pin, quiz, secrets.token_hex(16)
        self.state, self.at, self.players, self.events, self.rounds, self.real = "lobby", -1, {}, [], [], False

    # ---- what happens ----

    def say(self, event, data):
        self.events.append((event, json.dumps(data)))

    def join(self, name):
        if self.state == "over":
            raise Refused(409, "over")
        if name.lower() in [p["name"].lower() for p in self.players.values()]:
            raise Refused(409, "name_taken")
        p = {"id": secrets.token_hex(6), "name": name, "token": secrets.token_hex(16), "score": 0, "row": 0, "since": self.at + (self.state != "question")}
        self.players[p["id"]] = p
        self.say("joined", {"name": name, "players": len(self.players)})
        return {k: p[k] for k in ("id", "name", "token")}

    def leave(self, p):
        if self.state == "over":
            raise Refused(409, "over")
        del self.players[p["id"]]
        for r in self.rounds:
            r["answers"].pop(p["id"], None)
        self.say("left", {"name": p["name"], "players": len(self.players)})
        self.all_there()

    def next(self, now, real):
        if self.state == "over":
            raise Refused(409, "over")
        if self.state == "lobby" and not self.players:
            raise Refused(409, "no_players")
        if self.state == "question":
            return self.end()
        self.at += 1
        if self.at == len(self.quiz["questions"]):
            self.at, self.state = self.at - 1, "over"
            return self.say("over", {"leaderboard": self.leaderboard()})
        q = self.quiz["questions"][self.at]
        self.state, self.real = "question", real
        self.rounds.append({"began": now, "ends": now + q["seconds"] * 1000, "answers": {}})
        self.say("question", {"question": self.at + 1, **{k: q[k] for k in ("text", "answers", "seconds", "points")}, "ends": now + q["seconds"] * 1000})

    def answer(self, p, body, now):
        q = self.quiz["questions"][self.at]
        picked = numbers(body.get("answer"), len(q["answers"]) if self.state == "question" else 1000)
        if self.state != "question":
            raise Refused(409, "no_question")
        r = self.rounds[-1]
        if p["id"] in r["answers"]:
            raise Refused(409, "answered")
        r["answers"][p["id"]] = {"answer": picked, "after": now - r["began"], "gained": 0, "right": picked == q["correct"]}
        self.say("answered", {"answered": len(r["answers"]), "players": len(self.players)})
        self.all_there()
        return {"question": self.at + 1, "answer": picked}

    def all_there(self):
        if self.state == "question" and self.players and len(self.rounds[-1]["answers"]) == len(self.players):
            self.end()

    def end(self):
        q, r, self.state = self.quiz["questions"][self.at], self.rounds[-1], "results"
        for p in self.players.values() if q["points"] else ():
            a, long = r["answers"].get(p["id"]), 2000 * q["seconds"]
            if a and a["right"]:
                a["gained"] = q["points"] * (long - a["after"]) // long + min(500, 100 * p["row"])
                p["score"], p["row"] = p["score"] + a["gained"], p["row"] + 1
            else:
                p["row"] = 0
        self.say("results", {"question": self.at + 1, "correct": q["correct"], "counts": self.counts(), "leaderboard": self.leaderboard()})

    def catch_up(self, now):
        if self.state == "question" and now >= self.rounds[-1]["ends"]:
            self.end()

    # ---- what is shown ----

    def counts(self):
        picked = [n for a in self.rounds[-1]["answers"].values() for n in a["answer"]]
        return [picked.count(n) for n in range(len(self.quiz["questions"][self.at]["answers"]))]

    def rank(self, p):
        return 1 + sum(x["score"] > p["score"] for x in self.players.values())

    def leaderboard(self):
        return [{"rank": self.rank(p), "name": p["name"], "score": p["score"]} for p in sorted(self.players.values(), key=lambda p: -p["score"])]

    def show(self, who):
        q, current = self.quiz["questions"][self.at], None
        if self.state in ("question", "results"):
            r = self.rounds[-1]
            current = {**{k: q[k] for k in ("text", "answers", "seconds", "points")}, "ends": r["ends"], "answered": len(r["answers"])}
            if self.state == "results" or who == "host":
                current["correct"] = q["correct"]
            if self.state == "results":
                current["counts"] = self.counts()
        d = {"pin": self.pin, "title": self.quiz["title"], "state": self.state, "question": self.at + 1 or None, "questions": len(self.quiz["questions"]),
             "players": [p["name"] for p in self.players.values()], "current": current, "leaderboard": self.leaderboard()}
        if isinstance(who, dict):
            a, done = self.rounds[-1]["answers"].get(who["id"]) if current else None, self.state == "results"
            d["you"] = {"id": who["id"], "name": who["name"], "score": who["score"], "rank": self.rank(who), "row": who["row"], "answer": a and a["answer"],
                        "right": bool(a and a["right"]) if done else None, "gained": (a["gained"] if a else 0) if done else None}
        return d

    def report(self):
        done = self.rounds[:-1] if self.state == "question" else self.rounds
        return {"questions": [{"text": q["text"], "right": sum(a["right"] for a in r["answers"].values()),
                               "answers": [{"name": self.players[i]["name"], **{k: a[k] for k in ("answer", "after", "gained")}} for i, a in r["answers"].items()]} for q, r in zip(self.quiz["questions"], done)]}


class Quizzes:
    def __init__(self):
        self.quizzes, self.games, self.news = {}, {}, threading.Condition()

    def add(self, d):
        title, questions = text(d.get("title"), 100), []
        for q in listed(d.get("questions"), 1, 100):
            bad(isinstance(q, dict))
            answers = [text(a, 100) for a in listed(q.get("answers"), 2, 6)]
            bad(len({*answers}) == len(answers))
            points = whole(q.get("points", 1000), 0, 2000)
            bad(points in (0, 1000, 2000))
            questions.append({"text": text(q.get("text"), 200), "answers": answers, "correct": numbers(q.get("correct"), len(answers)), "seconds": whole(q.get("seconds", 20), 1, 300), "points": points})
        quiz = {"id": secrets.token_hex(6), "title": title, "questions": questions}
        self.quizzes[quiz["id"]] = quiz
        return {**quiz, "questions": len(questions)}

    def open(self, d):
        bad(isinstance(d.get("quiz"), str))
        if d["quiz"] not in self.quizzes:
            raise Refused(409, "no_quiz")
        while (pin := f"{random.randrange(10 ** 6):06}") in self.games:
            pass
        g = self.games[pin] = Game(pin, self.quizzes[d["quiz"]])
        return {"pin": pin, "host": g.host}

    def tick(self):
        while True:
            time.sleep(0.05)
            with self.news:
                for g in self.games.values():
                    if g.real:
                        g.catch_up(time.time() * 1000)
                self.news.notify_all()


ROUTES = {
    r"/quizzes": {"POST": ("", "add")},
    r"/games": {"POST": ("", "open")},
    r"/games/([^/]+)": {"GET": ("", "show")},
    r"/games/([^/]+)/next": {"POST": ("host", "next")},
    r"/games/([^/]+)/players": {"POST": ("", "join")},
    r"/games/([^/]+)/players/([^/]+)": {"DELETE": ("either", "leave")},
    r"/games/([^/]+)/answers": {"POST": ("player", "answer")},
    r"/games/([^/]+)/events": {"GET": ("", "events")},
    r"/games/([^/]+)/report": {"GET": ("host", "report")},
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

    def who(self, game, needs, pid):
        """ "" for nobody, "host", or the player."""
        sent = self.headers.get("Authorization")
        if sent is None and not needs:
            return ""
        token = (sent or "").removeprefix("Bearer ").strip()
        who = "host" if token == game.host else next((p for p in game.players.values() if p["token"] == token), None)
        if not who or needs == "host" and who != "host" or needs == "player" and who == "host" or needs == "either" and who != "host" and who["id"] != pid:
            raise Refused(401, "not_allowed")
        return who

    def answer(self, all):
        path = urlsplit(self.path).path
        found, methods = next(((m, r) for p, r in ROUTES.items() if (m := re.fullmatch(p, path))), (None, {}))
        if not found:
            raise Refused(404, "not_found")
        pin, pid = (*map(unquote, found.groups()), None, None)[:2]
        game, now, late = all.games.get(pin), int(time.time() * 1000), None
        if "X-Time" in self.headers:
            sent = self.headers["X-Time"].strip()
            now, late = (int(sent), None) if re.fullmatch(r"\d{1,15}", sent) else (0, True)
        if game and not late:
            game.catch_up(now)
        if pin and not game or pid and pid not in game.players:
            raise Refused(404, "not_found")
        if self.command not in methods:
            raise Refused(405, "wrong_method")
        needs, do = methods[self.command]
        who = self.who(game, needs, pid) if game else ""
        bad(not late)
        if do in ("add", "open"):
            return 201, getattr(all, do)(self.body())
        if do == "join":
            return 201, game.join(text(re.sub(r"\s+", " ", self.name()), 20))
        if do == "answer":
            return 201, game.answer(who, self.body(), now)
        if do == "leave":
            return 204, game.leave(game.players[pid])
        if do == "next":
            game.next(now, "X-Time" not in self.headers)
        return 200, game.report() if do == "report" else game if do == "events" else game.show(who)

    def name(self):
        name = self.body().get("name")
        bad(isinstance(name, str))
        return name

    def stream(self, game):
        last = self.headers.get("Last-Event-ID", "").strip()
        sent = int(last) if last.isdigit() else 0
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        while True:
            with self.server.all.news:
                while not (new := game.events[sent:]) and game.state != "over":
                    self.server.all.news.wait()
                over = game.state == "over"
            try:
                self.wfile.write("".join(f"id: {i}\nevent: {e}\ndata: {d}\n\n" for i, (e, d) in enumerate(new, sent + 1)).encode())
            except OSError:
                break
            sent += len(new)
            if over:
                break
        self.close_connection = True

    def handle_one(self):
        self.raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        with self.server.all.news:
            try:
                status, body = self.answer(self.server.all)
            except Refused as e:
                status, body = e.status, e.body
            self.server.all.news.notify_all()
        if isinstance(body, Game):
            return self.stream(body)
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        if body is not None:
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_DELETE = do_PUT = do_PATCH = handle_one


class Server(ThreadingHTTPServer):
    request_queue_size, daemon_threads = 256, True


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    server = Server(("127.0.0.1", p.parse_args().port), Handler)
    server.all = Quizzes()
    threading.Thread(target=server.all.tick, daemon=True).start()
    server.serve_forever()
