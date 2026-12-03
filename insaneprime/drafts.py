"""Reviewed changes to a game's text files (design docs, notes, scripts): Jarvis proposes, the author sees the
diff, and only an approved draft is written. A draft remembers the file's hash when it was made, so a file that
changed since is never overwritten, and the old version is kept in notes/backups first."""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import shutil
import tempfile
import time
import uuid
from typing import Optional
from pathlib import Path

from insaneprime.workspace import GameProject, InsanePrimeError, _now, log_activity, notes_path, safe_path

WRITABLE = ("design/", "notes/", "game/scripts/", "game/scenes/", "README.md")
TEXT = (".md", ".txt", ".json", ".gd", ".tscn", ".cfg")
MAX_CHARS = 200_000
DIFF_LINES = 120


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _drafts(project: GameProject) -> Path:
    return notes_path(project.root, "drafts")


def _lines(text: str) -> str:
    """Text with Windows line ends made plain, so a file saved in Notepad compares equal to the same words."""
    return text.replace("\r\n", "\n")


def _check(project: GameProject, rel: str) -> tuple[str, Path]:
    target = safe_path(project.root, rel)
    # Decide on where the path really leads (after .. and links), never on how it was spelled.
    rel = str(target.relative_to(project.root.resolve())).replace("\\", "/")
    if not rel.startswith(WRITABLE) or target.suffix.lower() not in TEXT:
        raise InsanePrimeError(f"Jarvis can change text files under {', '.join(WRITABLE)} ({rel} isn't one)")
    if "notes/drafts/" in rel or "notes/backups/" in rel or rel == "notes/activity.jsonl":
        raise InsanePrimeError(f"{rel} is kept by Jarvis himself")
    return rel, target


def propose(project: GameProject, rel: str, content: str, summary: str = "") -> dict:
    rel, target = _check(project, rel)
    from insaneprime import work
    item = work.require_build(project)  # a task's plan and second review come before its changes
    if len(content or "") > MAX_CHARS:
        raise InsanePrimeError(f"that's too long for one change ({len(content)} characters)")
    old = target.read_bytes() if target.is_file() else None
    old_text = old.decode("utf-8", errors="replace") if old is not None else ""
    if old is not None and _lines(old_text) == _lines(content or ""):
        raise InsanePrimeError(f"{rel} already says exactly that")
    diff = list(difflib.unified_diff(old_text.splitlines(), (content or "").splitlines(), f"a/{rel}", f"b/{rel}",
                                     lineterm=""))
    draft = {"id": uuid.uuid4().hex[:10], "at": _now(), "file": rel, "summary": (summary or "").strip()[:300],
             "expected_sha256": _sha(old) if old is not None else None, "content": content or "",
             "status": "proposed", "work_item": item, "written_ns": time.time_ns()}
    folder = _drafts(project)
    folder.mkdir(parents=True, exist_ok=True)
    _write_json(folder / f"{draft['id']}.json", json.dumps(draft, indent=2))
    log_activity(project.root, "propose_change", True, f"{rel}: {draft['summary']}", draft=draft["id"])
    shown = diff[:DIFF_LINES] + ([f"... {len(diff) - DIFF_LINES} more lines"] if len(diff) > DIFF_LINES else [])
    return {"draft": draft["id"], "file": rel, "new_file": old is None, "summary": draft["summary"],
            "diff": "\n".join(shown), "next": "show the author this change; insaneprime_apply_change saves it after a yes"}


def _write_json(path: Path, text: str) -> None:
    """Whole or not at all, so a reader (the window refreshing) never sees half a file."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def load(project: GameProject, draft_id: str) -> dict:
    if not (draft_id or "").isalnum():
        raise InsanePrimeError(f"no draft {draft_id!r}")
    f = _drafts(project) / f"{draft_id}.json"
    if not f.is_file():
        raise InsanePrimeError(f"no draft {draft_id!r} in {project.name}")
    return json.loads(f.read_text(encoding="utf-8"))


def pending(project: GameProject) -> list[dict]:
    folder = _drafts(project)
    out = []
    for f in folder.glob("*.json") if folder.is_dir() else ():
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            written = d.get("written_ns") or f.stat().st_mtime_ns  # file times can be a few ms coarse
        except (OSError, ValueError):  # a change being written right now, or a damaged file: not a reviewable change
            continue
        if d.get("status") == "proposed":
            out.append((d["at"], written, {k: d[k] for k in ("id", "at", "file", "summary")}))
    return [d for _, _, d in sorted(out, key=lambda x: (x[0], x[1]))]  # oldest first; ids are random


def _mark(project: GameProject, draft: dict, status: str) -> None:
    draft["status"] = status
    _write_json(_drafts(project) / f"{draft['id']}.json", json.dumps(draft, indent=2))


def apply(project: GameProject, draft_id: str) -> dict:
    draft = load(project, draft_id)
    if draft["status"] != "proposed":
        raise InsanePrimeError(f"draft {draft_id} was already {draft['status']}")
    rel, target = _check(project, draft["file"])
    now = target.read_bytes() if target.is_file() else None
    if (_sha(now) if now is not None else None) != draft["expected_sha256"]:
        _mark(project, draft, "stale")
        log_activity(project.root, "apply_change", False, f"{rel} changed since the draft", draft=draft_id)
        raise InsanePrimeError(f"{rel} changed since Jarvis wrote this draft, so it wasn't saved. Ask for a new one")
    backup = None
    if now is not None:
        backup = notes_path(project.root, "backups", f"{draft['at'].replace(':', '')}-{draft_id}", rel)
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, backup)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".jarvis-tmp")
    tmp.write_text(draft["content"], encoding="utf-8", newline="")  # exactly what the author saw in the diff
    tmp.replace(target)
    _mark(project, draft, "applied")
    log_activity(project.root, "apply_change", True, f"saved {rel}", draft=draft_id)
    return {"ok": True, "saved": rel, "backup": str(backup.relative_to(project.root)) if backup else None}


def undo(project: GameProject, draft_id: str, backup: Optional[str], review_again: bool = False) -> dict:
    """Puts back what a saved change replaced (its backup, or no file when the change made it).
    review_again puts the change back in the review list, e.g. when nothing could check it."""
    draft = load(project, draft_id)
    if draft["status"] != "applied":
        raise InsanePrimeError(f"draft {draft_id} is {draft['status']}, not saved, so there's nothing to put back")
    rel, target = _check(project, draft["file"])
    now = target.read_bytes() if target.is_file() else None
    if now is None or now != draft["content"].encode("utf-8"):
        raise InsanePrimeError(f"{rel} was changed again after it was saved, so the newer version is kept")
    if backup:
        src = (project.root / backup).resolve()
        if project.root.resolve() / "notes" / "backups" not in src.parents or not src.is_file():
            raise InsanePrimeError(f"the backup of {rel} isn't there, so it can't be put back")
        tmp = target.with_name(target.name + ".jarvis-tmp")
        shutil.copy2(src, tmp)
        tmp.replace(target)
    else:
        target.unlink(missing_ok=True)
    _mark(project, draft, "proposed" if review_again else "undone")
    log_activity(project.root, "undo_change", True, f"put back {rel}", draft=draft_id)
    return {"ok": True, "restored": rel}


def reject(project: GameProject, draft_id: str) -> dict:
    draft = load(project, draft_id)
    if draft["status"] != "proposed":
        raise InsanePrimeError(f"draft {draft_id} was already {draft['status']}")
    _mark(project, draft, "rejected")
    log_activity(project.root, "reject_change", True, draft["file"], draft=draft_id)
    return {"ok": True, "rejected": draft["file"]}


def add_task(project: GameProject, title: str, stage: str = "") -> dict:
    title = (title or "").strip()
    if not title:
        raise InsanePrimeError("say what the task is")
    f = notes_path(project.root, "tasks.json")
    data = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {"schemaVersion": 1, "tasks": []}
    task = {"id": len(data["tasks"]) + 1, "title": title[:200], "stage": (stage or "").strip()[:40], "done": False,
            "added": _now()}
    data["tasks"].append(task)
    _write_json(f, json.dumps(data, indent=2) + "\n")
    log_activity(project.root, "add_task", True, title[:200])
    return task


def tasks(project: GameProject) -> list[dict]:
    f = notes_path(project.root, "tasks.json")
    return json.loads(f.read_text(encoding="utf-8")).get("tasks", []) if f.is_file() else []


def propose_preview(target: Path, content: str, rel: str) -> str:
    """The diff a draft would make to the file as it is now."""
    old = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
    return "\n".join(difflib.unified_diff(old.splitlines(), content.splitlines(), f"a/{rel}", f"b/{rel}",
                                          lineterm=""))


def finish_task(project: GameProject, task_id: int) -> dict:
    f = notes_path(project.root, "tasks.json")
    data = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {"schemaVersion": 1, "tasks": []}
    task = next((t for t in data["tasks"] if t["id"] == int(task_id)), None)
    if task is None:
        raise InsanePrimeError(f"no task {task_id} in {project.name}")
    task["done"] = True
    task["finished"] = _now()
    _write_json(f, json.dumps(data, indent=2) + "\n")
    log_activity(project.root, "finish_task", True, task["title"])
    return task
