import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def pytest_configure(config):
    """CI and the RSI set INSANEPRIME_REQUIRE_GODOT=1: there a missing Godot is an error, not skipped Godot tests."""
    if os.environ.get("INSANEPRIME_REQUIRE_GODOT") == "1":
        from insaneprime.apps.locate import find_app
        if not find_app("godot"):
            raise pytest.UsageError("INSANEPRIME_REQUIRE_GODOT=1 but Godot 4.8 wasn't found (set INSANEPRIME_GODOT)")


@pytest.fixture(autouse=True)
def private_homes(tmp_path, monkeypatch):
    """Tests never touch the real InsanePrime settings, games or Jarvis Book Writer's key on this computer."""
    monkeypatch.setenv("INSANEPRIME_HOME", str(tmp_path / "insaneprime-home"))
    monkeypatch.setenv("INSANEPRIME_GAMES", str(tmp_path / "insaneprime-games"))
    monkeypatch.setenv("JARVIS_BOOKS_HOME", str(tmp_path / "jarvis-home"))
    monkeypatch.setenv("JARVIS_BOOKS_MIRROR", str(tmp_path / "jarvis-books"))
    monkeypatch.delenv("INSANEPRIME_GITHUB_TOKEN", raising=False)
    from insaneprime import suggestions

    def offline(*a, **kw):
        raise OSError("tests never reach the real GitHub")
    monkeypatch.setattr(suggestions, "git_token", lambda *a, **kw: None)  # nor the real sign-in
    monkeypatch.setattr(suggestions, "http", offline)


@pytest.fixture(scope="session")
def qapp():
    from PyQt6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])
