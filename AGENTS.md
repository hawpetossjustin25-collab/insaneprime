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
