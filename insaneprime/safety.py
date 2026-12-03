"""Code that InsanePrime runs inside Godot or Blender has the author's own rights on the computer, so it is checked
against the same refusal list as Jarvis's terminal: wiping drives, deleting Windows and the like are always refused."""
from __future__ import annotations

import re
from typing import Optional

BLOCKED = [
    (r"\bformat(-volume)?\s+[a-z]:", "formats a drive"), (r"\bformat-volume\b", "formats a drive"),
    (r"\b(clear|initialize)-disk\b", "wipes a disk"), (r"\bdiskpart\b", "edits disk partitions"),
    (r"\bremove-partition\b", "deletes a partition"), (r"\bcipher\s+/w", "wipes free space"),
    (r"\bvssadmin\s+delete\b", "deletes restore points"), (r"\bbcdedit\b", "edits how Windows boots"),
    (r"\breg(\.exe)?\s+delete\s+hklm", "deletes system registry keys"),
    (r"remove-item\s+(-\w+\s+)*['\"]?hklm:", "deletes system registry keys"),
    (r"(remove-item|rm|del|rmdir|rd)\b[^|;&]*\b[a-z]:\\(windows|program files|programdata)\b",
     "deletes Windows or program files"),
    (r"(remove-item|rm|del|rmdir|rd)\b[^|;&]*\s['\"]?[a-z]:\\?['\"]?(\s|$)", "deletes a whole drive"),
    (r"\brm\s+-[a-z]*r[a-z]*f?[a-z]*\s+(/|~|/\*)(\s|$)", "deletes everything"),
    (r"\bmkfs(\.\w+)?\b", "formats a drive"), (r"\bdd\s+[^|;&]*of=/dev/", "overwrites a disk"),
    (r":\(\)\s*\{\s*:\|:&\s*\};:", "crashes the computer"),
    (r"\bset-mppreference\b[^|;&]*disable", "turns off virus protection"),
]


def blocked(code: str) -> Optional[str]:
    """Why this code is refused, or None."""
    c = (code or "").lower()
    return next((why for pat, why in BLOCKED if re.search(pat, c)), None)
