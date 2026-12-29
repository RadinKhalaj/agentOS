"""The official JSON-Schema-Test-Suite, draft 2020-12, everything that isn't optional."""
import json
import re
import xml.etree.ElementTree as ET

import suites

ABOUT = "JSON Schema validator"
MODULE = "jsv"
_documents: dict = {}


def prose(xml: str) -> str:
    """The chapters of an RFC draft as Markdown."""
    root = ET.fromstring(re.sub(r"&(?!lt;|gt;|amp;|quot;|apos;|#)[\w-]+;", "", re.sub(r"(?s)<!DOCTYPE.*?\]>", "", xml)))
    titles, out = {s.get("anchor"): s.get("title").strip() for s in root.iter("section")}, []

    def say(words: str, before: str) -> None:
        if words := " ".join(words.split()):
            out.append(before + words)

    def paragraph(t, before: str) -> None:
        words = (f"{t.get('hangText')} " if t.get("hangText") else "") + (t.text or "")
        for e in t:
            if e.tag == "list":
                say(words, before)
                words = ""
                for item in e:
                    paragraph(item, " " * len(before) + "- ")
                before = " " * len(before)
            elif e.tag == "figure":
                say(words, before)
                words = ""
                figure(e)
            elif e.tag in ("xref", "eref"):
                words += "".join(e.itertext()) or titles.get(e.get("target"), e.get("target"))
            else:
                words += "".join(e.itertext())
            words += e.tail or ""
        say(words, before)

    def figure(f) -> None:
        for e in f:
            if e.tag == "artwork":
                out.append("```\n" + "".join(e.itertext()).strip("\n ") + "\n```")
            else:
                paragraph(e, "")

    def section(s, depth: int) -> None:
        if s.get("title") in ("Acknowledgments", "ChangeLog"):
            return
        out.append(f"{'#' * depth} {s.get('title').strip()}")
        for e in s:
            if e.tag == "section":
                section(e, depth + 1)
            elif e.tag == "figure":
                figure(e)
            elif e.tag == "t":
                paragraph(e, "")

    out.append(f"# {root.find('front/title').text.strip()}")
    for s in [*root.findall("middle/section"), *root.findall("back/section")]:
        section(s, 2)
    return "\n\n".join(out) + "\n"


def standard() -> str:
    return "\n\n".join(prose(suites.fetch(f"jsonschema-{part}").decode()) for part in ("core", "validation"))


def documents() -> dict:
    """The schemas the collection keeps at http://localhost:1234, and the standard's own."""
    if not _documents:
        for name, raw in suites.files("jsonschema").items():
            if name.startswith("remotes/draft2020-12/") or name.startswith("remotes/") and name.count("/") == 1:
                _documents[f"http://localhost:1234/{name.removeprefix('remotes/')}"] = json.loads(suites.text(raw))
        for name, raw in suites.files("metaschemas").items():
            if "/draft202012/" in name:
                schema = json.loads(suites.text(raw))
                _documents[schema["$id"]] = schema
    return _documents


def cases() -> list[dict]:
    return [{"name": f"{name.rsplit('/', 1)[1].removesuffix('.json')}: {group['description']}: {t['description']}", "schema": group["schema"], "data": t["data"], "valid": t["valid"]}
            for name, raw in suites.files("jsonschema").items() if name.startswith("tests/draft2020-12/") and name.count("/") == 2 and name.endswith(".json")
            for group in json.loads(suites.text(raw)) for t in group["tests"]]


def one(jsv, case) -> str:
    got = jsv.valid(case["schema"], case["data"], json.loads(json.dumps(documents())))
    return "" if got is case["valid"] else f"{json.dumps(case['data'])} with {json.dumps(case['schema'])} is {got!r} instead of {case['valid']}"
