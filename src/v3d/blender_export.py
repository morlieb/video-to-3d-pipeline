"""Headless Blender export helper for .blend scenes and GLB/OBJ packaging."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional


BLENDER_SCRIPT = """
import os
import sys
import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
input_path = argv[0]
output_blend = argv[1] if argv[1] != "-" else None
output_glb = argv[2] if argv[2] != "-" else None

# Reset scene
bpy.ops.wm.read_factory_settings(use_empty=True)

ext = os.path.splitext(input_path)[1].lower()
if ext == ".obj":
    bpy.ops.wm.obj_import(filepath=input_path)
elif ext in (".glb", ".gltf"):
    bpy.ops.import_scene.gltf(filepath=input_path)
elif ext == ".ply":
    bpy.ops.wm.ply_import(filepath=input_path)
elif ext == ".stl":
    bpy.ops.wm.stl_import(filepath=input_path)
else:
    raise ValueError(f"Unsupported import extension for Blender: {ext}")

# Ensure smooth camera & neutral lighting for inspection
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"

world = bpy.data.worlds.new("StudioWorld")
scene.world = world
world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
if bg:
    bg.inputs[0].default_value = (0.18, 0.18, 0.18, 1.0)
    bg.inputs[1].default_value = 1.0

# Add a basic camera looking at origin if none exists
if not any(obj.type == "CAMERA" for obj in scene.objects):
    cam_data = bpy.data.cameras.new("PreviewCamera")
    cam_obj = bpy.data.objects.new("PreviewCamera", cam_data)
    scene.collection.objects.link(cam_obj)
    cam_obj.location = (3.0, -3.0, 2.2)
    cam_obj.rotation_euler = (1.1, 0.0, 0.785)
    scene.camera = cam_obj

# Pack external textures so .blend is self-contained
try:
    bpy.ops.file.pack_all()
except Exception:
    pass

if output_glb:
    bpy.ops.export_scene.gltf(filepath=output_glb, export_format="GLB")
if output_blend:
    bpy.ops.wm.save_as_mainfile(filepath=output_blend)
"""


def run_blender_export(
    input_path: Path,
    output_blend: Optional[Path] = None,
    output_glb: Optional[Path] = None,
) -> dict:
    """Invoke headless Blender to create a self-contained .blend and/or .glb."""
    blender_bin = shutil.which("blender")
    if not blender_bin:
        raise RuntimeError("blender not found in PATH.")

    if output_blend:
        output_blend.parent.mkdir(parents=True, exist_ok=True)
    if output_glb:
        output_glb.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tmp:
        tmp.write(BLENDER_SCRIPT)
        script_path = Path(tmp.name)

    try:
        cmd = [
            blender_bin,
            "--background",
            "--python",
            str(script_path),
            "--",
            str(input_path),
            str(output_blend) if output_blend else "-",
            str(output_glb) if output_glb else "-",
        ]
        subprocess.run(cmd, check=True)
    finally:
        script_path.unlink(missing_ok=True)

    return {
        "blend": str(output_blend) if output_blend and output_blend.exists() else None,
        "glb": str(output_glb) if output_glb and output_glb.exists() else None,
    }
