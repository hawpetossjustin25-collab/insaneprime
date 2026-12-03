"""Jarvis's voice agent inside InsanePrime: a request (spoken or typed) becomes catalog actions, from the offline
grammar for common commands or from Jarvis's brain for everything else. The brain's answer is untrusted: only
known actions with known args get through, at most MAX_CALLS. Reads run at once; anything that changes a file or
starts a program waits for the author's yes, held here in code, and every result is said from what the action
really returned."""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Optional

from insaneprime import drafts, plan, safety
from insaneprime.jarvis_link import JarvisNotConnected
from pathlib import Path
from insaneprime.voice import catalog, intents
from insaneprime.jarvis_link import GAME_DIRS, GAME_EXT
from insaneprime.voice.catalog import ACTIONS, APPS, CHANGE_GAME, DESIGN_DOCS, WRITE_DESIGN
from insaneprime.workspace import InsanePrimeError

log = logging.getLogger(__name__)
MAX_CALLS = 3
PENDING_S = 300
PACKAGE = Path(__file__).resolve().parent.parent
GUIDES = ("guides/voice_control.md", "guides/game_making.md")
GUIDE_CHARS = 7000
INT_ARGS = {"seconds": (3, 120), "limit": (1, 20), "lines": (1, 200)}
VOICE_SYSTEM = (
    "You are Jarvis inside InsanePrime Game Studio. The author talks to you, mostly by voice, to make 3D games with "
    "Godot 4.8, Blender, Krita and Material Maker. Reply with ONE JSON object and nothing else: "
    '{"say": "<what you say back: one to three short spoken sentences>", "calls": [{"call": "<action>", "args": {}}]}. '
    "Use only the actions listed below, with only their args (a ? marks an optional one). Leave out \"game\" to use "
    "the open game. Use no calls when the author is only talking, or asks something the state already answers. "
    f"At most {MAX_CALLS} calls. InsanePrime runs them and tells the author what really happened, so never say an "
    "action is done; actions that change something wait for the author's yes, so say what you are about to do. "
    "To change how the game plays or looks, use change_game on the right file from game_files (one file per call; "
    "scripts in game/scripts, levels in game/scenes). Models and textures can't be changed by voice: use tell (a task) "
    "for those, and say so.")


class PlanError(ValueError):
    pass


@dataclass
class Step:
    call: str
    args: dict
    file: str = ""

    def needs_yes(self, controller) -> bool:
        return catalog.needs_yes(controller, self.call)


@dataclass
class Pending:
    steps: list[Step]
    at: float = field(default_factory=time.monotonic)


def parse_plan(text: str) -> tuple[str, list[dict]]:
    """The brain's JSON answer -> (say, raw calls). Raises PlanError when it isn't the asked-for shape."""
    t = (text or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", t)
    try:
        data = json.loads(t)
    except ValueError:
        a, b = t.find("{"), t.rfind("}")
        if a < 0 or b <= a:
            raise PlanError("no JSON object in Jarvis's answer") from None
        try:
            data = json.loads(t[a:b + 1])
        except ValueError as exc:
            raise PlanError("Jarvis's answer isn't valid JSON") from exc
    if not isinstance(data, dict):
        raise PlanError("Jarvis's answer isn't a JSON object")
    say = data.get("say", "")
    calls = data.get("calls")
    calls = [] if calls is None else calls
    if not isinstance(say, str) or not isinstance(calls, list):
        raise PlanError("Jarvis's answer has the wrong shape")
    return say.strip(), [c for c in calls if isinstance(c, dict)]


class VoiceAgent:
    def __init__(self, controller, link=None, guide: Optional[str] = None, history: int = 8):
        self.controller = controller
        self.link = link if link is not None else getattr(controller, "link", None)
        self.guide = guide if guide is not None else _read_guides()
        self.pending: Optional[Pending] = None
        self.history: deque[tuple[str, str]] = deque(maxlen=history)
        self._lock = threading.Lock()

    # ---- public -------------------------------------------------------------------------------------------
    def handle(self, text: str) -> dict:
        """One request -> {"heard", "say", "ran", "waiting", "source", "changed"}."""
        with self._lock:
            heard = intents.clean(text)
            if not heard:
                return self._reply(heard, "I didn't catch that.", source="none")
            prefix = ""
            if self.pending is not None:
                if time.monotonic() - self.pending.at > PENDING_S:
                    self.pending = None
                else:
                    yes = intents.answer(heard)
                    instead = intents.after_no(heard) if yes is False else ""
                    if yes is not None and not instead:
                        return self._decide(heard, yes)
                    instead = instead or (intents.after_yes(heard) if yes is None else "")
                    if instead:  # "wait, open Blender instead": the old request is dropped, the new one is asked
                        heard = instead
                    self.pending = None
                    prefix = "I dropped the last request. "
            out = self._request(heard)
            out["say"] = prefix + out["say"]
            self.history.append(("author", heard))
            self.history.append(("jarvis", out["say"]))
            return out

    def confirm(self, yes: bool) -> dict:
        """The Yes / No buttons."""
        with self._lock:
            if self.pending is None:
                return self._reply("", "Nothing is waiting for a yes.", source="gate")
            return self._decide("yes" if yes else "no", yes)

    def waiting(self) -> list[str]:
        p = self.pending
        return [self._describe(s) for s in p.steps] if p else []

    # ---- request -> steps ---------------------------------------------------------------------------------
    def _request(self, heard: str) -> dict:
        calls = intents.match(heard)
        if calls == []:
            return self._reply(heard, intents.HELP, source="local")
        source, say = "local", ""
        if calls is None:
            if self.link is None:
                return self._reply(heard, "Jarvis isn't connected, so I only know the common commands. Say help "
                                          "to hear them.", source="none")
            try:
                say, calls = self._brain(heard)
            except JarvisNotConnected as exc:
                return self._reply(heard, f"Jarvis isn't connected ({exc}), so I only know the common commands. "
                                          "Say help to hear them.", source="none")
            except PlanError as exc:
                log.info("voice: unusable brain answer: %s", exc)
                return self._reply(heard, "I didn't get that. Could you say it another way?", source="jarvis")
            except InsanePrimeError as exc:
                return self._reply(heard, f"Jarvis couldn't answer: {exc}", source="jarvis")
            source = "jarvis"
        steps, problems = [], []
        if len(calls) > MAX_CALLS:
            problems.append(f"(I'll do the first {MAX_CALLS} things now; ask me for the rest after.)")
            calls = calls[:MAX_CALLS]
        for c in calls:
            try:
                steps.append(self._step(c))
            except InsanePrimeError as exc:
                problems.append(str(exc))
        note = (" " + " ".join(problems)) if problems else ""
        if not steps:
            return self._reply(heard, ((say + note).strip() or "I'm not sure what to do with that."), source=source)
        first = next((i for i, s in enumerate(steps) if s.needs_yes(self.controller)), None)
        if first is not None:
            ran, spoken = self._run(steps[:first]) if first else ([], "")  # reads before the first change run now
            if ran and not ran[-1]["ok"]:
                return self._reply(heard, " ".join(x for x in (say, note.strip(), spoken) if x), source=source, ran=ran)
            self.pending = Pending(steps[first:])
            ask = "; then ".join(self._describe(s) for s in steps[first:])
            said = " ".join(x for x in (say, note.strip(), spoken) if x)
            return self._reply(heard, f"{said + ' ' if said else ''}Should I {ask}? Say yes or no.",
                               source=source, waiting=self.waiting(), ran=ran)
        ran, spoken = self._run(steps)
        return self._reply(heard, " ".join(x for x in (say, note.strip(), spoken) if x), source=source, ran=ran)

    def _decide(self, heard: str, yes: bool) -> dict:
        steps, self.pending = self.pending.steps, None
        if not yes:
            return self._reply(heard, "OK, I won't.", source="gate")
        ran, spoken = self._run(steps)
        return self._reply(heard, spoken, source="gate", ran=ran)

    def _step(self, raw: dict) -> Step:
        name = raw.get("call")
        if name not in ACTIONS or (name not in (WRITE_DESIGN, CHANGE_GAME) and name not in self.controller.calls):
            raise InsanePrimeError(f"(I don't have an action called {name}.)")
        a = ACTIONS[name]
        given = raw.get("args") if isinstance(raw.get("args"), dict) else {}
        args = {}
        for k, v in given.items():
            if k not in a.args or v in (None, ""):
                continue
            if k in INT_ARGS:
                lo, hi = INT_ARGS[k]
                try:
                    args[k] = max(lo, min(hi, int(v)))
                except (TypeError, ValueError):
                    continue
            elif isinstance(v, (str, int, float)):
                args[k] = str(v).strip()[:4000]
        if "game" in a.args and not args.get("game") and self.controller.hub.last_project is not None:
            args["game"] = str(self.controller.hub.last_project.root)  # a later yes still means this very game
        missing = [k for k in a.required if k not in args]
        if missing:
            raise InsanePrimeError(f"({name} needs {', '.join(missing)}.)")
        if name == "open_app" and args["app"] not in APPS:
            raise InsanePrimeError(f"(I can open {', '.join(catalog.APP_LABELS.values())}.)")
        file = ""
        if name == WRITE_DESIGN:
            doc = args["file"].replace("\\", "/").removeprefix("design/").removesuffix(".md").lower()
            if doc not in DESIGN_DOCS:
                raise InsanePrimeError(f"(Design documents are {', '.join(DESIGN_DOCS)}.)")
            args["file"] = file = f"design/{doc}.md"
        if name == CHANGE_GAME:
            args["file"] = file = self._game_file(args)
        if name in ("apply_change", "reject_change", "change"):
            args["draft"], file = self._draft(args)
        return Step(name, args, file)

    def _draft(self, args: dict) -> tuple[str, str]:
        project = self.controller._g(args.get("game", ""))
        waiting = drafts.pending(project)
        if not waiting:
            raise InsanePrimeError(f"No changes are waiting in {project.name}.")
        want = args["draft"]
        if want.lower() in ("latest", "last", "newest", "that", "it"):
            d = waiting[-1]
        else:
            d = next((w for w in waiting if w["id"] == want), None)
            if d is None:
                raise InsanePrimeError(f"There's no waiting change {want}.")
        return d["id"], d["file"]

    def _game_file(self, args: dict) -> str:
        """game/scripts/player.gd, or just "player.gd" / "player" when only one of the game's files has that name."""
        want = args["file"].replace("\\", "/").strip().lstrip("/")
        if want.startswith(GAME_DIRS) and want.lower().endswith(GAME_EXT) and ".." not in want.split("/"):
            return want
        project = self.controller._g(args.get("game", ""))
        name = want.rsplit("/", 1)[-1].lower()
        found = sorted({str(f.relative_to(project.root)).replace("\\", "/") for d in GAME_DIRS
                        for f in (project.root / d).rglob("*") if f.suffix.lower() in GAME_EXT
                        and name in (f.name.lower(), f.stem.lower())})
        if len(found) != 1:
            raise InsanePrimeError(f"(Which file? {project.name} has " + (", ".join(found) if found else
                                   "no script or scene called " + want) + ".)")
        return found[0]

    def _describe(self, s: Step) -> str:
        said = catalog.describe(s.call, s.args, self._game_name(s.args.get("game", "")), s.file)
        if s.call == "apply_change" and s.file.startswith(GAME_DIRS):
            said += " and have Godot check the game (the old file comes back if it breaks)"
        return said

    def _game_name(self, game: str = "") -> str:
        try:
            return self.controller._g(game).name
        except InsanePrimeError:
            return game

    # ---- run ----------------------------------------------------------------------------------------------
    def _run(self, steps: list[Step]) -> tuple[list[dict], str]:
        ran, said = [], []
        for s in steps:
            result = self._one(s)
            ok = not (isinstance(result, dict) and result.get("ok") is False)
            ran.append({"call": s.call, "args": s.args, "ok": ok, "result": result})
            if ok and s.call == "apply_change" and s.file.startswith(GAME_DIRS):
                ok, text = self._check_saved(s, result, ran)
                said.append(text)
            else:
                said.append(catalog.summary(s.call, result))
            if not ok:
                break
        return ran, " ".join(said)

    def _check_saved(self, s: Step, saved: dict, ran: list) -> tuple[bool, str]:
        """A saved script or scene: Godot loads the game, and a change that breaks it is put back at once."""
        game = s.args.get("game", "")
        project = self.controller._g(game)
        why = safety.blocked((project.root / s.file).read_text(encoding="utf-8", errors="replace"))
        if why:
            check = {"ok": False, "errors": [f"the code {why}, so Godot wasn't started"]}
        elif not self.controller.hub.app_path("godot"):  # nothing can check it: the change stays, unchecked
            return True, f"I saved {s.file}, but I couldn't check it because Godot isn't set up."
        else:
            check = self.controller.call("check_game", {"game": game} if game else {}, by="voice")
        ran.append({"call": "check_game", "args": {}, "ok": bool(check.get("ok")), "result": check})
        if check.get("ok"):
            return True, f"I saved {s.file}, and Godot loads the game with no errors."
        problems = catalog._list(check.get("errors") or [check.get("error") or "the game didn't load"], 2)
        try:
            # Godot couldn't start, so the change was never tested: it waits again. A hang counts as broken.
            retry = not check.get("errors") and "didn't finish" not in str(check.get("error"))
            drafts.undo(project, s.args["draft"], saved.get("backup"), review_again=retry)
        except InsanePrimeError as exc:
            return False, f"I saved {s.file}, but Godot found problems: {problems}. I couldn't put it back: {exc}"
        ran.append({"call": "undo_change", "args": {"draft": s.args["draft"]}, "ok": True, "result": {}})
        if retry:
            return False, (f"I saved {s.file}, but Godot couldn't check it: {problems}. I put the old file back; the "
                           "change is still in the list, so save it again once Godot works.")
        return False, (f"I saved {s.file}, but Godot found problems: {problems}. I put the old file back, so the "
                       "game works like before.")

    def _one(self, s: Step) -> dict:
        if s.call not in (WRITE_DESIGN, CHANGE_GAME):
            return self.controller.call(s.call, s.args, by="voice")
        if self.link is None:
            return {"ok": False, "error": "Jarvis isn't connected, so he can't write it now."}
        write = self.link.write if s.call == WRITE_DESIGN else self.link.write_game
        try:
            return write(self.controller._g(s.args.get("game", "")), s.args["file"], s.args["goal"])
        except InsanePrimeError as exc:
            return {"ok": False, "error": str(exc)}

    # ---- brain --------------------------------------------------------------------------------------------
    def _brain(self, heard: str) -> tuple[str, list[dict]]:
        system = (f"{VOICE_SYSTEM}\n\nActions:\n{catalog.catalog_text(self.controller)}\n\n"
                  f"How InsanePrime works:\n{self.guide}")
        talk = "\n".join(f"{who}: {text}" for who, text in self.history)
        prompt = (f"State now:\n{json.dumps(self.state(), ensure_ascii=False)}\n\n"
                  + (f"Earlier in this conversation:\n{talk}\n\n" if talk else "")
                  + f"The author just said: {heard}")
        out = self.link.ask(prompt, purpose="chat", system=system, max_tokens=700)
        return parse_plan(out.get("text", ""))

    def state(self) -> dict:
        """What Jarvis needs to know to pick actions: the open game, what's waiting and what's next."""
        hub = self.controller.hub
        st: dict = {"games": [g.get("name") for g in hub.recent()[:10] if "missing" not in g],
                    "apps_set_up": sorted(a for a, v in (hub.tools() or {}).items() if v.get("ready"))}
        try:
            p = self.controller._g("")
        except InsanePrimeError:
            st["open_game"] = None
            return st
        st["open_game"] = p.name
        try:
            st["changes_waiting"] = [{"id": d["id"], "file": d["file"], "summary": d["summary"][:120]}
                                     for d in drafts.pending(p)[-5:]]
            st["next_steps"] = [s["title"] for s in plan.plan(p)["steps"][:5]]
            st["running"] = bool(hub.status(p).get("running"))
            st["game_files"] = sorted(str(f.relative_to(p.root)).replace("\\", "/") for d in GAME_DIRS
                                      for f in (p.root / d).rglob("*") if f.suffix.lower() in GAME_EXT)[:40]
        except (InsanePrimeError, OSError, KeyError) as exc:
            st["note"] = f"couldn't read everything: {exc}"
        return st

    def _reply(self, heard: str, say: str, source: str, ran: Optional[list] = None,
               waiting: Optional[list] = None) -> dict:
        ran = ran or []
        changed = any(catalog.level(self.controller, r["call"]) != "read" or r["call"] == "show" for r in ran)
        return {"heard": heard, "say": say.strip(), "ran": ran, "waiting": waiting or [], "source": source,
                "changed": changed}


def _read_guides() -> str:
    parts = []
    for rel in GUIDES:
        try:
            parts.append((PACKAGE / rel).read_text(encoding="utf-8"))
        except OSError:
            continue
    return "\n\n".join(parts)[:GUIDE_CHARS]
