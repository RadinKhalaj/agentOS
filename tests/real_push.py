"""Whether the real push services accept our signature. The phone is made up, so what they may say is that they don't know it: python tests/real_push.py"""
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agentos import push  # noqa: E402

key, bad = push.Key(), False
for site, path in (("https://fcm.googleapis.com", "/fcm/send/made-up"), ("https://web.push.apple.com", "/made-up"), ("https://updates.push.services.mozilla.com", "/wpush/v2/made-up")):
    for signed in (True, False):
        token = key.token(site, "https://example.com/") if signed else key.token(site, "https://example.com/")[:-6] + "AAAAAA"
        head = {"TTL": "60", "Authorization": f"vapid t={token}, k={key.public}", "User-Agent": "agentos"}
        try:
            with urllib.request.urlopen(urllib.request.Request(site + path, data=b"", headers=head, method="POST"), timeout=20) as r:
                code, said = r.status, ""
        except urllib.error.HTTPError as e:
            code, said = e.code, " ".join(e.read(300).decode("utf-8", "replace").split())
        except OSError as e:
            code, said = 0, str(e)
        print(site, "signed" if signed else "signed wrongly", code, said[:160], flush=True)
        bad |= signed and (code in (0, 401, 403))
sys.exit(bad)
