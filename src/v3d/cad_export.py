"""CAD-oriented exports: watertight STL repair and optional STEP export."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Optional

import trimesh

from .scale import compute_scale_factor


def repair_and_export_stl(
    input_mesh: Path,
    output_stl: Path,
    scale_factor: Optional[float] = None,
    target_size_mm: Optional[float] = None,
    axis: str = "max",
    decimate_target_faces: int = 0,
) -> dict:
    """Load, repair normals/holes, optionally scale to mm and decimate, then export binary STL."""
    mesh = trimesh.load(str(input_mesh), force="mesh")
    if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
        raise ValueError(f"Input file does not contain a valid triangle mesh: {input_mesh}")

    # Clean topology for CAD/slicer compatibility (trimesh 4.x compatible)
    if hasattr(mesh, "unique_faces"):
        mesh.update_faces(mesh.unique_faces())
    if hasattr(mesh, "nondegenerate_faces"):
        mesh.update_faces(mesh.nondegenerate_faces())
    mesh.remove_unreferenced_vertices()
    trimesh.repair.fix_inversion(mesh)
    trimesh.repair.fix_normals(mesh)
    if not mesh.is_watertight:
        trimesh.repair.fill_holes(mesh)

    factor = compute_scale_factor(
        mesh, scale_factor=scale_factor, target_size_mm=target_size_mm, axis=axis
    )
    if factor != 1.0:
        mesh.apply_scale(factor)

    if decimate_target_faces > 0 and len(mesh.faces) > decimate_target_faces:
        if importlib.util.find_spec("fast_simplification") is not None:
            mesh = mesh.simplify_quadric_decimation(face_count=decimate_target_faces)
        elif hasattr(mesh, "simplify_quadric_decimation"):
            try:
                mesh = mesh.simplify_quadric_decimation(face_count=decimate_target_faces)
            except Exception:
                pass

    output_stl.parent.mkdir(parents=True, exist_ok=True)
    mesh.export(str(output_stl), file_type="stl")
    extents = [round(float(x), 3) for x in mesh.extents]
    return {
        "output": str(output_stl),
        "faces": int(len(mesh.faces)),
        "vertices": int(len(mesh.vertices)),
        "watertight": bool(mesh.is_watertight),
        "scale_factor": factor,
        "extents_mm": {"x": extents[0], "y": extents[1], "z": extents[2]},
    }


def export_step_placeholder_or_cad(
    stl_path: Path,
    output_step: Path,
) -> dict:
    """Export a faceted STEP shell from an STL if CadQuery/OCP is installed.

    Note: Photogrammetry yields triangle meshes, not parametric B-Rep features.
    For exact engineering CAD solids (planes, cylinders, holes), use reverse
    engineering against the scaled STL.
    """
    if importlib.util.find_spec("OCP") is None:
        return {
            "exported": False,
            "reason": (
                "Optional dependency 'cadquery' (OCP/OpenCASCADE) is not installed. "
                "Install with: pip install '.[cad]'. "
                "For parametric CAD solids, import the scaled STL into FreeCAD/Fusion "
                "or model features against it."
            ),
            "source_stl": str(stl_path),
        }

    # Import lazily so core CLI stays lightweight
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeShell, BRepBuilderAPI_Sewing  # type: ignore
    from OCP.IFSelect import IFSelect_RetDone  # type: ignore
    from OCP.StlAPI import StlAPI_Reader  # type: ignore
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer  # type: ignore
    from OCP.TopoDS import TopoDS_Shape  # type: ignore

    shape = TopoDS_Shape()
    reader = StlAPI_Reader()
    ok = reader.Read(shape, str(stl_path))
    if not ok:
        raise RuntimeError(f"OpenCASCADE failed to read STL: {stl_path}")

    sewer = BRepBuilderAPI_Sewing(1e-3)
    sewer.Add(shape)
    sewer.Perform()
    sewed = sewer.SewedShape()

    output_step.parent.mkdir(parents=True, exist_ok=True)
    writer = STEPControl_Writer()
    writer.Transfer(sewed, STEPControl_AsIs)
    status = writer.Write(str(output_step))
    if status != IFSelect_RetDone:
        raise RuntimeError(f"STEP write failed with OpenCASCADE status {status}")

    return {
        "exported": True,
        "output": str(output_step),
        "note": "Faceted STEP converted from scaled STL mesh.",
    }
