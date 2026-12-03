# Running InsanePrime by voice

The author talks to Jarvis in the Talk to Jarvis tab. Every request becomes InsanePrime actions from the catalog;
InsanePrime runs them and reads out what really happened.

- **Reads run straight away:** what's next (plan), the changes waiting, a game's status, play-test reports, the
  game's output, the list of games.
- **Changes and outside actions wait for a yes:** making a game, saving or throwing away a change, writing a design
  document, adding tasks, sending a suggestion, opening Godot/Blender/Krita/Material Maker, running, checking or
  play-testing the game (Godot runs the game's own code). Jarvis says what he's about to do; the author says yes or no.
- **Nothing is saved without review:** Jarvis writes design documents as changes. "Save that change" saves the
  newest one after a yes; the old file is backed up.
- **Changing the game:** "make the player jump higher" or "make the cave darker" is change_game on one script
  (game/scripts/*.gd) or scene (game/scenes/*.tscn) from game_files. Jarvis writes the whole new file as a change
  to review. When the author saves it, Godot loads the game; if that finds errors the old file is put back at once
  and Jarvis says what broke. Models and textures can't be changed by voice: add a task for those (tell).
- **New game:** "make a new game called <name> about <idea>". The idea goes in design/brief.md.
- **Typical loop:** describe the game -> new_game -> write_design brief -> plan -> run_game -> playtest -> fix
  what the report found -> repeat.
- Keep answers short: one to three spoken sentences. Never claim something worked before InsanePrime reports it.
