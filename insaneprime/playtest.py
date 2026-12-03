"""Play-test reports: InsanePrime plays the game by itself in Godot 4.8 without a window. It loads the main scene,
walks the player forward, right, back and left and jumps (the template's input actions), and records frame times,
how far the player moved, whether it fell, and every script error Godot printed. Each report is kept in
notes/playtests/ and compared with the last one, so a new error, a fixed error or a slowdown shows up at once.

Headless Godot doesn't draw, so frame times measure the game's own work (scripts, physics), not the graphics card."""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from insaneprime.apps.proc import run as run_app
from insaneprime.workspace import GameProject, InsanePrimeError, log_activity, notes_path

MARK = "INSANEPRIME_PLAYTEST:"
RUNNER = ".insaneprime_playtest.gd"
FPS = 60
MIN_S, MAX_S = 2, 120
ACTIONS = ("move_forward", "move_right", "move_back", "move_left")
KEEP = 50
SLOWER = 1.5  # average frame time this many times the last report's, and at least SLOWER_MS more, is a slowdown
SLOWER_MS = 2.0
STUCK_M = 0.5
FELL_Y = -10.0
# Godot starts its own error lines with these; anything the game prints itself is left alone.
ERROR_LINE = re.compile(r"^(?:USER )?(?:SCRIPT )?ERROR:|^Parse Error|^Failed loading resource")
NOISE = re.compile(r"Couldn't load file '.*\.uid'|no project\.binary|Failed to read the root certificate|"
                   r"ERROR: Condition \"!is_inside_tree\(\)\".*? is true")

SCRIPT = """extends SceneTree
# Written by InsanePrime for one play-test, then deleted.

const TOTAL := __FRAMES__
const ACTIONS := __ACTIONS__
var frame := 0
var last := 0
var times := []
var player: Node3D = null
var start := Vector3.ZERO
var lowest := 1.0e9
var highest := -1.0e9
var farthest := 0.0
var nodes := 0
var pressed := ""
var finished := false

func _find_player(n: Node) -> Node3D:
\tif n is CharacterBody3D:
\t\treturn n
\tfor c in n.get_children():
\t\tvar p := _find_player(c)
\t\tif p != null:
\t\t\treturn p
\treturn null

func _finish(report: Dictionary) -> void:
\tif finished:
\t\treturn
\tfinished = true
\tif pressed != "":
\t\tInput.action_release(pressed)
\tprint("__MARK__", JSON.stringify(report))
\tquit(0)

func _initialize() -> void:
\tvar path: String = ProjectSettings.get_setting("application/run/main_scene", "")
\tif path == "":
\t\t_finish({"loaded": false, "error": "the game has no main scene"})
\t\treturn
\tvar packed = load(path)
\tif packed == null:
\t\t_finish({"loaded": false, "error": "the main scene " + path + " didn't load"})
\t\treturn
\tvar scene: Node = packed.instantiate()
\troot.add_child(scene)
\tcurrent_scene = scene
\tnodes = scene.find_children("*", "", true, false).size() + 1
\tplayer = _find_player(scene)
\tif player != null:
\t\tstart = player.global_position
\tlast = Time.get_ticks_usec()

func _drive() -> void:
\tvar have := []
\tfor a in ACTIONS:
\t\tif InputMap.has_action(a):
\t\t\thave.append(a)
\tif have.is_empty():
\t\treturn
\tvar segment := int(max(1, TOTAL / have.size()))
\tvar want: String = have[min(have.size() - 1, frame / segment)]
\tif want != pressed:
\t\tif pressed != "":
\t\t\tInput.action_release(pressed)
\t\tInput.action_press(want)
\t\tpressed = want
\tif InputMap.has_action("jump"):
\t\tif frame % segment == segment / 2:
\t\t\tInput.action_press("jump")
\t\telif frame % segment == segment / 2 + 2:
\t\t\tInput.action_release("jump")

func _process(_delta: float) -> bool:
\tif finished:
\t\treturn true
\tvar now := Time.get_ticks_usec()
\tif frame > 0:
\t\ttimes.append((now - last) / 1000.0)
\tlast = now
\tframe += 1
\t_drive()
\tif player != null and is_instance_valid(player):
\t\tvar p := player.global_position
\t\tlowest = min(lowest, p.y)
\t\thighest = max(highest, p.y)
\t\tfarthest = max(farthest, Vector2(p.x - start.x, p.z - start.z).length())
\tif frame >= TOTAL:
\t\tvar missing := []
\t\tfor a in ACTIONS + ["jump"]:
\t\t\tif not InputMap.has_action(a):
\t\t\t\tmissing.append(a)
\t\t_finish({"loaded": true, "scene": current_scene.scene_file_path, "frames": frame, "frame_ms": times,
\t\t\t"nodes": nodes, "player": player != null and is_instance_valid(player),
\t\t\t"player_name": str(player.name) if player != null and is_instance_valid(player) else "",
\t\t\t"start_y": start.y, "lowest_y": lowest if player != null else 0.0,
\t\t\t"highest_y": highest if player != null else 0.0, "moved_m": farthest, "missing_actions": missing})
\t\treturn true
\treturn false
"""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def script(frames: int) -> str:
    return (SCRIPT.replace("__FRAMES__", str(int(frames))).replace("__MARK__", MARK)
            .replace("__ACTIONS__", json.dumps(list(ACTIONS))))


def _folder(project: GameProject) -> Path:
    return notes_path(project.root, "playtests")


def problems_in(text: str) -> list[str]:
    out = []
    for ln in text.splitlines():
        ln = ln.strip()
        if ln and ERROR_LINE.search(ln) and not NOISE.search(ln) and ln not in out:
            out.append(ln[:400])
    return out[:40]


def _stats(times: list) -> dict:
    t = sorted(float(x) for x in times if isinstance(x, (int, float)) and x >= 0)
    if not t:
        return {"avg": None, "p95": None, "max": None}
    return {"avg": round(sum(t) / len(t), 3), "p95": round(t[min(len(t) - 1, math.ceil(len(t) * 0.95) - 1)], 3),
            "max": round(t[-1], 3)}


def build_report(raw: Optional[dict], output: str, exit_code: int, seconds: int) -> dict:
    """Turns what the runner printed into a report with a plain list of what's wrong."""
    errors = problems_in(output)
    raw = raw or {}
    issues: list[str] = []
    if not raw:
        issues.append("Godot stopped before the play-test finished" + (f" (exit code {exit_code})" if exit_code else ""))
    elif not raw.get("loaded"):
        issues.append(raw.get("error") or "the main scene didn't load")
    elif exit_code:
        issues.append(f"Godot exited with code {exit_code} after the play-test")
    frames = _stats(raw.get("frame_ms") or [])
    player = bool(raw.get("player"))
    moved = round(float(raw.get("moved_m") or 0.0), 3)
    fell = player and float(raw.get("lowest_y") or 0.0) < FELL_Y
    jumped = player and float(raw.get("highest_y") or 0.0) - float(raw.get("start_y") or 0.0) > 0.3
    missing = [a for a in raw.get("missing_actions") or [] if isinstance(a, str)]
    if raw.get("loaded"):
        if not player:
            issues.append("there's no player (a CharacterBody3D) in the main scene to walk around")
        elif missing and len(missing) >= len(ACTIONS):
            issues.append("the game has none of the walking actions (" + ", ".join(ACTIONS) + ")")
        elif moved < STUCK_M:
            issues.append(f"the player didn't move when walked (only {moved} m)")
        if fell:
            issues.append(f"the player fell below {FELL_Y:g} m")
    issues += [f"Godot printed: {e}" for e in errors]
    return {"schemaVersion": 1, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "seconds": seconds, "frames": int(raw.get("frames") or 0), "loaded": bool(raw.get("loaded")),
            "scene": raw.get("scene") or "", "nodes": int(raw.get("nodes") or 0), "frame_ms": frames,
            "player": {"found": player, "name": raw.get("player_name") or "", "moved_m": moved, "jumped": bool(jumped),
                       "fell": bool(fell)},
            "missing_actions": missing, "errors": errors, "issues": issues, "ok": not issues, "exit": exit_code}


def compare(report: dict, previous: Optional[dict]) -> dict:
    if not previous:
        return {"first": True, "new_errors": report["errors"], "fixed_errors": [], "slower": False,
                "summary": "first play-test of this game"}
    before, now = set(previous.get("errors") or []), set(report["errors"])
    new = sorted(now - before)
    fixed = sorted(before - now) if report.get("loaded") else []  # a run that never got going fixed nothing
    a, b = (previous.get("frame_ms") or {}).get("avg"), report["frame_ms"]["avg"]
    slower = bool(a and b and b > a * SLOWER and b - a >= SLOWER_MS)
    was_ok = bool(previous.get("ok"))
    parts = []
    if new:
        parts.append(f"{len(new)} new error{'s' if len(new) != 1 else ''}")
    if fixed:
        parts.append(f"{len(fixed)} error{'s' if len(fixed) != 1 else ''} fixed")
    if slower:
        parts.append(f"slower: {b} ms a frame, was {a} ms")
    if report["ok"] and not was_ok:
        parts.append("it passes now")
    elif was_ok and not report["ok"]:
        parts.append("it passed last time and fails now")
    return {"first": False, "previous": previous.get("at"), "new_errors": new, "fixed_errors": fixed,
            "slower": slower, "summary": "; ".join(parts) or "same as last time"}


def reports(project: GameProject, limit: int = 10) -> list[dict]:
    folder = _folder(project)
    out = []
    for f in sorted(folder.glob("*.json"), reverse=True)[:max(1, int(limit))] if folder.is_dir() else ():
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            out.append({**data, "id": f.stem})
    return out


def latest(project: GameProject) -> Optional[dict]:
    got = reports(project, 1)
    return got[0] if got else None


def _save(project: GameProject, report: dict) -> str:
    folder = _folder(project)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = _now()
    tmp = folder / f"{stamp}.json.tmp"
    tmp.write_text(json.dumps(report, indent=2), encoding="utf-8")
    tmp.replace(folder / f"{stamp}.json")
    for old in sorted(folder.glob("*.json"))[:-KEEP]:
        old.unlink(missing_ok=True)
    return stamp


def play(project: GameProject, godot: str, seconds: int = 10, timeout: Optional[int] = None) -> dict:
    """Plays the game headless for `seconds` of game time and saves the report next to the earlier ones."""
    if not godot or not Path(godot).is_file():
        raise InsanePrimeError("Godot 4.8 isn't set up. Choose its program in InsanePrime first")
    seconds = max(MIN_S, min(MAX_S, int(seconds)))
    frames = seconds * FPS
    game = project.game_dir
    if not (game / "project.godot").is_file():
        raise InsanePrimeError(f"{project.name} has no Godot project in game/")
    runner = game / RUNNER
    previous = latest(project)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform.startswith("win") else 0
    try:
        runner.write_text(script(frames), encoding="utf-8")
        imported = run_app([godot, "--headless", "--path", str(game), "--import"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout or 300, creationflags=flags)
        done = run_app([godot, "--headless", "--path", str(game), "--fixed-fps", str(FPS),
                        "--quit-after", str(frames + FPS * 5), "-s", f"res://{RUNNER}"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=timeout or seconds * 6 + 120,
                       creationflags=flags)
    except subprocess.TimeoutExpired as exc:
        log_activity(project.root, "playtest", False, "Godot didn't finish the play-test in time")
        raise InsanePrimeError("Godot didn't finish the play-test in time") from exc
    except OSError as exc:
        raise InsanePrimeError(f"Godot couldn't be started: {exc}") from exc
    finally:
        runner.unlink(missing_ok=True)
        runner.with_name(RUNNER + ".uid").unlink(missing_ok=True)
    output = f"{done.stdout}\n{done.stderr}"
    raw = None
    for ln in done.stdout.splitlines():
        if ln.startswith(MARK):
            try:
                raw = json.loads(ln[len(MARK):])
            except ValueError:
                raw = None
    import_errors = [e for e in problems_in(f"{imported.stdout}\n{imported.stderr}")
                     if "Error importing" in e or "Failed to import" in e]
    report = build_report(raw, "\n".join(ln for ln in output.splitlines() if not ln.startswith(MARK)), done.returncode,
                          seconds)
    if imported.returncode and not import_errors:
        import_errors = [f"Godot's import exited with code {imported.returncode}"]
    if import_errors:
        report["errors"] = import_errors + [e for e in report["errors"] if e not in import_errors]
        report["issues"] += [f"import: {e}" for e in import_errors]
        report["ok"] = False
    report["compared"] = compare(report, previous)
    report["id"] = _save(project, {k: v for k, v in report.items() if k != "id"})
    log_activity(project.root, "playtest", report["ok"],
                 ("passed" if report["ok"] else f"{len(report['issues'])} problems") + f"; {report['compared']['summary']}")
    return report
