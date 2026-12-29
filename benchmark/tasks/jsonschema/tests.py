"""The official JSON-Schema-Test-Suite, draft 2020-12, everything that isn't optional."""
import json

import suites

ABOUT = "JSON Schema validator"
MODULE = "jsv"
_documents: dict = {}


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
