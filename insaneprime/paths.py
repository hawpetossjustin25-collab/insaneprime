"""Where InsanePrime keeps things on this computer. Settings and the control key are per Windows user in
%LOCALAPPDATA%\\InsanePrime; games default to OneDrive Documents\\InsanePrime Games; Jarvis Book Writer's data is
read from %LOCALAPPDATA%\\JarvisBooks and its book copies from OneDrive Documents\\Jarvis Books."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional


def _local_data(name: str, linux: str) -> Path:
    if sys.platform.startswith("win"):
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / name
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / linux


def home() -> Path:
    override = os.environ.get("INSANEPRIME_HOME")
    root = Path(override) if override else _local_data("InsanePrime", "insaneprime")
    root.mkdir(parents=True, exist_ok=True)
    return root


def documents() -> Path:
    onedrive = os.environ.get("OneDrive") or os.environ.get("OneDriveConsumer")
    return Path(onedrive) / "Documents" if onedrive and Path(onedrive).exists() else Path.home() / "Documents"


def games_dir() -> Path:
    override = os.environ.get("INSANEPRIME_GAMES")
    return Path(override) if override else documents() / "InsanePrime Games"


def jarvis_home() -> Path:
    override = os.environ.get("JARVIS_BOOKS_HOME")
    return Path(override) if override else _local_data("JarvisBooks", "jarvis-books")


def books_dir() -> Path:
    override = os.environ.get("JARVIS_BOOKS_MIRROR")
    return Path(override) if override else documents() / "Jarvis Books"


def app_root() -> Path:
    return Path(__file__).resolve().parent.parent


def installed_commit(root: Optional[Path] = None, run: Callable = subprocess.run) -> Optional[str]:
    """The commit that is installed: version.json written by the installer, else the git checkout this runs from."""
    root = Path(root) if root else app_root()
    meta = root / "version.json"
    if meta.is_file():
        try:
            commit = str(json.loads(meta.read_text(encoding="utf-8-sig"))["commit"]).strip().lower()
            if re.fullmatch(r"[0-9a-f]{7,40}", commit):
                return commit
        except (ValueError, KeyError, OSError, TypeError):
            pass
    if (root / ".git").exists():
        try:
            out = run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None
        commit = out.stdout.strip().lower()
        if out.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", commit):
            return commit
    return None


def private_file(path: Path, text: str) -> None:
    """Writes a key file only this user can read (atomic replace)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
