"""InsanePrime as its own program: the control API Jarvis Book Writer uses (key file, auth, every call), the link to
Jarvis's brain (key, offline, reviewed changes only), play-test reports (real Godot where installed, parsing and
comparison everywhere), the window's new buttons, and one window per user."""
from __future__ import annotations

import json
import os
import stat
import sys
import time
from pathlib import Path

import pytest
import requests

from insaneprime import drafts, paths, playtest, work
from insaneprime.apps.locate import find_app
from insaneprime.control import CONTROL_FILE, ControlServer, Controller
from insaneprime.jarvis_link import KEY_FILE, JarvisLink, JarvisNotConnected
from insaneprime.workspace import InsanePrimeError, StudioHub, activity

GODOT = find_app("godot")
needs_godot = pytest.mark.skipif(not GODOT, reason="Godot 4.8 isn't installed here")


@pytest.fixture
def hub(tmp_path):
    return StudioHub(tmp_path / "home", find=lambda a: GODOT if a == "godot" else None,
                     default_parent=tmp_path / "games", start=lambda cmd, cwd, **kw: None)


@pytest.fixture
def game(hub):
    return hub.create("Zombie Mall", "Survive the night in a shopping mall")


@pytest.fixture
def server(hub, tmp_path):
    shown = []
    s = ControlServer(Controller(hub, show=shown.append), tmp_path / "home", port=0)
    s.start()
    s.shown = shown
    yield s
    s.stop()


def call(s: ControlServer, op: str, key: str = "", **args):
    return requests.post(f"http://127.0.0.1:{s.port}/v1/call", json={"call": op, "args": args}, timeout=60,
                         headers={"Authorization": f"Bearer {key or s.token}"})


# ---- paths
def test_settings_and_games_go_to_their_own_places(tmp_path, monkeypatch):
    assert paths.home() == tmp_path / "insaneprime-home" and paths.home().is_dir()
    assert paths.games_dir() == tmp_path / "insaneprime-games"
    monkeypatch.delenv("INSANEPRIME_GAMES")
    monkeypatch.setenv("OneDrive", str(tmp_path / "od"))
    (tmp_path / "od").mkdir()
    assert paths.games_dir() == tmp_path / "od" / "Documents" / "InsanePrime Games"


def test_the_installed_commit_comes_from_version_json(tmp_path):
    (tmp_path / "version.json").write_text(json.dumps({"commit": "ABCDEF1234567"}))
    assert paths.installed_commit(tmp_path) == "abcdef1234567"
    (tmp_path / "version.json").write_text("{broken")
    assert paths.installed_commit(tmp_path) is None


# ---- the control API
def test_the_control_file_has_the_port_and_key_for_this_user_only(server, tmp_path):
    data = json.loads((tmp_path / "home" / CONTROL_FILE).read_text())
    assert data["port"] == server.port and data["token"] == server.token and data["pid"] == os.getpid()
    if not sys.platform.startswith("win"):
        assert stat.S_IMODE((tmp_path / "home" / CONTROL_FILE).stat().st_mode) == 0o600
    server.stop()
    assert not (tmp_path / "home" / CONTROL_FILE).exists()


def test_calls_need_the_key_and_browsers_are_refused(server):
    assert requests.get(f"http://127.0.0.1:{server.port}/v1/health", timeout=5).json()["app"] == "insaneprime"
    assert call(server, "status", key="wrong").status_code == 401
    r = requests.post(f"http://127.0.0.1:{server.port}/v1/call", json={"call": "status"}, timeout=5)
    assert r.status_code == 401
    r = requests.post(f"http://127.0.0.1:{server.port}/v1/call", json={"call": "status"}, timeout=5,
                      headers={"Authorization": f"Bearer {server.token}", "Origin": "https://evil.example"})
    assert r.status_code == 403
    r = requests.post(f"http://127.0.0.1:{server.port}/v1/call", data="{nope", timeout=5,
                      headers={"Authorization": f"Bearer {server.token}"})
    assert r.status_code == 400


def test_unknown_calls_and_arguments_are_explained(server):
    assert "has no" in call(server, "format_disk").json()["error"]
    assert "doesn't take" in call(server, "games", wipe=True).json()["error"]
    assert "no InsanePrime games" in call(server, "game").json()["error"]


def test_jarvis_makes_a_game_tells_it_and_proposes_a_change_that_waits_for_review(server, hub):
    made = call(server, "new_game", name="Moon Base", idea="Fix the base before the air runs out").json()
    assert made["ok"] and made["name"] == "Moon Base" and server.shown == [made["folder"]]
    assert call(server, "games").json()["games"][0]["name"] == "Moon Base"
    told = call(server, "tell", game="Moon Base", kind="suggestion", text="Add a rover").json()
    assert told["item"]["kind"] == "suggestion" and told["position"] == 1
    assert call(server, "queue", game="Moon Base").json()["order"] == [told["item"]["id"]]
    change = call(server, "propose_change", game="Moon Base", file="design/story.md",
                  content="# Story\nThe air is running out.\n", summary="first story").json()
    assert change["draft"] and "+The air is running out." in change["diff"]
    game = hub.find_project("Moon Base")
    assert "The air is running out" not in (game.root / "design/story.md").read_text()
    seen = call(server, "change", game="Moon Base", draft=change["draft"]).json()
    assert seen["file"] == "design/story.md" and seen["status"] == "proposed"
    assert call(server, "apply_change", game="Moon Base", draft=change["draft"]).json()["ok"]
    assert "The air is running out" in (game.root / "design/story.md").read_text()
    assert any(a["action"] == "jarvis_apply_change" and a["detail"] == "by Jarvis" for a in activity(game.root))


def test_reading_a_game_shows_its_plan_changes_queue_and_last_playtest(server, game):
    got = call(server, "game", game="Zombie Mall").json()
    assert got["name"] == "Zombie Mall" and got["changes"] == [] and got["playtest"] is None
    assert call(server, "plan", game="Zombie Mall").json()["steps"]
    assert call(server, "show", game="Zombie Mall").json()["shown"] == str(game.root)


def test_a_call_that_fails_inside_never_stops_the_server(server, monkeypatch, game):
    monkeypatch.setattr(server.controller, "status", lambda: 1 / 0)
    server.controller.calls["status"] = (server.controller.status, (), "read")
    assert "failed" in call(server, "status").json()["error"]
    assert call(server, "games").json()["games"]


def test_a_connection_that_never_sends_its_request_is_dropped(server):
    import socket
    assert server._server.RequestHandlerClass.timeout == 15
    server._server.RequestHandlerClass.timeout = 1
    idle = socket.create_connection(("127.0.0.1", server.port), timeout=10)
    try:
        idle.sendall(b"POST /v1/call HTTP/1.1\r\n")  # and then nothing more
        assert call(server, "games").status_code == 200
        start = time.monotonic()
        assert idle.recv(1024) == b"" and time.monotonic() - start < 8
    finally:
        idle.close()


def test_a_taken_port_falls_back_to_a_free_one(hub, tmp_path):
    first = ControlServer(Controller(hub), tmp_path / "a", port=0)
    port = first.start()
    second = ControlServer(Controller(hub), tmp_path / "b", port=port)
    try:
        assert second.start() != port
    finally:
        first.stop()
        second.stop()


# ---- Jarvis's help
class FakeJarvis:
    def __init__(self, text="# Brief\nYou are the last guard in the mall.\n", up=True, status="success"):
        self.text, self.up, self.status, self.sent = text, up, status, []

    def get(self, url, timeout):
        if not self.up:
            raise requests.ConnectionError("refused")
        return type("R", (), {"status_code": 200})()

    def post(self, url, data, timeout, headers):
        if not self.up:
            raise requests.ConnectionError("refused")
        body = json.loads(data)
        self.sent.append({"body": body, "auth": headers["Authorization"]})
        if body["operation"] == "status":
            results = [{"current": "gemini"}]
        else:
            results = [{"text": self.text, "model": "gemini-test", "ai_made": True}]
        payload = {"status": self.status, "results": results if self.status == "success" else [],
                   "error": None if self.status == "success" else {"code": "unavailable", "message": "quota"}}
        return type("R", (), {"status_code": 200, "json": lambda self_: payload})()


def link_with(tmp_path, fake, key="nx_game_key"):
    home = tmp_path / "jarvis"
    home.mkdir(exist_ok=True)
    if key:
        (home / KEY_FILE).write_text(key)
    return JarvisLink(home, post=fake.post, get=fake.get)


def test_without_jarvis_everything_else_works_and_it_says_why(tmp_path, game):
    assert not link_with(tmp_path, FakeJarvis(), key="").status()["connected"]
    off = link_with(tmp_path, FakeJarvis(up=False))
    st = off.status()
    assert not st["connected"] and "isn't running" in st["why"]
    with pytest.raises(JarvisNotConnected):
        off.write(game, "design/brief.md", "write the brief")
    assert drafts.pending(game) == []


def test_jarvis_writes_a_design_file_as_a_change_to_review(tmp_path, game):
    fake = FakeJarvis(text="```markdown\n# Brief\nYou are the last guard in the mall.\n```")
    link = link_with(tmp_path, fake)
    assert link.status()["connected"]
    out = link.write(game, "design/brief.md", "Turn my idea into a brief")
    sent = fake.sent[-1]
    assert sent["auth"] == "Bearer nx_game_key" and sent["body"]["destination"] == "brain"
    assert sent["body"]["payload"]["purpose"] == "game_design" and "Survive the night" in sent["body"]["payload"]["prompt"]
    assert out["ai_made"] and "+You are the last guard in the mall." in out["diff"] and "```" not in out["diff"]
    assert "last guard" not in (game.root / "design/brief.md").read_text()
    assert [c["id"] for c in drafts.pending(game)] == [out["draft"]]


def test_an_edit_made_while_jarvis_writes_is_never_overwritten(tmp_path, game):
    fake = FakeJarvis()
    brief = game.root / "design/brief.md"
    real_post = fake.post

    def post(url, data, timeout, headers):  # the author saves the brief while Jarvis is still writing
        if json.loads(data)["operation"] == "generate":
            brief.write_text("# Brief\nMy own new idea.\n", encoding="utf-8")
        return real_post(url, data, timeout, headers)
    link = JarvisLink(link_with(tmp_path, fake).home, post=post, get=fake.get)
    with pytest.raises(InsanePrimeError, match="changed while Jarvis was writing"):
        link.write(game, "design/brief.md", "rewrite the brief")
    assert brief.read_text(encoding="utf-8") == "# Brief\nMy own new idea.\n" and drafts.pending(game) == []
    assert activity(game.root)[-1]["action"] == "ask_jarvis" and not activity(game.root)[-1]["ok"]


def test_jarvis_only_writes_design_documents_and_errors_are_logged(tmp_path, game):
    link = link_with(tmp_path, FakeJarvis())
    for bad in ("game/scripts/player.gd", "design/../game/project.godot", "notes/tasks.json"):
        with pytest.raises(InsanePrimeError):
            link.write(game, bad, "change it")
    with pytest.raises(InsanePrimeError, match="quota"):
        link_with(tmp_path, FakeJarvis(status="error")).write(game, "design/story.md", "write the story")
    assert any(a["action"] == "ask_jarvis" and not a["ok"] for a in activity(game.root))


# ---- play-tests
def test_a_report_explains_what_went_wrong():
    raw = {"loaded": True, "scene": "res://scenes/main.tscn", "frames": 120, "frame_ms": [1, 2, 3, 40],
           "nodes": 9, "player": True, "player_name": "Player", "start_y": 1.0, "lowest_y": -30.0,
           "highest_y": 1.0, "moved_m": 0.1, "missing_actions": []}
    r = playtest.build_report(raw, "SCRIPT ERROR: Invalid call. Nonexistent function 'jump'\nGodot Engine v4.8", 0, 2)
    assert not r["ok"] and r["frame_ms"]["max"] == 40 and r["player"]["fell"]
    assert any("didn't move" in i for i in r["issues"]) and any("fell" in i for i in r["issues"])
    assert r["errors"] == ["SCRIPT ERROR: Invalid call. Nonexistent function 'jump'"]
    assert "stopped before" in playtest.build_report(None, "", 1, 2)["issues"][0]
    none = playtest.build_report({**raw, "player": False}, "", 0, 2)
    assert any("no player" in i for i in none["issues"])


def test_a_run_that_never_loaded_fixes_nothing_and_a_bad_exit_fails():
    old = {"at": "then", "ok": False, "loaded": True, "errors": ["SCRIPT ERROR: a"], "frame_ms": {"avg": 2.0}}
    stopped = playtest.build_report(None, "", 1, 2)
    assert playtest.compare(stopped, old)["fixed_errors"] == []
    raw = {"loaded": True, "scene": "res://scenes/main.tscn", "frames": 120, "frame_ms": [1, 2], "nodes": 3,
           "player": True, "player_name": "Player", "start_y": 1.0, "lowest_y": 1.0, "highest_y": 2.0,
           "moved_m": 5.0, "missing_actions": []}
    assert playtest.build_report(raw, "", 0, 2)["ok"]
    crashed = playtest.build_report(raw, "", 134, 2)
    assert not crashed["ok"] and any("exited with code 134" in i for i in crashed["issues"])


def test_comparing_reports_finds_new_and_fixed_errors_and_slowdowns():
    old = {"at": "then", "ok": False, "errors": ["SCRIPT ERROR: a"], "frame_ms": {"avg": 2.0}}
    new = {"ok": False, "loaded": True, "errors": ["SCRIPT ERROR: b"], "frame_ms": {"avg": 9.0}}
    c = playtest.compare(new, old)
    assert c["new_errors"] == ["SCRIPT ERROR: b"] and c["fixed_errors"] == ["SCRIPT ERROR: a"] and c["slower"]
    assert playtest.compare({"ok": True, "errors": [], "frame_ms": {"avg": 2.1}}, old)["summary"].endswith("it passes now")
    assert playtest.compare(new, None)["first"]


def test_a_playtest_without_godot_says_so(game):
    with pytest.raises(InsanePrimeError, match="isn't set up"):
        playtest.play(game, "")


@needs_godot
def test_real_godot_plays_the_starter_game_and_keeps_each_report(game):
    first = playtest.play(game, GODOT, 3)
    assert first["ok"], first["issues"]
    assert first["loaded"] and first["frames"] == 180 and first["player"]["moved_m"] > 1 and first["player"]["jumped"]
    assert first["compared"]["first"] and not (game.game_dir / playtest.RUNNER).exists()
    script = game.game_dir / "scripts" / "player.gd"
    script.write_text(script.read_text().replace("move_and_slide()", "move_and_slide()\n\tcall(\"no_such_thing\")"))
    second = playtest.play(game, GODOT, 2)
    assert not second["ok"] and second["compared"]["new_errors"]
    assert "passed last time and fails now" in second["compared"]["summary"]
    assert [r["id"] for r in playtest.reports(game)] == [second["id"], first["id"]]


# ---- the window
def test_the_window_play_tests_asks_jarvis_and_shows_jarvis_status(qapp, hub, game, tmp_path, monkeypatch):
    from insaneprime.app import MainWindow
    fake = FakeJarvis()
    win = MainWindow(hub, link_with(tmp_path, fake), ask=lambda *a: True)
    studio = win.studio
    wait(qapp, lambda: "connected" in studio.jarvis_label.text())
    assert "Jarvis is connected" in studio.jarvis_label.text()
    win.bring_up(str(game.root))
    wait(qapp, lambda: studio.ask_btn.isEnabled())
    assert studio.ask_jarvis("design/brief.md", "write the brief")
    wait(qapp, lambda: studio.changes.count() == 1)
    assert "last guard" in studio.view.toPlainText()
    monkeypatch.setattr(playtest, "play", lambda p, godot, seconds=10: {
        "ok": True, "issues": [], "seconds": 10, "frames": 600, "scene": "res://scenes/main.tscn",
        "player": {"found": True, "name": "Player", "moved_m": 9.5, "jumped": True}, "frame_ms": {"avg": 0.1, "max": 1},
        "compared": {"summary": "first play-test of this game"}})
    if studio.buttons["playtest"].isEnabled():
        assert studio.act("playtest")
        wait(qapp, lambda: "play-test passed" in studio.view.toPlainText())
    win.close()


def test_closing_a_studio_started_for_jarvis_only_hides_it(qapp, hub, game, tmp_path):
    from insaneprime.app import MainWindow, hand_off
    name = f"InsanePrime-test-{os.getpid()}-{time.monotonic_ns()}"
    win = MainWindow(hub, link_with(tmp_path, FakeJarvis(up=False)))
    assert win.listen(name)
    win.show()
    qapp.setQuitOnLastWindowClosed(False)
    try:
        win.close()
        assert not win.isVisible() and not win.studio._closed
        assert from_another_launch(qapp, name, {"show": True, "game": str(game.root)})
        wait(qapp, lambda: win.isVisible())
    finally:
        qapp.setQuitOnLastWindowClosed(True)
    win.close()
    assert win.studio._closed and not hand_off(name, {"show": True})


def test_the_window_works_without_jarvis(qapp, hub, game, tmp_path):
    from insaneprime.app import MainWindow
    win = MainWindow(hub, link_with(tmp_path, FakeJarvis(up=False)))
    wait(qapp, lambda: "connected" in win.studio.jarvis_label.text())
    assert "isn't connected" in win.studio.jarvis_label.text()
    win.close()


def test_a_second_launch_hands_off_to_the_running_window(qapp, hub, game, tmp_path):
    from insaneprime.app import MainWindow, hand_off
    name = f"InsanePrime-test-{os.getpid()}-{time.monotonic_ns()}"
    assert not hand_off(name, {"show": True})
    win = MainWindow(hub)
    assert win.listen(name)
    assert from_another_launch(qapp, name, {"show": True, "game": str(game.root)})
    wait(qapp, lambda: win.studio.project is not None and win.isVisible())
    assert win.studio.project.root == game.root
    win.close()


def from_another_launch(qapp, name: str, message: dict) -> bool:
    """A second InsanePrime is a second process; the running one keeps its event loop going meanwhile."""
    import subprocess
    code = ("import json, sys\nfrom PyQt6.QtCore import QCoreApplication\nfrom insaneprime.app import hand_off\n"
            "app = QCoreApplication([])\nsys.exit(0 if hand_off(sys.argv[1], json.loads(sys.argv[2])) else 3)\n")
    proc = subprocess.Popen([sys.executable, "-c", code, name, json.dumps(message)],
                            cwd=Path(__file__).resolve().parents[1])
    wait(qapp, lambda: proc.poll() is not None, 60)
    return proc.returncode == 0


def wait(qapp, ok, seconds=20.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        qapp.processEvents()
        if ok():
            return
        time.sleep(0.02)
    raise AssertionError("timed out")


# ---- the installer
INSTALLER = (Path(__file__).resolve().parents[1] / "scripts" / "install_windows.ps1").read_text(encoding="utf-8")


def test_the_installer_puts_the_icon_on_the_onedrive_desktop():
    assert "Join-Path $env:OneDrive 'Desktop'" in INSTALLER
    assert INSTALLER.index("$env:OneDrive 'Desktop'") < INSTALLER.index("GetFolderPath('Desktop')")
    assert "'InsanePrime Game Studio.lnk'" in INSTALLER and "(Join-Path $root 'launcher.pyw')" in INSTALLER
    assert "insaneprime\\assets\\insaneprime.ico" in INSTALLER
    assert (Path(__file__).resolve().parents[1] / "insaneprime" / "assets" / "insaneprime.ico").read_bytes()[:4] == \
        b"\x00\x00\x01\x00"


def test_the_installer_only_stops_insaneprime_and_keeps_games_and_settings():
    assert "-like '*-m insaneprime*'" in INSTALLER and "jarvis_books*'" not in INSTALLER
    assert "repos/hawpetossjustin25-collab/insaneprime/" in INSTALLER
    removed = [ln for ln in INSTALLER.splitlines() if "Remove-Item -Recurse" in ln]
    assert removed and all(any(v in ln for v in ("$new", "$old", "$tmp", "'app.next'")) for ln in removed)
    assert "app.next" not in INSTALLER.replace("(Join-Path $root 'app.next'), (Join-Path $root 'app.next.tmp')", "")
    assert 'throw "tests failed' in INSTALLER


def test_a_failed_install_leaves_the_working_program_in_place():
    tested = INSTALLER.index("Push-Location $new")
    assert INSTALLER.index("-r (Join-Path $new 'requirements-dev.txt')") < tested
    assert tested < INSTALLER.index('throw "tests failed') < INSTALLER.index("Move-Item $app $old") \
        < INSTALLER.index("Move-Item $new $app")
    assert "Remove-Item -Recurse -Force $app" not in INSTALLER
    swap = INSTALLER[INSTALLER.index("$old = Join-Path $root 'app.old'"):]
    assert swap.index("$ErrorActionPreference = 'Stop'") < swap.index("Move-Item $app $old")
    assert swap.index("catch {") < swap.index("Move-Item $old $app") < swap.rindex("Remove-Item -Recurse -Force $old")


def test_the_installer_still_makes_the_icon_when_onedrive_isnt_set():
    assert "if ($env:OneDrive) { Join-Path $env:OneDrive 'Desktop' } else { '' }" in INSTALLER
    assert "if (-not $desktop -or -not (Test-Path $desktop))" in INSTALLER


def test_python_m_insaneprime_is_the_program():
    import subprocess
    r = subprocess.run([sys.executable, "-m", "insaneprime", "--help"], capture_output=True, text=True, timeout=60,
                       cwd=Path(__file__).resolve().parents[1], env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert r.returncode == 0 and "InsanePrime Game Studio" in r.stdout and "--game" in r.stdout


def test_lines_the_game_prints_itself_are_not_errors():
    log = ("Invalid call count: 0\nplayer is a null instance? no\nmy ERROR: counter 0\n"
           "SCRIPT ERROR: Invalid call. Nonexistent function 'jump'\n"
           "ERROR: Failed loading resource: res://x.tscn\nUSER ERROR: from push_error\n")
    assert playtest.problems_in(log) == [
        "SCRIPT ERROR: Invalid call. Nonexistent function 'jump'",
        "ERROR: Failed loading resource: res://x.tscn",
        "USER ERROR: from push_error",
    ]
