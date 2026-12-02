# InsanePrime Game Studio

A Windows program for making 3D games. One game workspace holds the story, tasks and art next to a Godot 4.8
project, and InsanePrime opens each file in the right app: Godot 4.8, Blender, Krita or Material Maker. It
orchestrates those apps; it doesn't replace them.

- **Games:** make a 3D game from an idea (a starter Godot project you can walk around in) or open one.
- **Apps:** open the game in Godot, run it, check it (import and script errors), and open its art in Blender,
  Krita and Material Maker. Apps are found through `INSANEPRIME_GODOT`, `INSANEPRIME_BLENDER`,
  `INSANEPRIME_KRITA`, `INSANEPRIME_MATERIAL_MAKER`, then PATH and `GameDev\Tools`.
- **Play-tests:** InsanePrime plays the game by itself in headless Godot (walks the player, jumps), and saves a
  report of script errors, a player that can't move or falls, and frame times. Each report is compared with the
  last one: new errors, fixed errors, slowdowns. Reports are in `notes/playtests/`.
- **Reviewed changes:** anything Jarvis writes is a diff first. It's saved only when you press Save, refused when
  the file changed since, and the old file is kept in `notes/backups/`.
- **Tell Jarvis:** a queue of messages, tasks and suggestions that Jarvis works through, with checkpoints so paused
  work resumes after a restart.
- **Jarvis as a helper:** with Jarvis Book Writer running, "Ask Jarvis to write..." sends the request to Jarvis's
  local NEXUS API (127.0.0.1:8770) with the limited key Jarvis made for InsanePrime
  (`%LOCALAPPDATA%\JarvisBooks\nexus_insaneprime.key`). Without Jarvis everything else still works.
- **Jarvis in control:** InsanePrime runs a control API on 127.0.0.1 (port 8781, or a free one) and writes its port
  and a fresh key to `%LOCALAPPDATA%\InsanePrime\control.json`. Jarvis Book Writer reads it to open games, run and
  play-test them, propose changes and queue tasks; Jarvis's own yes/no gate runs before each change.

## Install on Windows

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_windows.ps1
```

It installs the newest `main` into `%LOCALAPPDATA%\InsanePrimeStudio\app`, runs the test suite (the install fails
if it fails), and puts **InsanePrime Game Studio** on the OneDrive desktop. Games are in
`OneDrive\Documents\InsanePrime Games` and settings in `%LOCALAPPDATA%\InsanePrime`; an install never touches them.

## Run and test

```bash
pip install -r requirements-dev.txt
python -m insaneprime            # the window; --game <folder> opens a game, --background starts hidden
QT_QPA_PLATFORM=offscreen python -m pytest -q    # on Windows leave QT_QPA_PLATFORM unset
```

Real Godot and Blender checks run where they are installed and are skipped otherwise.
