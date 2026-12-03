# Deep doc: talk to Jarvis in InsanePrime (voice control of the game maker)

## What it is

A **Talk to Jarvis** tab in InsanePrime. Justin presses **Talk** (or ticks **Keep listening**) and says what he
wants: "make a new game called Pirate Cove about sword fights on islands", "run my game", "play-test it for
20 seconds", "open Blender", "what's next", "write the design brief", "save that change". Jarvis answers out loud
and in the tab, and does it with the same actions the control API offers Jarvis Book Writer.

Jarvis has to know what he's doing, so:
- he only uses actions from a **catalog** that says what each one does, what it needs and whether it changes
  anything (read, change, outside);
- the catalog, a voice guide and the current state (open game, waiting changes, next steps) go in front of the
  brain on every request;
- every action that changes something or starts a program is said back first ("I'll start Godot and run Pirate
  Cove. Should I?") and only runs after a spoken or clicked **yes**;
- what an action did is read out from its real result, never made up by the brain.

Typing works too (same box), so it works with no microphone. Common commands are understood without the brain,
so "run my game" works while Jarvis Book Writer is closed; anything else says Jarvis isn't connected.

## Code structure

```
insaneprime/voice/
  catalog.py   ACTIONS: every action voice may use (control call name, level, args, what it does, how to say
               it back); catalog_text() for the brain; describe(call, args) and summary(call, result) in plain words
  intents.py   offline grammar: match(text) -> [Call] for the common commands; yes/no/cancel words
  agent.py     VoiceAgent: heard text -> local grammar, else the brain (JarvisLink.ask, purpose "chat") with
               catalog + guide + state -> validated plan {"say", "calls"} -> reads run now, changes wait for a yes
               -> Controller.call -> spoken summary. Keeps the pending plan and a short history.
  speech.py    SpeechListener: Windows speech recognition (System.Speech) in a PowerShell helper started with an
               argument list; one phrase (Talk) or keep listening; JSON lines back. Speaker: Qt text-to-speech.
  listen.ps1   the helper
insaneprime/guides/voice_control.md   what Jarvis reads about running InsanePrime by voice
insaneprime/ui/voice_panel.py         the Talk to Jarvis tab
```

`control.Controller` stays the one place actions run, so voice, Jarvis Book Writer and the API share the same
checks and activity log ("by voice").

## How the code is written

- Brain output is untrusted: parse JSON only, drop unknown calls and unknown args, at most 3 calls, and fill
  `game` with the open game. A broken answer is said as "I didn't get that" and nothing runs.
- No file is written by voice except through reviewed changes: `write_design` makes a change to review;
  `apply_change` / `reject_change` are change-level and need a yes.
- The yes/no gate is in code (agent.py), not in the prompt. A new request while one waits cancels the old one.
- The helper runs with `powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File listen.ps1`, no shell,
  no window; it is stopped when the tab closes. Without Windows or a recognizer, Talk is off and says why.
- Work happens on a worker thread; the UI gets results through Qt signals.

## Stages and tests

1. Catalog + offline grammar + agent with a fake controller and fake brain: every command maps to the right call,
   yes/no gate, cancel, unknown calls dropped, broken brain JSON, Jarvis not connected. (tests/test_voice.py)
2. Speech helper + listener with a fake process (JSON lines, errors, stop), the real PowerShell helper on Windows.
3. Talk to Jarvis tab (offscreen Qt): typed request, spoken request, Yes/No buttons, Talk disabled without speech.
4. Real end to end: the agent drives a real Controller on a temp StudioHub (new game, plan, changes, reviewed
   design write with a fake brain, apply after yes).
5. Laptop: install, say "run my game" and "new game", check the activity log.

Progress:
- [x] Stage 1
- [x] Stage 2
- [x] Stage 3
- [x] Stage 4
- [ ] Stage 5
