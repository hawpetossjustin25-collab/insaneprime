# Polished Godot Starter Level Environment and Lighting Setup

Job: `goal:bf6636b55e`. Written by the RSI before any code; it builds one stage per round and ticks it off here.

## What it is

Every new game created from the InsanePrime starter template will look polished out of the box. The starter Godot scene main.tscn is updated with a WorldEnvironment containing a ProceduralSkyMaterial, sky-based ambient lighting, bloom/glow enabled, filmic tonemapping, and color adjustments. The sun (DirectionalLight3D) is configured with soft shadows enabled. A test loads the template scene file and checks every environment and sun setting.

## Code structure

Updates insaneprime/template/game/scenes/main.tscn with SubResource declarations for ProceduralSkyMaterial, Sky, and Environment, referencing them in a WorldEnvironment node, along with soft shadow configuration on DirectionalLight3D. Adds test coverage in tests/test_insaneprime.py that loads main.tscn (and newly instantiated template games) and asserts each environment and light property.

## How the code is written

Godot 4.8 scene (.tscn) format specifications must be strictly followed. Existing scripts (autoplay.gd, insaneprime_bridge.gd, player.gd) and nodes must continue working without errors. Protected files must not be edited. The full test suite must pass with QT_QPA_PLATFORM=offscreen.

## Build stages

- [x] **Stage 1: Configure template main scene and add environment validation tests**
  - Build: Update insaneprime/template/game/scenes/main.tscn to configure WorldEnvironment with ProceduralSkyMaterial sky background, sky ambient light, glow enabled, filmic tonemapping (tonemap_mode = 3), and color adjustments enabled (adjustment_enabled = true), plus soft shadows on DirectionalLight3D. Add tests in tests/test_insaneprime.py to parse main.tscn and verify all environment settings.
  - Files: `insaneprime/template/game/scenes/main.tscn`, `tests/test_insaneprime.py`
  - Tests: pytest tests/test_insaneprime.py -k test_template_world_environment

<!-- rsi-doc {"id": "goal:bf6636b55e", "goal": "Make every new game look polished out of the box: the Godot starter level gets a real sky (ProceduralSkyMaterial), a sun with soft shadows, ambient light from the sky, glow, filmic tonemapping and color adjustment in a WorldEnvironment, with a test that loads the template scene and checks each setting.", "title": "Polished Godot Starter Level Environment and Lighting Setup", "what": "Every new game created from the InsanePrime starter template will look polished out of the box. The starter Godot scene main.tscn is updated with a WorldEnvironment containing a ProceduralSkyMaterial, sky-based ambient lighting, bloom/glow enabled, filmic tonemapping, and color adjustments. The sun (DirectionalLight3D) is configured with soft shadows enabled. A test loads the template scene file and checks every environment and sun setting.", "structure": "Updates insaneprime/template/game/scenes/main.tscn with SubResource declarations for ProceduralSkyMaterial, Sky, and Environment, referencing them in a WorldEnvironment node, along with soft shadow configuration on DirectionalLight3D. Adds test coverage in tests/test_insaneprime.py that loads main.tscn (and newly instantiated template games) and asserts each environment and light property.", "rules": "Godot 4.8 scene (.tscn) format specifications must be strictly followed. Existing scripts (autoplay.gd, insaneprime_bridge.gd, player.gd) and nodes must continue working without errors. Protected files must not be edited. The full test suite must pass with QT_QPA_PLATFORM=offscreen.", "stages": [{"name": "Configure template main scene and add environment validation tests", "build": "Update insaneprime/template/game/scenes/main.tscn to configure WorldEnvironment with ProceduralSkyMaterial sky background, sky ambient light, glow enabled, filmic tonemapping (tonemap_mode = 3), and color adjustments enabled (adjustment_enabled = true), plus soft shadows on DirectionalLight3D. Add tests in tests/test_insaneprime.py to parse main.tscn and verify all environment settings.", "files": ["insaneprime/template/game/scenes/main.tscn", "tests/test_insaneprime.py"], "tests": "pytest tests/test_insaneprime.py -k test_template_world_environment"}], "done": 1} -->
