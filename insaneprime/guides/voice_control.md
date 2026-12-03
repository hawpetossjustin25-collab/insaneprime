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
- **What Jarvis can't do by voice yet:** edit scripts, scenes or models directly. For "make the cave darker" or
  "add a bridge here", add a task to the Tell Jarvis list (tell) or update the design (write_design), and say so.
- **New game:** "make a new game called <name> about <idea>". The idea goes in design/brief.md.
- **Typical loop:** describe the game -> new_game -> write_design brief -> plan -> run_game -> playtest -> fix
  what the report found -> repeat.
- Keep answers short: one to three spoken sentences. Never claim something worked before InsanePrime reports it.
