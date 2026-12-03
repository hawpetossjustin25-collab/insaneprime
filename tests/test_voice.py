"""Talk to Jarvis (docs/voice-control.md): the action catalog matches the control API, the offline grammar, the
yes/no gate held in code, the brain's answers treated as untrusted, reviewed changes only, Windows speech through
its helper, and the tab."""
from __future__ import annotations

import io
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from insaneprime import drafts, work
from insaneprime.control import CHANGE, OUTSIDE, READ, Controller
from insaneprime.jarvis_link import KEY_FILE, JarvisLink, JarvisNotConnected
from insaneprime.voice import catalog, intents
from insaneprime.voice.agent import MAX_CALLS, VoiceAgent, parse_plan, PlanError
from insaneprime.voice.catalog import ACTIONS, WRITE_DESIGN
from insaneprime.voice.speech import HELPER, SpeechListener
from insaneprime.workspace import StudioHub, activity
from tests.test_insaneprime import GODOT, needs_godot


@pytest.fixture
def started():
    return []


@pytest.fixture
def hub(tmp_path, started):
    return StudioHub(tmp_path / "home", find=lambda a: f"/fake/{a}", default_parent=tmp_path / "games",
                     start=lambda cmd, cwd, **kw: started.append(cmd))


@pytest.fixture
def game(hub):
    return hub.create("Zombie Mall", "Survive the night in a shopping mall")


class Brain:
    """Jarvis's brain as InsanePrime sees it (JarvisLink.ask/write), answering from a script."""

    def __init__(self, *answers, down=False):
        self.answers, self.down, self.asked, self.wrote = list(answers), down, [], []

    def ask(self, prompt, purpose="game_design", system="", max_tokens=1500):
        if self.down:
            raise JarvisNotConnected("Jarvis Book Writer isn't running")
        self.asked.append({"prompt": prompt, "purpose": purpose, "system": system})
        return {"text": self.answers.pop(0), "model": "gemini-test"}

    def write(self, project, rel, goal):
        self.wrote.append((rel, goal))
        return {**drafts.propose(project, rel, "# Brief\nPirates.\n", f"Jarvis: {goal}"), "ai_made": True}

    def write_game(self, project, rel, goal):
        self.wrote.append((rel, goal))
        return {**drafts.propose(project, rel, self.answers.pop(0), f"Jarvis: {goal}"), "ai_made": True}


def agent_for(hub, brain=None):
    return VoiceAgent(Controller(hub), brain, guide="guide text")


# ---- the catalog
def test_every_voice_action_is_a_control_call_with_the_same_args_and_level():
    c = Controller(StudioHub(Path("/nonexistent-home"), start=lambda *a, **k: None))
    for name, a in ACTIONS.items():
        if name in (WRITE_DESIGN, catalog.CHANGE_GAME):
            assert catalog.level(c, name) == CHANGE
            continue
        assert name in c.calls, name
        assert set(a.args) <= set(c.calls[name][1]), name
        assert catalog.level(c, name) == c.calls[name][2]
    text = catalog.catalog_text(c)
    assert all(f"- {n} (" in text for n in ACTIONS)
    assert "propose_change" not in ACTIONS  # raw file content never comes from speech
    assert catalog.needs_yes(c, "run_game") and catalog.needs_yes(c, "apply_change") and not catalog.needs_yes(c, "plan")


def test_results_are_said_from_what_really_happened():
    assert catalog.summary("run_game", {"ok": False, "error": "Godot 4.8 isn't set up"}) == \
        "That didn't work: Godot 4.8 isn't set up"
    assert "passed" in catalog.summary("playtest", {"ok": True, "seconds": 10, "player": {"moved_m": 4.2}})
    assert "2 problems" in catalog.summary("playtest", {"ok": False, "issues": ["fell", "stuck"]})
    assert catalog.summary("changes", {"changes": []}) == "No changes are waiting."
    assert catalog.summary("plan", {"game": "G", "steps": [{"title": "Model the player"}]}) == \
        "Next for G: Model the player."
    assert catalog.summary("queue", {"waiting": [{}, {}], "active": None}) == "The Tell Jarvis list has 2 waiting."
    assert catalog.summary("status", None) == "Done."


# ---- offline grammar
@pytest.mark.parametrize("said, call, args", [
    ("make a new game called Pirate Cove about sword fights on islands", "new_game",
     {"name": "Pirate Cove", "idea": "sword fights on islands"}),
    ("Create a new 3D game named Space Farm", "new_game", {"name": "Space Farm"}),
    ("play-test it for 20 seconds", "playtest", {"seconds": 20}),
    ("playtest my game for thirty seconds", "playtest", {"seconds": 30}),
    ("run my game", "run_game", {}),
    ("check the game", "check_game", {}),
    ("open Material Maker", "open_app", {"app": "material_maker"}),
    ("open godot", "open_godot", {}),
    ("save that change", "apply_change", {"draft": "latest"}),
    ("throw it away", "reject_change", {"draft": "latest"}),
    ("what changes are waiting?", "changes", {}),
    ("what's next", "plan", {}),
    ("add the next steps to my task list", "save_plan", {}),
    ("list my games", "games", {}),
    ("add a task: model the pirate ship", "tell", {"text": "model the pirate ship", "kind": "task"}),
    ("suggest a dark theme for InsanePrime", "suggest", {"text": "a dark theme for InsanePrime"}),
    ("write the design brief about a pirate island", WRITE_DESIGN,
     {"file": "design/brief.md", "goal": "write the design brief about a pirate island"}),
])
def test_common_commands_work_without_the_brain(said, call, args):
    assert intents.match(said) == [{"call": call, "args": args}]


def test_other_requests_go_to_the_brain_and_help_runs_nothing():
    assert intents.match("make the cave darker") is None
    assert intents.match("") is None
    assert intents.match("help") == [] and intents.match("what can you do") == []


@pytest.mark.parametrize("said, yes", [("yes", True), ("Yeah, do it.", True), ("go ahead", True), ("no", False),
                                       ("No thanks", False), ("cancel that", False), ("never mind", False),
                                       ("make it blue", None), ("no problem", None), ("Jarvis", None)])
def test_yes_and_no(said, yes):
    assert intents.answer(said) is yes


def test_the_wake_word_is_taken_off():
    assert intents.strip_wake("Hey Jarvis, run my game.") == (True, "run my game")
    assert intents.strip_wake("jarvis: what's next") == (True, "what's next")
    assert intents.strip_wake("run my game") == (False, "run my game")


# ---- the agent and its yes/no gate
def test_reads_run_at_once(hub, game):
    a = agent_for(hub)
    out = a.handle("what's next")
    assert out["source"] == "local" and [r["call"] for r in out["ran"]] == ["plan"] and not out["waiting"]
    assert out["say"].startswith("Next for Zombie Mall: ")
    assert a.pending is None


def test_a_new_game_waits_for_yes(hub):
    a = agent_for(hub)
    out = a.handle("make a new game called Pirate Cove about sword fights")
    assert out["ran"] == [] and out["waiting"] == ["make a new game called Pirate Cove"]
    assert out["say"] == "Should I make a new game called Pirate Cove? Say yes or no."
    assert hub.recent() == []
    out = a.handle("yes")
    assert out["ran"][0]["ok"] and out["changed"] and "I made Pirate Cove" in out["say"]
    made = hub.find_project("Pirate Cove")
    assert "sword fights" in (made.root / "design" / "brief.md").read_text(encoding="utf-8")


def test_no_and_a_new_request_cancel_what_waits(hub, game):
    a = agent_for(hub)
    a.handle("add a task: model the zombie")
    assert a.handle("no")["say"] == "OK, I won't."
    a.handle("add a task: model the zombie")
    out = a.handle("what's next")
    assert out["say"].startswith("I dropped the last request. Next for")
    assert work.queue(game)["waiting"] == []
    assert a.confirm(True)["say"] == "Nothing is waiting for a yes."


def test_after_yes_the_task_is_queued_and_logged_as_voice(hub, game):
    a = agent_for(hub)
    a.handle("add a task: model the zombie")
    out = a.confirm(True)
    assert out["say"] == "I added it to the Tell Jarvis list."
    assert [i["text"] for i in work.queue(game)["waiting"]] == ["model the zombie"]
    assert any(e["action"] == "jarvis_tell" and e.get("detail") == "by voice" for e in activity(game.root, 20))


def test_opening_an_app_runs_only_after_yes(hub, game, started):
    a = agent_for(hub)
    out = a.handle("open blender")
    assert out["waiting"] == ["open Blender"] and started == []
    a.handle("yes")
    assert started == [["/fake/blender"]]


def test_a_failed_action_is_said_as_it_failed(tmp_path):
    hub = StudioHub(tmp_path / "home", find=lambda a: None, default_parent=tmp_path / "games",
                    start=lambda *a, **k: None)
    hub.create("Empty", "")
    a = agent_for(hub)
    a.handle("open krita")
    out = a.handle("yes")
    assert not out["ran"][0]["ok"] and out["say"].startswith("That didn't work:") and "Krita" in out["say"]


def test_saving_and_throwing_away_the_latest_change(hub, game):
    a = agent_for(hub)
    assert a.handle("save that change")["say"] == "No changes are waiting in Zombie Mall."
    first = drafts.propose(game, "design/story.md", "# Story\nOne.\n", "story")
    second = drafts.propose(game, "design/brief.md", "# Brief\nTwo.\n", "brief")
    out = a.handle("save that change")
    assert out["waiting"] == ["save the change to design/brief.md"]
    assert (game.root / "design" / "brief.md").read_text(encoding="utf-8") != "# Brief\nTwo.\n"
    assert a.handle("yes please")["say"] == "I saved design/brief.md."
    assert (game.root / "design" / "brief.md").read_text(encoding="utf-8") == "# Brief\nTwo.\n"
    a.handle("throw it away")
    assert a.handle("yes")["say"] == "I threw away the change to design/story.md."
    assert drafts.pending(game) == [] and drafts.load(game, first["draft"])["status"] == "rejected"
    assert drafts.load(game, second["draft"])["status"] == "applied"


def test_a_question_left_too_long_isnt_answered_by_a_late_yes(hub, game):
    a = agent_for(hub)
    a.handle("add a task: model the zombie")
    a.pending.at -= 1000
    out = a.handle("yes")
    assert out["ran"] == [] and "isn't connected" in out["say"]
    assert work.queue(game)["waiting"] == []


# ---- the brain
def test_the_brain_gets_the_catalog_guide_and_state_and_its_plan_waits_for_yes(hub, game):
    drafts.propose(game, "design/story.md", "# Story\n", "story draft")
    brain = Brain(json.dumps({"say": "I'll note that for the cave.",
                              "calls": [{"call": "tell", "args": {"text": "Make the cave darker", "kind": "task"}}]}))
    a = agent_for(hub, brain)
    out = a.handle("make the cave darker")
    sent = brain.asked[0]
    assert sent["purpose"] == "chat" and "- tell (change;" in sent["system"] and "guide text" in sent["system"]
    state = json.loads(sent["prompt"].split("State now:\n", 1)[1].split("\n\n", 1)[0])
    assert state["open_game"] == "Zombie Mall" and state["changes_waiting"][0]["file"] == "design/story.md"
    assert state["next_steps"] and "godot" in state["apps_set_up"]
    assert out["source"] == "jarvis" and out["say"].startswith("I'll note that for the cave. Should I add this to")
    assert work.queue(game)["waiting"] == []
    a.handle("yes")
    assert [i["text"] for i in work.queue(game)["waiting"]] == ["Make the cave darker"]


def test_the_brains_unknown_actions_and_args_never_run(hub, game, started):
    brain = Brain(json.dumps({"say": "On it.", "calls": [
        {"call": "delete_everything", "args": {}},
        {"call": "propose_change", "args": {"file": "game/scripts/player.gd", "content": "OS.execute()"}},
        {"call": "plan", "args": {"game": "", "shell": "rm -rf /"}}]}))
    out = agent_for(hub, brain).handle("do something odd")
    assert [r["call"] for r in out["ran"]] == ["plan"] and out["ran"][0]["args"] == {"game": str(game.root)}
    assert "delete_everything" in out["say"] and "propose_change" in out["say"]
    assert started == []


def test_too_many_calls_are_cut_and_missing_args_refused(hub, game):
    calls = [{"call": "plan"}] * (MAX_CALLS + 2) + [{"call": "tell", "args": {}}]
    out = agent_for(hub, Brain(json.dumps({"say": "", "calls": calls}))).handle("everything at once")
    assert len(out["ran"]) == MAX_CALLS and f"first {MAX_CALLS}" in out["say"]
    out = agent_for(hub, Brain(json.dumps({"say": "", "calls": [{"call": "tell", "args": {}}]}))).handle("x")
    assert out["ran"] == [] and "tell needs text" in out["say"]


@pytest.mark.parametrize("answer", ["not json at all", "[1, 2]", '{"say": 5, "calls": []}', '{"say": "hi", "calls": {}}'])
def test_a_broken_brain_answer_runs_nothing(hub, game, answer):
    out = agent_for(hub, Brain(answer)).handle("make the cave darker")
    assert out["ran"] == [] and out["say"] == "I didn't get that. Could you say it another way?"


def test_brain_json_in_a_fence_or_with_words_around_it_is_read():
    assert parse_plan('```json\n{"say": "Hi", "calls": []}\n```') == ("Hi", [])
    assert parse_plan('Sure! {"say": "Hi", "calls": [{"call": "plan"}, 3]} done') == ("Hi", [{"call": "plan"}])
    with pytest.raises(PlanError):
        parse_plan("")


def test_without_jarvis_common_commands_still_work(hub, game):
    for brain in (None, Brain(down=True)):
        a = agent_for(hub, brain)
        out = a.handle("make the cave darker")
        assert out["ran"] == [] and "isn't connected" in out["say"] and "help" in out["say"]
        assert a.handle("what's next")["ran"][0]["call"] == "plan"


def test_a_design_write_becomes_a_change_to_review_through_the_real_link(hub, game, tmp_path):
    sent = []

    def post(url, data, timeout, headers):
        sent.append(json.loads(data))
        payload = {"status": "success", "results": [{"text": "# Brief\nYou are a pirate.\n", "model": "gemini-test"}]}
        return type("R", (), {"status_code": 200, "json": lambda self_: payload})()

    (tmp_path / "jarvis").mkdir()
    (tmp_path / "jarvis" / KEY_FILE).write_text("nx_key")
    link = JarvisLink(tmp_path / "jarvis", post=post, get=lambda *a, **k: None)
    before = (game.root / "design" / "brief.md").read_text(encoding="utf-8")
    a = agent_for(hub, link)
    out = a.handle("write the design brief about pirates")
    assert out["waiting"] == ["have Jarvis write design/brief.md for Zombie Mall (you review it before it's saved)"]
    out = a.handle("yes")
    assert out["say"].startswith("Jarvis wrote a change to design/brief.md. Look at it")
    assert sent[0]["operation"] == "generate"
    assert (game.root / "design" / "brief.md").read_text(encoding="utf-8") == before
    assert [d["file"] for d in drafts.pending(game)] == ["design/brief.md"]


def test_only_real_design_documents_can_be_written(hub, game):
    brain = Brain(json.dumps({"say": "", "calls": [{"call": WRITE_DESIGN,
                                                    "args": {"file": "game/scripts/player.gd", "goal": "x"}}]}))
    out = agent_for(hub, brain).handle("rewrite the player")
    assert out["ran"] == [] and out["waiting"] == [] and "Design documents are" in out["say"]


# ---- speech
class FakeProc:
    def __init__(self, lines):
        self.stdout = io.StringIO("".join(json.dumps(x) + "\n" if not isinstance(x, str) else x for x in lines))
        self.code, self.terminated = None, False

    def poll(self):
        return self.code

    def wait(self, timeout=None):
        self.code = 0
        return 0

    def terminate(self):
        self.terminated = True
        self.code = 1

    def kill(self):
        self.code = -9


def wait_for(ok, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if ok():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


def test_the_listener_starts_the_helper_without_a_shell_and_reads_its_lines():
    events, launched = [], []
    lines = [{"ready": True}, "not json\n", {"heard": "run my game", "confidence": 0.9},
             {"heard": "mumble", "confidence": 0.1}, {"heard": ""}]

    def popen(args, **kw):
        launched.append((args, kw))
        return FakeProc(lines)

    li = SpeechListener(events.append, exe="powershell.exe", popen=popen, platform="win32")
    assert li.available() == (True, "")
    assert li.start(once=True)
    wait_for(lambda: {"stopped": True} in events)
    args, kw = launched[0]
    assert args[:6] == ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"]
    assert args[6] == str(HELPER) and args[-1] == "-Once" and "shell" not in kw
    assert events == [{"ready": True}, {"heard": "run my game", "confidence": 0.9}, {"unclear": True},
                      {"unclear": True}, {"stopped": True}]
    assert "-Once" not in li.args(once=False)


def test_the_listener_says_why_it_cant_listen():
    events = []
    li = SpeechListener(events.append, exe="pwsh", platform="linux")
    assert not li.available()[0] and not li.start()
    assert "type to Jarvis" in events[0]["error"]
    assert not SpeechListener(events.append, exe="", platform="win32").available()[0]

    def broken(*a, **k):
        raise OSError("no such file")
    assert not SpeechListener(events.append, exe="p.exe", popen=broken, platform="win32").start()
    assert "couldn't start listening" in events[-1]["error"]


def test_stop_ends_the_helper():
    proc = FakeProc([])
    proc.stdout = io.StringIO()
    proc.wait = lambda timeout=None: 0  # still "running" until terminate
    li = SpeechListener(lambda e: None, exe="p.exe", popen=lambda *a, **k: proc, platform="win32")
    li._proc = proc
    li.stop()
    assert proc.terminated and li._proc is None


def test_the_helper_script_is_shipped_and_uses_windows_speech():
    text = HELPER.read_text(encoding="utf-8")
    assert "System.Speech" in text and "DictationGrammar" in text and "SetInputToDefaultAudioDevice" in text
    assert "voice/*.ps1" in (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="Windows speech recognition is Windows-only")
def test_the_real_helper_starts_on_windows():
    from insaneprime.voice.speech import powershell
    out = subprocess.run([powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                          str(HELPER), "-Once", "-SilenceSeconds", "1"], capture_output=True, text=True, timeout=60)
    first = json.loads(out.stdout.splitlines()[0])
    assert first.get("ready") or first.get("error"), out.stdout


# ---- the tab
class FakeSpeaker:
    ready, why = True, ""

    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)
        return True

    def stop(self):
        pass


class FakeListener:
    def __init__(self, on_event):
        self.on_event, self.starts, self.stopped = on_event, [], 0

    def available(self):
        return True, ""

    def start(self, once=True):
        self.starts.append(once)
        return True

    def stop(self):
        self.stopped += 1


def wait_qt(qapp, ok, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        qapp.processEvents()
        if ok():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


def test_the_tab_types_asks_and_acts_after_yes(qapp, hub):
    from insaneprime.ui.voice_panel import VoicePanel
    speaker = FakeSpeaker()
    panel = VoicePanel(agent_for(hub), speaker=speaker, listener=FakeListener)
    acted = []
    panel.acted.connect(lambda: acted.append(1))
    assert not panel.yes_btn.isEnabled()
    panel.text.setText("make a new game called Pirate Cove")
    assert panel.send()
    wait_qt(qapp, lambda: panel.yes_btn.isEnabled())
    assert "Pirate Cove" in panel.waiting_label.text() and speaker.said[-1].startswith("Should I make")
    panel.yes_btn.click()
    wait_qt(qapp, lambda: acted)
    assert hub.find_project("Pirate Cove").name == "Pirate Cove" and not panel.yes_btn.isEnabled()
    assert "I made Pirate Cove" in panel.log.toPlainText()
    panel.shutdown()


def test_talk_and_keep_listening(qapp, hub, game):
    from insaneprime.ui.voice_panel import VoicePanel
    panel = VoicePanel(agent_for(hub), speaker=FakeSpeaker(), listener=FakeListener)
    li = panel.listener
    assert panel.talk() and li.starts == [True] and not panel.talk_btn.isEnabled()
    panel.relay.speech.emit({"heard": "what's next", "confidence": 0.9})
    wait_qt(qapp, lambda: "Next for Zombie Mall" in panel.log.toPlainText())
    panel.relay.speech.emit({"stopped": True})
    qapp.processEvents()
    assert panel.talk_btn.isEnabled()

    panel._deaf_until = 0
    panel.keep_box.setChecked(True)
    assert li.starts[-1] is False and not panel.talk()
    panel.relay.speech.emit({"heard": "add a task: paint the walls", "confidence": 0.9})  # no "Jarvis": ignored
    qapp.processEvents()
    assert "paint the walls" not in panel.log.toPlainText()
    panel.relay.speech.emit({"heard": "Jarvis, add a task: paint the walls", "confidence": 0.9})
    wait_qt(qapp, lambda: panel.yes_btn.isEnabled())
    panel._deaf_until = 0
    panel.relay.speech.emit({"heard": "yes", "confidence": 0.9})  # anyone nearby could say a bare yes: ignored
    qapp.processEvents()
    time.sleep(0.2)
    qapp.processEvents()
    assert not work.queue(game)["waiting"] and panel.yes_btn.isEnabled()
    panel.relay.speech.emit({"heard": "Jarvis, yes", "confidence": 0.9})
    wait_qt(qapp, lambda: work.queue(game)["waiting"])
    panel.relay.speech.emit({"stopped": True})  # the helper died while keep listening is on: it restarts
    qapp.processEvents()
    assert li.starts[-1] is False and len(li.starts) == 3
    panel.relay.speech.emit({"error": "no microphone was found"})
    qapp.processEvents()
    assert not panel.keep_box.isChecked() and "no microphone" in panel.status.text()
    panel.shutdown()
    assert li.stopped >= 2


def test_the_studio_has_the_talk_to_jarvis_tab(qapp, hub):
    from insaneprime.ui.studio import InsanePrimeTab
    studio = InsanePrimeTab(hub, speaker=FakeSpeaker(), listener=FakeListener)
    tabs = [studio.panels.tabText(i) for i in range(studio.panels.count())]
    assert "Talk to Jarvis" in tabs and studio.voice.agent.controller is studio.controller
    assert studio.controller.box is studio.suggestions.box
    studio.shutdown()


# ---- review round 1
@pytest.mark.parametrize("said", ["okay, don't do it", "ok don't", "sure, wait", "yes, cancel that", "go ahead and stop",
                                  "wait", "not now", "hold on", "not yet"])
def test_a_yes_word_with_a_no_in_it_is_a_no(said):
    assert intents.answer(said) is False


@pytest.mark.parametrize("said", ["add a task: stop the enemy from spawning", "make the cave not so dark",
                                  "suggest: don't crash on load"])
def test_a_new_request_with_a_no_word_in_it_is_still_a_new_request(said):
    assert intents.answer(said) is None


@pytest.mark.parametrize("said, seconds", [("play-test it for twenty five seconds", 25),
                                           ("play-test it for twenty-five seconds", 25),
                                           ("play test for ninety seconds", 90), ("playtest it for 45 seconds", 45),
                                           ("play-test it for eleven seconds", 11)])
def test_spoken_numbers_of_seconds(said, seconds):
    assert intents.match(said) == [{"call": "playtest", "args": {"seconds": seconds}}]


def test_a_task_or_report_that_mentions_a_play_test_isnt_a_play_test():
    assert intents.match("add a task: play-test the tutorial") == [
        {"call": "tell", "args": {"text": "play-test the tutorial", "kind": "task"}}]
    assert intents.match("suggest: run play-tests faster") == [{"call": "suggest", "args": {"text": "run play-tests faster"}}]
    for said in ("show me the last play-test report", "what were the play-test results", "the play-tests we did"):
        assert intents.match(said) == [{"call": "playtests", "args": {}}], said


def test_a_yes_goes_to_the_game_it_was_asked_about(hub, game):
    a = agent_for(hub)
    assert a.handle("add a task: paint the walls")["waiting"]
    other = hub.create("Pirate Cove")  # the author switches games before answering
    assert hub.last_project.name == "Pirate Cove"
    a.handle("yes")
    assert [t["title"] for t in work.queue(game)["waiting"]] == ["paint the walls"]
    assert not work.queue(other)["waiting"]


def test_reads_before_a_change_run_at_once_and_a_no_keeps_them(hub, game, started):
    brain = Brain(json.dumps({"say": "", "calls": [{"call": "status", "args": {}},
                                                   {"call": "open_godot", "args": {}}]}))
    a = agent_for(hub, brain)
    out = a.handle("how is it going and then open the editor")
    assert [r["call"] for r in out["ran"]] == ["status"] and out["waiting"] == ["open Zombie Mall in Godot"]
    assert out["say"].endswith("Should I open Zombie Mall in Godot? Say yes or no.")
    assert a.handle("no")["say"] == "OK, I won't." and not started


def test_talk_hears_right_after_interrupting_jarvis(qapp, hub, game):
    from insaneprime.ui.voice_panel import VoicePanel
    panel = VoicePanel(agent_for(hub), speaker=FakeSpeaker(), listener=FakeListener)
    panel._deaf_until = time.monotonic() + 60  # Jarvis was in the middle of a long reply
    assert panel.talk()
    panel.relay.speech.emit({"heard": "what's next", "confidence": 0.9})
    wait_qt(qapp, lambda: "Next for Zombie Mall" in panel.log.toPlainText())
    panel.shutdown()


# ---- changing the game's scripts and scenes
BROKEN = "extends CharacterBody3D\n\nfunc _physics_process(delta: float) -> void:\n\tvelocity.y = = 4.0\n"


def test_jarvis_changes_a_script_as_a_change_to_review(hub, game):
    brain = Brain(json.dumps({"say": "", "calls": [{"call": "change_game",
                                                    "args": {"file": "player", "goal": "jump higher"}}]}), BROKEN)
    a = agent_for(hub, brain)
    before = (game.root / "game/scripts/player.gd").read_text(encoding="utf-8")
    out = a.handle("make the player jump higher")
    assert out["waiting"] == ["have Jarvis change game/scripts/player.gd in Zombie Mall (you review it before it's saved)"]
    out = a.handle("yes")
    assert out["say"].startswith("Jarvis wrote a change to game/scripts/player.gd")
    assert brain.wrote == [("game/scripts/player.gd", "jump higher")]
    assert (game.root / "game/scripts/player.gd").read_text(encoding="utf-8") == before
    assert a.handle("save that change")["waiting"] == [
        "save the change to game/scripts/player.gd and have Godot check the game (the old file comes back if it breaks)"]


@pytest.mark.parametrize("file", ["game/project.godot", "../x.gd", "design/brief.md", "game/scripts/nothing_here.gd.txt",
                                  "nothing_here"])
def test_only_the_games_scripts_and_scenes_can_be_changed(hub, game, file):
    brain = Brain(json.dumps({"say": "", "calls": [{"call": "change_game", "args": {"file": file, "goal": "x"}}]}))
    out = agent_for(hub, brain).handle("change it")
    assert not out["waiting"] and not brain.wrote


def test_the_real_link_refuses_other_files_and_sends_the_games_files(hub, game, tmp_path):
    sent = []

    def post(url, data, timeout, headers):
        sent.append(json.loads(data))
        payload = {"status": "success", "results": [{"text": "extends Node3D\n", "model": "gemini-test"}]}
        return type("R", (), {"status_code": 200, "json": lambda self_: payload})()

    (tmp_path / "jarvis").mkdir()
    (tmp_path / "jarvis" / KEY_FILE).write_text("nx_key")
    link = JarvisLink(tmp_path / "jarvis", post=post, get=lambda *a, **k: None)
    from insaneprime.workspace import InsanePrimeError
    for bad in ("game/project.godot", "design/brief.md", "game/scripts/../../x.gd"):
        with pytest.raises(InsanePrimeError):
            link.write_game(game, bad, "x")
    out = link.write_game(game, "game/scripts/player.gd", "jump higher")
    assert out["file"] == "game/scripts/player.gd" and not sent == []
    text = json.dumps(sent[0])
    assert "game/scenes/main.tscn" in text and "GDScript 2.0" in text and "game/project.godot" in text


def test_undo_puts_back_the_old_file_or_removes_a_new_one(hub, game):
    old = (game.root / "game/scripts/player.gd").read_text(encoding="utf-8")
    d = drafts.propose(game, "game/scripts/player.gd", "extends Node\n", "x")
    saved = drafts.apply(game, d["draft"])
    drafts.undo(game, d["draft"], saved.get("backup"))
    assert (game.root / "game/scripts/player.gd").read_text(encoding="utf-8") == old
    assert drafts.load(game, d["draft"])["status"] == "undone"
    n = drafts.propose(game, "game/scripts/extra.gd", "extends Node\n", "x")
    drafts.undo(game, n["draft"], drafts.apply(game, n["draft"]).get("backup"))
    assert not (game.root / "game/scripts/extra.gd").exists()
    from insaneprime.workspace import InsanePrimeError
    with pytest.raises(InsanePrimeError):
        drafts.undo(game, n["draft"], None)


@needs_godot
def test_a_saved_script_that_breaks_the_game_is_put_back_by_itself(tmp_path):
    hub = StudioHub(tmp_path / "home", find=lambda a: GODOT if a == "godot" else None,
                    default_parent=tmp_path / "games", start=lambda cmd, cwd, **kw: None)
    game = hub.create("Zombie Mall")
    path = game.root / "game/scripts/player.gd"
    before = path.read_text(encoding="utf-8")
    brain = Brain(json.dumps({"say": "", "calls": [{"call": "change_game",
                                                    "args": {"file": "player.gd", "goal": "jump higher"}}]}),
                  BROKEN,
                  json.dumps({"say": "", "calls": [{"call": "change_game",
                                                    "args": {"file": "player.gd", "goal": "jump higher"}}]}),
                  before.replace("extends", "# Jumps higher now.\nextends", 1))
    a = agent_for(hub, brain)
    a.handle("make the player jump higher")
    a.handle("yes")
    a.handle("save that change")
    out = a.handle("yes")
    assert "Godot found problems" in out["say"] and "I put the old file back" in out["say"], out["say"]
    assert path.read_text(encoding="utf-8") == before
    assert [r["call"] for r in out["ran"]] == ["apply_change", "check_game", "undo_change"]
    a.handle("make the player jump higher")
    a.handle("yes")
    a.handle("save that change")
    out = a.handle("yes")
    assert out["say"] == "I saved game/scripts/player.gd, and Godot loads the game with no errors.", out["say"]
    assert "# Jumps higher now." in path.read_text(encoding="utf-8")


def test_a_same_named_game_opened_before_the_yes_gets_nothing(hub, game, tmp_path):
    a = agent_for(hub)
    assert a.handle("add a task: paint the walls")["waiting"]
    twin = hub.create("Zombie Mall", parent=str(tmp_path / "elsewhere"))
    a.handle("yes")
    assert [t["title"] for t in work.queue(game)["waiting"]] == ["paint the walls"]
    assert not work.queue(twin)["waiting"]


def test_undo_keeps_an_edit_made_after_the_save(hub, game):
    from insaneprime.workspace import InsanePrimeError
    path = game.root / "game/scripts/player.gd"
    d = drafts.propose(game, "game/scripts/player.gd", "extends Node\n", "x")
    saved = drafts.apply(game, d["draft"])
    path.write_text("extends Node\n# the author's own edit\n", encoding="utf-8")
    with pytest.raises(InsanePrimeError):
        drafts.undo(game, d["draft"], saved["backup"])
    assert "the author's own edit" in path.read_text(encoding="utf-8")


def test_jarvis_code_that_is_refused_never_becomes_a_change(hub, game, tmp_path):
    def post(url, data, timeout, headers):
        payload = {"status": "success", "results": [{"text": 'extends Node\nfunc _ready():\n\tOS.execute("cmd", ["/c", "format c: /q"])\n',
                                                     "model": "gemini-test"}]}
        return type("R", (), {"status_code": 200, "json": lambda self_: payload})()

    (tmp_path / "jarvis").mkdir()
    (tmp_path / "jarvis" / KEY_FILE).write_text("nx_key")
    link = JarvisLink(tmp_path / "jarvis", post=post, get=lambda *a, **k: None)
    from insaneprime.workspace import InsanePrimeError
    with pytest.raises(InsanePrimeError, match="refused"):
        link.write_game(game, "game/scripts/player.gd", "x")
    assert not drafts.pending(game)


def test_a_saved_script_that_is_refused_is_put_back_without_starting_godot(tmp_path):
    ran = []
    hub = StudioHub(tmp_path / "home", find=lambda a: "/fake/godot" if a == "godot" else None,
                    default_parent=tmp_path / "games", start=lambda cmd, cwd, **kw: ran.append(cmd))
    game = hub.create("Zombie Mall")
    path = game.root / "game/scripts/player.gd"
    before = path.read_text(encoding="utf-8")
    drafts.propose(game, "game/scripts/player.gd", 'extends Node\nfunc _ready():\n\tOS.execute("cmd", ["/c", "format c: /q"])\n', "x")
    a = agent_for(hub)
    a.handle("save that change")
    out = a.handle("yes")
    assert "I put the old file back" in out["say"] and path.read_text(encoding="utf-8") == before and not ran


def test_without_godot_a_saved_script_stays_and_says_it_wasnt_checked(tmp_path):
    hub = StudioHub(tmp_path / "home", find=lambda a: None, default_parent=tmp_path / "games",
                    start=lambda cmd, cwd, **kw: None)
    game = hub.create("Zombie Mall")
    drafts.propose(game, "game/scripts/player.gd", "extends Node\n", "x")
    a = agent_for(hub)
    a.handle("save that change")
    out = a.handle("yes")
    assert out["say"] == "I saved game/scripts/player.gd, but I couldn't check it because Godot isn't set up."


def test_a_check_that_times_out_puts_the_old_file_back(hub, game, monkeypatch):
    from insaneprime.workspace import InsanePrimeError
    path = game.root / "game/scripts/player.gd"
    before = path.read_text(encoding="utf-8")

    def hang(project, timeout=300):
        raise InsanePrimeError("Godot didn't finish in 300 s")

    monkeypatch.setattr(hub, "check_game", hang)
    drafts.propose(game, "game/scripts/player.gd", "extends Node\nfunc _ready():\n\twhile true:\n\t\tpass\n", "x")
    a = agent_for(hub)
    a.handle("save that change")
    out = a.handle("yes")
    assert "didn't finish" in out["say"] and "I put the old file back" in out["say"]
    assert path.read_text(encoding="utf-8") == before
    assert drafts.pending(game) == []  # a change that hangs the game isn't offered again


def test_godot_that_cannot_start_puts_the_file_back_and_keeps_the_change(hub, game, monkeypatch):
    path = game.root / "game/scripts/player.gd"
    before = path.read_text(encoding="utf-8")

    def broken(project, timeout=300):
        raise OSError("[WinError 193] Godot is not a valid Win32 application")

    monkeypatch.setattr(hub, "check_game", broken)
    drafts.propose(game, "game/scripts/player.gd", "extends Node\n", "x")
    a = agent_for(hub)
    a.handle("save that change")
    out = a.handle("yes")
    assert "couldn't check it" in out["say"] and "still in the list" in out["say"]
    assert path.read_text(encoding="utf-8") == before
    assert [d["file"] for d in drafts.pending(game)] == ["game/scripts/player.gd"]


def test_a_new_command_after_wait_replaces_the_pending_one(hub, game, started):
    a = agent_for(hub)
    a.handle("run my game")
    assert a.pending is not None
    out = a.handle("wait, open Blender instead")
    assert started == []
    assert a.pending is not None and "Blender" in out["say"] and out["waiting"]
    assert a.handle("no")["say"] == "OK, I won't."


@pytest.mark.parametrize("said,rest", [
    ("wait, open Blender instead", "open Blender instead"),
    ("please wait, open Blender instead", "open Blender instead"),
    ("Jarvis, hold on, help", "help"),
    ("wait, add a task: give the player 1,500 coins", "add a task: give the player 1,500 coins"),
    ("don't list my games", ""),
    ("stop, list my games", ""),
    ("wait", ""),
    ("no thanks", ""),
])
def test_after_no_finds_only_real_replacement_commands(said, rest):
    assert intents.after_no(said) == rest


def test_wait_then_help_lists_the_commands(hub, game):
    a = agent_for(hub)
    a.handle("run my game")
    out = a.handle("wait, help")
    assert a.pending is None and "dropped" in out["say"].lower() and out["source"] != "gate"


def test_keep_listening_wait_plus_command_without_jarvis_only_cancels(qapp, hub, game, monkeypatch):
    from insaneprime.ui.voice_panel import VoicePanel
    panel = VoicePanel(agent_for(hub), speaker=FakeSpeaker(), listener=FakeListener)
    sent = []
    panel.keep_box.setChecked(True)
    panel.agent.handle("run my game")
    monkeypatch.setattr(panel, "send", sent.append)
    panel._asked_at, panel._deaf_until = time.monotonic(), 0
    panel.relay.speech.emit({"heard": "wait, list my games", "confidence": 0.9})
    qapp.processEvents()
    assert sent == ["no"]
    panel.shutdown()


@pytest.mark.parametrize("said,want", [("okay, open Blender instead", None), ("sure, run my game", None),
                                       ("okay do it", True), ("yes please", True), ("yes, go ahead", True)])
def test_a_yes_followed_by_a_new_command_is_a_new_request(said, want):
    assert intents.answer(said) is want


def test_okay_plus_a_new_command_asks_about_the_new_one(hub, game, started):
    a = agent_for(hub)
    a.handle("run my game")
    out = a.handle("okay, open Blender instead")
    assert started == [] and "Blender" in out["say"] and out["waiting"]


def test_a_design_brief_about_play_testing_is_a_design_write():
    calls = intents.match("write the design brief about play-testing robots")
    assert calls and calls[0]["call"] == "write_design" and calls[0]["args"]["file"] == "design/brief.md"


def test_a_game_started_by_voice_shows_its_output(qapp, hub, game, monkeypatch):
    from insaneprime.ui.studio import InsanePrimeTab
    studio = InsanePrimeTab(hub, speaker=FakeSpeaker(), listener=FakeListener)
    assert studio.load(str(game.root))
    wait_qt(qapp, lambda: studio.project is not None and not studio._busy)
    assert not studio._timer.isActive()
    monkeypatch.setattr(hub, "run_output", lambda project, lines=40: {"running": True, "output": ["hello"], "exit": None})
    studio.voice.acted.emit()
    assert studio._timer.isActive()
    studio.shutdown()


def test_keep_listening_asks_for_jarvis_yes(qapp, hub, game):
    from insaneprime.ui.voice_panel import VoicePanel
    panel = VoicePanel(agent_for(hub), speaker=FakeSpeaker(), listener=FakeListener)
    panel.keep_box.setChecked(True)
    panel.send("run my game")
    wait_qt(qapp, lambda: panel.yes_btn.isEnabled())
    assert "Jarvis, yes" in panel.status.text()
    panel.shutdown()


def test_okay_plus_a_new_task_adds_that_task(hub, game, started):
    a = agent_for(hub)
    a.handle("run my game")
    out = a.handle("okay, add a task: open Blender")
    assert started == [] and out["waiting"] == ['add this to Zombie Mall\'s Tell Jarvis list: "open Blender"']
