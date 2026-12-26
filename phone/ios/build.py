"""Build the iPhone app: python phone/ios/build.py [where to put it]. Needs a Mac with Xcode 16 or later.

The file isn't signed. An iPhone only opens apps that are, so a tool such as Sideloadly or AltStore signs it with your own Apple
account while installing it. See the README.
"""

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "agentos.ipa").resolve()
    version = re.search(r'"(.+)"', (HERE.parents[1] / "agentos" / "__init__.py").read_text())[1]
    with tempfile.TemporaryDirectory() as tmp:
        if subprocess.run(["xcodebuild", "-quiet", "-project", HERE / "AgentOS.xcodeproj", "-target", "AgentOS", "-configuration", "Release", "-sdk", "iphoneos",
                           f"SYMROOT={tmp}/out", f"OBJROOT={tmp}/work", f"MARKETING_VERSION={version}", "CODE_SIGNING_ALLOWED=NO"]).returncode:
            sys.exit("xcodebuild failed")
        app = Path(tmp) / "ipa" / "Payload" / "AgentOS.app"
        shutil.copytree(Path(tmp) / "out" / "Release-iphoneos" / "AgentOS.app", app, symlinks=True)
        shutil.make_archive(str(Path(tmp) / "app"), "zip", Path(tmp) / "ipa")
        shutil.move(Path(tmp) / "app.zip", out)
    print(f"{out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
