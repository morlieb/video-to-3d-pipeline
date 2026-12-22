"""Metric scaling utilities for converting unitless photogrammetry outputs into millimeters."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import trimesh


def compute_scale_factor(
    mesh: trimesh.Trimesh,
    scale_factor: Optional[float] = None,
    target_size_mm: Optional[float] = None,
    axis: str = "max",
) -> float:
    """Return the multiplicative scale factor to convert mesh units to millimeters."""
    if scale_factor is not None:
        if scale_factor <= 0:
            raise ValueError("scale_factor must be positive.")
        return float(scale_factor)

    if target_size_mm is not None:
        if target_size_mm <= 0:
            raise ValueError("target_size_mm must be positive.")
        extents = mesh.extents
        axis_map = {"x": 0, "y": 1, "z": 2}
        if axis == "max":
            current = float(max(extents))
        elif axis in axis_map:
            current = float(extents[axis_map[axis]])
        else:
            raise ValueError("axis must be one of: x, y, z, max")
        if current <= 1e-9:
            raise ValueError("Mesh extent on selected axis is zero; cannot compute scale.")
        return float(target_size_mm) / current

    return 1.0


def apply_scale_to_file(
    input_path: Path,
    output_path: Path,
    scale_factor: Optional[float] = None,
    target_size_mm: Optional[float] = None,
    axis: str = "max",
) -> float:
    """Load a mesh, apply metric scaling, and export to output_path."""
    loaded = trimesh.load(str(input_path), force="mesh")
    if not isinstance(loaded, trimesh.Trimesh) or len(loaded.vertices) == 0:
        raise ValueError(f"Could not load a valid mesh from {input_path}")
    factor = compute_scale_factor(
        loaded, scale_factor=scale_factor, target_size_mm=target_size_mm, axis=axis
    )
    loaded.apply_scale(factor)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    loaded.export(str(output_path))
    return factor
