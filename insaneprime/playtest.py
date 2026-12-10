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
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Union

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
	if n is CharacterBody3D:
		return n
	for c in n.get_children():
		var p := _find_player(c)
		if p != null:
			return p
	return null

func _finish(report: Dictionary) -> void:
	if finished:
		return
	finished = true
	if pressed != "":
		Input.action_release(pressed)
	print("__MARK__", JSON.stringify(report))
	quit(0)

func _initialize() -> void:
	var path: String = ProjectSettings.get_setting("application/run/main_scene", "")
	if path == "":
		_finish({"loaded": false, "error": "the game has no main scene"})
		return
	var packed = load(path)
	if packed == null:
		_finish({"loaded": false, "error": "the main scene " + path + " didn't load"})
		return
	var scene: Node = packed.instantiate()
	root.add_child(scene)
	current_scene = scene
	nodes = scene.find_children("*", "", true, false).size() + 1
	player = _find_player(scene)
	if player != null:
		start = player.global_position
	last = Time.get_ticks_usec()

func _drive() -> void:
	var have := []
	for a in ACTIONS:
		if InputMap.has_action(a):
			have.append(a)
	if have.is_empty():
		return
	var segment := int(max(1, TOTAL / have.size()))
	var want: String = have[min(have.size() - 1, frame / segment)]
	if want != pressed:
		if pressed != "":
			Input.action_release(pressed)
		Input.action_press(want)
		pressed = want
	if InputMap.has_action("jump"):
		if frame % segment == segment / 2:
			Input.action_press("jump")
		elif frame % segment == segment / 2 + 2:
			Input.action_release("jump")

func _process(_delta: float) -> bool:
	if finished:
		return true
	var now := Time.get_ticks_usec()
	if frame > 0:
		times.append((now - last) / 1000.0)
	last = now
	frame += 1
	_drive()
	if player != null and is_instance_valid(player):
		var p := player.global_position
		lowest = min(lowest, p.y)
		highest = max(highest, p.y)
		farthest = max(farthest, Vector2(p.x - start.x, p.z - start.z).length())
	if frame >= TOTAL:
		var missing := []
		for a in ACTIONS + ["jump"]:
			if not InputMap.has_action(a):
				missing.append(a)
		_finish({"loaded": true, "scene": current_scene.scene_file_path, "frames": frame, "frame_ms": times,
			"nodes": nodes, "player": player != null and is_instance_valid(player),
			"player_name": str(player.name) if player != null and is_instance_valid(player) else "",
			"start_y": start.y, "lowest_y": lowest if player != null else 0.0,
			"highest_y": highest if player != null else 0.0, "moved_m": farthest, "missing_actions": missing})
		return true
	return false
"""


@dataclass
class PlaytestComparison:
    first: bool = False
    previous: Optional[str] = None
    new_errors: list[str] = field(default_factory=list)
    fixed_errors: list[str] = field(default_factory=list)
    slower: bool = False
    performance_delta: float = 0.0
    summary: str = ""

    @property
    def perf_delta(self) -> float:
        return self.performance_delta

    def to_dict(self) -> dict:
        return {
            "first": self.first,
            "previous": self.previous,
            "new_errors": self.new_errors,
            "fixed_errors": self.fixed_errors,
            "slower": self.slower,
            "performance_delta": self.performance_delta,
            "summary": self.summary,
        }

    def items(self):
        return self.to_dict().items()

    def keys(self):
        return self.to_dict().keys()

    def values(self):
        return self.to_dict().values()

    def __getitem__(self, key: str):
        if hasattr(self, key):
            return getattr(self, key)
        if key == "perf_delta":
            return self.performance_delta
        raise KeyError(key)

    def get(self, key: str, default=None):
        try:
            return self[key]
        except KeyError:
            return default


class PlaytestReport:
    def __init__(self, data: Optional[dict] = None, **kwargs):
        if data is None:
            data = kwargs
        else:
            data = dict(data)
            data.update(kwargs)
        self.data = data
        self.id = data.get("id", "")
        self.schema_version = data.get("schemaVersion", 1)
        self.at = data.get("at", "")
        self.seconds = data.get("seconds", 0)
        self.frames = data.get("frames", 0)
        self.loaded = data.get("loaded", False)
        self.scene = data.get("scene", "")
        self.nodes = data.get("nodes", 0)
        self.frame_ms = data.get("frame_ms") or {}
        self.player = data.get("player") or {}
        self.missing_actions = data.get("missing_actions") or []
        self.errors = data.get("errors") or []
        self.issues = data.get("issues") or []
        self.ok = data.get("ok", True)
        self.exit = data.get("exit", 0)
        self.compared = data.get("compared")

    def to_dict(self) -> dict:
        out = dict(self.data)
        out.update({
            "id": self.id,
            "schemaVersion": self.schema_version,
            "at": self.at,
            "seconds": self.seconds,
            "frames": self.frames,
            "loaded": self.loaded,
            "scene": self.scene,
            "nodes": self.nodes,
            "frame_ms": self.frame_ms,
            "player": self.player,
            "missing_actions": self.missing_actions,
            "errors": self.errors,
            "issues": self.issues,
            "ok": self.ok,
            "exit": self.exit,
        })
        if self.compared:
            out["compared"] = self.compared.to_dict() if isinstance(self.compared, PlaytestComparison) else self.compared
        return out

    def items(self):
        return self.to_dict().items()

    def keys(self):
        return self.to_dict().keys()

    def values(self):
        return self.to_dict().values()

    def __getitem__(self, key: str):
        return self.to_dict()[key]

    def get(self, key: str, default=None):
        return self.to_dict().get(key, default)

    def compare(self, previous: Optional[Union[PlaytestReport, dict]]) -> PlaytestComparison:
        return compare(self, previous)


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


def _normalize_error(err: str) -> str:
    """Normalizes an error message by stripping line numbers to handle line number shifts."""
    return re.sub(r':\d+|line \d+', ':<line>', str(err))


def compare(report: Union[dict, PlaytestReport], previous: Optional[Union[dict, PlaytestReport]]) -> PlaytestComparison:
    if isinstance(report, PlaytestReport):
        rep_errors = list(report.errors or [])
        rep_loaded = report.loaded
        rep_frame_ms = report.frame_ms or {}
        rep_ok = report.ok
    else:
        rep_errors = list(report.get("errors") or [])
        rep_loaded = report.get("loaded", False)
        rep_frame_ms = report.get("frame_ms") or {}
        rep_ok = report.get("ok", True)

    if not previous:
        return PlaytestComparison(
            first=True,
            previous=None,
            new_errors=list(rep_errors),
            fixed_errors=[],
            slower=False,
            performance_delta=0.0,
            summary="first play-test of this game",
        )

    if isinstance(previous, PlaytestReport):
        prev_errors = list(previous.errors or [])
        prev_at = previous.at
        prev_frame_ms = previous.frame_ms or {}
        was_ok = previous.ok
    else:
        prev_errors = list(previous.get("errors") or [])
        prev_at = previous.get("at", "")
        prev_frame_ms = previous.get("frame_ms") or {}
        was_ok = previous.get("ok", True)

    # Multiset matching based on normalized error strings so duplicate errors aren't dropped
    prev_used = [False] * len(prev_errors)
    prev_norms = [_normalize_error(e) for e in prev_errors]

    new_errors = []
    for err in rep_errors:
        norm = _normalize_error(err)
        matched = False
        for idx, p_norm in enumerate(prev_norms):
            if not prev_used[idx] and p_norm == norm:
                prev_used[idx] = True
                matched = True
                break
        if not matched:
            new_errors.append(err)

    fixed_errors = []
    if rep_loaded:
        for idx, used in enumerate(prev_used):
            if not used:
                fixed_errors.append(prev_errors[idx])

    a = (prev_frame_ms or {}).get("avg")
    b = (rep_frame_ms or {}).get("avg")

    if a and b and isinstance(a, (int, float)) and isinstance(b, (int, float)) and a > 0:
        performance_delta = round(((b - a) / a) * 100.0, 2)
    else:
        performance_delta = 0.0

    slower = bool(a and b and (performance_delta > 10.0 or (b > a * SLOWER and b - a >= SLOWER_MS)))

    parts = []
    if new_errors:
        parts.append(f"{len(new_errors)} new error{'s' if len(new_errors) != 1 else ''}")
    if fixed_errors:
        parts.append(f"{len(fixed_errors)} error{'s' if len(fixed_errors) != 1 else ''} fixed")
    if slower:
        parts.append(f"slower: {b} ms a frame, was {a} ms")
    elif performance_delta < 0:
        parts.append(f"{abs(performance_delta):g}% faster")
    elif performance_delta > 0:
        parts.append(f"{performance_delta:g}% slower")
    if rep_ok and not was_ok:
        parts.append("it passes now")
    elif was_ok and not rep_ok:
        parts.append("it passed last time and fails now")

    summary = "; ".join(parts) or "same as last time"

    return PlaytestComparison(
        first=False,
        previous=prev_at,
        new_errors=new_errors,
        fixed_errors=fixed_errors,
        slower=slower,
        performance_delta=performance_delta,
        summary=summary,
    )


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


def _save(project: GameProject, report: Union[dict, PlaytestReport]) -> str:
    folder = _folder(project)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = _now()
    tmp = folder / f"{stamp}.json.tmp"
    rep_dict = report.to_dict() if isinstance(report, PlaytestReport) else dict(report)
    save_data = {}
    for k, v in rep_dict.items():
        if isinstance(v, PlaytestComparison):
            save_data[k] = v.to_dict()
        elif isinstance(v, PlaytestReport):
            save_data[k] = v.to_dict()
        else:
            save_data[k] = v
    tmp.write_text(json.dumps(save_data, indent=2), encoding="utf-8")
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
