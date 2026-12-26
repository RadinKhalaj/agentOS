"""Build the Android app: python phone/build.py [where to put it]. Needs a JDK (17 or later) and the Android SDK (ANDROID_HOME).

Android only installs an update that is signed with the same key as before. Set ANDROID_KEYSTORE (a file) and
ANDROID_KEYSTORE_PASSWORD to sign with yours. Without them, a key is made once and kept in your home directory.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MIN, TARGET = "29", "34"  # Android 10 and later


def run(*argv, **kw):
    argv = [str(shutil.which(str(argv[0])) or argv[0]), *map(str, argv[1:])]
    if subprocess.run(argv, **kw).returncode:
        sys.exit(f"{Path(argv[0]).name} failed")


def newest(folder: Path, pattern: str) -> Path:
    found = sorted((p for p in folder.glob(pattern) if re.fullmatch(r"[\d.]+", p.name)), key=lambda p: [int(n) for n in p.name.split(".")])
    if not found:
        sys.exit(f"nothing like {pattern} in {folder}. Install it with Android's sdkmanager")
    return found[-1]


def tools() -> tuple[Path, Path]:
    sdk = Path(os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or sys.exit("set ANDROID_HOME to where the Android SDK is"))
    platform = sdk / "platforms" / f"android-{TARGET}" / "android.jar"
    if not platform.exists():
        sys.exit(f"install it first: sdkmanager \"platforms;android-{TARGET}\" \"build-tools;{TARGET}.0.0\"")
    return newest(sdk / "build-tools", "*"), platform


def dex(sources: list, out: Path, classpath: Path, build: Path) -> None:
    """Compile Java files to what Android runs, in the folder `out`."""
    with tempfile.TemporaryDirectory() as tmp:
        run("javac", "-encoding", "UTF-8", "--release", "17", "-Xlint:deprecation", "-cp", classpath, "-d", tmp, *sources)
        run("jar", "cf", Path(tmp) / "all.jar", "-C", tmp, ".")
        run("java", "-cp", build / "lib" / "d8.jar", "com.android.tools.r8.D8", "--release", "--min-api", MIN, "--lib", classpath,
            "--output", out, Path(tmp) / "all.jar")


def key() -> tuple[Path, str]:
    if os.environ.get("ANDROID_KEYSTORE"):
        return Path(os.environ["ANDROID_KEYSTORE"]), os.environ["ANDROID_KEYSTORE_PASSWORD"]
    mine = Path.home() / ".agentos-android.p12"
    if not mine.exists():
        run("keytool", "-genkeypair", "-keystore", mine, "-storetype", "PKCS12", "-storepass", "agentos", "-alias", "agentos", "-keyalg", "RSA",
            "-keysize", "3072", "-validity", "10000", "-dname", "CN=AgentOS")
        print(f"made a signing key: {mine}")
    return mine, "agentos"


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "agentos.apk").resolve()
    build, platform = tools()
    version = re.search(r'^version = "([\d.]+)"', (HERE.parent / "pyproject.toml").read_text(encoding="utf-8"), re.M)[1]
    code = sum(int(n) * 1000 ** i for i, n in enumerate(reversed(version.split("."))))
    exe = ".exe" if os.name == "nt" else ""
    main = HERE / "src" / "main"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        run(build / f"aapt2{exe}", "compile", "--dir", main / "res", "-o", tmp / "res.zip")
        run(build / f"aapt2{exe}", "link", "-o", tmp / "app.zip", "-I", platform, "--manifest", main / "AndroidManifest.xml", "--java", tmp / "gen",
            "--min-sdk-version", MIN, "--target-sdk-version", TARGET, "--version-code", code, "--version-name", version, tmp / "res.zip")
        dex([*sorted(main.glob("java/**/*.java")), *sorted((tmp / "gen").glob("**/*.java"))], tmp, platform, build)
        run("jar", "uf0", tmp / "app.zip", "-C", tmp, "classes.dex")
        run(build / f"zipalign{exe}", "-f", "4", tmp / "app.zip", tmp / "aligned.apk")
        store, password = key()
        run("java", "-jar", build / "lib" / "apksigner.jar", "sign", "--ks", store, "--ks-pass", "env:KEY_PASS", "--out", out, tmp / "aligned.apk",
            env={**os.environ, "KEY_PASS": password})
    print(f"{out} ({out.stat().st_size // 1024} KB), version {version}")


if __name__ == "__main__":
    main()
