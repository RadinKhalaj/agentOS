"""The official Mustache spec 1.4.3: the required parts, inheritance and dynamic names."""
import json

import suites

ABOUT = "Mustache templates"
MODULE = "stache"
PRACTICE = True
PARTS = ("comments", "delimiters", "interpolation", "inverted", "partials", "sections", "~inheritance", "~dynamic-names")


def standard() -> str:
    """What the standard says about each part, and the sentence that goes with each of its examples. Some rules are only there. The examples themselves are the tests."""
    have, said = suites.files("mustache"), []
    for part in PARTS:
        d = json.loads(suites.text(have[f"specs/{part}.json"]))
        about = dict.fromkeys(f"- {t['name']}: {' '.join(t['desc'].split())}" for t in d["tests"])
        said.append("\n\n".join([f"# {part.strip('~').replace('-', ' ').capitalize()}", d["overview"].strip(), "What the examples show:", "\n".join(about)]) + "\n")
    return "\n".join(said)


def cases() -> list[dict]:
    have, found = suites.files("mustache"), {}
    for part in PARTS:
        for t in json.loads(suites.text(have[f"specs/{part}.json"]))["tests"]:
            name = f"{part.strip('~')}: {t['name']}"
            name += " (again)" * (name in found)  # one name is there twice
            found[name] = {"name": name, **{k: t.get(k) for k in ("template", "data", "partials", "expected")}}
    return [*found.values()]


def one(stache, case) -> str:
    got = stache.render(case["template"], case["data"], case["partials"] or {})
    return "" if got == case["expected"] else f"{case['template']!r} gives {got!r} instead of {case['expected']!r}"
