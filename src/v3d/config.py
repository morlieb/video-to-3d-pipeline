"""Profile and pipeline configuration loader."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import yaml


SUPPORTED_FORMATS = ("glb", "obj", "ply", "blend", "stl", "step")


@dataclass
class Profile:
    name: str
    description: str = ""
    fps: float = 1.5
    max_frames: int = 90
    max_image_size: int = 1920
    max_num_features: int = 12288
    matcher: str = "sequential"  # sequential | exhaustive
    openmvs_resolution_level: int = 1
    number_views_fuse: int = 2
    decimate: float = 1.0
    texture_size: int = 4096
    decimate_target_faces: int = 0
    formats: List[str] = field(default_factory=lambda: ["glb", "ply"])


DEFAULT_PROFILES: Dict[str, Profile] = {
    "fast-preview": Profile(
        name="fast-preview",
        description="Quick CPU-friendly preview for checking video coverage and camera tracking.",
        fps=1.0,
        max_frames=45,
        max_image_size=1280,
        max_num_features=8192,
        matcher="sequential",
        openmvs_resolution_level=2,
        number_views_fuse=3,
        decimate=0.5,
        texture_size=2048,
        decimate_target_faces=50000,
        formats=["glb", "ply"],
    ),
    "object-color": Profile(
        name="object-color",
        description="Single object in full color with high-resolution textures for Blender/Web.",
        fps=1.5,
        max_frames=90,
        max_image_size=1920,
        max_num_features=12288,
        matcher="exhaustive",
        openmvs_resolution_level=1,
        number_views_fuse=2,
        decimate=1.0,
        texture_size=4096,
        decimate_target_faces=0,
        formats=["glb", "obj", "ply", "blend"],
    ),
    "scene-blender": Profile(
        name="scene-blender",
        description="Full-color scene tuned for Blender viewing on CPU hosts.",
        fps=1.5,
        max_frames=120,
        max_image_size=1920,
        max_num_features=16384,
        matcher="sequential",
        openmvs_resolution_level=1,
        number_views_fuse=2,
        decimate=0.8,
        texture_size=4096,
        decimate_target_faces=0,
        formats=["glb", "ply", "blend"],
    ),
    "scene-4k-max": Profile(
        name="scene-4k-max",
        description="Complex 4K scene at maximum quality. Needs 16-32 GiB RAM (or large swap) at level 0.",
        fps=2.0,
        max_frames=180,
        max_image_size=3840,
        max_num_features=24576,
        matcher="sequential",
        openmvs_resolution_level=1,
        number_views_fuse=2,
        decimate=1.0,
        texture_size=4096,
        decimate_target_faces=0,
        formats=["glb", "ply", "blend"],
    ),
    "object-cad": Profile(
        name="object-cad",
        description="Dimensionally scaled, watertight single-object mesh for CAD/3D printing.",
        fps=2.0,
        max_frames=100,
        max_image_size=1920,
        max_num_features=16384,
        matcher="exhaustive",
        openmvs_resolution_level=0,
        number_views_fuse=2,
        decimate=1.0,
        texture_size=2048,
        decimate_target_faces=150000,
        formats=["stl", "step", "glb"],
    ),
}


def load_profiles(config_path: Optional[Path] = None) -> Dict[str, Profile]:
    profiles = {k: Profile(**vars(v)) for k, v in DEFAULT_PROFILES.items()}
    if config_path and config_path.exists():
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        for name, entry in (raw.get("profiles") or {}).items():
            base = profiles.get(name)
            data = vars(base).copy() if base else {"name": name}
            data.update(entry or {})
            data["name"] = name
            profiles[name] = Profile(**data)
    return profiles


def parse_formats(raw: Optional[str], default: List[str]) -> List[str]:
    if not raw:
        return list(default)
    items = [item.strip().lower().lstrip(".") for item in raw.split(",") if item.strip()]
    invalid = [item for item in items if item not in SUPPORTED_FORMATS]
    if invalid:
        raise ValueError(
            f"Unsupported format(s): {', '.join(invalid)}. "
            f"Supported: {', '.join(SUPPORTED_FORMATS)}"
        )
    seen = set()
    result = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result
