"""Local dashboard. Reads snapshots from the Store; hands user input back to the orchestrator."""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import __version__, config, files, hackathon, health, history, maintain, packs, pins, pulls, qr, race, system
from . import gitops as g
from .booth import Booth
from .front import Server
from .memory import Record
from .orchestrator import Store
from .lend import LIMIT, Helpers
from .live import Live
from .machines import Machines
from .push import Push
from .share import People, Share
from .sketch import Sketches

UI = Path(__file__).with_name("ui.html")
PARTS = "board.css", "board.js", "leads.js", "stage.js", "product.js", "event.js"
# The phone app: a page of its own (docs/, on GitHub Pages), so that no host ever serves the page where a teammate enters an API key.
# It shows our page inside it, and works for us from there. No other site may do either.
APP = os.environ.get("AGENTOS_APP", "https://radinkhalaj.github.io/agentOS/")


def window() -> bytes:
    """All of it in one piece. If one part got lost on the way, because somebody's Wi-Fi just changed, the others wouldn't work without it."""
    text = UI.read_text(encoding="utf-8")
    for name in PARTS:
        part, style = UI.with_name(name).read_text(encoding="utf-8"), name.endswith(".css")
        was = f'<link rel="stylesheet" href="{name}">' if style else f'<script src="{name}"></script>'
        text = text.replace(was, f"<style>\n{part}</style>" if style else f"<script>\n{part}//# sourceURL={name}\n</script>", 1)
    return text.encode()


class Sent:
    """What comes with a request, and how much of it is still to come."""

    def __init__(self, stream, size: int):
        self.stream, self.left = stream, size

    def read(self, most: int) -> bytes:
        data = self.stream.read(min(most, self.left))
        self.left -= len(data)
        return data


ORIGIN = "/".join(APP.split("/")[:3])
HOST, TEAM, WATCH = "host", "team", "watch"
# What each needs. Stopping is for the host only: it's their computer.
KINDS = {"message": "chat", "talk": "chat", "pin": "chat", "race": "approve", "approve": "approve", "team": "team", "lead": "team", "only": "team", "effort": "team", "size": "team", "template": "team", "answer": "approve", "hold": "approve", "rollback": "approve", "stop": HOST}


class Dashboard:
    """`send(kind, text, by)` is called from server threads; None makes the dashboard read-only.

    Messages end up steering agents that run commands on this machine, so every API call needs a
    token. It travels in the URL fragment, which browsers never send to servers or other sites.
    The host's token only works on this machine; guests come in through `share` with tokens of their own.
    """

    def __init__(self, store: Store, port: int, send=None, host: str = "", sharable: bool = True, again: Path | None = None):
        self.token, port = self.resume(again) or (secrets.token_urlsafe(16), port)
        self.store, self.send = store, send  # both change when one window goes from run to run
        self.runs = again.parent / "runs" if again else store.path.parent if hasattr(store, "path") else None  # this project's
        self.files = again.parent / "files" if again else None  # where what people attach is kept
        self.lobby: dict | None = None  # set while waiting for a goal: who can lead, and who is going to
        self.asked: dict | None = None  # the lobby the autopilot has started a run from
        self.host = host or "The host"
        self.sharable = sharable
        self.project = {"repo": "", "branch": ""}  # where the work goes in the end
        self.home = os.environ.pop("AGENTOS_HOME", "")  # the desktop app's start screen, if that is where we came from
        self.people = People()
        self.helpers = Helpers()  # teammates' computers that lend their agents
        self.share = Share(lambda address, tls: self.serve(address, 0, guests=True, tls=tls), self.helpers.leave, self.out)
        self.push = Push(lambda: (str(getattr(self.store, "path", "")), self.store.events), lambda: list(self.share.guests.values()), APP if APP.startswith("https:") else "https://example.com")
        self.machines: Machines | None = None
        self.root: Path | None = None  # the project, if it's here
        self.booth: Booth | None = None  # what helps at a hackathon, in the same project
        self.live: Live | None = None  # the product itself
        self.sketches: Sketches | None = None  # of what it could be
        self.config = lambda: config.load(self.root)  # how things are set right now, for that
        self.changed = lambda: None  # called when what can be used here has changed
        self.checking = ""  # what a look at the project is doing right now
        self.coded = "", None  # the last link we made a QR code for
        self.httpd = self.serve("127.0.0.1", port)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.url = f"{self.base}/#{self.token}"

    @staticmethod
    def resume(again: Path | None) -> tuple[str, int] | None:
        """After a crash, come back at the same address with the same key, so the page that's still open goes on by itself."""
        try:
            info = json.loads(system.read(again))
            return info["token"], int(info["base"].rsplit(":", 1)[1])
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            return None

    def entry(self, d: dict, text: str) -> dict:
        """What someone wants to have built at once by how many, on which models. Raises ValueError."""
        have = (self.lobby or {}).get("models")
        if have is None:
            raise ValueError("there is a run already")
        made = race.tidy(json.dumps({**(d if isinstance(d, dict) else {}), "text": text}))
        if unknown := [n for n in made["on"] if n not in have]:
            raise ValueError(f"there is no agent called {unknown[0]} here")
        return made

    def at(self, root: Path) -> None:
        """This project is the one on the screen."""
        self.root, self.booth, self.live = root, Booth(root, lambda: self.config(), self.helpers, self), Live(root, lambda: self.config(), self)
        self.sketches = Sketches(root, lambda: self.config(), self.live, self.helpers, lambda: self.send)

    # ---- for the autopilot ----

    def free(self) -> bool:
        """Is nobody at work, so that something new can be asked for?"""
        return self.send is not None and self.lobby is not None and self.lobby is not self.asked

    def tell(self, text: str) -> None:
        self.asked = self.lobby  # there's a new one once that is done
        self.send("message", text, "")

    def status(self) -> str:
        return json.loads(self.store.snapshot).get("status", "")

    def reach(self, targets, say=print) -> None:
        """Have the host's other computers take work, over SSH."""
        if targets and not self.machines:
            door = self.serve("127.0.0.1", 0, guests=True)
            self.machines = Machines(targets, door.server_address[1], self.share.machine, lambda p: self.helpers.leave(p.name), say)
            self.door = door

    def out(self, person) -> None:
        if person.push:  # what they hear when they ask is that they are out
            self.push.wake(person)

    def view(self, role: str, since: int, can=(), me: str = "", see: str | None = None) -> bytes:
        """`see` is the version of the product that the page shows, if it shows one at all."""
        store = self.store
        event = hackathon.event(self.root) if self.root else hackathon.EMPTY
        extra = {"live": self.send is not None and role != WATCH, "role": role, "lends": me in self.helpers.summary(), "can": list(can), "me": me, "host": self.host, "lobby": self.lobby, "repo": self.root.name if self.root else "",
                 "people": self.people.here(), "now": time.time(), "events": store.events[since:since + 2000], "version": __version__}
        if event["ends"]:  # anyone may see how much time is left. Not how it's going: who watches can be on the jury
            extra["event"] = {"name": event["name"], "ends": event["ends"], "marks": [{k: m[k] for k in ("at", "title")} for m in hackathon.marks(event)]}
        if see is not None and self.live and role in (HOST, TEAM):
            extra["product"] = {**self.live.view(role == HOST, see), "sketches": self.sketches.view()}
        if role != HOST:
            extra["app"] = APP
        if role == HOST:
            extra["home"] = self.home
            if self.sharable:
                extra["share"] = self.sharing()
        return f'{{"state":{store.snapshot},{json.dumps(extra)[1:]}'.encode()

    def sharing(self) -> dict:
        """For the host only."""
        here, lent, state = {p["name"] for p in self.people.here()}, self.helpers.summary(), self.share.state
        return {**state, "error": state["error"] or self.share.moved(), "qr": self.code(state["team"]), "guests": [{"id": p.id, "name": p.name, "can": p.can, "machine": p.role == "machine", "here": p.name in here, "lends": lent.get(p.name, [])}
                                               for p in list(self.share.guests.values())]}

    def code(self, link: str) -> dict | None:
        """The link as a QR code, for a phone's camera."""
        if link != self.coded[0]:
            self.coded = link, qr.path(link) if link else None
        return self.coded[1]

    def serve(self, address: str, port: int, guests: bool = False, tls=None) -> Server:
        dash = self
        context = None
        if tls:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(*tls)

        class Handler(BaseHTTPRequestHandler):
            timeout = 30
            role = ""  # until we know who it is

            def setup(self):
                if context:  # here and not when accepting, so a slow visitor only holds up their own thread
                    self.request.settimeout(self.timeout)
                    self.request = context.wrap_socket(self.request, server_side=True)
                super().setup()

            def log_message(self, *a):
                pass

            def reply(self, code, body: bytes, ctype="application/json"):
                if self.command == "POST" and self.sent.left <= (LIMIT if self.role else 100_000):
                    while self.sent.read(1 << 16):  # all of it, whatever the answer is, or Windows may show them a broken connection in place of it
                        pass
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                if guests:
                    self.app_may()
                    self.send_header("Content-Security-Policy", "frame-ancestors " + ORIGIN)
                else:
                    self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(body)

            def app_may(self):
                """The phone app calls us from its own address. A token is still needed for everything."""
                self.send_header("Access-Control-Allow-Origin", ORIGIN)
                self.send_header("Vary", "Origin")

            def do_OPTIONS(self):
                """A browser asks first."""
                if not guests:
                    return self.reply(404, b"{}")
                self.send_response(204)
                self.app_may()
                self.send_header("Access-Control-Allow-Methods", "GET, POST")
                self.send_header("Access-Control-Allow-Headers", "X-Token, X-Name")
                self.send_header("Access-Control-Allow-Private-Network", "true")  # on the same Wi-Fi
                self.send_header("Access-Control-Max-Age", "7200")
                self.end_headers()

            def who(self) -> bool:
                """Work out who is calling. Replies if they aren't allowed in."""
                token = self.headers.get("X-Token", "")
                self.person = dash.share.find(token) if guests else None
                if self.person:
                    self.role, self.name, self.can = self.person.role, self.person.name, self.person.can
                elif not guests and hmac.compare_digest(token.encode(), dash.token.encode()):
                    self.role, self.name, self.can = HOST, "", [*KINDS.values()]
                else:
                    self.refuse("bad token")
                    return False
                return True

            def body(self, limit: int) -> dict | None:
                try:
                    if self.sent.left > limit:
                        raise ValueError
                    data = json.loads(self.sent.read(limit) or b"{}")
                    if isinstance(data, dict):
                        return data
                except ValueError:
                    pass
                self.close_connection = True
                self.reply(400, b'{"error":"bad request"}')
                return None

            def refuse(self, why: str) -> None:
                self.close_connection = True
                self.json({"error": why}, 403)

            def json(self, data, code=200):
                self.reply(code, json.dumps(data).encode())

            def do_GET(self):
                url = urlparse(self.path)
                if url.path == "/":
                    return self.reply(200, window(), "text/html; charset=utf-8")
                if url.path not in ("/api/state", "/api/news", "/api/past", "/api/search", "/api/library", "/api/project", "/api/hackathon", "/api/shot", "/api/made", "/api/picture"):
                    return self.reply(404, b"{}")
                if not self.who():
                    return
                q = {k: v[0] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
                if url.path == "/api/news":  # a notification woke the app
                    return self.json(self.person.news if self.person else {})
                if url.path in ("/api/library", "/api/project"):
                    if self.role != HOST or not dash.root:
                        return self.json({"error": "only the host can see that"}, 403)
                    return self.answer(dash.library if url.path == "/api/library" else dash.about)
                if url.path in ("/api/past", "/api/search"):
                    return self.past(url)
                if url.path in ("/api/hackathon", "/api/shot", "/api/made"):
                    if self.role not in (HOST, TEAM) or not dash.booth:
                        return self.json({"error": "only the team can see that"}, 403)
                    if url.path == "/api/hackathon":
                        return self.answer(lambda: dash.booth.view(self.role == HOST, "list" in q))
                    if url.path == "/api/made":
                        try:
                            made = dash.booth.file(q.get("what", ""))
                        except (ValueError, OSError) as e:
                            return self.json({"error": str(e)}, 400)
                        return self.reply(200, *made) if made else self.reply(404, b"{}")
                    shot = dash.booth.shot(q.get("id", ""), q.get("file", ""))
                    return self.reply(200, shot, "image/png") if shot else self.reply(404, b"{}")
                if url.path == "/api/picture":
                    if self.role not in (HOST, TEAM) or not dash.live:
                        return self.json({"error": "only the team can see that"}, 403)
                    if "map" in q:
                        return self.json(dash.live.album.map(q.get("sha", ""), q["map"]))
                    shot = dash.live.album.picture(q.get("sha", ""), q.get("size", ""))
                    return self.reply(200, shot, "image/jpeg") if shot else self.reply(404, b"{}")
                if self.headers.get("X-Name") is not None:  # a browser, not `agentos say`
                    dash.people.saw(self.name or dash.host, self.role)
                    if self.person and self.headers["X-Name"] != "-":  # "-": the page is open, but not on the screen
                        self.person.looking = time.time()
                try:
                    since = max(0, int(q.get("since", "0")))
                except ValueError:
                    since = 0
                self.reply(200, dash.view(self.role, since, self.can, self.name, q.get("see")))

            def do_POST(self):
                size = self.headers.get("Content-Length") or "0"
                self.sent = Sent(self.rfile, int(size) if size.isascii() and size.isdigit() else 0)
                kind = self.path.removeprefix("/api/")
                if kind == "join" and guests:  # the one thing a link is good for
                    d = self.body(10_000)
                    if d is not None:
                        p = dash.share.join(self.headers.get("X-Token", ""), str(d.get("name", "")))
                        self.json({"token": p.token, "name": p.name, "can": p.can, **dash.project} if p else {"error": "bad token"}, 200 if p else 403)
                    return
                if not self.who():
                    return
                if kind == "upload":
                    return self.upload()
                if kind.startswith("lend/"):
                    return self.lend(kind[5:])
                d = self.body(100_000)
                if d is None:
                    return
                if kind == "push" and self.person:
                    try:
                        dash.push.join(self.person, str(d.get("address", "")))
                    except ValueError as e:
                        return self.json({"error": str(e)}, 400)
                    return self.json({"key": dash.push.public()})
                if kind in ("library", "project"):
                    if self.role != HOST or not dash.root:
                        return self.json({"error": "only the host can do that"}, 403)
                    return self.answer(lambda: (dash.library if kind == "library" else dash.about)(d))
                if kind == "hackathon":
                    if self.role not in (HOST, TEAM) or not dash.booth or KINDS["message"] not in self.can:
                        return self.json({"error": f"{dash.host} hasn't given you permission for that"}, 403)
                    return self.answer(lambda: dash.booth.do(d, self.role == HOST, self.name))
                if kind == "sketch" and dash.sketches:
                    if self.role not in (HOST, TEAM) or KINDS["message"] not in self.can:
                        return self.json({"error": f"{dash.host} hasn't given you permission for that"}, 403)
                    if "race" in d:
                        if KINDS["race"] not in self.can:
                            return self.json({"error": f"{dash.host} hasn't given you permission for that"}, 403)
                        try:
                            d["race"] = dash.entry(d["race"], "as sketched")
                        except ValueError as e:
                            return self.json({"error": str(e)}, 400)
                    return self.answer(lambda: dash.sketches.do(d, self.name))
                if kind == "product" and dash.live:
                    if self.role != HOST:
                        return self.json({"error": "only the host can do that, because it runs on their computer"}, 403)
                    return self.answer(lambda: dash.live.do(d, self.role == HOST, self.name))
                text = str(d.get("text", "")).strip()
                if kind in ("share", "people") and dash.sharable:
                    if self.role != HOST:
                        return self.json({"error": "only the host can do that"}, 403)
                    if kind == "share":
                        dash.share.start(text)
                    elif d.get("op") == "remove":
                        dash.share.remove(str(d.get("id")))
                    elif isinstance(d.get("can"), list):
                        dash.share.allow(str(d.get("id")), d["can"])
                    return self.json(dash.sharing())
                if kind not in KINDS or (kind in ("lead", "size", "template", "race") and not dash.lobby):
                    return self.reply(404, b"{}")
                if KINDS[kind] not in self.can:
                    return self.json({"error": f"{dash.host} hasn't given you permission for that"}, 403)
                send = dash.send
                if send is None:
                    return self.reply(409, b'{"error":"this run is not active"}')
                if kind == "race":
                    try:
                        entry = json.loads(text)
                        text = str(entry.get("text") or "").strip()
                    except (ValueError, AttributeError):
                        return self.json({"error": "that can't be read"}, 400)
                if kind in ("message", "race"):
                    names = d.get("files") or []
                    if not isinstance(names, list) or len(names) > files.MANY or not all(isinstance(n, str) and n == files.clean(n) and dash.files and (dash.files / n).is_file() for n in names):
                        return self.reply(400, b'{"error":"no such file"}')
                    if not text and not names:
                        return self.reply(400, b'{"error":"empty message"}')
                    text = files.attach(text, list(dict.fromkeys(names)), *(["Build what the attached files describe."] if dash.lobby else []))
                if kind in ("pin", "race"):
                    try:
                        if kind == "pin":
                            pins.tidy(text)
                        else:
                            text = json.dumps(dash.entry(entry, text))
                    except ValueError as e:
                        return self.json({"error": str(e)}, 400)
                send(kind, text, self.name)
                self.reply(200, b"{}")

            def answer(self, do):
                """Something about the project or your packs, which may be refused."""
                try:
                    self.json(do())
                except (packs.PackError, maintain.ScheduleError, pulls.PullError, config.ConfigError, g.GitError, ValueError, KeyError, TypeError, OSError) as e:
                    self.json({"error": f"it lacks {e}" if isinstance(e, KeyError) else str(e)}, 400)

            def past(self, url):
                """How models did, and earlier runs. Those are the host's: who joins a session joins that one only."""
                own = self.role == HOST
                if url.path == "/api/past":
                    return self.json({"models": Record().all(), "runs": history.runs(dash.runs) if own and dash.runs else []})
                q = {k: v[0] for k, v in parse_qs(url.query).items()}
                run = q.get("run", "") if own else getattr(getattr(dash.store, "path", None), "name", "")
                if not dash.runs or not own and not run:
                    return self.json({"hits": [], "more": False})
                self.json(history.search(dash.runs, q.get("q", "")[:300], run, q.get("group", "")))

            def upload(self):
                """A file, as it is. It belongs to a message that is sent later, which names it."""
                try:
                    if KINDS["message"] not in self.can:
                        raise files.Refused(f"{dash.host} hasn't given you permission for that")
                    if dash.send is None or not dash.files:
                        raise files.Refused("this run is not active")
                    self.json({"name": files.save(dash.files, unquote(self.headers.get("X-File", "")), self.sent, self.sent.left)})
                except (files.Refused, OSError) as e:
                    self.close_connection = True
                    self.json({"error": str(e) if isinstance(e, files.Refused) else f"it couldn't be saved: {e.strerror or e}"}, 400)

            def lend(self, what: str):
                """A teammate's computer, offering its agents and working for us."""
                if not self.person or "lend" not in self.can:
                    return self.refuse(f"{dash.host} hasn't given you permission to use your own accounts here")
                d = self.body(LIMIT)
                if d is None:
                    return
                who = self.person.name
                try:
                    if what == "offer":
                        dash.helpers.offer(who, d, self.person.role == "machine")
                        self.json({})
                    elif what == "next":
                        self.json(dash.helpers.next(who) or {})
                    elif what == "report":
                        self.json(dash.helpers.report(who, d))
                    elif what == "leave":
                        dash.helpers.leave(who)
                        self.json({})
                    else:
                        self.reply(404, b"{}")
                except (ValueError, TypeError, AttributeError, KeyError):
                    self.reply(400, b'{"error":"bad request"}')

        for candidate in [*(range(port, port + 20) if port else ()), 0]:
            try:
                httpd = Server((address, candidate), Handler)
                break
            except OSError:
                if not candidate:
                    raise
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        return httpd

    # ---- the host's library and project, in the dashboard ----

    def library(self, d: dict | None = None) -> dict:
        """Teams, agents and settings to use again: yours and the community's. Adding one always shows first what it brings."""
        op, name = (str(d.get(k, "")) for k in ("op", "name")) if d else ("", "")
        if op == "community":
            return packs.community_listed(bool(d.get("again")))
        if op in ("look", "add"):
            p = packs.parse(str(d["text"])) if d.get("text") else packs.fetch(name)
            text = packs.dump(p)
            if op == "look":
                return {"text": text, **packs._entry(packs.slug(p["name"]), p, "")}
            packs.save(p, "" if d.get("text") else name if not re.match(r"https?:", name) else "")
            self.changed()
        elif op == "remove":
            packs.remove(name)
            self.changed()
        elif op == "save":  # the team of the run on the screen, or the one being put together for the next
            s = json.loads(self.store.snapshot)
            team, crew = (self.lobby["team"], self.lobby["crew"]) if self.lobby and self.lobby["team"] else (s["team"], s)
            packs.save(packs.of_team(name, team, crew.get("lead"), crew=crew))
            self.changed()
        elif op == "export":
            p, left = (packs.mine()[name], []) if name else packs.of_config(self.root.name, self.root)
            return {"text": packs.dump(p), "file": f"{packs.slug(p['name'])}.toml", "left": left, "propose": packs.propose(p) if name else ""}
        elif op:
            raise ValueError("unknown request")
        return {"packs": packs.listed(), "broken": packs.broken()}

    def about(self, d: dict | None = None) -> dict:
        """How the project is doing, and what AgentOS does for it by itself."""
        root, op = self.root, str(d.get("op", "")) if d else ""
        if op == "check":
            if not self.checking:
                self.checking = "starting"
                threading.Thread(target=self._look, daemon=True).start()
        elif op == "pulls":
            if d.get("on"):
                pulls.where(root)
            config.change(root, pull_requests=bool(d.get("on")))
        elif op == "schedule":
            if d.get("every") in ("day", "week"):
                maintain.schedule(root, d["every"], str(d.get("at") or "03:17"), str(d.get("day") or "Monday"))
            else:
                maintain.unschedule(root)
        elif op in ("accept", "decline"):
            if self.send and not self.lobby:
                raise ValueError("a run is going on. Do this when it's over")
            if op == "decline":
                maintain.decline(root)
            elif found := maintain.waiting(root):
                from .orchestrator import Orchestrator
                store = Store.open(found[0])
                try:
                    Orchestrator(root, config.load(root), store).land()
                finally:
                    store.close()
        elif op:
            raise ValueError("unknown request")
        past = health.history(root)
        try:
            repo, no_repo = pulls.where(root), ""
        except pulls.PullError as e:
            repo, no_repo = "", str(e)
        return {"now": past[-1] if past else None, "state": health.overall(past[-1] if past else None), "goal": health.goal(past[-1]) if past and health.todo(past[-1]) else "",
                "past": [{"t": h["t"], "state": health.overall(h), **h["numbers"]} for h in past], "checking": self.checking, "repo": repo, "no_repo": no_repo,
                "pulls": config.settings(root).get("pull_requests") is True, "pull": config.settings(root).get("pull"), "schedule": config.settings(root).get("maintenance"),
                "waiting": maintain.summary(root)}

    def _look(self) -> None:
        import asyncio
        try:
            asyncio.run(health.check(self.root, config.load(self.root), lambda text: setattr(self, "checking", text)))
            self.checking = ""
        except Exception as e:  # shown on the page, which is where it was asked for
            self.checking = f"failed: {e}"
            time.sleep(8)
            self.checking = ""

    def publish(self, path: Path) -> None:
        """Let `agentos say` and `agentos stop` in another terminal find us."""
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"pid": os.getpid(), "base": self.base, "token": self.token}, f)

    def close(self) -> None:
        self.push.close()
        if self.booth:
            self.booth.close()
        if self.sketches:
            self.sketches.close()
        if self.live:
            self.live.close()
        if self.machines:
            self.machines.close()
            self.door.shutdown()
            self.door.server_close()
        self.share.stop()
        self.httpd.shutdown()
        self.httpd.server_close()
