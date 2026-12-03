"""A repository's RSI settings, from .rsi.json at its root. Paths are POSIX globs relative to the root."""
from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass, field
from pathlib import Path

FILE = ".rsi.json"
# Never edited by the RSI whatever a repository says: its own engine, CI, and anything holding secrets.
ALWAYS_PROTECTED = (".github/*", ".github/**", "rsi/*", "rsi/**", ".rsi.json", ".rsi/**", ".git/**", "*.key", "*.pem",
                    ".env", ".env.*", "**/.env", "**/*.key", "**/*.pem", "third_party/**", "THIRD_PARTY_NOTICES.md")


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    product: str
    description: str
    test_command: list[str]
    test_globs: list[str] = field(default_factory=lambda: ["tests/**"])
    test_pattern: str = r"^\s*(?:async\s+)?def (test_\w+)|\b(?:it|test)\(\s*['\"`]([^'\"`]+)"
    protected: list[str] = field(default_factory=list)
    always_read: list[str] = field(default_factory=lambda: ["AGENTS.md", "README.md"])
    goals: list[str] = field(default_factory=list)
    scout_queries: list[str] = field(default_factory=list)
    prefer_models: list[str] = field(default_factory=list)
    max_calls: int = 16
    max_attempts: int = 6
    fresh_every: int = 3
    max_files: int = 12
    max_changed_lines: int = 1500
    max_file_bytes: int = 200_000
    test_timeout_s: int = 3600
    prompt_cap_chars: int = 400_000

    def is_protected(self, path: str) -> bool:
        return any(fnmatch.fnmatchcase(path, g) for g in (*ALWAYS_PROTECTED, *self.protected))

    def is_test(self, path: str) -> bool:
        return any(fnmatch.fnmatchcase(path, g) for g in self.test_globs)


def load(root: Path) -> Config:
    try:
        raw = json.loads((Path(root) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"{FILE} is missing or broken ({exc})") from None
    if not isinstance(raw, dict):
        raise ConfigError(f"{FILE} must be a JSON object")
    known = set(Config.__dataclass_fields__)
    extra = set(raw) - known
    if extra:
        raise ConfigError(f"{FILE} has unknown settings: {', '.join(sorted(extra))}")
    for need in ("product", "description", "test_command"):
        if not raw.get(need):
            raise ConfigError(f"{FILE} needs {need}")
    if not (isinstance(raw["test_command"], list) and all(isinstance(x, str) for x in raw["test_command"])):
        raise ConfigError("test_command must be a list of words, e.g. [\"python\", \"-m\", \"pytest\", \"-q\"]")
    return Config(**raw)
