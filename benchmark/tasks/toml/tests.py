"""toml-test 1.6.0, the official collection, as far as it's for TOML 1.0.0."""
import datetime
import json
import math

import suites

ABOUT = "TOML reader"
MODULE = "tomlread"
FORBIDDEN = ("tomllib",)


def standard() -> str:
    return suites.fetch("toml-text").decode()


def cases() -> list[dict]:
    have = suites.files("toml")
    names = [n for n in have["tests/files-toml-1.0.0"].split() if n.endswith(".toml")]
    return [{"name": n.removesuffix(".toml"), "toml": have[f"tests/{n}"], "want": json.loads(suites.text(have[f"tests/{n.removesuffix('.toml')}.json"])) if n.startswith("valid/") else None}
            for n in names]


def moment(text: str) -> str:
    """Dates and times as Python has them: up to microseconds, and a capital T."""
    text = text.upper().replace(" ", "T")
    head, dot, rest = text.partition(".")
    if dot:
        digits = rest[:len(rest) - len(rest.lstrip("0123456789"))]
        text = f"{head}.{digits[:6].ljust(6, '0')}{rest[len(digits):]}"
    return text


def differs(got, want, at: str = "") -> str:
    """`want` is how the collection writes values: {"type": "integer", "value": "1"}, and tables and lists as they are."""
    if isinstance(want, list):
        if not isinstance(got, list) or len(got) != len(want):
            return f"{at or 'the document'} is {got!r}, not a list of {len(want)}"
        return next(filter(None, (differs(g, w, f"{at}[{i}]") for i, (g, w) in enumerate(zip(got, want)))), "")
    if {*want} != {"type", "value"} or not isinstance(want["value"], str):
        if not isinstance(got, dict) or got.keys() != want.keys():
            return f"{at or 'the document'} is {got!r} instead of a table with {sorted(want)}"
        return next(filter(None, (differs(got[k], want[k], f"{at}.{k}".lstrip(".")) for k in want)), "")
    kind, value = want["type"], want["value"]
    if kind == "string":
        ok = type(got) is str and got == value
    elif kind == "integer":
        ok = type(got) is int and got == int(value)
    elif kind == "float":
        ok = type(got) is float and (got == float(value) or math.isnan(got) and value.lstrip("+-") == "nan")
    elif kind == "bool":
        ok = got is (value == "true")
    elif kind == "date-local":
        ok = type(got) is datetime.date and got == datetime.date.fromisoformat(value)
    elif kind == "time-local":
        ok = type(got) is datetime.time and got == datetime.time.fromisoformat(moment(value))
    else:
        right = datetime.datetime.fromisoformat(moment(value))
        ok = type(got) is datetime.datetime and (got.tzinfo is None) == (kind == "datetime-local") and got == right and got.utcoffset() == right.utcoffset()
    return "" if ok else f"{at} is {got!r} instead of {kind} {value!r}"


def one(tomlread, case) -> str:
    data = case["toml"].encode("latin-1")
    if case["want"] is None:
        try:
            got = tomlread.loads(data)
        except ValueError:
            return ""
        return f"{data!r} isn't allowed, but it's read as {got!r}"
    return differs(tomlread.loads(data), case["want"])
