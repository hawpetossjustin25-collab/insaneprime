"""InsanePrime: a Windows game studio for 3D games. One game workspace ties the story, tasks and assets to a Godot 4.8
project and opens each file in the right app (Godot, Blender, Krita, Material Maker). Jarvis Book Writer helps
through its local API and can control InsanePrime through insaneprime.control."""
from insaneprime.workspace import (GameProject, InsanePrimeError, StudioHub, create_workspace, open_workspace,
                                   safe_path)

__all__ = ["GameProject", "InsanePrimeError", "StudioHub", "create_workspace", "open_workspace", "safe_path"]
