"""Test collections that other people wrote, each in one exact version.

They aren't in this repository. They're downloaded once from where they're published, and refused if a single byte differs.
"""
from __future__ import annotations

import hashlib
import io
import os
import tarfile
import urllib.request
import zipfile
from pathlib import Path

GO = "https://proxy.golang.org/github.com/"
SUITES = {
    "commonmark": ("https://registry.npmjs.org/commonmark-spec/-/commonmark-spec-0.31.2.tgz",
                   "588280df96c211f7ce9db0b7943ded34ac4b8ba321e2fdf9c03d188ec0f01fea"),
    "toml": (GO + "toml-lang/toml-test/@v/v1.6.0.zip",
             "457ec12a2fc2a2eae13deeed1271eda9a95f2ecc157e54b6934567bc8a875286"),
    "jsonschema": (GO + "json-schema-org/!j!s!o!n-!schema-!test-!suite/@v/v0.0.0-20261014004009-55719286c33a.zip",
                   "4dad8d252ce5b7f7e61287640cbda8559220d59267396ce728002c1d5fa6eee5"),
    "metaschemas": ("https://files.pythonhosted.org/packages/41/45/1a4ed80516f02155c51f51e8cedb3c1902296743db0bbc66608a0db2814f/"
                    "jsonschema_specifications-2025.9.1-py3-none-any.whl",
                    "98802fee3a11ee76ecaca44429fda8a41bff98b00a0f2838151b113f210cc6fe"),
    "jmespath": (GO + "jmespath/jmespath.test/@v/v0.0.0-20220525214518-53abcc379018.zip",
                 "3b417f64c03adb4c1e196157633fdc3e019a421fb2b43216f2097a163122f966"),
    "mustache": (GO + "mustache/spec/@v/v1.4.3.zip",
                 "5cf055598d1695ecdf5c081a04b1e805f20dec172ae82b3e491c0253ab0b3b4e"),
}


def cache() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or (os.environ.get("LOCALAPPDATA") if os.name == "nt" else None) or Path.home() / ".cache"
    return Path(os.environ.get("AGENTOS_BENCHMARK_CACHE") or Path(base) / "agentos-benchmark")


def fetch(name: str) -> bytes:
    url, want = SUITES[name]
    kept = cache() / url.rsplit("/", 1)[1]
    if not kept.is_file():
        with urllib.request.urlopen(url, timeout=120) as r:
            data = r.read()
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_bytes(data)
    data = kept.read_bytes()
    if (got := hashlib.sha256(data).hexdigest()) != want:
        kept.unlink()
        raise SystemExit(f"{url} isn't the file this was made for: its checksum is {got}. Nothing was tested with it.")
    return data


def files(name: str) -> dict[str, str]:
    """What's in it: path inside the collection, and the text."""
    data = fetch(name)
    if SUITES[name][0].endswith(".tgz"):
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            have = {m.name.split("/", 1)[1]: t.extractfile(m).read() for m in t.getmembers() if m.isfile()}
    else:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            have = {i.filename.split("@", 1)[-1].split("/", 1)[-1]: z.read(i) for i in z.infolist() if not i.is_dir()}
    return {k: v.decode("latin-1") for k, v in sorted(have.items())}  # bytes as they are: some tests are about broken UTF-8


def text(raw: str) -> str:
    return raw.encode("latin-1").decode("utf-8")
