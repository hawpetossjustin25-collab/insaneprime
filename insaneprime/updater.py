"""Automatic updates for an installed InsanePrime (like Lil Puppa's): in the background it finds the newest preview
(updates.check), downloads its package from GitHub, checks the SHA-256 from the release's manifest, unpacks it into
app.next.tmp, installs what its requirements need, runs the new copy's full test suite there, and only then marks it
staged. The launcher (launcher.py) puts it in place at the next start and rolls back if it doesn't start properly.
The running program is never replaced, and games, settings and keys (outside app) are never touched."""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path, PurePosixPath
from typing import Callable, Optional

from insaneprime import launcher, updates

MAX_PACKAGE = 300 << 20
MAX_FILES = 20_000
TEST_TIMEOUT_S = 3600
LOCK = "updating.lock"
LOCK_STALE_S = 3 * 3600

Run = Callable[[list, Path, int], tuple[int, str]]  # command, cwd, timeout -> exit, last output


def run(cmd: list, cwd: Path, timeout: int) -> tuple[int, str]:
    flags = 0
    if os.name == "nt":
        flags = subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, errors="replace", timeout=timeout,
                           creationflags=flags)
        return p.returncode, (p.stdout + p.stderr)[-4000:]
    except subprocess.TimeoutExpired:
        return 124, f"stopped after {timeout} s"
    except OSError as exc:
        return 127, str(exc)


def console_python() -> str:
    exe = Path(sys.executable)
    alt = exe.with_name("python.exe")
    return str(alt if os.name == "nt" and exe.name.lower() == "pythonw.exe" and alt.exists() else exe)


def install_root(app_dir: Path) -> Optional[Path]:
    """%LOCALAPPDATA%\\InsanePrimeStudio when this runs from its app folder (installed by the installer), else None."""
    app_dir = Path(app_dir)
    if app_dir.name == "app" and (app_dir / "version.json").is_file() and (app_dir.parent / "launcher.pyw").is_file():
        return app_dir.parent
    return None


def unpack(package: bytes, dest: Path) -> None:
    """The package's one top folder becomes dest. Absolute paths, '..', links and oversized archives are refused."""
    try:
        z = zipfile.ZipFile(io.BytesIO(package))
    except zipfile.BadZipFile as exc:
        raise updates.UpdateError(f"the package isn't a zip ({exc})") from None
    infos = z.infolist()
    if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > 4 * MAX_PACKAGE:
        raise updates.UpdateError("the package is too big")
    tops = set()
    for i in infos:
        p = PurePosixPath(i.filename)
        if p.is_absolute() or ".." in p.parts or "\\" in i.filename or ":" in i.filename:
            raise updates.UpdateError(f"the package has an unsafe path {i.filename!r}")
        if (i.external_attr >> 16) & 0o170000 == 0o120000:
            raise updates.UpdateError(f"the package has a link {i.filename!r}")
        tops.add(p.parts[0])
    if len(tops) != 1:
        raise updates.UpdateError("the package must hold exactly one top folder")
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    for i in infos:
        rel = PurePosixPath(i.filename).parts[1:]
        if not rel:
            continue
        target = dest.joinpath(*rel)
        if i.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with z.open(i) as src, open(target, "wb") as out:
            shutil.copyfileobj(src, out)
    if not (dest / "insaneprime" / "__main__.py").is_file():
        raise updates.UpdateError("the package has no insaneprime program in it")


class Updater:
    def __init__(self, root: Path, home: Path, installed: Optional[str], get: updates.Fetch = updates.fetch,
                 runner: Run = run, python: str = "", clock: Callable[[], float] = time.time):
        self.root, self.home, self.installed = Path(root), Path(home), installed
        self.get, self.runner, self.python, self.clock = get, runner, python or console_python(), clock

    def status(self) -> dict:
        return launcher.read_state(self.root)

    def _set(self, **state) -> dict:
        launcher.write_state(self.root, state)
        return state

    def _lock(self) -> bool:
        lock = self.root / LOCK
        try:
            if lock.exists() and self.clock() - lock.stat().st_mtime > LOCK_STALE_S:
                lock.unlink()
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True

    def step(self) -> dict:
        """One background round: check, and if a newer preview is out, download, verify, test and stage it."""
        if (self.root / "installing.lock").exists():
            return {"state": "busy", "note": "the installer is running"}
        if not self._lock():
            return {"state": "busy", "note": "another update round is running"}
        try:
            return self._step()
        finally:
            (self.root / LOCK).unlink(missing_ok=True)

    def _step(self) -> dict:
        prev = self.status()
        if prev.get("state") == "trial":
            return prev  # the last update hasn't confirmed a good start yet
        found = updates.check(self.home, self.installed, get=self.get)
        if not found.get("ok"):
            return {**prev, "checked": found}
        latest = found.get("latest") or {}
        bad = list(prev.get("bad", []))
        if not found.get("update_available"):
            return {**prev, "checked": found}
        commit = latest["commit"]
        if commit in bad:
            return {**prev, "checked": found, "note": f"{commit[:12]} failed here before; waiting for a newer one"}
        if prev.get("state") == "staged" and prev.get("commit") == commit and (self.root / "app.next").is_dir():
            return prev
        base = {"commit": commit, "tag": latest["tag"], "version": latest.get("version"),
                "previous": self.installed, "bad": bad}
        tmp = self.root / "app.next.tmp"
        try:
            pkg = self._download(found)
            unpack(pkg, tmp)
            self._requirements(tmp)
            code, out = self.runner([self.python, "-m", "pytest", "-q", "-p", "no:cacheprovider"], tmp,
                                    TEST_TIMEOUT_S)
            if code != 0:
                raise updates.UpdateError(f"the new version's tests failed on this computer (exit {code}): "
                                          f"{out.strip().splitlines()[-1] if out.strip() else ''}")
            summary = out.strip().splitlines()[-1] if out.strip() else ""
            (tmp / "version.json").write_text(json.dumps({
                "commit": commit, "channel": "preview", "installed_at": int(self.clock()),
                "tests": {"ran": True, "exit": 0, "summary": summary}}, indent=2), encoding="utf-8")
            shutil.rmtree(self.root / "app.next", ignore_errors=True)
            os.replace(tmp, self.root / "app.next")
            return self._set(state="staged", **base, tests=summary, at=int(self.clock()))
        except (updates.UpdateError, OSError) as exc:
            shutil.rmtree(tmp, ignore_errors=True)
            bad = sorted({*bad, commit})
            if prev.get("state") == "staged" and (self.root / "app.next").is_dir():
                # an older tested update is still waiting: keep it, just note the newer one failed
                return self._set(**{**prev, "bad": bad, "newer_failed": {"commit": commit, "error": str(exc)}})
            return self._set(state="failed", **{**base, "bad": bad}, error=str(exc), at=int(self.clock()))

    def _download(self, found: dict) -> bytes:
        latest = found["latest"]
        status, body, final = self.get(updates._https(self._asset_url(latest), updates.ASSET_HOSTS))
        updates._https(final, updates.ASSET_HOSTS)
        if status != 200:
            raise updates.UpdateError(f"GitHub answered {status} for the package")
        if len(body) > MAX_PACKAGE:
            raise updates.UpdateError("the package is too big")
        digest = hashlib.sha256(body).hexdigest()
        if digest != latest["sha256"]:
            raise updates.UpdateError(f"the package's SHA-256 is {digest[:16]}..., not the "
                                      f"{latest['sha256'][:16]}... its manifest promises; it was thrown away")
        return body

    def _asset_url(self, latest: dict) -> str:
        return latest.get("package_url") or (f"https://github.com/{updates.REPO}/releases/download/"
                                             f"{latest['tag']}/{latest['package']}")

    def _requirements(self, new: Path) -> None:
        names = ("requirements.txt", "requirements-dev.txt")  # dev: the tests that gate the update need pytest
        req = new / "requirements-dev.txt"
        if not req.is_file() or all(_requirement_lines(self.root / "app" / n) == _requirement_lines(new / n) is not None
                                    for n in names):
            return
        code, out = self.runner([self.python, "-m", "pip", "install", "--user", "--quiet",
                                 "--disable-pip-version-check", "-r", str(req)], new, 1800)
        if code != 0:
            raise updates.UpdateError(f"installing the new version's requirements failed: {out[-300:]}")


def _requirement_lines(path: Path) -> Optional[list[str]]:
    """What a requirements file asks for, ignoring line endings (a Windows checkout writes CRLF, the release zip
    has LF), blank lines and comments. None if it's missing."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return None
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]
