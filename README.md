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

## Horde3D model checker

An extra check for models, next to Godot: the official [Horde3D](https://github.com/horde3d/Horde3D) engine
(v2.1.0, EPL licence, not copied into this project) loads and draws a `.glb` and says whether it loaded, was drawn
lit and has the right size. The `.glb` is written as COLLADA, converted by Horde3D's own ColladaConv, then drawn by
`h3dcheck` (`horde3d/checker`), which frames the model, takes a screenshot and prints one JSON report.

```bash
python horde3d/build_kit.py --out build/h3d --zip           # C++14 compiler, CMake 3.14+, OpenGL headers
python -m insaneprime.apps horde3d_install '{"zip": "build/h3d/horde3d-kit-win-x64.zip", "sha256": "<from .sha256>"}'
python -m insaneprime.apps horde3d_check                    # draws a 2 x 4 x 1 m test box
python -m insaneprime.apps horde3d_check '{"model": "assets/export/crate.glb"}'
```

The kit lives in `%LOCALAPPDATA%\InsanePrimeStudio\horde3d` (`~/tools/horde3d` on Linux, or `INSANEPRIME_HORDE3D`).
CI builds the Windows kit on every change and keeps it as the `horde3d-kit-win-x64` artifact. Drawing needs an
OpenGL 2 screen; without one `h3dcheck` exits 2 and the drawing tests are skipped. The kit also has `h3dkit` (both programs as one
library). When it's there, `insaneprime/apps/horde3d_run.py` loads it into Python and runs the programs from it,
because Windows Smart App Control blocks the unsigned programs but lets Python load the library. Screenshots are kept in
`%LOCALAPPDATA%\InsanePrime\horde3d_checks`.

## Always improving, always up to date

Every 4 hours a GitHub job (the RSI) has Gemini build one improvement, runs every test until they pass, has a second
review check it, and only then ships it. Installed copies download each new version in the background, check its
fingerprint, run its tests on your computer, and switch to it the next time you open InsanePrime. If the new version
doesn't start properly, the previous one comes back by itself. Your games and settings are never touched.
