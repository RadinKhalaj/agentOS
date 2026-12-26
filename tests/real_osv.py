"""Ask the real osv.dev about versions with well-known holes. Needs an open network."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agentos import audit  # noqa: E402

old = [("npm", "lodash", "4.17.20"), ("PyPI", "Jinja2", "2.10"), ("crates.io", "smallvec", "0.6.9"), ("Go", "golang.org/x/text", "0.3.5"),
       ("RubyGems", "rack", "2.0.1"), ("Packagist", "guzzlehttp/psr7", "1.8.3")]
found = audit.lookup([*old, ("npm", "left-pad", "1.3.0")])
for package, holes in found.items():
    for v in holes:
        print(*package, v["level"], v["id"], "fixed in", v["fix"] or "nothing", "-", v["what"][:70])
for package in old:
    assert any(v["fix"] and v["level"] != "unknown" for v in found.get(package, [])), f"nothing useful about {package}"
assert ("npm", "left-pad", "1.3.0") not in found
print("osv.dev answers as expected")
