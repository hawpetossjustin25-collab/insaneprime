"""InsanePrime in Jarvis: game workspaces (create, open, recent, safe paths, schema), app settings and launching
with argument lists, the game run's output, real Godot 4.8 checks of the starter game (skipped where Godot isn't
installed), reviewed changes (diff, hash check, backup), tasks, lessons, the tools behind the yes/no gate, and the
tab."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from insaneprime import drafts
from insaneprime.workspace import (FOLDERS, PROJECT_FILE, REQUIRED, SCHEMA, InsanePrimeError,
                                                StudioHub, activity, create_workspace, log_activity,
                                                open_workspace, safe_path)
from insaneprime.apps.locate import APPS, find_app

GODOT = find_app("godot")
needs_godot = pytest.mark.skipif(not GODOT, reason="Godot 4.8 isn't installed here")


class FakeStart:
    """Records each program start instead of running it."""

    def __init__(self):
        self.calls = []

    def __call__(self, cmd, cwd, **kw):
        assert isinstance(cmd, list) and all(isinstance(c, str) for c in cmd)
        assert "shell" not in kw
        self.calls.append({"cmd": cmd, "cwd": Path(cwd), **kw})
        return subprocess.Popen([sys.executable, "-c", "pass"])


@pytest.fixture
def apps(tmp_path):
    out = {}
    for a in APPS:
        f = tmp_path / "apps" / f"{a}.exe"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("")
        out[a] = str(f)
    return out


@pytest.fixture
def hub(tmp_path, apps):
    return StudioHub(tmp_path / "jarvis", start=FakeStart(), find=lambda a: apps.get(a),
                     default_parent=tmp_path / "games")


@pytest.fixture
def game(hub):
    return hub.create("Zombie Mall", "Survive the night in a shopping mall")


# ---- workspaces
def test_a_new_game_has_the_spec_layout_and_a_relative_project_file(game, tmp_path):
    root = tmp_path / "games" / "Zombie Mall"
    assert game.root == root and root.is_dir()
    for rel in REQUIRED:
        assert (root / rel).is_file(), rel
    for folder in FOLDERS:
        assert (root / folder).is_dir(), folder
    data = json.loads((root / PROJECT_FILE).read_text(encoding="utf-8"))
    assert data["schemaVersion"] == SCHEMA and data["name"] == "Zombie Mall"
    assert data["engine"] == {"kind": "godot", "projectPath": "game/project.godot", "targetVersion": "4.8"}
    assert str(tmp_path) not in json.dumps(data)  # only relative paths, so the folder can move
    assert 'config/name="Zombie Mall"' in (root / "game/project.godot").read_text(encoding="utf-8")
    assert "Survive the night in a shopping mall" in (root / "design/brief.md").read_text(encoding="utf-8")
    assert "__GAME" not in "".join(f.read_text(encoding="utf-8") for f in root.rglob("*.md"))
    assert not [p for p in (tmp_path / "games").iterdir() if p.name.startswith(".")]  # no temp folder left
    assert activity(root)[0]["action"] == "create"


@pytest.mark.parametrize("bad", ["", "  ", "../evil", "a/b", "con", "Name.", "x" * 65, "-dash", "a\\b", "x:y"])
def test_unsafe_game_names_are_refused(bad, tmp_path):
    with pytest.raises(InsanePrimeError):
        create_workspace(bad, tmp_path)
    assert not any(tmp_path.iterdir())


def test_an_existing_folder_is_never_touched(tmp_path):
    keep = tmp_path / "Mine" / "important.txt"
    keep.parent.mkdir()
    keep.write_text("mine")
    with pytest.raises(InsanePrimeError, match="already exists"):
        create_workspace("Mine", tmp_path)
    assert keep.read_text() == "mine" and len(list(keep.parent.iterdir())) == 1


def test_an_empty_folder_with_the_name_is_used(tmp_path):
    (tmp_path / "Empty").mkdir()
    assert create_workspace("Empty", tmp_path).root == tmp_path / "Empty"


def test_a_failed_create_leaves_nothing_under_the_real_name(tmp_path, monkeypatch):
    import insaneprime.workspace as ws
    monkeypatch.setattr(ws, "REQUIRED", (*ws.REQUIRED, "no/such/file"))
    with pytest.raises(InsanePrimeError, match="check the workspace"):
        create_workspace("Broken", tmp_path)
    assert not (tmp_path / "Broken").exists()


def test_opening_checks_the_project_file(game, tmp_path):
    assert open_workspace(game.root) == open_workspace(game.root / PROJECT_FILE)
    with pytest.raises(InsanePrimeError, match="isn't an InsanePrime game"):
        open_workspace(tmp_path)
    f = game.root / PROJECT_FILE
    good = f.read_text(encoding="utf-8")
    f.write_text("{not json", encoding="utf-8")
    with pytest.raises(InsanePrimeError, match="can't be read"):
        open_workspace(game.root)
    f.write_text(json.dumps({**json.loads(good), "schemaVersion": 99}), encoding="utf-8")
    with pytest.raises(InsanePrimeError, match="schema version 99"):
        open_workspace(game.root)
    f.write_text(json.dumps({**json.loads(good), "engine": {"projectPath": "../outside/project.godot"}}),
                 encoding="utf-8")
    with pytest.raises(InsanePrimeError, match="outside"):
        open_workspace(game.root)
    f.write_text(good, encoding="utf-8")
    (game.root / "game/project.godot").unlink()
    with pytest.raises(InsanePrimeError, match="Godot project"):
        open_workspace(game.root)


def test_a_moved_game_still_opens(game, tmp_path):
    moved = tmp_path / "elsewhere" / "Moved"
    moved.parent.mkdir()
    game.root.rename(moved)
    p = open_workspace(moved)
    assert p.root == moved.resolve() and p.game_dir == (moved / "game").resolve()


@pytest.mark.parametrize("rel", ["../x", "/etc/passwd", "C:/Windows", "c:\\x", "design/../../x", ""])
def test_paths_outside_the_game_are_refused(game, rel):
    with pytest.raises(InsanePrimeError):
        safe_path(game.root, rel)


def test_paths_inside_the_game_are_allowed(game):
    assert safe_path(game.root, "design\\brief.md") == (game.root / "design" / "brief.md").resolve()
    assert safe_path(game.root, "assets/source/../export") == (game.root / "assets" / "export").resolve()


def test_recent_games_are_newest_first_without_repeats_and_show_missing_ones(hub, tmp_path):
    a = hub.create("Alpha")
    b = hub.create("Beta")
    hub.open(str(a.root))
    names = [g.get("name") for g in hub.recent()]
    assert names == ["Alpha", "Beta"]
    import shutil
    shutil.rmtree(b.root)
    missing = [g for g in hub.recent() if "missing" in g]
    assert len(missing) == 1 and missing[0]["folder"] == str(b.root)
    for i in range(20):
        hub.create(f"G{i}")
    assert len(hub.settings()["recent"]) == 12


def test_finding_a_game_by_name_or_the_newest(hub):
    hub.create("Zombie Mall")
    hub.create("Sky Realm")
    assert hub.find_project("").name == "Sky Realm"
    assert hub.find_project("zombie").name == "Zombie Mall"
    with pytest.raises(InsanePrimeError, match="no game called"):
        hub.find_project("Nope")


def test_no_games_yet_says_so(hub):
    with pytest.raises(InsanePrimeError, match="no InsanePrime games yet"):
        hub.find_project("")


def test_corrupt_settings_start_fresh(hub):
    hub.home.mkdir(parents=True, exist_ok=True)
    (hub.home / "insaneprime.json").write_text("garbage", encoding="utf-8")
    assert hub.settings()["recent"] == [] and hub.recent() == []


def test_activity_log_is_one_json_line_per_action_and_skips_bad_lines(game):
    log_activity(game.root, "x", False, "y" * 900, extra=1)
    with open(game.root / "notes/activity.jsonl", "a", encoding="utf-8") as f:
        f.write("not json\n")
    entries = activity(game.root)
    assert entries[-1]["action"] == "x" and entries[-1]["ok"] is False and entries[-1]["extra"] == 1
    assert len(entries[-1]["detail"]) == 500


# ---- apps
def test_apps_are_found_and_a_chosen_path_wins(hub, apps, tmp_path):
    assert all(v["ready"] for v in hub.tools().values())
    mine = tmp_path / "my_blender.exe"
    mine.write_text("")
    assert hub.set_app_path("blender", str(mine))["path"] == str(mine)
    assert hub.app_path("blender") == str(mine)
    with pytest.raises(InsanePrimeError, match="isn't a program file"):
        hub.set_app_path("blender", str(tmp_path / "missing.exe"))
    with pytest.raises(InsanePrimeError, match="app is one of"):
        hub.set_app_path("photoshop", str(mine))
    hub.set_app_path("blender", "")
    assert hub.app_path("blender") == apps["blender"]


def test_a_missing_art_app_doesnt_block_making_a_game(tmp_path):
    h = StudioHub(tmp_path / "j", start=FakeStart(), find=lambda a: None, default_parent=tmp_path / "g")
    p = h.create("No Tools")
    tools = h.tools()
    assert not tools["krita"]["ready"] and "optional" in tools["krita"]["note"]
    assert "needed" in tools["godot"]["note"]
    with pytest.raises(InsanePrimeError, match="Krita isn't set up"):
        h.open_app(p, "krita")
    with pytest.raises(InsanePrimeError, match="Godot 4.8 Game Studio isn't set up"):
        h.run_game(p)
    assert h.start.calls == []


def test_godot_opens_the_game_folder_as_an_argument_list(hub, game, tmp_path):
    hub.set_app_path("godot", str(_console(tmp_path)))
    hub.open_godot(game)
    call = hub.start.calls[-1]
    assert call["cmd"] == [str(tmp_path / "Godot_v4.8_win64.exe"), "--editor", "--path", str(game.game_dir)]
    assert activity(game.root)[-1]["action"] == "open_godot"


def _console(tmp_path):
    (tmp_path / "Godot_v4.8_win64.exe").write_text("")
    f = tmp_path / "Godot_v4.8_win64_console.exe"
    f.write_text("")
    return f


def test_art_apps_open_in_their_source_folder_and_files_in_the_right_app(hub, game, apps):
    hub.open_app(game, "blender")
    assert hub.start.calls[-1]["cmd"] == [apps["blender"]]
    assert hub.start.calls[-1]["cwd"] == (game.root / "assets/source/blender").resolve()
    for name, app in (("hero.blend", "blender"), ("menu.kra", "krita"), ("rust.ptex", "material_maker")):
        f = game.root / "assets/source" / app / name
        f.write_text("x")
        r = hub.open_file(game, f"assets/source/{app}/{name}")
        assert r["ok"] and hub.start.calls[-1]["cmd"] == [apps[app], str(f.resolve())]
    assert (game.root / "assets/source/blender/hero.blend").read_text() == "x"  # opening never changes it
    with pytest.raises(InsanePrimeError, match="outside"):
        hub.open_file(game, "../../etc/passwd")
    with pytest.raises(InsanePrimeError, match="isn't in"):
        hub.open_file(game, "assets/source/blender/missing.blend")
    (game.root / "notes/thing.xyz").write_text("x")
    with pytest.raises(InsanePrimeError, match="say which app"):
        hub.open_file(game, "notes/thing.xyz")


def test_a_run_keeps_the_games_output_and_logs_how_it_ended(tmp_path):
    fake_godot = tmp_path / "godot.py"
    fake_godot.write_text("import sys\nprint('Godot Engine v4.8')\nprint('SCRIPT ERROR: oops')\nsys.exit(3)\n")
    runs = []

    def start(cmd, cwd, **kw):
        runs.append(cmd)
        return subprocess.Popen([sys.executable, str(fake_godot)], cwd=cwd, **kw)
    h = StudioHub(tmp_path / "j", start=start, find=lambda a: str(fake_godot), default_parent=tmp_path / "g")
    p = h.create("Runner")
    assert h.run_output(p)["note"]
    assert h.run_game(p)["started"]
    assert runs[-1] == [str(fake_godot), "--path", str(p.game_dir)]
    deadline = time.time() + 20
    while time.time() < deadline and not any(e["action"] == "game_closed" for e in activity(p.root)):
        time.sleep(0.05)
    out = h.run_output(p)
    assert out["running"] is False and out["exit"] == 3
    assert out["output"] == ["Godot Engine v4.8", "SCRIPT ERROR: oops"]
    closed = activity(p.root)[-1]
    assert closed["action"] == "game_closed" and closed["ok"] is False and "oops" in closed["detail"]


def test_a_running_game_isnt_started_twice(tmp_path):
    slow = tmp_path / "slow.py"
    slow.write_text("import time\ntime.sleep(30)\n")
    procs = []

    def start(cmd, cwd, **kw):
        procs.append(subprocess.Popen([sys.executable, str(slow)], cwd=cwd, **kw))
        return procs[-1]
    h = StudioHub(tmp_path / "j", start=start, find=lambda a: str(slow), default_parent=tmp_path / "g")
    p = h.create("Once")
    try:
        h.run_game(p)
        assert h.run_game(p)["already_running"] and len(procs) == 1
        assert h.status(p)["running"]
    finally:
        for pr in procs:
            pr.kill()
            pr.wait()


@needs_godot
def test_the_starter_game_loads_in_real_godot(tmp_path):
    h = StudioHub(tmp_path / "j", default_parent=tmp_path / "g")
    p = h.create("Real Check", "a walk on a floor")
    r = h.check_game(p)
    assert r["ok"], r
    assert r["root"] == "Main" and {"Player", "Camera", "Floor", "Sun"} <= set(r["nodes"])
    assert activity(p.root)[-1]["action"] == "check_game" and activity(p.root)[-1]["ok"]


@needs_godot
def test_real_godot_reports_a_broken_script(tmp_path):
    h = StudioHub(tmp_path / "j", default_parent=tmp_path / "g")
    p = h.create("Broken Script")
    (p.root / "game/scripts/player.gd").write_text("extends CharacterBody3D\nfunc _ready(\n", encoding="utf-8")
    r = h.check_game(p)
    assert not r["ok"]
    assert activity(p.root)[-1]["ok"] is False


def test_template_world_environment(hub):
    template_scene = Path(__file__).parent.parent / "insaneprime" / "template" / "game" / "scenes" / "main.tscn"
    assert template_scene.is_file()
    game = hub.create("Env Test Game")
    game_scene = game.root / "game" / "scenes" / "main.tscn"
    assert game_scene.is_file()

    for scene_file in (template_scene, game_scene):
        text = scene_file.read_text(encoding="utf-8")
        assert '[sub_resource type="ProceduralSkyMaterial" id="Sky_mat"]' in text
        assert '[sub_resource type="Sky" id="Sky_main"]' in text
        assert 'sky_material = SubResource("Sky_mat")' in text
        assert '[sub_resource type="Environment" id="Environment_main"]' in text
        assert "background_mode = 2" in text
        assert 'sky = SubResource("Sky_main")' in text
        assert "ambient_light_source = 3" in text
        assert "tonemap_mode = 3" in text
        assert "glow_enabled = true" in text
        assert "adjustment_enabled = true" in text
        assert '[node name="WorldEnvironment" type="WorldEnvironment" parent="."]' in text
        assert 'environment = SubResource("Environment_main")' in text
        assert '[node name="Sun" type="DirectionalLight3D" parent="."]' in text
        assert "shadow_enabled = true" in text
        assert "directional_shadow_blend_splits = true" in text


# ---- reviewed changes
def test_a_change_is_only_a_diff_until_it_is_applied_with_a_backup(game):
    brief = game.root / "design/brief.md"
    before = brief.read_text(encoding="utf-8")
    r = drafts.propose(game, "design/brief.md", before + "\n## Night\n\nThe mall is dark.\n", "make it night")
    assert "+## Night" in r["diff"] and not r["new_file"]
    assert brief.read_text(encoding="utf-8") == before
    assert [d["id"] for d in drafts.pending(game)] == [r["draft"]]
    out = drafts.apply(game, r["draft"])
    assert "The mall is dark." in brief.read_text(encoding="utf-8")
    assert (game.root / out["backup"]).read_text(encoding="utf-8") == before
    assert drafts.pending(game) == []
    with pytest.raises(InsanePrimeError, match="already applied"):
        drafts.apply(game, r["draft"])


def test_a_file_changed_since_the_draft_is_not_overwritten(game):
    brief = game.root / "design/brief.md"
    r = drafts.propose(game, "design/brief.md", "new text")
    brief.write_text("the author edited it", encoding="utf-8")
    with pytest.raises(InsanePrimeError, match="changed since"):
        drafts.apply(game, r["draft"])
    assert brief.read_text(encoding="utf-8") == "the author edited it"
    assert drafts.load(game, r["draft"])["status"] == "stale"


def test_a_new_file_is_created_and_a_draft_for_it_goes_stale_if_someone_makes_it_first(game):
    r = drafts.propose(game, "design/characters/rook.md", "# Rook\n")
    assert r["new_file"]
    drafts.apply(game, r["draft"])
    assert (game.root / "design/characters/rook.md").read_text(encoding="utf-8") == "# Rook\n"
    r2 = drafts.propose(game, "design/quests/q1.md", "# Q1\n")
    (game.root / "design/quests/q1.md").write_text("mine", encoding="utf-8")
    with pytest.raises(InsanePrimeError, match="changed since"):
        drafts.apply(game, r2["draft"])


@pytest.mark.parametrize("rel", ["insaneprime.project.json", "assets/source/blender/a.blend", "../x.md",
                                 "notes/activity.jsonl", "notes/drafts/x.json", "game/project.godot",
                                 "design/model.blend"])
def test_jarvis_cant_change_project_source_art_or_his_own_records(game, rel):
    with pytest.raises(InsanePrimeError):
        drafts.propose(game, rel, "x")


def test_reject_and_unchanged_and_unknown_drafts(game):
    with pytest.raises(InsanePrimeError, match="already says exactly"):
        drafts.propose(game, "design/brief.md", (game.root / "design/brief.md").read_text(encoding="utf-8"))
    r = drafts.propose(game, "design/story.md", "other")
    drafts.reject(game, r["draft"])
    assert drafts.pending(game) == [] and "other" not in (game.root / "design/story.md").read_text()
    for bad in ("nope", "../../x"):
        with pytest.raises(InsanePrimeError, match="no draft"):
            drafts.load(game, bad)


def test_tasks_are_kept_in_the_task_list(game):
    drafts.add_task(game, "Model the hero", "art")
    drafts.add_task(game, "Add a zombie", "godot")
    assert [(t["id"], t["stage"]) for t in drafts.tasks(game)] == [(1, "art"), (2, "godot")]
    with pytest.raises(InsanePrimeError):
        drafts.add_task(game, "  ")


# ---- lessons
@pytest.fixture
def qapp():
    from PyQt6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _wait(qapp, cond, s=10):
    end = time.time() + s
    while time.time() < end and not cond():
        qapp.processEvents()
        time.sleep(0.02)
    assert cond()


def test_the_tab_makes_opens_runs_and_reviews(qapp, hub, apps, tmp_path):
    from insaneprime.ui.studio import InsanePrimeTab
    asked = []
    tab = InsanePrimeTab(hub, ask=lambda title, text: asked.append(text) or True)
    try:
        _wait(qapp, lambda: not tab._busy)
        assert not tab.buttons["run"].isEnabled()
        assert tab.new_game("Tab Game", "made from the tab")
        _wait(qapp, lambda: not tab._busy and tab.recent.count() == 1)
        assert "Tab Game" in tab.header.text() and tab.buttons["run"].isEnabled()
        assert "Next steps" in tab.view.toPlainText() and "Model the player in Blender" in tab.view.toPlainText()
        assert tab.act("blender") and hub.start.calls[-1]["cmd"] == [apps["blender"]]
        assert tab.act("godot") and "--editor" in hub.start.calls[-1]["cmd"]
        p = tab.project
        d = drafts.propose(p, "design/story.md", "# Story\nA new story.\n", "new story")
        tab.refresh()
        _wait(qapp, lambda: not tab._busy and tab.changes.count() == 1)
        tab.changes.setCurrentRow(0)
        tab.show_change(d["draft"])
        assert "A new story." in tab.view.toPlainText()
        assert tab.decide(True) and asked and "design/story.md" in asked[0]
        assert "A new story." in (p.root / "design/story.md").read_text(encoding="utf-8")
        _wait(qapp, lambda: not tab._busy and tab.changes.count() == 0)
        assert not tab.new_game("Tab Game")  # already exists: shown, not raised
        assert "already exists" in tab.view.toPlainText()
        assert not tab.load(str(tmp_path / "nothing"))
        assert tab.choose_app("krita", str(Path(apps["krita"])))
    finally:
        tab.shutdown()


def test_the_plan_shrinks_as_the_game_is_made(game):
    from insaneprime import plan
    root = game.root
    (root / "design/characters/hero.md").write_text("# Hero\n", encoding="utf-8")
    (root / "assets/source/blender/hero.blend").write_bytes(b"BLENDER")
    (root / "assets/export/models/hero.glb").write_bytes(b"glTF")
    (root / "game/assets/hero.glb").write_bytes(b"glTF")
    scene = root / "game/scenes/main.tscn"
    scene.write_text(scene.read_text(encoding="utf-8").replace("CapsuleMesh_player", "HeroMesh"), encoding="utf-8")
    log_activity(root, "check_game", True, "9 nodes")
    titles = {s["title"] for s in plan.plan(game)["steps"]}
    for done in ("Describe the main character", "Model the player in Blender", "Export the player model as .glb",
                 "Copy the exported art into game/assets", "Replace the placeholder capsule with the player model",
                 "Check the game loads in Godot"):
        assert done not in titles
    log_activity(root, "check_game", False, "error")
    assert "Check the game loads in Godot (the last check failed)" in {s["title"] for s in plan.plan(game)["steps"]}


def test_saving_the_plan_adds_each_step_once_and_finishing_marks_it(game):
    from insaneprime import plan
    n = len(plan.plan(game)["steps"])
    assert plan.save_plan(game)["added"] == n
    assert plan.plan(game)["steps"] == [] and len(plan.plan(game)["open_tasks"]) == n
    assert plan.save_plan(game)["added"] == 0
    t = drafts.finish_task(game, 1)
    assert t["done"] and len(plan.plan(game)["open_tasks"]) == n - 1
    with pytest.raises(InsanePrimeError, match="no task 999"):
        drafts.finish_task(game, 999)


def test_a_draft_path_is_judged_by_where_it_leads_not_how_it_is_spelled(game):
    for sneaky in ("design/../insaneprime.project.json", "design/../notes/activity.jsonl",
                   "design/../notes/drafts/x.json", "game/scripts/../project.godot"):
        with pytest.raises(InsanePrimeError):
            drafts.propose(game, sneaky, "{}")
    r = drafts.propose(game, "design/../design/story.md", "# Story\nA quiet mall.\n")
    assert r["file"] == "design/story.md"


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="no symlinks here")
def test_a_linked_notes_folder_outside_the_game_is_never_written(game, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    shutil.rmtree(game.root / "notes")
    try:
        os.symlink(outside, game.root / "notes", target_is_directory=True)
    except OSError:
        pytest.skip("this account can't make symlinks")
    with pytest.raises(InsanePrimeError, match="outside the game folder"):
        log_activity(game.root, "x", True)
    with pytest.raises(InsanePrimeError, match="outside the game folder"):
        drafts.add_task(game, "Model the hero")
    with pytest.raises(InsanePrimeError, match="outside the game folder"):
        drafts.propose(game, "design/story.md", "new story")
    assert activity(game.root) == [] and list(outside.iterdir()) == []


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="no symlinks here")
def test_a_linked_design_file_is_judged_by_its_real_place(game, tmp_path):
    link = game.root / "design" / "alias.md"
    try:
        os.symlink(game.root / "insaneprime.project.json", link)
    except OSError:
        pytest.skip("this account can't make symlinks")
    with pytest.raises(InsanePrimeError):
        drafts.propose(game, "design/alias.md", "{}")


def test_opening_a_scene_in_godot_passes_it_to_the_editor(hub, game, apps):
    r = hub.open_file(game, "game/scenes/main.tscn")
    assert r["scene"] == "res://scenes/main.tscn"
    assert hub.start.calls[-1]["cmd"] == [apps["godot"], "--editor", "--path", str(game.game_dir),
                                          "res://scenes/main.tscn"]
    r = hub.open_file(game, "game/scripts/player.gd")
    assert r["file"] == "game/scripts/player.gd" and "FileSystem dock" in r["note"]
    with pytest.raises(InsanePrimeError, match="scenes"):
        hub.open_godot(game, "design/brief.md")


def test_a_failed_import_fails_the_check(hub, game, monkeypatch):
    from insaneprime.apps import godot as g
    monkeypatch.setattr(g.GodotControl, "_run", lambda self, args, timeout=None: subprocess.CompletedProcess(
        args, 0, "ERROR: Error importing 'res://assets/hero.glb'.\n", ""))
    monkeypatch.setattr(g.GodotControl, "run_gdscript", lambda self, body, timeout=None: {
        "ok": True, "result": {"ok": True, "scene": "res://scenes/main.tscn", "root": "Main", "nodes": ["Floor"]},
        "errors": []})
    r = hub.check_game(game)
    assert r["ok"] is False and r["errors"] == ["ERROR: Error importing 'res://assets/hero.glb'."]
    assert activity(game.root)[-1]["action"] == "check_game" and not activity(game.root)[-1]["ok"]


@needs_godot
def test_a_broken_model_fails_the_check_with_real_godot(tmp_path):
    h = StudioHub(tmp_path / "jarvis", default_parent=tmp_path / "games")
    p = h.create("Broken Art")
    (p.game_dir / "assets" / "hero.glb").write_bytes(b"glTF not really")
    r = h.check_game(p)
    assert r["ok"] is False and any("hero.glb" in e for e in r["errors"]), r


@needs_godot
def test_a_main_scene_that_fails_when_it_starts_fails_the_check_with_real_godot(tmp_path):
    h = StudioHub(tmp_path / "jarvis", default_parent=tmp_path / "games")
    p = h.create("Bad Start")
    assert h.check_game(p)["ok"]
    script = p.game_dir / "scripts" / "boom.gd"
    script.write_text("extends Node\nfunc _ready():\n\tvar nothing = null\n\tnothing.explode()\n", encoding="utf-8")
    scene = p.game_dir / "scenes" / "main.tscn"
    text = scene.read_text(encoding="utf-8")
    head, rest = text.split("\n", 1)
    scene.write_text(head + '\n[ext_resource type="Script" path="res://scripts/boom.gd" id="boom_1"]\n' + rest
                     + '\n[node name="Boom" type="Node" parent="."]\nscript = ExtResource("boom_1")\n', encoding="utf-8")
    r = h.check_game(p)
    assert r["ok"] is False and any("explode" in e or "SCRIPT ERROR" in e for e in r["errors"]), r
    script.write_text("extends Node\nfunc _ready():\n\tprint(get_node(\"Missing\"))\n", encoding="utf-8")
    r = h.check_game(p)
    assert r["ok"] is False and any("Node not found" in e for e in r["errors"]), r


def test_a_game_that_crashes_on_start_fails_the_check(hub, game, monkeypatch):
    from insaneprime.apps import godot as g
    monkeypatch.setattr(g.GodotControl, "_run", lambda self, args, timeout=None: subprocess.CompletedProcess(
        args, 139 if "--quit-after" in args else 0, "", ""))
    monkeypatch.setattr(g.GodotControl, "run_gdscript", lambda self, body, timeout=None: {
        "ok": True, "result": {"ok": True, "scene": "res://scenes/main.tscn", "root": "Main", "nodes": []},
        "errors": []})
    r = hub.check_game(game)
    assert r["ok"] is False and r["errors"] == ["Godot exited with code 139 while starting the game"]


@needs_godot
def test_the_starter_player_comes_back_after_falling_off(tmp_path):
    from insaneprime.apps.godot import GodotControl
    h = StudioHub(tmp_path / "jarvis", default_parent=tmp_path / "games")
    p = h.create("Falling")
    out = GodotControl(GODOT, p.game_dir, timeout_s=120).run_gdscript(
        "var player = load(\"res://scenes/main.tscn\").instantiate().get_node(\"Player\")\n"
        "root.add_child(player)\n"
        "player.global_position = Vector3(0, -50, 0)\n"
        "player._physics_process(0.016)\n"
        "done({\"y\": player.global_position.y, \"spawn\": player.spawn.y})")
    res = out["result"]
    assert res["y"] == pytest.approx(res["spawn"]) and res["y"] > -20, out


def test_the_tab_keeps_the_draft_on_screen_shows_chat_games_and_launch_errors(qapp, hub, apps, tmp_path):
    from insaneprime.ui.studio import InsanePrimeTab
    asked = []
    tab = InsanePrimeTab(hub, ask=lambda title, text: asked.append(text) or True)
    try:
        _wait(qapp, lambda: not tab._busy)
        made_in_chat = hub.create("Chat Game", "made by talking to Jarvis")
        tab.show()  # coming on screen picks up the game Jarvis just made
        _wait(qapp, lambda: not tab._busy and tab.recent.count() == 1)
        assert tab.project is not None and tab.project.root == made_in_chat.root
        first = drafts.propose(made_in_chat, "design/story.md", "# Story\nFirst.\n", "first")
        second = drafts.propose(made_in_chat, "design/brief.md", "# Brief\nSecond.\n", "second")
        tab.refresh()
        _wait(qapp, lambda: not tab._busy and tab.changes.count() == 2)
        tab.changes.setCurrentItem(None)
        assert tab._selected() is None  # two drafts and none picked: nothing is guessed
        tab.show_change(second["draft"])
        assert tab._selected() == second["draft"]
        assert tab.act("blender")  # refreshes the list
        _wait(qapp, lambda: not tab._busy)
        assert tab._selected() == second["draft"]
        assert tab.decide(True) and "design/brief.md" in asked[-1]
        assert "Second." in (made_in_chat.root / "design/brief.md").read_text(encoding="utf-8")
        assert drafts.load(made_in_chat, first["draft"])["status"] == "proposed"

        def broken(cmd, cwd, **kw):
            raise PermissionError(13, "Access is denied", cmd[0])
        hub.start = broken
        assert tab.act("krita") is False and "Access is denied" in tab.view.toPlainText()
        tab._finished("check", {"ok": False, "error": "main scene didn't load", "errors": []})
        assert "main scene didn't load" in tab.view.toPlainText()
    finally:
        tab.shutdown()


def test_line_ends_are_the_same_on_windows_and_never_count_as_a_change(game):
    brief = (game.root / "design/brief.md").read_bytes()
    assert b"\r\n" not in brief  # starter files are written the same way on every computer
    (game.root / "design/brief.md").write_bytes(brief.replace(b"\n", b"\r\n"))  # saved in Notepad
    with pytest.raises(InsanePrimeError, match="already says exactly"):
        drafts.propose(game, "design/brief.md", brief.decode("utf-8"))
    d = drafts.propose(game, "design/story.md", "# Story\nLine one.\nLine two.\n")
    drafts.apply(game, d["draft"])
    assert (game.root / "design/story.md").read_bytes() == b"# Story\nLine one.\nLine two.\n"


def test_saving_the_plan_never_follows_a_link_left_in_the_folder(tmp_path):
    from insaneprime.drafts import _write_json
    outside = tmp_path / "outside.txt"
    outside.write_text("keep me")
    target = tmp_path / "game" / "notes" / "tasks.json"
    target.parent.mkdir(parents=True)
    try:
        (target.parent / "tasks.json.tmp").symlink_to(outside)
    except OSError:
        pytest.skip("this computer can't make links")
    _write_json(target, '{"tasks": []}')
    assert outside.read_text() == "keep me" and target.read_text() == '{"tasks": []}'
    assert not [p for p in target.parent.iterdir() if p.name.startswith(".tasks.json.")]


def test_saving_a_draft_never_follows_a_link_left_in_the_folder(tmp_path):
    test_saving_the_plan_never_follows_a_link_left_in_the_folder(tmp_path)


def test_playtest_compare_identifies_new_and_fixed_errors_handling_line_shifts():
    from insaneprime.playtest import PlaytestReport, compare

    prev_report = PlaytestReport(
        errors=[
            "SCRIPT ERROR: Parse Error at res://scripts/player.gd:10",
            "SCRIPT ERROR: Null instance at res://scripts/main.gd:5",
        ],
        loaded=True,
        frame_ms={"avg": 10.0},
        ok=False,
        at="2026-03-30T10:00:00Z",
    )

    curr_report = PlaytestReport(
        errors=[
            "SCRIPT ERROR: Parse Error at res://scripts/player.gd:25",
            "SCRIPT ERROR: New Error at res://scripts/enemy.gd:1",
        ],
        loaded=True,
        frame_ms={"avg": 10.0},
        ok=False,
        at="2026-03-30T11:00:00Z",
    )

    comp = compare(curr_report, prev_report)
    assert comp.new_errors == ["SCRIPT ERROR: New Error at res://scripts/enemy.gd:1"]
    assert comp.fixed_errors == ["SCRIPT ERROR: Null instance at res://scripts/main.gd:5"]


def test_playtest_compare_multiset_matching_prevents_error_dropping():
    from insaneprime.playtest import PlaytestReport, compare

    prev_report = PlaytestReport(
        errors=[
            "SCRIPT ERROR: Parse Error at res://scripts/player.gd:10",
            "SCRIPT ERROR: Parse Error at res://scripts/player.gd:20",
        ],
        loaded=True,
        frame_ms={"avg": 10.0},
        ok=False,
        at="2026-03-30T10:00:00Z",
    )

    curr_report = PlaytestReport(
        errors=[
            "SCRIPT ERROR: Parse Error at res://scripts/player.gd:15",
            "SCRIPT ERROR: Parse Error at res://scripts/player.gd:25",
            "SCRIPT ERROR: Parse Error at res://scripts/player.gd:35",
        ],
        loaded=True,
        frame_ms={"avg": 10.0},
        ok=False,
        at="2026-03-30T11:00:00Z",
    )

    comp = compare(curr_report, prev_report)
    assert len(comp.new_errors) == 1
    assert comp.new_errors[0] == "SCRIPT ERROR: Parse Error at res://scripts/player.gd:35"
    assert comp.fixed_errors == []


def test_playtest_save_accepts_playtestreport_instance(game):
    from insaneprime.playtest import PlaytestReport, _save, reports

    rep = PlaytestReport(
        at="2026-03-30T10:00:00Z",
        seconds=10,
        frames=600,
        loaded=True,
        scene="res://scenes/main.tscn",
        frame_ms={"avg": 16.6},
        errors=["SCRIPT ERROR: Oops"],
        ok=False,
    )
    stamp = _save(game, rep)
    saved = reports(game, 1)
    assert len(saved) == 1
    assert saved[0]["id"] == stamp
    assert saved[0]["errors"] == ["SCRIPT ERROR: Oops"]


def test_playtest_compare_performance_delta_and_slowdowns():
    from insaneprime.playtest import PlaytestReport, compare

    prev_report = PlaytestReport(
        errors=[], loaded=True, frame_ms={"avg": 10.0}, ok=True, at="2026-03-30T10:00:00Z"
    )

    curr_slower = PlaytestReport(
        errors=[], loaded=True, frame_ms={"avg": 12.0}, ok=True, at="2026-03-30T11:00:00Z"
    )
    comp_slower = compare(curr_slower, prev_report)
    assert comp_slower.performance_delta == 20.0
    assert comp_slower.perf_delta == 20.0
    assert comp_slower.slower is True

    curr_ok = PlaytestReport(
        errors=[], loaded=True, frame_ms={"avg": 10.5}, ok=True, at="2026-03-30T11:00:00Z"
    )
    comp_ok = compare(curr_ok, prev_report)
    assert comp_ok.performance_delta == 5.0
    assert comp_ok.slower is False


def test_workspace_get_playtest_reports_sorted_by_timestamp(game):
    from insaneprime.workspace import Workspace, notes_path

    pt_folder = notes_path(game.root, "playtests")
    pt_folder.mkdir(parents=True, exist_ok=True)

    r1 = {"id": "p1", "at": "2026-03-30T12:00:00Z", "errors": [], "ok": True}
    r2 = {"id": "p2", "at": "2026-03-30T10:00:00Z", "errors": [], "ok": True}
    r3 = {"id": "p3", "at": "2026-03-30T11:00:00Z", "errors": [], "ok": True}

    (pt_folder / "file1.json").write_text(json.dumps(r1), encoding="utf-8")
    (pt_folder / "file2.json").write_text(json.dumps(r2), encoding="utf-8")
    (pt_folder / "file3.json").write_text(json.dumps(r3), encoding="utf-8")

    reports = Workspace.get_playtest_reports(game)
    timestamps = [r.get("at") for r in reports]
    assert timestamps == [
        "2026-03-30T10:00:00Z",
        "2026-03-30T11:00:00Z",
        "2026-03-30T12:00:00Z",
    ]


def test_studio_playtest_comparison_display(qapp, hub, tmp_path):
    from insaneprime.ui.studio import InsanePrimeTab, report_html
    from insaneprime.playtest import PlaytestReport, PlaytestComparison

    tab = InsanePrimeTab(hub)
    try:
        p = hub.create("Playtest UI Game")
        tab.load(str(p.root))
        _wait(qapp, lambda: not tab._busy)

        comp = PlaytestComparison(
            first=False,
            previous="2026-03-30T10:00:00Z",
            new_errors=["SCRIPT ERROR: New Bug"],
            fixed_errors=["SCRIPT ERROR: Old Bug"],
            slower=True,
            performance_delta=15.0,
            summary="1 new error; 1 error fixed; slower: 12 ms a frame, was 10 ms",
        )
        rep = PlaytestReport(
            id="test_pt",
            at="2026-03-30T11:00:00Z",
            seconds=5,
            frames=300,
            loaded=True,
            scene="res://scenes/main.tscn",
            frame_ms={"avg": 12.0, "max": 15.0},
            player={"found": True, "name": "Player", "moved_m": 2.5, "jumped": False, "fell": False},
            errors=["SCRIPT ERROR: New Bug"],
            issues=["Godot printed: SCRIPT ERROR: New Bug"],
            ok=False,
            compared=comp,
        )

        tab._finished("playtest", rep)
        html_text = tab.view.toHtml()
        assert "Since last time:" in html_text
        assert "+1 new error" in html_text
        assert "1 error fixed" in html_text
        assert "slower" in html_text
    finally:
        tab.shutdown()
