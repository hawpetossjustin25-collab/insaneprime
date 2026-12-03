"""Every action voice may use, in words Jarvis and the author both understand. The level of each action comes from
`control.Controller.calls`, so voice can't treat a change as a read; this file only adds what each action does, how
to ask for a yes before it and how to say what it did from its real result."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from insaneprime.control import CHANGE, OUTSIDE, READ

WRITE_DESIGN = "write_design"  # voice only: Jarvis writes a design document as a reviewed change (JarvisLink.write)
CHANGE_GAME = "change_game"  # voice only: Jarvis rewrites a script or scene as a reviewed change (JarvisLink.write_game)
DESIGN_DOCS = ("brief", "story", "world", "characters", "quests", "levels", "art", "sound")
APPS = ("godot", "blender", "krita", "material_maker")


@dataclass(frozen=True)
class Action:
    name: str
    args: tuple[str, ...]          # what Jarvis may fill in ("game" is always the open game unless he names one)
    required: tuple[str, ...]
    does: str                      # what it does, for the brain
    ask: str                       # the question before it runs ("start Godot and run {game}")


ACTIONS: dict[str, Action] = {a.name: a for a in (
    Action("status", (), (), "What InsanePrime has: recent games, the open game, which apps are set up.", ""),
    Action("games", (), (), "The list of the author's games.", ""),
    Action("game", ("game",), (), "One game: running or not, changes waiting, tasks, the last play-test.", ""),
    Action("plan", ("game",), (), "The next steps for the game (design, art, Godot, testing).", ""),
    Action("changes", ("game",), (), "The changes Jarvis wrote that wait for the author's review.", ""),
    Action("change", ("game", "draft"), ("draft",), "One waiting change and its diff.", ""),
    Action("queue", ("game",), (), "The Tell Jarvis list for the game.", ""),
    Action("playtests", ("game", "limit"), (), "The latest play-test reports.", ""),
    Action("run_output", ("game", "lines"), (), "The last lines the running game printed.", ""),
    Action("show", ("game",), (), "Brings InsanePrime's window up on the game.", ""),
    Action("suggestions", (), (), "Suggestions sent to InsanePrime's self-improver on GitHub.", ""),
    Action("suggest", ("text",), ("text",), "Sends an idea for InsanePrime itself (not the game) to its "
           "self-improver on GitHub.", "send this suggestion to InsanePrime's self-improver: \"{text}\""),
    Action("new_game", ("name", "idea"), ("name",), "Makes a new game folder with a Godot 4.8 starter project and "
           "a design brief from the idea.", "make a new game called {name}"),
    Action("tell", ("game", "text", "kind", "title", "priority"), ("text",), "Adds a task, message or suggestion "
           "for the game to the Tell Jarvis list (kind: task, message or suggestion).",
           "add this to {game}'s Tell Jarvis list: \"{text}\""),
    Action(WRITE_DESIGN, ("game", "file", "goal"), ("file", "goal"), "Jarvis writes a design document "
           f"(design/<{'|'.join(DESIGN_DOCS)}>.md) from the goal. It becomes a change to review; nothing is saved.",
           "have Jarvis write {file} for {game} (you review it before it's saved)"),
    Action(CHANGE_GAME, ("game", "file", "goal"), ("file", "goal"), "Jarvis rewrites one game script "
           "(game/scripts/<name>.gd) or scene (game/scenes/<name>.tscn) for the goal, e.g. jump higher, a darker cave, "
           "a bridge in the level. Pick the file from game_files. It becomes a change to review; when it's saved Godot "
           "checks the game and the old file comes back if it breaks.",
           "have Jarvis change {file} in {game} (you review it before it's saved)"),
    Action("apply_change", ("game", "draft"), ("draft",), "Saves a waiting change (draft id or \"latest\"); the "
           "old file is backed up.", "save the change to {file}"),
    Action("reject_change", ("game", "draft"), ("draft",), "Throws away a waiting change (draft id or \"latest\").",
           "throw away the change to {file}"),
    Action("save_plan", ("game",), (), "Adds the next steps to the game's task list.", "add the next steps to "
           "{game}'s task list"),
    Action("open_godot", ("game", "scene"), (), "Opens the Godot editor on the game.", "open {game} in Godot"),
    Action("open_app", ("game", "app"), ("app",), f"Opens an art app ({', '.join(APPS)}) in the game's source "
           "folder.", "open {app_label}"),
    Action("run_game", ("game",), (), "Starts the game in its own Godot window.", "start Godot and run {game}"),
    Action("check_game", ("game",), (), "Godot loads the game headless and reports errors (runs the game's code).",
           "have Godot load {game} and check it for errors"),
    Action("playtest", ("game", "seconds"), (), "Plays the game headless for some seconds (default 10) and saves a "
           "report: did it load, could the player walk and jump, errors, frame times.",
           "play-test {game} for {seconds} seconds"),
)}

APP_LABELS = {"godot": "Godot", "blender": "Blender", "krita": "Krita", "material_maker": "Material Maker"}


def level(controller, name: str) -> str:
    """READ, CHANGE or OUTSIDE, from the controller itself (write_design changes files, so it's CHANGE)."""
    if name in (WRITE_DESIGN, CHANGE_GAME):
        return CHANGE
    return controller.calls[name][2]


def needs_yes(controller, name: str) -> bool:
    return level(controller, name) in (CHANGE, OUTSIDE)


def catalog_text(controller) -> str:
    lines = []
    for a in ACTIONS.values():
        lv = level(controller, a.name)
        args = ", ".join(f"{x}{'' if x in a.required else '?'}" for x in a.args) or "no args"
        lines.append(f"- {a.name} ({lv}; {args}): {a.does}")
    return "\n".join(lines)


def describe(name: str, args: dict, game: str = "", file: str = "") -> str:
    a = ACTIONS[name]
    fill = {"game": args.get("game") or game or "the open game", "text": str(args.get("text", ""))[:160],
            "name": args.get("name", ""), "file": file or args.get("file") or "it",
            "app_label": APP_LABELS.get(args.get("app", ""), args.get("app", "the app")),
            "seconds": args.get("seconds") or 10}
    return (a.ask or a.does).format(**fill)


def _list(items: list[str], most: int = 5) -> str:
    items = [i for i in items if i]
    if not items:
        return ""
    more = f", and {len(items) - most} more" if len(items) > most else ""
    return ", ".join(items[:most]) + more


def _playtest(r: dict) -> str:
    if r.get("ok"):
        p = r.get("player") or {}
        return (f"The play-test passed: it ran {r.get('seconds', '?')} seconds and the player walked "
                f"{p.get('moved_m', 0)} metres" + (" and jumped." if p.get("jumped") else "."))
    issues = r.get("issues") or r.get("errors") or []
    return f"The play-test found {len(issues)} problem{'s' if len(issues) != 1 else ''}: {_list(issues, 2)}."


SUMMARIES: dict[str, Callable[[dict], str]] = {
    "status": lambda r: (f"You have {len(r.get('games') or [])} games" +
                         (f", and {r['current']['name']} is open." if r.get("current") else ".") +
                         (" Jarvis's brain is connected." if (r.get("jarvis") or {}).get("connected") else "")),
    "games": lambda r: ("Your games are " + _list([g.get("name", "") for g in r.get("games") or []]) + "."
                        if r.get("games") else "You don't have any games yet."),
    "game": lambda r: (f"{r.get('name', 'The game')} is {'running' if r.get('running') else 'not running'}, with "
                       f"{len(r.get('changes') or [])} changes waiting and "
                       f"{sum(1 for t in r.get('tasks') or [] if not t.get('done'))} open tasks."),
    "plan": lambda r: (f"Next for {r.get('game', 'the game')}: " + "; ".join(s["title"] for s in (r.get("steps") or [])[:3])
                       + "." if r.get("steps") else f"{r.get('game', 'The game')} has no open steps right now."),
    "changes": lambda r: (f"{len(r['changes'])} change{'s' if len(r['changes']) != 1 else ''} waiting: " +
                          _list([f"{c['file']}" for c in r["changes"]], 3) + "."
                          if r.get("changes") else "No changes are waiting."),
    "change": lambda r: f"The change to {r.get('file')}: {r.get('summary') or 'no summary'}.",
    "queue": lambda r: (f"The Tell Jarvis list has {len(r.get('waiting') or [])} waiting" +
                       (f", and Jarvis is on {r['active'].get('title') or 'one now'}." if r.get("active") else ".")),
    "playtests": lambda r: _playtest(r["reports"][0]) if r.get("reports") else "There are no play-tests yet.",
    "run_output": lambda r: "Here's what the game printed last: " + " / ".join(r["output"][-3:]) if r.get("output") else "The game hasn't printed anything.",
    "show": lambda r: "Here it is.",
    "suggestions": lambda r: f"You've made {len(r.get('suggestions') or [])} suggestions.",
    "suggest": lambda r: ("I sent your suggestion to the self-improver on GitHub." if r.get("sent")
                          else "I kept your suggestion; it goes to GitHub as soon as InsanePrime can reach it."),
    "new_game": lambda r: f"I made {r.get('name', 'the game')}. It has a starter level you can run now.",
    "tell": lambda r: "I added it to the Tell Jarvis list.",
    WRITE_DESIGN: lambda r: (f"Jarvis wrote a change to {r.get('file')}. Look at it, then say save it or throw it away."),
    CHANGE_GAME: lambda r: (f"Jarvis wrote a change to {r.get('file')}. Look at it, then say save it or throw it away."),
    "apply_change": lambda r: f"I saved {r.get('saved')}.",
    "reject_change": lambda r: f"I threw away the change to {r.get('rejected')}.",
    "save_plan": lambda r: f"I added {r.get('added', 0)} steps to the task list.",
    "open_godot": lambda r: "Godot is opening.",
    "open_app": lambda r: f"{r.get('opened', 'The app')} is opening.",
    "run_game": lambda r: "The game is already running." if r.get("already_running") else "The game is starting.",
    "check_game": lambda r: (f"The game loads in Godot with {len(r.get('nodes') or [])} nodes and no errors."
                             if r.get("ok") else "Godot found problems: " + _list(r.get("errors") or ["it didn't load"], 2) + "."),
    "playtest": _playtest,
}


def summary(name: str, result: dict) -> str:
    """What an action did, from its real result (never from the brain)."""
    if not isinstance(result, dict):
        return "Done."
    if result.get("ok") is False and result.get("error"):
        return f"That didn't work: {result['error']}"
    try:
        return SUMMARIES[name](result)
    except (KeyError, TypeError, AttributeError, IndexError):
        return "Done."
