"""Command-line entry point for video-to-3d-pipeline (v3d)."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List

from .blender_export import run_blender_export
from .cad_export import export_step_placeholder_or_cad, repair_and_export_stl
from .config import SUPPORTED_FORMATS, load_profiles, parse_formats
from .frames import extract_sharp_frames, probe_video
from .images_input import find_images, prepare_images
from .reconstruct import run_reconstruction
from .scale import apply_scale_to_file
from .system_info import inspect_environment


def _cmd_check(_args: argparse.Namespace) -> int:
    print(json.dumps(inspect_environment(), indent=2))
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    inp = Path(args.input).resolve()
    if not inp.exists():
        print(f"Error: Input path not found: {inp}", file=sys.stderr)
        return 1

    is_dir = inp.is_dir()
    if is_dir:
        found_images = find_images(inp)
        if not found_images:
            print(f"Error: No supported images found in directory: {inp}", file=sys.stderr)
            return 1
    else:
        found_images = []

    config_path = Path(args.config).resolve() if args.config else None
    profiles = load_profiles(config_path)
    if args.profile not in profiles:
        print(
            f"Error: Unknown profile '{args.profile}'. Available: {', '.join(profiles.keys())}",
            file=sys.stderr,
        )
        return 1
    profile = profiles[args.profile]
    formats = parse_formats(args.formats, profile.formats)

    fps = args.fps if args.fps is not None else profile.fps
    max_frames = args.max_frames if args.max_frames is not None else profile.max_frames
    max_image_size = (
        args.max_image_size if args.max_image_size is not None else profile.max_image_size
    )
    max_num_features = (
        args.max_num_features
        if args.max_num_features is not None
        else profile.max_num_features
    )
    openmvs_level = (
        args.openmvs_level
        if args.openmvs_level is not None
        else profile.openmvs_resolution_level
    )
    number_views_fuse = (
        args.number_views_fuse
        if args.number_views_fuse is not None
        else profile.number_views_fuse
    )
    decimate = args.decimate if args.decimate is not None else profile.decimate
    texture_size = (
        args.texture_size if args.texture_size is not None else profile.texture_size
    )

    # Explicit object vs scene mode overrides matcher if user did not specify one
    mode = args.mode
    if args.matcher:
        matcher = args.matcher
    elif mode == "object":
        matcher = "exhaustive"
    elif mode == "scene":
        matcher = "sequential"
    else:
        matcher = profile.matcher

    out_dir = Path(args.output).resolve()
    work_dir = out_dir / "_work"
    images_dir = work_dir / "images"
    export_dir = out_dir / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)

    print("=== Input Info ===", flush=True)
    if is_dir:
        print(json.dumps({"type": "image_folder", "path": str(inp), "image_count": len(found_images)}, indent=2), flush=True)
    else:
        info = probe_video(inp)
        print(json.dumps({"type": "video", **info.__dict__}, indent=2), flush=True)
        if info.is_hdr:
            print(
                "[warn] HDR video detected. For best photogrammetry colors and accuracy, "
                "record in SDR (no HDR). Automatic fallback conversion is enabled.",
                flush=True,
            )

    plan = {
        "mode": mode or ("object" if matcher == "exhaustive" else "scene"),
        "profile": profile.name,
        "formats": formats,
        "fps": fps if not is_dir else None,
        "max_frames": max_frames,
        "max_image_size": max_image_size,
        "max_num_features": max_num_features,
        "matcher": matcher,
        "openmvs_level": openmvs_level,
        "number_views_fuse": number_views_fuse,
        "decimate": decimate,
        "texture_size": texture_size,
        "target_size_mm": args.target_size_mm,
        "output_dir": str(out_dir),
    }
    print("=== Run Plan ===", flush=True)
    print(json.dumps(plan, indent=2), flush=True)

    if args.dry_run:
        return 0

    print("\n=== Step 1: Preparing sharp input frames ===", flush=True)
    if is_dir:
        total, frames = prepare_images(
            images=found_images,
            output_dir=images_dir,
            max_frames=max_frames,
            max_image_size=max_image_size,
            drop_blurry_percent=args.drop_blurry,
        )
        print(f"Prepared {len(frames)} of {total} input images.", flush=True)
    else:
        _, frames = extract_sharp_frames(
            video_path=inp,
            output_dir=images_dir,
            sample_fps=fps,
            max_frames=max_frames,
            max_image_size=max_image_size,
        )
        print(f"Selected {len(frames)} sharp frames from video.", flush=True)

    print("\n=== Step 2: 3D Reconstruction ===", flush=True)
    result = run_reconstruction(
        images_dir=images_dir,
        work_dir=work_dir,
        matcher=matcher,
        max_image_size=max_image_size,
        max_num_features=max_num_features,
        openmvs_resolution_level=openmvs_level,
        number_views_fuse=number_views_fuse,
        decimate=decimate,
        texture_size=texture_size,
    )
    print(f"Reconstruction backend used: {result.backend}", flush=True)

    print("\n=== Step 3: Exporting requested formats ===", flush=True)
    exports: Dict[str, Any] = {"backend": result.backend, "mode": plan["mode"], "files": {}}

    if "ply" in formats and result.dense_cloud and result.dense_cloud.exists():
        dst = export_dir / "scene.ply"
        shutil.copy2(result.dense_cloud, dst)
        exports["files"]["ply"] = str(dst)

    primary_mesh = result.textured_obj or result.raw_mesh
    if not primary_mesh:
        print(
            "[warn] No dense mesh was produced (sparse point cloud only). "
            "Install OpenMVS or run on a CUDA GPU for textured meshes & CAD exports.",
            flush=True,
        )
    else:
        if "obj" in formats:
            if primary_mesh.suffix.lower() == ".obj":
                dst = export_dir / "scene.obj"
                shutil.copy2(primary_mesh, dst)
                for sidecar in primary_mesh.parent.glob(f"{primary_mesh.stem}*"):
                    if sidecar != primary_mesh and sidecar.is_file():
                        shutil.copy2(sidecar, export_dir / sidecar.name)
                exports["files"]["obj"] = str(dst)
            else:
                import trimesh

                mesh = trimesh.load(str(primary_mesh), force="mesh")
                dst = export_dir / "scene.obj"
                mesh.export(str(dst))
                exports["files"]["obj"] = str(dst)

        if "blend" in formats or "glb" in formats:
            if shutil.which("blender"):
                b_res = run_blender_export(
                    input_path=primary_mesh,
                    output_blend=(export_dir / "scene.blend") if "blend" in formats else None,
                    output_glb=(export_dir / "scene.glb") if "glb" in formats else None,
                )
                exports["files"].update({k: v for k, v in b_res.items() if v})
            elif "glb" in formats:
                import trimesh

                mesh = trimesh.load(str(primary_mesh), force="scene")
                dst = export_dir / "scene.glb"
                mesh.export(str(dst))
                exports["files"]["glb"] = str(dst)

        if "stl" in formats or "step" in formats:
            stl_dst = export_dir / "object_scaled.stl"
            stl_info = repair_and_export_stl(
                input_mesh=primary_mesh,
                output_stl=stl_dst,
                scale_factor=args.scale_factor,
                target_size_mm=args.target_size_mm,
                axis=args.axis,
                decimate_target_faces=profile.decimate_target_faces,
            )
            exports["files"]["stl"] = stl_info
            if "step" in formats:
                exports["files"]["step"] = export_step_placeholder_or_cad(
                    stl_path=stl_dst,
                    output_step=export_dir / "object_scaled.step",
                )

    manifest = out_dir / "manifest.json"
    manifest.write_text(json.dumps(exports, indent=2), encoding="utf-8")
    print("\n=== Export Summary ===", flush=True)
    print(json.dumps(exports, indent=2), flush=True)
    return 0


def _cmd_scale(args: argparse.Namespace) -> int:
    factor = apply_scale_to_file(
        input_path=Path(args.input).resolve(),
        output_path=Path(args.output).resolve(),
        scale_factor=args.scale_factor,
        target_size_mm=args.target_size_mm,
        axis=args.axis,
    )
    print(json.dumps({"output": args.output, "scale_factor_applied": factor}, indent=2))
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    inp = Path(args.input).resolve()
    out_dir = Path(args.output).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    formats: List[str] = parse_formats(args.formats, ["glb", "stl"])
    results: Dict[str, Any] = {}

    if "blend" in formats or "glb" in formats:
        b_res = run_blender_export(
            input_path=inp,
            output_blend=(out_dir / f"{inp.stem}.blend") if "blend" in formats else None,
            output_glb=(out_dir / f"{inp.stem}.glb") if "glb" in formats else None,
        )
        results.update({k: v for k, v in b_res.items() if v})

    if "stl" in formats or "step" in formats:
        stl_dst = out_dir / f"{inp.stem}.stl"
        results["stl"] = repair_and_export_stl(
            input_mesh=inp,
            output_stl=stl_dst,
            scale_factor=args.scale_factor,
            target_size_mm=args.target_size_mm,
            axis=args.axis,
        )
        if "step" in formats:
            results["step"] = export_step_placeholder_or_cad(
                stl_path=stl_dst,
                output_step=out_dir / f"{inp.stem}.step",
            )

    print(json.dumps(results, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="v3d",
        description="Video/Images-to-3D photogrammetry pipeline with selectable Blender and CAD exports.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="Check installed system and Python tools.")
    p_check.set_defaults(func=_cmd_check)

    p_run = sub.add_parser("run", help="Run full Video/Images-to-3D pipeline.")
    p_run.add_argument("-i", "--input", required=True, help="Input video file or image folder.")
    p_run.add_argument("-o", "--output", required=True, help="Output directory.")
    p_run.add_argument(
        "--mode",
        choices=["object", "scene"],
        help="Optimize matching & defaults for a single object (exhaustive) or scene (sequential).",
    )
    p_run.add_argument(
        "--profile",
        default="object-color",
        help="Preset profile (fast-preview, object-color, scene-blender, scene-4k-max, object-cad).",
    )
    p_run.add_argument(
        "--formats",
        help=f"Comma-separated export formats ({', '.join(SUPPORTED_FORMATS)}).",
    )
    p_run.add_argument("--config", help="Optional YAML profile override file.")
    p_run.add_argument("--fps", type=float, help="Target keyframe sampling rate (video only).")
    p_run.add_argument("--max-frames", type=int, help="Maximum frames/images to keep.")
    p_run.add_argument("--max-image-size", type=int, help="Max image side length in pixels.")
    p_run.add_argument("--max-num-features", type=int, help="COLMAP SIFT features per image.")
    p_run.add_argument("--matcher", choices=["sequential", "exhaustive"])
    p_run.add_argument("--openmvs-level", type=int, help="OpenMVS resolution level (0=full).")
    p_run.add_argument("--number-views-fuse", type=int, help="OpenMVS views required to fuse.")
    p_run.add_argument("--decimate", type=float, help="OpenMVS TextureMesh decimate factor (0..1).")
    p_run.add_argument("--texture-size", type=int, help="Max texture atlas size in pixels.")
    p_run.add_argument(
        "--drop-blurry",
        type=float,
        default=0.0,
        help="Fraction (0..0.5) of blurriest images to drop when input is a photo folder.",
    )
    p_run.add_argument("--scale-factor", type=float, help="Manual metric scale factor.")
    p_run.add_argument(
        "--target-size-mm",
        type=float,
        help="Known object dimension in mm for automatic CAD scaling.",
    )
    p_run.add_argument("--axis", default="max", choices=["x", "y", "z", "max"])
    p_run.add_argument("--dry-run", action="store_true", help="Inspect input and print plan only.")
    p_run.set_defaults(func=_cmd_run)

    p_scale = sub.add_parser("scale", help="Scale an existing mesh into millimeters.")
    p_scale.add_argument("-i", "--input", required=True)
    p_scale.add_argument("-o", "--output", required=True)
    p_scale.add_argument("--scale-factor", type=float)
    p_scale.add_argument("--target-size-mm", type=float)
    p_scale.add_argument("--axis", default="max", choices=["x", "y", "z", "max"])
    p_scale.set_defaults(func=_cmd_scale)

    p_exp = sub.add_parser("export", help="Convert an existing mesh into Blender/CAD formats.")
    p_exp.add_argument("-i", "--input", required=True)
    p_exp.add_argument("-o", "--output", required=True)
    p_exp.add_argument("--formats", default="glb,stl")
    p_exp.add_argument("--scale-factor", type=float)
    p_exp.add_argument("--target-size-mm", type=float)
    p_exp.add_argument("--axis", default="max", choices=["x", "y", "z", "max"])
    p_exp.set_defaults(func=_cmd_export)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
