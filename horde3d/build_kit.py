"""Builds the Horde3D kit InsanePrime's model checker uses, from the official Horde3D release source:

    python horde3d/build_kit.py --out DIR [--source CHECKOUT] [--zip]

It clones Horde3D at the pinned release tag and commit (or uses --source, which must be at that commit), builds
the engine, ColladaConv and h3dcheck with CMake (C++14), plus h3dkit (both of them as one library that Python
loads, for Windows computers whose Smart App Control blocks the unsigned programs), installs them with Horde3D's pipelines and shaders into
DIR/horde3d, and with --zip also writes DIR/horde3d-kit-<platform>.zip and its SHA-256 next to it."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = "https://github.com/horde3d/Horde3D.git"
TAG = "v2.1.0"
COMMIT = "8c1e91f220ad431db335b0562055d1f964e24c45"
CHECKER = Path(__file__).resolve().parent / "checker"
PLATFORM = "win-x64" if sys.platform == "win32" else f"{sys.platform}-x64"


def sh(*cmd: str, cwd: Path | None = None) -> str:
    print("+", " ".join(cmd), flush=True)
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"{cmd[0]} failed ({r.returncode}):\n{(r.stdout + r.stderr)[-4000:]}")
    return r.stdout.strip()


def source(out: Path, given: str) -> Path:
    src = Path(given).resolve() if given else out / "src"
    if not given and not (src / ".git").is_dir():
        sh("git", "clone", "--depth", "1", "--branch", TAG, REPO, str(src))
    head = sh("git", "-C", str(src), "rev-parse", "HEAD")
    if head != COMMIT:
        sys.exit(f"Horde3D at {src} is {head}, not {TAG} ({COMMIT})")
    return src


def build(out: Path, src: Path) -> Path:
    kit, work = out / "horde3d", out / "build"
    shutil.rmtree(kit, ignore_errors=True)
    sh("cmake", "-S", str(CHECKER), "-B", str(work), f"-DHORDE3D_SOURCE={src}", "-DCMAKE_BUILD_TYPE=Release",
       f"-DCMAKE_INSTALL_PREFIX={kit}")
    sh("cmake", "--build", str(work), "--config", "Release", "--parallel")
    sh("cmake", "--install", str(work), "--config", "Release")
    for extra in ("include", "lib"):  # Horde3D's own SDK install; the checker doesn't need it
        shutil.rmtree(kit / extra, ignore_errors=True)
    exe = ".exe" if sys.platform == "win32" else ""
    lib = "h3dkit.dll" if sys.platform == "win32" else "h3dkit.so"
    missing = [n for n in (f"h3dcheck{exe}", f"ColladaConv{exe}", lib, "Content/pipelines/forward.pipeline.xml",
                           "Content/shaders/model.shader", "HORDE3D-LICENSE.txt") if not (kit / n).is_file()]
    if missing:
        sys.exit(f"the kit is missing {', '.join(missing)}")
    (kit / "kit.json").write_text(json.dumps({"horde3d": TAG, "commit": COMMIT, "platform": PLATFORM}, indent=1))
    return kit


def pack(out: Path, kit: Path) -> Path:
    z = out / f"horde3d-kit-{PLATFORM}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        for p in sorted(kit.rglob("*")):
            if p.is_file():
                f.write(p, p.relative_to(kit).as_posix())
    digest = hashlib.sha256(z.read_bytes()).hexdigest()
    Path(f"{z}.sha256").write_text(f"{digest}  {z.name}\n")
    return z


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--source", default="")
    ap.add_argument("--zip", action="store_true")
    a = ap.parse_args()
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    kit = build(out, source(out, a.source))
    print(f"kit: {kit}")
    if a.zip:
        print(f"zip: {pack(out, kit)}")
    gh = os.environ.get("GITHUB_ENV")
    if gh:
        with open(gh, "a", encoding="utf-8") as f:
            f.write(f"HORDE3D_KIT={kit}\n")


if __name__ == "__main__":
    main()
