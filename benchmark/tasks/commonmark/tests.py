"""All 652 examples of CommonMark 0.31.2, compared the way the standard's own test program does it."""
import html
import re
from html.parser import HTMLParser

import suites

ABOUT = "Markdown converter"
MODULE = "md"
BLOCKS = {"article", "header", "aside", "hgroup", "blockquote", "hr", "iframe", "body", "li", "map", "button", "object", "canvas", "ol", "caption", "output", "col", "p", "colgroup", "pre",
          "dd", "progress", "div", "section", "dl", "table", "td", "dt", "tbody", "embed", "textarea", "fieldset", "tfoot", "figcaption", "th", "figure", "thead", "footer", "tr", "form",
          "ul", "h1", "h2", "h3", "h4", "h5", "h6", "video", "script", "style"}


def standard() -> str:
    """The whole text without its examples, because those are the tests."""
    return re.sub(r"(?ms)^`{32} example$.*?^`{32}$", "(example)", suites.text(suites.files("commonmark")["spec.txt"]))


def cases() -> list[dict]:
    found, section = [], ""
    lines = iter(suites.text(suites.files("commonmark")["spec.txt"]).splitlines())
    for line in lines:
        if line == "`" * 32 + " example":
            parts: list[list[str]] = [[], []]
            at = 0
            for line in lines:
                if line == "`" * 32:
                    break
                if line == "." and not at:
                    at = 1
                else:
                    parts[at].append(line.replace("→", "\t") + "\n")
            found.append({"name": f"{len(found) + 1} {section}", "markdown": "".join(parts[0]), "html": "".join(parts[1])})
        elif m := re.match(r"#+ (.*)", line):
            section = m[1]
    return found


class Plain(HTMLParser):
    """HTML without what makes no difference: spaces around blocks, runs of spaces outside of <pre>, the order of attributes."""

    def __init__(self, text: str):
        super().__init__(convert_charrefs=False)
        self.out, self.tag, self.last, self.pre = "", "", "start", False
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs, last="start"):
        self.pre = self.pre or tag == "pre"
        if tag in BLOCKS:
            self.out = self.out.rstrip()
        self.out += f"<{tag}" + "".join(f" {k}" if v is None else f' {k}="{html.escape(v)}"' for k, v in sorted(attrs, key=lambda a: (a[0], a[1] or ""))) + ">"
        self.tag, self.last = tag, last

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs, "end")

    def handle_endtag(self, tag):
        if tag == "pre":
            self.pre = False
        elif tag in BLOCKS:
            self.out = self.out.rstrip()
        self.out += f"</{tag}>"
        self.tag, self.last = tag, "end"

    def handle_data(self, data):
        after = self.last in ("start", "end")
        if after and self.tag == "br":
            data = data.lstrip("\n")
        if not self.pre:
            data = re.sub(r"\s+", " ", data)
            if after and self.tag in BLOCKS:
                data = data.lstrip() if self.last == "start" else data.strip()
        self.say(data)

    def say(self, text):
        self.out += text
        self.last = "data"

    def handle_comment(self, data):
        self.say(f"<!--{data}-->")

    def handle_decl(self, data):
        self.say(f"<!{data}>")

    def unknown_decl(self, data):
        self.say(f"<![{data}]>")

    def handle_pi(self, data):
        self.say(f"<?{data}>")

    def handle_entityref(self, name):
        self.char(f"&{name};")

    def handle_charref(self, name):
        self.char(f"&#{name};")

    def char(self, ref):
        c = html.unescape(ref)
        self.say(html.escape(c) if c in '<>&"' else c)


def one(md, case) -> str:
    got = md.render(case["markdown"])
    if got == case["html"] or isinstance(got, str) and Plain(got).out == Plain(case["html"]).out:
        return ""
    return f"{case['markdown']!r} becomes {got!r} instead of {case['html']!r}"
