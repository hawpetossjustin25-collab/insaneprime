"""The common commands, understood without Jarvis's brain, so they work while Jarvis Book Writer is closed. Each
pattern gives control calls with the same names and args as the catalog; anything else goes to the brain."""
from __future__ import annotations

import re
from typing import Optional

from insaneprime.voice.catalog import APPS, DESIGN_DOCS, WRITE_DESIGN

YES = ("yes", "yeah", "yep", "yup", "sure", "ok", "okay", "do it", "go ahead", "please do", "yes please", "correct",
       "affirmative", "go for it")
NO = ("no", "nope", "cancel", "stop", "don't", "do not", "never mind", "nevermind", "forget it", "no thanks", "wait",
      "hold on", "not now", "not yet", "hang on")
WAKE = re.compile(r"^\s*(?:hey |ok |okay )?jarvis\b[\s,.:!]*", re.I)
_APP = {"godot": "godot", "blender": "blender", "krita": "krita", "material maker": "material_maker",
        "materialmaker": "material_maker"}
_ONES = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9}
_TEENS = {"ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
          "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80,
         "ninety": 90}
_WORD_NUM = (r"(?:(?:" + "|".join(_TENS) + r")(?:[- ](?:" + "|".join(_ONES) + r"))?|"
             + "|".join(list(_TEENS) + list(_ONES)) + r"|a hundred|one hundred)")
_NEGATED = re.compile(r"\b(?:don'?t|do not|not|never ?mind|cancel|stop|forget it|wait)\b")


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
    if t in YES:
        return True
    for y in sorted(YES, key=len, reverse=True):
        if t.startswith(y + " "):
            if _NEGATED.search(t):  # "okay, don't do it" is a no
                return False
            return None if match(clean(text[_after(text, y):])) else True  # "okay, open Blender instead": new request

    return None


# Words that put a request on hold; "don't" or "stop" before a command negate it instead, so they never start one.
_HOLD = re.compile(r"^(?:(?:hey |ok |okay )?jarvis\b[\s,.:!]*)?(?:please[\s,]+)?"
                   r"(?:wait|hold on|hang on|no|nope|not now|not yet|actually)\b[\s,.:;!-]*(?:please[\s,]+)?", re.I)


def _after(text: str, word: str) -> int:
    """Where the rest of text begins after its leading yes word (punctuation and "jarvis"/"please" skipped)."""
    m = re.match(r"^\W*(?:(?:hey |ok |okay )?jarvis\W+)?(?:please\W+)?" + re.escape(word).replace("\\ ", r"\W+")
                 + r"\W*", text, re.I)
    return m.end() if m else 0


def after_yes(text: str) -> str:
    """"okay, add a task: open Blender" -> "add a task: open Blender" (the new request after a yes word, or "")."""
    t = clean(text).lower().replace(",", "")
    t = re.sub(r"\b(jarvis|please)\b", "", t).strip()
    for y in sorted(YES, key=len, reverse=True):
        if t.startswith(y + " "):
            rest = clean(text[_after(text, y):])
            return rest if match(rest) is not None else ""
    return ""


def after_no(text: str) -> str:
    """"wait, open Blender instead" -> "open Blender instead": a new command said right after a no ("" if none).
    The command keeps its own wording and punctuation."""
    t = clean(text)
    m = _HOLD.match(t)
    if not m or m.end() == len(t):
        return ""
    rest = clean(t[m.end():])
    return rest if match(rest) is not None else ""


def _seconds(text: str) -> Optional[int]:
    m = re.search(r"\b(\d{1,3}|" + _WORD_NUM + r") ?(?:seconds?|secs?)\b", text, re.I)
    if not m:
        return None
    return max(3, min(120, _number(m.group(1).lower())))


def _number(v: str) -> int:
    if v.isdigit():
        return int(v)
    if v.endswith("hundred"):
        return 100
    words = re.split(r"[- ]", v)
    return sum(_TENS.get(w) or _TEENS.get(w) or _ONES.get(w, 0) for w in words)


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
    m = re.match(r"^(?:add (?:a )?task|remind me to|put on (?:the|my) list)[:,]? (.+)$", t, re.I)
    if m:
        return [_call("tell", text=m.group(1), kind="task")]
    m = re.match(r"^(?:suggest|suggestion|send (?:a |this )?suggestion)[:,]? (.+)$", t, re.I)
    if m:
        return [_call("suggest", text=m.group(1))]
    m = re.match(r"^(?:write|draft|make) (?:the |a |my )?(?:design )?(" + "|".join(DESIGN_DOCS) + r")"
                 r"(?: doc(?:ument)?)?\b(.*)$", t, re.I)
    if m and ("design" in low or m.group(1).lower() != "art"):
        return [_call(WRITE_DESIGN, file=f"design/{m.group(1).lower()}.md", goal=t)]
    if re.search(r"\bplay[- ]?test (?:reports?|results?)\b|\b(?:last|latest|recent|old|past|previous) play[- ]?tests?\b"
                 r"|\bplay[- ]?tests? (?:i|we) (?:did|ran|had)\b", low):
        return [_call("playtests")]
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
    return None


assert all(a in APPS for a in _APP.values())
