"""Standards and their test collections, all written by other people, each in one exact version.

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
RAW = "https://raw.githubusercontent.com/"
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
    "jsonpath": (GO + "jsonpath-standard/jsonpath-compliance-test-suite/@v/v0.0.0-20261013211032-20ebdcce5008.zip",
                 "f109cb345b7851863532dc21356d9988b55575e5c213c72020db45cce16cbe71"),
    # What the standards say. That of commonmark and mustache comes with their tests.
    "toml-text": (RAW + "toml-lang/toml/8eae5e1c005bc5836098505f85a7aa06568999dd/toml.md",
                  "db2ee7bd0bd4145cf9621313f0cfaa42977bb17da7d176b09a1b866f2b8b5ffa"),
    "jsonschema-core": (RAW + "json-schema-org/json-schema-spec/601a66c8b0f25246bf0e1fb488c5b5f030a79b72/jsonschema-core.xml",
                        "94fe780e41c5230db71549786f57db9e24544828e23a4a94714545d9b41f1431"),
    "jsonschema-validation": (RAW + "json-schema-org/json-schema-spec/601a66c8b0f25246bf0e1fb488c5b5f030a79b72/jsonschema-validation.xml",
                              "dcba094c316c17922cb95cc36affc53b9d9521139bfd5a3afdd1cc810ab39773"),
    "jmespath-text": (RAW + "jmespath/jmespath.site/e7e6d36d7723cd212c58434ef56b64f97d170fd1/docs/specification.rst",
                      "f7b45c9d53998a1da53e86e8be9078ccc2b2c453c820470276d4ef5c19a1cc67"),
    "jsonpath-text": (RAW + "ietf-wg-jsonpath/draft-ietf-jsonpath-base/d6c8d7be0d7146e9db9b3db0d382ba53ede48a93/draft-ietf-jsonpath-base.md",
                      "05233e0831f5e16cbf9f996817a548121be223a6aad105eb05464ba921d21ea1"),
    "iregexp-text": (RAW + "ietf-wg-jsonpath/iregexp/edceaa5ea0c433bd3bdcbd1ddeb6a2d82d09cd25/draft-ietf-jsonpath-iregexp.md",
                     "72c7cb44c64b6bf0d125498c2e7a7c630cfbea435bc50a4c05f0df020c749148"),
    "iregexp-abnf": (RAW + "ietf-wg-jsonpath/iregexp/edceaa5ea0c433bd3bdcbd1ddeb6a2d82d09cd25/iregexp.abnf",
                     "9f213731546f3ca8ae4c6342a9c2e046118c83c9685b79944f4fa80236e62048"),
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
