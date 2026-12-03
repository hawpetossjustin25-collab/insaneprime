"""The common commands, understood without Jarvis's brain, so they work while Jarvis Book Writer is closed. Each
pattern gives control calls with the same names and args as the catalog; anything else goes to the brain."""
from __future__ import annotations

import re
from typing import Optional

from insaneprime.voice.catalog import APPS, DESIGN_DOCS, WRITE_DESIGN

YES = ("yes", "yeah", "yep", "yup", "sure", "ok", "okay", "do it", "go ahead", "please do", "yes please", "correct",
       "affirmative", "go for it")
NO = ("no", "nope", "cancel", "stop", "don't", "do not", "never mind", "nevermind", "forget it", "no thanks")
WAKE = re.compile(r"^\s*(?:hey |ok |okay )?jarvis\b[\s,.:!]*", re.I)
_APP = {"godot": "godot", "blender": "blender", "krita": "krita", "material maker": "material_maker",
        "materialmaker": "material_maker"}
_NUM = {"five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "sixty": 60}


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).strip(" .!?")


def strip_wake(text: str) -> tuple[bool, str]:
    """("hey jarvis, run my game") -> (True, "run my game")."""
    m = WAKE.match(text or "")
    return (True, clean(text[m.end():])) if m else (False, clean(text))


def answer(text: str) -> Optional[bool]:
    """True for a yes, False for a no, None when it's something else (a new request)."""
    t = clean(text).lower().replace(",", "")
    t = re.sub(r"\b(jarvis|please)\b", "", t).strip()
    if not t:
        return None
    if t in NO or any(t.startswith(n + " ") for n in NO if n not in ("no",)) or re.match(r"^no\b(?! problem)", t):
        return False
    if t in YES or any(t.startswith(y + " ") for y in YES):
        return True
    return None


def _seconds(text: str) -> Optional[int]:
    m = re.search(r"\b(\d{1,3}|" + "|".join(_NUM) + r") ?(?:seconds?|secs?)\b", text, re.I)
    if not m:
        return None
    v = m.group(1).lower()
    return max(3, min(120, int(v) if v.isdigit() else _NUM[v]))


def _call(call: str, **args) -> dict:
    return {"call": call, "args": {k: v for k, v in args.items() if v not in (None, "")}}


HELP = ("I can make a new game, run it, check it, play-test it, open Godot, Blender, Krita or Material Maker, tell "
        "you what's next, list the changes waiting, save or throw away a change, write a design document, add a "
        "task, or send a suggestion for InsanePrime. Things like \"make a new game called Pirate Cove about sword "
        "fights\", \"play-test it for 20 seconds\" or \"save that change\".")


def match(text: str) -> Optional[list[dict]]:
    """Calls for a common command; [] for help (nothing to run); None when the brain has to work it out."""
    t = clean(text)
    low = t.lower()
    if not t:
        return None
    if re.match(r"^(help|what can (you|i) (do|say)|what do you do)\b", low):
        return []
    m = re.match(r"^(?:please )?(?:can you )?(?:make|create|start|build) (?:me )?(?:a )?(?:brand )?new (?:3d )?game "
                 r"(?:called|named) (.+?)(?:,? (?:about|where|with|that has|that's about) (.+))?$", t, re.I)
    if m:
        name = m.group(1).strip(" \"'")
        return [_call("new_game", name=name[:80], idea=(m.group(2) or "").strip())] if name else None
    if re.search(r"\bplay[- ]?test", low):
        return [_call("playtest", seconds=_seconds(low))]
    if re.search(r"\b(?:check|test) (?:my|the|this) game\b", low):
        return [_call("check_game")]
    if re.search(r"\b(?:run|start|launch|play) (?:my|the|this) game\b|^(?:run|play) it$", low):
        return [_call("run_game")]
    m = re.search(r"\bopen (?:up )?(godot|blender|krita|material ?maker)\b", low)
    if m:
        app = _APP[m.group(1).replace("  ", " ")]
        return [_call("open_godot")] if app == "godot" else [_call("open_app", app=app)]
    if re.search(r"\b(?:save|apply|keep|accept) (?:the |that |this )?(?:last |latest |newest )?change\b|^save it$", low):
        return [_call("apply_change", draft="latest")]
    if re.search(r"\b(?:throw away|reject|discard|drop|delete|undo) (?:the |that |this )?(?:last |latest |newest )?change\b"
                 r"|^throw it away$", low):
        return [_call("reject_change", draft="latest")]
    if re.search(r"\b(?:what|which|show|list|any)\b.*\bchanges?\b", low):
        return [_call("changes")]
    if re.search(r"\b(?:save|add|put) (?:the |my )?(?:plan|next steps|steps) (?:to|in|on|as) (?:my |the )?(?:task|todo)", low):
        return [_call("save_plan")]
    if re.search(r"\bwhat'?s next\b|\bnext steps?\b|\bwhat should i do next\b|\bwhat do i do next\b", low):
        return [_call("plan")]
    if re.search(r"\b(?:list|show|what are) (?:all )?my games\b", low):
        return [_call("games")]
    if re.search(r"\b(?:game'?s? output|what did (?:the|my) game (?:print|say))\b", low):
        return [_call("run_output")]
    if re.match(r"^(?:status|how'?s it going|what'?s going on)$", low):
        return [_call("status")]
    m = re.match(r"^(?:write|draft|make) (?:the |a |my )?(?:design )?(" + "|".join(DESIGN_DOCS) + r")"
                 r"(?: doc(?:ument)?)?\b(.*)$", t, re.I)
    if m and ("design" in low or m.group(1).lower() != "art"):
        return [_call(WRITE_DESIGN, file=f"design/{m.group(1).lower()}.md", goal=t)]
    m = re.match(r"^(?:add (?:a )?task|remind me to|put on (?:the|my) list)[:,]? (.+)$", t, re.I)
    if m:
        return [_call("tell", text=m.group(1), kind="task")]
    m = re.match(r"^(?:suggest|suggestion|send (?:a |this )?suggestion)[:,]? (.+)$", t, re.I)
    if m:
        return [_call("suggest", text=m.group(1))]
    return None


assert all(a in APPS for a in _APP.values())
