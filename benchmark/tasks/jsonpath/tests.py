"""The official JSONPath compliance tests."""
import json
import re

import suites
from hidden import equal

ABOUT = "JSONPath queries, RFC 9535"
MODULE = "jsonpath"
PRACTICE = True


def readable(text: str) -> str:
    """The main part of an RFC, without what's only there for the program that makes pages of it."""
    titles = {i: t for t, i in re.findall(r"^#* *(\S.*?) *\{#([\w-]+)\}$", text, re.M)} | dict(re.findall(r'^\{: #([\w-]+) title="(.*?)" *\}$', text, re.M))
    text = re.sub(r"<!--.*?-->\n?|^\{:[^\n]*\}\n|^</?aside[^\n]*\n", "", text[text.index("--- middle") + 10:re.search(r"^(# )?IANA ", text, re.M).start()], flags=re.S | re.M)
    text = re.sub(r"^(\S.*?) *\{#[\w-]+\}$", r"\1", text, flags=re.M)
    text = re.sub(r"\{\{<?([^{}]+)\}\}", lambda m: f'"{titles[m[1]]}"' if m[1] in titles else re.sub(r"\bof -|^-", lambda x: x[0].replace("-", ""), " ".join(m[1].split())), text)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def standard() -> str:
    regexps = suites.fetch("iregexp-text").decode().replace("{::include iregexp.abnf}", suites.fetch("iregexp-abnf").decode().strip())
    return f"# JSONPath: Query Expressions for JSON (RFC 9535)\n\n{readable(suites.fetch('jsonpath-text').decode())}\n\n# I-Regexp: An Interoperable Regular Expression Format (RFC 9485)\n\n{readable(regexps)}"


def cases() -> list[dict]:
    return json.loads(suites.text(suites.files("jsonpath")["cts.json"]))["tests"]


def one(jsonpath, case) -> str:
    query = case["selector"]
    if case.get("invalid_selector"):
        for do in (jsonpath.find, jsonpath.locate):
            try:
                got = do(query, {"a": [1]})
            except jsonpath.QueryError:
                continue
            return f"{query!r} gives {got!r} instead of raising QueryError"
        return ""
    got = jsonpath.find(query, case["document"]), jsonpath.locate(query, case["document"])
    right = [*zip(case.get("results") or [case["result"]], case.get("results_paths") or [case["result_paths"]])]
    return "" if any(equal(got, r) for r in right) else f"{query!r} gives {got!r} instead of {right[0]!r}"
