# InsanePrime: brief for coding agents

InsanePrime Game Studio is Justin's (GitHub `hawpetossjustin25-collab`) standalone Windows game studio (PyQt6,
Python 3.12). It started as the InsanePrime tab in Jarvis Book Writer
(https://github.com/hawpetossjustin25-collab/jarvis-book-writer), which keeps its own copy of the tab; Justin asked
for both, and for Jarvis to control this program. Spec: Justin's `INSANEPRIME_IDE_SPEC.md` (milestones A-E).

## Layout

```
insaneprime/
  app.py          the window (MainWindow), one per user (QLocalServer hand-off), starts the control API
  ui/studio.py    the studio panel: games, app buttons, play-test, Ask Jarvis, reviewed changes, Tell Jarvis, updates
  workspace.py    workspaces (relative paths only, safe_path), StudioHub (recent games, app paths, run/check)
  drafts.py       reviewed changes (diff, sha256 stale check, backups)   plan.py   next steps
  work.py         Tell Jarvis queue, checkpoints, plan + review gate      updates.py preview updates (GitHub)
  playtest.py     headless Godot play-tests and reports in notes/playtests/
  jarvis_link.py  Jarvis's brain through the NEXUS API (key nexus_insaneprime.key, game role)
  control.py      the control API Jarvis uses (127.0.0.1, Bearer key from control.json)
  apps/           Godot, Blender, Krita, Material Maker adapters and guides
  voice/          Talk to Jarvis: catalog.py (actions voice may use), intents.py (offline grammar), agent.py
                  (yes/no gate, brain plans), speech.py + listen.ps1 (Windows speech); tab ui/voice_panel.py
  paths.py safety.py
scripts/install_windows.ps1   install + OneDrive desktop icon      scripts/package_release.py   update packages
```

## Rules

- Production quality only, with tests for every change. Run the whole suite before saying anything works:
  `QT_QPA_PLATFORM=offscreen python -m pytest -q` (unset on Windows). If it fails, fix it and run it again.
- Desktop icons go on the OneDrive desktop (`$env:OneDrive\Desktop`), the plain desktop only without OneDrive.
- Never commit, print or log keys. control.json and the NEXUS key are written readable by this user only.
- Jarvis never saves a file directly: its text becomes a reviewed change. Catastrophic code stays refused
  (`safety.blocked`). External apps start with argument lists, never a shell.
- Only report what you saw in test output or logs.

## RSI on GitHub and automatic updates

- **RSI** (`rsi/`, settings `.rsi.json`, workflow `.github/workflows/insaneprime-rsi.yml`, every 4 hours and on
  demand): picks one improvement (a failing suite first, then the owner's open issues labelled `rsi`, then the
  goals in `.rsi.json`, then every other run a project found on GitHub by `scout_queries`, else Gemini's own idea),
  first writes a deep doc for it (`docs/rsi/<job>.md`: what it is, the code structure, how the code is written,
  and build stages with their tests and to-do lists; protected from the LLM's edits), has the whole plan reviewed
  before any code (`plan_doc`: a plan with problems is rewritten, up to `MAX_DOC_REWRITES` times, else the round
  fails), has the model explain how the stage is built in code (`explain_stage`, saved in the doc), builds the next unticked stage of it
  in a clean git worktree, runs the full suite and feeds failures back (fresh copy every `fresh_every`
  tries, `max_attempts` in all), then gates (protected files, no tests removed, a new test required, size, secrets)
  and a second Gemini review. The `improve` job has only read access; the commit goes as a git bundle to `verify` (full suite, no secrets) and then `ship` (git only, never runs the commit's code) pushes it if main hasn't moved and starts the update workflow. A goal counts as done only when its commit is in main's history. Code may be
  copied only from PERMISSIVE licences, with the licence in `third_party/` and a line in `THIRD_PARTY_NOTICES.md`;
  other projects give ideas only. Tests run with no keys or tokens in their environment. CI and the RSI install the pinned Godot 4.8 (`scripts/install_godot.py`, SHA-512 checked) and set `INSANEPRIME_REQUIRE_GODOT=1`, so the real Godot tests run there instead of skipping. When the
  `AWS_BEARER_TOKEN_BEDROCK` secret is set it writes with Amazon Ergo 1.0 (`rsi.llm.Ergo`: Bedrock's OpenAI-style
  endpoint in us-east-2, the only region the owner's AWS organization allows for API keys; model
  `us.amazon.ergo-1.0`) and never falls back to Gemini. Otherwise it needs the
  `GEMINI_API_KEY` repository secret, plus `GEMINI_API_KEY_2` (a model out of quota on one key is tried on the next).
  The two keys are shared out by day: InsanePrime's RSI works Monday to Friday (`.rsi.json` `days`, `timezone`
  America/Chicago); Justin's other repositories get Saturday and Sunday. A round on another day ends as "nothing". An owner issue's commit says "Part of #N" until its last stage ships, then "Fixes #N".
  Only billed Gemini calls count toward `max_calls` (404s and 429s don't); the report lists every call's model and status. History: `.rsi/history.jsonl`; reports are run artifacts. Tests: tests/test_rsi.py.
- **Suggestions tab** (`insaneprime/suggestions.py`, `ui/suggestions_panel.py`, control calls `suggest` and
  `suggestions`): the author's ideas for InsanePrime itself, kept in `suggestions.json` in the InsanePrime home and
  filed as issues labelled `rsi` signed in with Git Credential Manager's GitHub login (never stored by InsanePrime;
  "Sign in to GitHub" opens GCM's window). The RSI builds them oldest first; its "Fixes #N" commit closes the issue,
  which the tab shows as built and shipped. Offline or signed out, they wait and are sent by the next sync (on show,
  after a new one, every 10 minutes). A hidden marker with the suggestion's id stops a resend from filing it twice.
  Tests: tests/test_suggestions.py (fake GitHub; conftest blocks the real one).
- **Automatic updates** (`insaneprime/updater.py`, `insaneprime/launcher.py`): an installed copy (app folder with
  version.json and `launcher.pyw` beside it) checks 2 minutes after start and every 4 hours (setting `auto_update`,
  default on, the checkbox in the Updates tab), downloads the preview package, checks its SHA-256, unpacks it to `app.next.tmp`, installs changed
  requirements, runs the full suite there and stages it as `app.next`. The desktop icon runs `launcher.pyw`, which
  swaps it in at the next start, runs `--self-check`, and rolls back to `app.old` if that fails or the new copy
  doesn't confirm a good start (60 s) twice. Failed commits are never retried. State: `update-state.json`, log:
  `launcher.log`. Tests: tests/test_updater.py.

## Talk to Jarvis (voice control)

Deep doc: `docs/voice-control.md`. Spoken (Windows System.Speech via `voice/listen.ps1`) or typed requests go
through `VoiceAgent`: common commands use the offline grammar, the rest go to Jarvis's brain (`JarvisLink.ask`,
purpose `chat`) with the catalog, `guides/voice_control.md` and the current state. Brain answers are untrusted
(known actions and args only, at most 3). Reads run at once; change and outside actions wait for a spoken or
clicked yes, held in code. Results are said from the real result (`catalog.summary`). Every action goes through
`control.Controller.call(..., by="voice")`. A new control call needs a catalog entry to be usable by voice; the test
checks catalog args and levels match the controller. `change_game` has Jarvis rewrite one game/scripts/*.gd or
game/scenes/*.tscn (`JarvisLink.write_game`) as a reviewed change; saving such a change by voice runs `check_game`
and `drafts.undo` puts the old file back when Godot finds errors. In Keep listening only "Jarvis, yes" approves
(a bare no still cancels). Tests: tests/test_voice.py.
