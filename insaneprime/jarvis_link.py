"""InsanePrime asks Jarvis Book Writer for writing and planning help through Jarvis's local NEXUS API
(127.0.0.1 only). Jarvis gives InsanePrime its own limited "game" key in JarvisBooks\\nexus_insaneprime.key, which can
only reach Jarvis's brain and Telegram. With Jarvis closed or not installed, every other part of InsanePrime still
works and this says Jarvis isn't connected. Nothing Jarvis writes is saved straight away: it becomes a reviewed
change (a diff the author saves or throws away)."""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

import requests

from insaneprime import drafts, safety
from insaneprime.paths import jarvis_home
from insaneprime.workspace import GameProject, InsanePrimeError, log_activity, safe_path

PORT = 8770
KEY_FILE = "nexus_insaneprime.key"  # NexusTokens.app_token("insaneprime", "game") in Jarvis
VERSION = "1.0"
WAIT_S = 180
MAX_EXISTING = 12000
WRITE_SYSTEM = ("You are Jarvis, helping the author make a 3D game in InsanePrime (Godot 4.8, Blender, Krita, "
                "Material Maker). Write the whole new content of the file you are asked for, in Markdown, ready to "
                "save. Keep what the author already wrote unless asked to change it. Don't wrap it in a code fence "
                "and don't add notes about what you did.")
DESIGN_EXT = (".md", ".txt")
GAME_EXT = (".gd", ".tscn")
GAME_DIRS = ("game/scripts/", "game/scenes/")
MAX_GAME_FILE = 40000
GAME_SYSTEM = ("You are Jarvis, changing one file of a Godot 4.8 game made in InsanePrime. Write the whole new content "
               "of the file, ready to save. .gd files are GDScript 2.0 for Godot 4 (tabs for indentation, typed "
               "variables, CharacterBody3D with velocity and move_and_slide(), @export and @onready). .tscn and .tres "
               "files are Godot 4 text resources (format=3). Keep everything the change doesn't need to touch: node "
               "names and paths, input action names, ext_resource ids and uids, and the insaneprime_bridge script. "
               "Don't wrap it in a code fence and don't add notes about what you did.")


class JarvisNotConnected(InsanePrimeError):
    pass


class JarvisLink:
    def __init__(self, home: Optional[Path] = None, port: int = PORT, post: Optional[Callable] = None,
                 get: Optional[Callable] = None):
        self.home = Path(home) if home else None
        self.port = port
        self._post = post or requests.post
        self._get = get or requests.get

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def _key(self) -> Optional[str]:
        try:
            key = ((self.home or jarvis_home()) / KEY_FILE).read_text(encoding="utf-8").strip()
        except OSError:
            return None
        return key or None

    def status(self) -> dict:
        key = self._key()
        if not key:
            return {"connected": False, "why": "Jarvis Book Writer hasn't given InsanePrime a key yet. Start Jarvis once "
                                               "(with its NEXUS API on) and it makes one."}
        try:
            r = self._get(f"{self.base}/v1/health", timeout=3)
            ok = r.status_code == 200
        except requests.RequestException:
            ok = False
        if not ok:
            return {"connected": False, "why": "Jarvis Book Writer isn't running, so Jarvis can't help right now."}
        try:
            brain = self._call(key, "brain", "status", {}, 10)
        except InsanePrimeError as exc:
            return {"connected": False, "why": str(exc)}
        return {"connected": True, "brain": brain}

    def _call(self, key: str, destination: str, operation: str, payload: dict, wait_s: float):
        rid = uuid.uuid4().hex
        body = {"version": VERSION, "request_id": rid, "correlation_id": rid, "source": "jarvis",  # NEXUS knows its own systems only; the key says who
               
                "destination": destination, "operation": operation, "payload": payload,
                "created_at": time.time(), "timeout_ms": int(wait_s * 1000)}
        try:
            r = self._post(f"{self.base}/v1/request", data=json.dumps(body), timeout=wait_s + 15,
                           headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        except requests.RequestException as exc:
            raise JarvisNotConnected(f"Jarvis Book Writer isn't answering: {exc.__class__.__name__}") from exc
        if r.status_code == 401:
            raise JarvisNotConnected("Jarvis refused InsanePrime's key. Restart Jarvis and it makes a new one.")
        try:
            data = r.json()
        except ValueError as exc:
            raise JarvisNotConnected(f"Jarvis answered with something that isn't JSON ({r.status_code})") from exc
        if data.get("status") != "success":
            err = data.get("error") or {}
            raise InsanePrimeError(f"Jarvis couldn't do it: {err.get('message') or err.get('code') or r.status_code}")
        results = data.get("results") or []
        return results[0] if results else {}

    def ask(self, prompt: str, purpose: str = "game_design", system: str = "", max_tokens: int = 1500) -> dict:
        key = self._key()
        if not key:
            raise JarvisNotConnected(self.status()["why"])
        out = self._call(key, "brain", "generate", {"prompt": prompt, "system": system, "purpose": purpose,
                                                    "max_tokens": max_tokens}, WAIT_S)
        text = (out.get("text") or "").strip()
        if not text:
            raise InsanePrimeError("Jarvis sent back an empty answer")
        return {"text": text, "model": out.get("model"), "brain": out.get("brain")}

    def write(self, project: GameProject, rel: str, goal: str) -> dict:
        """Jarvis writes a design document; the result is a reviewed change, never a saved file."""
        rel = (rel or "").replace("\\", "/").strip()
        if not rel.startswith("design/") or not rel.lower().endswith(DESIGN_EXT):
            raise InsanePrimeError("Jarvis writes design documents: a .md or .txt file under design/")
        return self._write(project, rel, goal, WRITE_SYSTEM, 3000, MAX_EXISTING)

    def write_game(self, project: GameProject, rel: str, goal: str) -> dict:
        """Jarvis changes one of the game's scripts, scenes or resources; also only ever a reviewed change."""
        rel = (rel or "").replace("\\", "/").strip()
        if not rel.startswith(GAME_DIRS) or not rel.lower().endswith(GAME_EXT):
            raise InsanePrimeError("Jarvis changes the game's scripts (game/scripts/*.gd) and scenes (game/scenes/*.tscn)")
        target = safe_path(project.root, rel)
        if target.is_file() and target.stat().st_size > MAX_GAME_FILE:
            raise InsanePrimeError(f"{rel} is too big for Jarvis to rewrite safely in one go; change it in Godot")
        files = sorted(str(f.relative_to(project.root)).replace("\\", "/") for f in project.game_dir.rglob("*")
                       if f.suffix.lower() in GAME_EXT and ".godot" not in f.parts)[:60]
        settings = safe_path(project.root, "game/project.godot")
        extra = (f"The game's files: {', '.join(files)}\n\n"
                 + (f"game/project.godot:\n{settings.read_text(encoding='utf-8', errors='replace')[:4000]}\n\n"
                    if settings.is_file() and rel != "game/project.godot" else ""))
        return self._write(project, rel, goal, GAME_SYSTEM, 8000, MAX_GAME_FILE, extra)

    def _write(self, project: GameProject, rel: str, goal: str, system: str, max_tokens: int, most: int,
               extra: str = "") -> dict:
        if not (goal or "").strip():
            raise InsanePrimeError("say what Jarvis should write")
        target = safe_path(project.root, rel)
        before = target.read_bytes() if target.is_file() else None
        existing = before.decode("utf-8", errors="replace")[:most] if before is not None else ""
        brief = safe_path(project.root, "design/brief.md")
        context = brief.read_text(encoding="utf-8", errors="replace")[:4000] if brief.is_file() and rel != "design/brief.md" else ""
        prompt = (f"Game: {project.name}\nFile: {rel}\nWhat the author wants: {goal.strip()}\n\n"
                  + (f"The game's brief:\n{context}\n\n" if context else "") + extra
                  + (f"What {rel} says now:\n{existing}\n" if existing else f"{rel} doesn't exist yet.\n"))
        try:
            answer = self.ask(prompt, "game_design", system, max_tokens)
        except InsanePrimeError as exc:
            log_activity(project.root, "ask_jarvis", False, f"{rel}: {exc}")
            raise
        now = target.read_bytes() if target.is_file() else None
        if now != before:  # Jarvis wrote from the old text; reviewing it would undo the author's edit
            log_activity(project.root, "ask_jarvis", False, f"{rel} changed while Jarvis was writing")
            raise InsanePrimeError(f"{rel} changed while Jarvis was writing, so his version is out of date. Ask again.")
        text = _unfence(answer["text"])
        why = safety.blocked(text) if rel.lower().endswith(GAME_EXT) else None
        if why:  # Godot runs a saved script when the game is checked: refuse it before it can be saved
            log_activity(project.root, "ask_jarvis", False, f"{rel}: refused, the code {why}")
            raise InsanePrimeError(f"Jarvis's version of {rel} was refused because the code {why}.")
        change = drafts.propose(project, rel, text + ("\n" if not text.endswith("\n") else ""),
                                f"Jarvis ({answer.get('model') or 'brain'}): {goal.strip()[:200]}")
        log_activity(project.root, "ask_jarvis", True, f"{rel}: change {change['draft']} waits for your review")
        return {**change, "model": answer.get("model"), "ai_made": True}


def _unfence(text: str) -> str:
    t = text.strip()
    if t.startswith("```") and t.endswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else ""
        t = t[: t.rfind("```")].rstrip()
    return t
