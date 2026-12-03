"""Downloads the pinned official Godot build for CI, checks its SHA-512 and says where it is.

The RSI and CI runners have no Godot, so without this every real Godot test skips and a template that doesn't
even parse can ship. Usage: python scripts/install_godot.py --dest DIR [--github-env FILE]
"""
from __future__ import annotations

import argparse
import hashlib
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

VERSION = "4.8-beta5"
BASE = f"https://github.com/godotengine/godot-builds/releases/download/{VERSION}/"
# Archive, the program to run, and its SHA-512 from the release's SHA512-SUMS.txt. On Windows the console program
# is a small wrapper that starts the real Godot_v..._win64.exe beside it, so the whole archive is unpacked.
BUILDS = {
    "win32": (f"Godot_v{VERSION}_win64.exe.zip", f"Godot_v{VERSION}_win64_console.exe",
              "d80185a94140a494498ace26cb57b74452a3271e277773bf0fb511ade376df6b"
              "9fb43c17732f892d7a104f02a94f46adf8f00f8dbf4386a44945e461d74f4ba9"),
    "linux": (f"Godot_v{VERSION}_linux.x86_64.zip", f"Godot_v{VERSION}_linux.x86_64",
              "37f81c4e3d6c0a9d8ab5304dfe24d32cbd31590cb847b10530466276eb1dac33"
              "8cd653f8fe6005e1610906cd887ea804d875b85a63da10b3220085fad9ceab18"),
}


class ChecksumError(RuntimeError):
    pass


def build_for(platform: str = sys.platform) -> tuple[str, str, str]:
    key = "win32" if platform.startswith("win") else "linux" if platform.startswith("linux") else None
    if key is None:
        raise SystemExit(f"no pinned Godot build for {platform}")
    return BUILDS[key]


def unpack(data: bytes, sha512: str, member: str, dest: Path) -> Path:
    """Checks the archive against its pinned hash before anything is written, then extracts its programs
    (flat, into dest) and returns the one to run."""
    got = hashlib.sha512(data).hexdigest()
    if got != sha512:
        raise ChecksumError(f"Godot download has SHA-512 {got}, expected {sha512}")
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if member not in z.namelist():
            raise ChecksumError(f"{member} isn't in the Godot archive")
        for info in z.infolist():
            if info.is_dir():
                continue
            f = dest / Path(info.filename).name  # flat: no path in the archive can point outside dest
            f.write_bytes(z.read(info))
            f.chmod(0o755)
    return dest / Path(member).name


def install(dest: Path, fetch=None) -> Path:
    archive, member, sha512 = build_for()
    exe = dest / Path(member).name
    if exe.is_file():
        return exe
    fetch = fetch or (lambda url: urllib.request.urlopen(url, timeout=300).read())
    return unpack(fetch(BASE + archive), sha512, member, dest)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dest", type=Path, required=True)
    ap.add_argument("--github-env", type=Path, help="append INSANEPRIME_GODOT=<path> to this file")
    a = ap.parse_args(argv)
    exe = install(a.dest)
    print(f"Godot {VERSION}: {exe}")
    if a.github_env:
        # newline="\n": text mode on Windows would turn os.linesep into "\r\r\n" and leave a "\r" in the path.
        with open(a.github_env, "a", encoding="utf-8", newline="\n") as f:
            f.write(f"INSANEPRIME_GODOT={exe}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
