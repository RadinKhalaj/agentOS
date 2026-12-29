"""Hidden tests for the short links. Each one says which sentences of SPEC.md it is about."""
import csv
import io
import re
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from urllib.parse import quote

from hidden import CROWD, same, true

ABOUT = "A web service for short links, and a command line for it"
PRACTICE = True
URL = "https://example.org/"


class Links:
    """The service and the command line, with the same folder."""

    def __init__(self, t, serve=True):
        self.t, self.dir = t, t.tmp / "some" / "data"
        if serve:
            self.start()

    def start(self):
        self.server = self.t.serve("server.py", "--port", "{port}", "--data", self.dir)

    def ask(self, method, path, body=None, **kw):
        return self.server.ask(method, path, body, **kw)

    def ok(self, method, path, body=None, status=200, **kw):
        r = self.ask(method, path, body, **kw)
        same(r.status, status, f"{method} {path} {r.body[:80].decode('utf-8', 'replace') if r.status != status else ''}")
        true(r.status == 204 or r.headers.get("content-type", "").lower().startswith("application/json"), f"{method} {path} doesn't say that it's JSON")
        return r.data if r.status != 204 else None

    def no(self, status, code, method, path, body=None, **kw):
        r = self.ask(method, path, body, **kw)
        same((r.status, r.data.get("error")), (status, code), f"{method} {path} with {body!r}"[:120])

    def make(self, name=None, url=URL, **more):
        return self.ok("POST", "/api/links", {"url": url, **({"name": name} if name else {}), **more}, 201)

    def get(self, name):
        return self.ok("GET", f"/api/links/{name}")

    def names(self, query=""):
        return [x["name"] for x in self.ok("GET", "/api/links" + query)["links"]]

    def use(self, path, method="GET", **headers):
        r = self.ask(method, path, headers=headers)
        return r.status, r.headers.get("location")

    def click(self, name, times=1, **headers):
        for _ in range(times):
            same(self.use(f"/{name}", **headers)[0], 302, f"GET /{name}")

    def tool(self, *argv, code=0):
        r = self.t.run("links.py", "--data", self.dir, *argv)
        same(r.code, code, f"the exit code of {argv[0]} {r.err.strip()[-150:] if r.code != code else ''}")
        return r

    def file(self, text):
        path = self.t.tmp / "in.csv"
        path.write_text(text, "utf-8", newline="")
        return path


class Cells(HTMLParser):
    """The cells of a page's table rows, and where the links in them lead."""

    def __init__(self, text):
        super().__init__()
        self.rows, self.inside, self.leads = [], False, []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag == "td":
            self.rows[-1].append("")
            self.inside = True
        elif tag == "a" and self.inside:
            self.leads.append(dict(attrs).get("href"))

    def handle_endtag(self, tag):
        self.inside = self.inside and tag != "td"

    def handle_data(self, data):
        if self.inside:
            self.rows[-1][-1] += data


# ---- making and changing links ----

def test_making_one(t):
    """`POST /api/links` with `{"url"}` and possibly `"name"`, `"title"` and `"uses"` makes one, and answers 201 with it."""
    s = Links(t)
    want = {"name": "my-talk-1", "url": "https://example.org/a?b=1", "title": "Mein Vortrag, größer", "uses": 3, "clicks": 0}
    same(s.make("my-talk-1", "https://example.org/a?b=1", title="Mein Vortrag, größer", uses=3), want)
    same(s.get("my-talk-1"), want)
    same(s.make("plain", "http://example.org"), {"name": "plain", "url": "http://example.org", "title": "", "uses": None, "clicks": 0})


def test_names_that_are_made_up(t):
    """If there is no `name`, the service makes one up, with 6 characters."""
    s = Links(t)
    names = [s.make()["name"] for _ in range(20)]
    true(all(re.fullmatch("[a-z0-9-]{6}", n) for n in names), f"not 6 of the characters that a name can have: {names[:3]}")
    same(len(set(names)), 20, "different names")
    same(s.use(f"/{names[0]}"), (302, URL))


def test_names(t):
    """It has 3 to 30 characters, which are letters from a to z, digits and `-`. Capital letters are fine, but become small ones."""
    s = Links(t)
    for name in ("abc", "a" * 30, "4-2", "---"):
        same(s.make(name)["name"], name)
    same(s.make("My-Talk")["name"], "my-talk")
    s.no(409, "taken", "POST", "/api/links", {"url": URL, "name": "MY-talk"})


def test_names_that_do_not_work(t):
    """Everything else is 400 `bad_name`, and so is `api`."""
    s = Links(t)
    for name in ("ab", "a" * 31, "a_b", "a b", "a/b", "größe", "api", "API", 123):
        s.no(400, "bad_name", "POST", "/api/links", {"url": URL, "name": name})
    same(s.names(), [])


def test_urls_that_do_not_work(t):
    """a text that begins with `http://` or `https://`, has something after that, and has no spaces in it. Otherwise it's 400 `bad_url`, also if it's missing."""
    s = Links(t)
    for url in ("example.org", "ftp://example.org", "https://", "http://", "https://example.org/a b", " https://example.org", "javascript:alert(1)//http://", "", None, 5):
        s.no(400, "bad_url", "POST", "/api/links", {"url": url, "name": "abc"})
    s.no(400, "bad_url", "POST", "/api/links", {"name": "abc"})
    same(s.names(), [])


def test_titles_and_limits_that_do_not_work(t):
    """`uses` is how often the link works: a whole number of 1 or more, or `null` if there is no limit."""
    s = Links(t)
    for uses in (0, -1, 1.5, "3", True, []):
        s.no(400, "bad_uses", "POST", "/api/links", {"url": URL, "uses": uses})
    for title in (5, ["a"], {}):
        s.no(400, "bad_title", "POST", "/api/links", {"url": URL, "title": title})
    same(s.names(), [])
    same([s.make("one", uses=1)["uses"], s.make("many", uses=None)["uses"]], [1, None])


def test_the_first_thing_that_is_wrong_counts(t):
    """If several of these apply, the first one counts. A body that isn't a JSON object is 400 `bad_json`."""
    s = Links(t)
    s.make("abc")
    s.no(400, "bad_url", "POST", "/api/links", {"url": "x", "name": "a", "title": 1, "uses": 0})
    s.no(400, "bad_name", "POST", "/api/links", {"url": URL, "name": "a", "title": 1, "uses": 0})
    s.no(400, "bad_title", "POST", "/api/links", {"url": URL, "name": "abc", "title": 1, "uses": 0})
    s.no(400, "bad_uses", "POST", "/api/links", {"url": URL, "name": "abc", "uses": 0})
    s.no(409, "taken", "POST", "/api/links", {"url": URL, "name": "abc"})
    for raw in (b"", b"{", b"[1]", b'"text"'):
        s.no(400, "bad_json", "POST", "/api/links", raw=raw)


def test_changing_one(t):
    """changes the `url`, the `title` or the `uses`, whichever are in the body, by the same rules, and answers 200 with the link."""
    s = Links(t)
    s.make("abc", title="Old", uses=5)
    s.click("abc", 2)
    same(s.ok("PATCH", "/api/links/abc", {"title": "New"}), {"name": "abc", "url": URL, "title": "New", "uses": 5, "clicks": 2})
    same(s.ok("PATCH", "/api/links/ABC", {"url": "http://example.org/new", "uses": None}), {"name": "abc", "url": "http://example.org/new", "title": "New", "uses": None, "clicks": 2})
    same(s.use("/abc"), (302, "http://example.org/new"))


def test_changes_that_do_not_work(t):
    """The name can't be changed: a body that has one is 400 `bad_name`. If anything is wrong, nothing is changed."""
    s = Links(t)
    before = s.make("abc", title="Old", uses=5)
    s.no(400, "bad_name", "PATCH", "/api/links/abc", {"name": "other", "title": "New"})
    s.no(400, "bad_uses", "PATCH", "/api/links/abc", {"url": "http://example.org/new", "title": "New", "uses": 0})
    s.no(400, "bad_url", "PATCH", "/api/links/abc", {"title": "New", "url": "nowhere"})
    s.no(400, "bad_title", "PATCH", "/api/links/abc", {"title": 5, "uses": 9})
    s.no(400, "bad_json", "PATCH", "/api/links/abc", raw=b"[]")
    same(s.get("abc"), before)


def test_deleting_one(t):
    """The name can be used again after that, and the new link begins with 0 clicks."""
    s = Links(t)
    s.make("abc")
    s.click("abc", 2, Referer="https://news.example/")
    s.ok("DELETE", "/api/links/abc", status=204)
    s.no(404, "not_found", "GET", "/api/links/abc")
    same(s.use("/abc")[0], 404, "GET /abc after deleting it")
    same(s.make("abc", "http://example.org/2")["clicks"], 0)
    same(s.ok("GET", "/api/links/abc/sources"), {"sources": []}, "the sources of the new one")


def test_what_does_not_exist(t):
    """Whatever doesn't exist there is 404 `not_found`."""
    s = Links(t)
    for method, path, body in (("GET", "/api/links/none", None), ("PATCH", "/api/links/none", {"title": "a"}), ("DELETE", "/api/links/none", None), ("GET", "/api/links/none/sources", None),
                               ("GET", "/api/nothing", None)):
        s.no(404, "not_found", method, path, body)
    same(s.use("/none")[0], 404, "GET /none")


def test_finding_and_ordering(t):
    """it's only those that have this text in their name, their url or their title, whether in capital letters or small ones."""
    s = Links(t)
    s.make("summer", "https://a.example/Plan", title="Holidays")
    s.make("budget", "https://b.example/", title="Money for SUMMER")
    s.make("dance", "https://summer.example/")
    s.make("api-docs", "https://c.example/")
    same(s.names(), ["api-docs", "budget", "dance", "summer"], "all of them")
    same(s.names("?q=summer"), ["budget", "dance", "summer"], "q=summer")
    same(s.names("?q=" + quote("PLAN")), ["summer"], "q=PLAN")
    same(s.names("?q=" + quote("for s")), ["budget"], "q=for s")
    same(s.names("?q=nothing"), [], "q=nothing")
    s.click("summer", 2)
    s.click("dance", 1)
    same(s.names("?sort=clicks"), ["summer", "dance", "api-docs", "budget"], "sort=clicks")
    same(s.names("?sort=clicks&q=summer"), ["summer", "dance", "budget"], "both")


# ---- using a link ----

def test_a_click(t):
    """`GET /NAME` answers 302 with the url in the header `Location`, and counts as a click. Capital letters in the name don't matter. A `HEAD` request gets the same answer, but isn't a click."""
    s = Links(t)
    s.make("abc", "https://example.org/a?b=c#d")
    same([s.use("/abc"), s.use("/ABC"), s.use("/abc", "HEAD")], [(302, "https://example.org/a?b=c#d")] * 3)
    same(s.get("abc")["clicks"], 2, "clicks")


def test_the_limit(t):
    """A link that has as many clicks as its `uses`, or more, answers 410, and that isn't a click."""
    s = Links(t)
    s.make("abc", uses=2)
    same([s.use("/abc")[0] for _ in range(4)] + [s.use("/abc", "HEAD")[0]], [302, 302, 410, 410, 410])
    same(s.get("abc")["clicks"], 2, "clicks")
    s.ok("PATCH", "/api/links/abc", {"uses": 3})
    same([s.use("/abc")[0] for _ in range(2)], [302, 410], "with a higher limit")
    s.ok("PATCH", "/api/links/abc", {"uses": 1})
    same(s.use("/abc")[0], 410, "with a lower limit")


def test_many_clicks_at_the_same_time(t):
    """It never works more often than that, also if many come at the same time."""
    s = Links(t)
    s.make("few", uses=10)
    s.make("many")
    with ThreadPoolExecutor(CROWD) as pool:
        got = [x[0] for x in pool.map(s.use, ["/few", "/many"] * 40)]
    same((got[::2].count(302), got[::2].count(410), got[1::2].count(302)), (10, 30, 40))
    same((s.get("few")["clicks"], s.get("many")["clicks"]), (10, 40), "clicks")


def test_one_name_for_many_at_the_same_time(t):
    """A name that another link has is 409 `taken`."""
    s = Links(t)
    with ThreadPoolExecutor(CROWD) as pool:
        got = [*pool.map(lambda n: s.ask("POST", "/api/links", {"url": URL + str(n), "name": "abc"}), range(12))]
    same(sorted(r.status for r in got), [201] + [409] * 11)
    same(s.get("abc")["url"], next(r.data["url"] for r in got if r.status == 201))


def test_a_query_is_passed_on(t):
    """What comes after a `?` in the request is added to the url: after a `?` if the url has none, and after a `&` if it has one. If the url has a part that begins with `#`, that stays at the end."""
    s = Links(t)
    for i, (url, asked, leads) in enumerate((("https://example.org/a?x=1#top", "y=2", "https://example.org/a?x=1&y=2#top"), ("https://example.org/a", "y=2&z=%20a", "https://example.org/a?y=2&z=%20a"),
                                             ("https://example.org/a#top", "y", "https://example.org/a?y#top"), ("https://example.org/a?x=1", "x=1", "https://example.org/a?x=1&x=1"))):
        s.make(f"abc{i}", url)
        same(s.use(f"/abc{i}?{asked}"), (302, leads))


def test_where_clicks_come_from(t):
    """`host` is the host in the request's `Referer` header, in small letters and without a port, or an empty text if there was no such header."""
    s = Links(t)
    s.make("abc")
    same(s.ok("GET", "/api/links/abc/sources"), {"sources": []}, "before the first click")
    s.click("abc", 1, Referer="https://art.example")
    s.click("abc", 1, Referer="https://Zoo.example:8443/page?x=1")
    s.click("abc", 2, Referer="http://news.example/")
    s.click("abc", 1, Referer="https://news.example/other")
    s.click("abc", 1)
    s.use("/abc", "HEAD", Referer="https://zoo.example/")
    same(s.ok("GET", "/api/links/abc/sources"), {"sources": [{"host": "news.example", "clicks": 3}, {"host": "", "clicks": 1}, {"host": "art.example", "clicks": 1}, {"host": "zoo.example", "clicks": 1}]})


def test_everything_is_there_after_a_kill(t):
    """It can be killed at any moment and started again with the same `DIR`. Everything it had answered with success is still there then, clicks too."""
    s = Links(t)
    s.make("abc", title="A", uses=9)
    s.make("gone")
    s.ok("DELETE", "/api/links/gone", status=204)
    s.click("abc", 3, Referer="https://news.example/")
    s.server.kill()
    s.start()
    same((s.names(), s.get("abc")), (["abc"], {"name": "abc", "url": URL, "title": "A", "uses": 9, "clicks": 3}))
    same(s.ok("GET", "/api/links/abc/sources"), {"sources": [{"host": "news.example", "clicks": 3}]})


# ---- the page ----

def test_the_page(t):
    """Each link is a row (`<tr>`) with four cells (`<td>`): the name, the title, the url and the clicks. The name is a link to `/NAME`."""
    s = Links(t)
    s.make("one", "https://example.org/?a=1&b=2", title="Größe & <b>more</b>")
    s.make("two", title="<script>alert(1)</script>")
    s.make("few")
    s.click("two", 2)
    r = s.ask("GET", "/")
    same((r.status, r.headers.get("content-type", "").lower().replace(" ", "").startswith("text/html")), (200, True), "status and type")
    true("<script>alert" not in r.text, "a title brought a script into the page")
    page = Cells(r.text)
    same([[c.strip() for c in row] for row in page.rows if row],
         [["two", "<script>alert(1)</script>", URL, "2"], ["few", "", URL, "0"], ["one", "Größe & <b>more</b>", "https://example.org/?a=1&b=2", "0"]])
    same([x for x in page.leads if x in ("/one", "/two", "/few")], ["/two", "/few", "/one"], "what the names link to")


# ---- on the command line ----

def test_the_list(t):
    """`list` prints one line for each link, ordered by name: the name, the clicks and the url, with a tab between them."""
    s = Links(t)
    s.make("two", "https://example.org/2")
    s.make("one", "https://example.org/1", title="First")
    s.click("two", 3)
    same(s.tool("list").out, "one\t0\thttps://example.org/1\ntwo\t3\thttps://example.org/2\n", "while the service is running")
    s.server.kill()
    same(s.tool("list").out, "one\t0\thttps://example.org/1\ntwo\t3\thttps://example.org/2\n", "after that")


def test_importing(t):
    """Its first line has the names of the columns, which can come in any order: `name`, `url`, and possibly `title` and `uses`. Other columns are ignored. An empty field is as if it was missing."""
    s = Links(t, serve=False)
    text = 'title,note,url,uses,name\r\n"Größe, ""quoted""",x,https://example.org/1,5,One\r\n,,https://example.org/2,,two\r\nNo name,,https://example.org/3,,\r\n'
    same(s.tool("import", s.file(text)).out.strip().splitlines()[-1], "Imported 3")
    s.start()
    same(s.get("one"), {"name": "one", "url": "https://example.org/1", "title": 'Größe, "quoted"', "uses": 5, "clicks": 0})
    same(s.get("two"), {"name": "two", "url": "https://example.org/2", "title": "", "uses": None, "clicks": 0})
    made_up = [x for x in s.ok("GET", "/api/links")["links"] if x["name"] not in ("one", "two")]
    same([(x["title"], len(x["name"])) for x in made_up], [("No name", 6)], "the one without a name")


def test_rows_that_can_not_be_imported(t):
    """A row that can't be added is left out, and `Row N: CODE` is printed on stderr, with the code that the service would answer."""
    s = Links(t, serve=False)
    same(s.tool("import", s.file("name,url,uses\nabc,https://example.org/,\n")).out.strip(), "Imported 1")
    r = s.tool("import", s.file("name,url,uses\nnew,https://example.org/,2\nabc,https://example.org/2,\nx,https://example.org/,\nfour,nowhere,\nfive,https://example.org/,0\nsix,https://example.org/,many\n"
                                "seven,https://example.org/,\nSEVEN,https://example.org/,\n"), code=1)
    same([line for line in r.err.splitlines() if line.startswith("Row ")], ["Row 2: taken", "Row 3: bad_name", "Row 4: bad_url", "Row 5: bad_uses", "Row 6: bad_uses", "Row 8: taken"])
    same(r.out.strip().splitlines()[-1], "Imported 2")
    same([line.split("\t")[0] for line in s.tool("list").out.splitlines()], ["abc", "new", "seven"])


def test_exporting(t):
    """`export` prints all links as CSV, ordered by name. The first line is `name,url,title,uses,clicks`. Without a limit, `uses` is empty."""
    s = Links(t)
    s.make("two", title='Two, "2"\nlines', uses=4)
    s.make("one", "https://example.org/?a=1,2", title="Größe")
    s.click("two", 1)
    out = s.tool("export").out
    rows = [*csv.reader(io.StringIO(out, newline=""))]
    same(rows, [["name", "url", "title", "uses", "clicks"], ["one", "https://example.org/?a=1,2", "Größe", "", "0"], ["two", URL, 'Two, "2"\nlines', "4", "1"]])
    for name in ("one", "two"):
        s.ok("DELETE", f"/api/links/{name}", status=204)
    same(s.tool("import", s.file(out)).out.strip(), "Imported 2")
    same(s.get("two"), {"name": "two", "url": URL, "title": 'Two, "2"\nlines', "uses": 4, "clicks": 0}, "after importing it again")


def test_deleting_on_the_command_line(t):
    """`delete NAME` deletes a link. If there is no such link, it says so on stderr, and the exit code is 1."""
    s = Links(t)
    s.make("abc")
    s.tool("delete", "abc")
    s.no(404, "not_found", "GET", "/api/links/abc")
    true(s.tool("delete", "abc", code=1).err.strip(), "nothing on stderr")


def test_both_at_the_same_time(t):
    """Both work with the same folder of data, also at the same time: what one of them changes, the other one knows at once."""
    s = Links(t)
    s.make("web", uses=2)
    s.click("web", 1)
    s.tool("import", s.file("name,url\ntool,https://example.org/t\n"))
    same(s.use("/tool"), (302, "https://example.org/t"), "a link that was imported")
    s.click("web", 1)
    same(s.tool("list").out, f"tool\t1\thttps://example.org/t\nweb\t2\t{URL}\n")
    with ThreadPoolExecutor(CROWD) as pool:
        clicks = pool.map(lambda _: s.use("/tool")[0], range(60))
        text = "name,url\n" + "".join(f"more{n},https://example.org/{n}\n" for n in range(30))
        same(s.tool("import", s.file(text)).out.strip(), "Imported 30")
        same([*clicks].count(302), 60, "clicks while something was imported")
    same((s.get("tool")["clicks"], len(s.names()), s.use("/web")[0]), (61, 32, 410), "after that")
