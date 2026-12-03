"""The InsanePrime launcher (standard library only). The installer copies this file to
%LOCALAPPDATA%\\InsanePrimeStudio\\launcher.pyw and the desktop icon runs it. Before starting InsanePrime it puts a
staged, tested update in place (app -> app.old, app.next -> app), runs the new copy's self-check, and goes back to
app.old when the self-check fails or the new copy didn't confirm a good start twice in a row. Games, settings and
keys live outside app and are never touched."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

STATE = "update-state.json"
TRIAL_STARTS = 2
SELF_CHECK_S = 180
LOG = "launcher.log"
_discard_lock = threading.Lock()

Run = Callable[[list, Path, int], int]  # command, cwd, timeout -> exit code


def read_state(root: Path) -> dict:
    try:
        s = json.loads((Path(root) / STATE).read_text(encoding="utf-8-sig"))  # PowerShell writes a BOM
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(root: Path, state: dict) -> None:
    p = Path(root) / STATE
    tmp = p.with_name(f"{STATE}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")  # unique: two threads may write
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def note(root: Path, text: str) -> None:
    try:
        with open(Path(root) / LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
    except OSError:
        pass


def _python(gui: bool) -> str:
    exe = Path(sys.executable)
    want = exe.with_name("pythonw.exe" if gui else "python.exe") if os.name == "nt" else exe
    return str(want if want.exists() else exe)


def self_check(cmd_dir: Path, timeout: int = SELF_CHECK_S) -> int:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    try:
        return subprocess.run([_python(False), "-m", "insaneprime", "--self-check"], cwd=cmd_dir, env=env,
                              timeout=timeout, capture_output=True, creationflags=flags).returncode
    except (OSError, subprocess.SubprocessError):
        return 1


def roll_back(root: Path, state: dict, why: str) -> bool:
    root = Path(root)
    app, old, bad = root / "app", root / "app.old", root / "app.bad"
    if not old.is_dir():
        note(root, f"can't roll back ({why}): no app.old")
        return False
    shutil.rmtree(bad, ignore_errors=True)
    try:
        if app.exists():
            os.replace(app, bad)
        os.replace(old, app)
    except OSError as exc:
        if not app.exists() and bad.exists():
            os.replace(bad, app)
        note(root, f"roll back failed: {exc}")
        return False
    _rejected(root, state, why)
    shutil.rmtree(bad, ignore_errors=True)
    return True


def _rejected(root: Path, state: dict, why: str) -> None:
    """The trial version is out: never confirm it and never fetch that commit again."""
    failed = state.get("commit")
    write_state(root, {"state": "rolled_back", "commit": state.get("previous"), "error": why,
                       "bad": sorted({*state.get("bad", []), *([failed] if failed else [])}), "at": int(time.time())})
    note(root, f"rolled back from {str(failed)[:12]}: {why}")


def _staged_commit(nxt: Path) -> Optional[str]:
    """The commit really in app.next (its version.json), which the state file can miss if staging was cut short."""
    try:
        commit = json.loads((nxt / "version.json").read_text(encoding="utf-8-sig")).get("commit")
    except (OSError, ValueError, AttributeError):
        return None
    return commit if isinstance(commit, str) and commit else None


def discard_staged(root: Path) -> bool:
    """Automatic updates were switched off: the waiting update is thrown away instead of going in at next start."""
    root = Path(root)
    with _discard_lock:  # the checkbox and a finishing update round can both get here
        state = read_state(root)
        if state.get("state") != "staged":
            return False
        shutil.rmtree(root / "app.next", ignore_errors=True)
        write_state(root, {**state, "state": "discarded", "at": int(time.time())})
    note(root, f"threw away the waiting update {str(state.get('commit'))[:12]}: automatic updates are off")
    return True


def prepare(root: Path, check: Callable[[Path], int] = self_check) -> str:
    """Puts a staged update in place or rolls a bad one back. Returns what happened (for the log and tests)."""
    root = Path(root)
    state = read_state(root)
    app, nxt, old = root / "app", root / "app.next", root / "app.old"
    if (root / "installing.lock").exists():
        return "installer running"
    if not app.exists() and old.is_dir():  # stopped between the two renames: the working copy is app.old
        os.replace(old, app)
        note(root, "put the previous version back after an interrupted update")
        if state.get("state") == "trial":  # it was a roll back that got cut short
            _rejected(root, state, "a roll back was interrupted")
            shutil.rmtree(root / "app.bad", ignore_errors=True)
            return "rolled back"
    if state.get("state") == "staged" and nxt.is_dir():
        shutil.rmtree(old, ignore_errors=True)
        try:
            os.replace(app, old)  # Windows refuses while InsanePrime is running from app: try again next start
        except OSError:
            return "busy"
        try:
            os.replace(nxt, app)
        except OSError as exc:
            os.replace(old, app)
            write_state(root, {**state, "state": "failed", "error": f"couldn't put the update in place: {exc}"})
            return "swap failed"
        state = {**state, "commit": _staged_commit(app) or state.get("commit"), "state": "trial", "starts": 0,
                 "at": int(time.time())}
        write_state(root, state)
        note(root, f"put {str(state.get('commit'))[:12]} in place")
        if check(app) != 0:
            roll_back(root, state, "the new version failed its self-check")
            return "rolled back"
        return "activated"
    if state.get("state") == "trial":
        starts = int(state.get("starts", 0)) + 1
        if starts > TRIAL_STARTS:
            roll_back(root, state, f"the new version didn't start properly {TRIAL_STARTS} times")
            return "rolled back"
        write_state(root, {**state, "starts": starts})
        return "trial"
    return "nothing"


def confirm(root: Path, app_dir: Path) -> bool:
    """Called by InsanePrime once it has run well: the trial update is kept and the launcher refreshed from it."""
    root = Path(root)
    state = read_state(root)
    if state.get("state") != "trial":
        return False
    write_state(root, {**state, "state": "ok", "confirmed": int(time.time())})
    shutil.rmtree(root / "app.old", ignore_errors=True)
    src = Path(app_dir) / "insaneprime" / "launcher.py"
    if src.is_file():
        tmp = root / "launcher.pyw.new"
        shutil.copyfile(src, tmp)
        os.replace(tmp, root / "launcher.pyw")
    note(root, f"{str(state.get('commit'))[:12]} started well and is kept")
    return True


def main(argv: Optional[list] = None) -> int:
    root = Path(__file__).resolve().parent
    try:
        note(root, "start: " + prepare(root))
    except Exception as exc:  # the program must still open
        note(root, f"update step failed: {exc!r}")
    app = root / "app"
    flags = getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen([_python(True), "-m", "insaneprime", *(sys.argv[1:] if argv is None else argv)], cwd=app,
                     creationflags=flags, close_fds=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
