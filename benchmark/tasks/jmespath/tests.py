"""The official JMESPath compliance tests."""
import json

import suites
from hidden import equal

ABOUT = "JMESPath queries"
MODULE = "jmes"


def standard() -> str:
    return suites.fetch("jmespath-text").decode()


def cases() -> list[dict]:
    found = []
    for name, raw in suites.files("jmespath").items():
        if name.startswith("tests/") and name.endswith(".json"):
            for i, group in enumerate(json.loads(suites.text(raw)), 1):
                for j, c in enumerate(group["cases"], 1):
                    if "bench" not in c:  # those only measure how long it takes
                        found.append({"name": f"{name[6:-5]} {i}.{j}", "given": group["given"], "expression": c["expression"], **{k: c[k] for k in ("result", "error") if k in c}})
    return found


def one(jmes, case) -> str:
    try:
        got = jmes.search(case["expression"], case["given"])
    except jmes.QueryError as e:
        if case.get("error") == getattr(e, "kind", None):
            return ""
        return f"{case['expression']!r} raises {getattr(e, 'kind', None)!r} instead of {'giving ' + repr(case['result']) if 'result' in case else repr(case['error'])}"
    if "error" in case:
        return f"{case['expression']!r} gives {got!r} instead of raising {case['error']!r}"
    return "" if equal(got, case["result"]) else f"{case['expression']!r} gives {got!r} instead of {case['result']!r}"
