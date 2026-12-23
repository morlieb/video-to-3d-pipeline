"""COLMAP Structure-from-Motion and dense reconstruction wrappers."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class ReconstructionResult:
    backend: str
    sparse_dir: Path
    dense_cloud: Optional[Path] = None
    textured_obj: Optional[Path] = None
    raw_mesh: Optional[Path] = None


def has_nvidia_gpu() -> bool:
    if not shutil.which("nvidia-smi"):
        return False
    res = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True)
    return res.returncode == 0 and "GPU" in res.stdout


def _find_openmvs_bin(name: str) -> Optional[str]:
    direct = shutil.which(name)
    if direct:
        return direct
    for candidate in (
        f"/usr/local/bin/OpenMVS/{name}",
        f"/opt/openmvs/bin/{name}",
        f"/usr/bin/{name}",
    ):
        if Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def _get_available_ram_gb() -> Optional[float]:
    """Return available physical RAM in GiB (Linux/Windows, stdlib only)."""
    try:
        if os.name == "posix" and Path("/proc/meminfo").exists():
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                if line.startswith("MemAvailable:"):
                    return round(int(line.split()[1]) / (1024 * 1024), 2)
        elif os.name == "nt":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return round(stat.ullAvailPhys / (1024**3), 2)
    except Exception:
        return None
    return None


def compute_safe_threads(
    task: str,
    max_image_size: int = 1920,
    requested_threads: Optional[int] = None,
    avail_ram_gb: Optional[float] = None,
) -> int:
    """Cap CPU threads based on available RAM to avoid OOM crashes on high-res jobs."""
    base = max(1, requested_threads or os.cpu_count() or 4)
    if has_nvidia_gpu():
        return base
    avail = _get_available_ram_gb() if avail_ram_gb is None else avail_ram_gb
    if avail is None:
        return base

    reserve_gb = 1.5
    if task == "extract":
        if max_image_size >= 3200:
            per_thread_gb = 2.2
        elif max_image_size >= 2000:
            per_thread_gb = 1.3
        else:
            per_thread_gb = 0.7
    elif task == "match":
        per_thread_gb = 0.8
    else:
        # OpenMVS densify / mesh / texture
        per_thread_gb = 1.5 if max_image_size >= 2000 else 1.0

    usable_gb = max(0.5, avail - reserve_gb)
    budget = max(1, int(usable_gb // per_thread_gb))
    chosen = min(base, budget)
    if chosen < base:
        print(
            f"[mem] Capping {task} threads {base} -> {chosen} "
            f"(avail RAM: {avail:.1f} GiB, max_image_size={max_image_size})",
            flush=True,
        )
    return chosen


def _run(cmd: list[str], cwd: Optional[Path] = None) -> None:
    print(f"[cmd] {' '.join(cmd)}", flush=True)
    env = os.environ.copy()
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env.setdefault("MALLOC_ARENA_MAX", "2")
    subprocess.run(cmd, check=True, cwd=str(cwd) if cwd else None, env=env)


def _colmap_help_text(subcommand: str) -> str:
    if not shutil.which("colmap"):
        return ""
    env = os.environ.copy()
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    res = subprocess.run(
        ["colmap", subcommand, "--help"], capture_output=True, text=True, env=env
    )
    return (res.stdout or "") + (res.stderr or "")


def _pick_colmap_option(help_text: str, *candidates: str) -> Optional[str]:
    for cand in candidates:
        if cand in help_text:
            return cand
    return None


def run_colmap_sfm(
    images_dir: Path,
    work_dir: Path,
    matcher: str = "sequential",
    max_image_size: int = 1920,
    max_num_features: int = 12288,
    threads: Optional[int] = None,
) -> Path:
    """Run COLMAP sparse reconstruction and undistortion (3.x and 4.x compatible)."""
    if not shutil.which("colmap"):
        raise RuntimeError("colmap not found in PATH.")

    work_dir.mkdir(parents=True, exist_ok=True)
    db_path = work_dir / "database.db"
    sparse_dir = work_dir / "sparse"
    sparse_dir.mkdir(parents=True, exist_ok=True)

    use_gpu = 1 if has_nvidia_gpu() else 0
    extract_threads = compute_safe_threads("extract", max_image_size=max_image_size, requested_threads=threads)
    match_threads = compute_safe_threads("match", max_image_size=max_image_size, requested_threads=threads)
    num_threads = threads or os.cpu_count() or 4

    fe_help = _colmap_help_text("feature_extractor")
    extract_cmd = [
        "colmap",
        "feature_extractor",
        "--database_path",
        str(db_path),
        "--image_path",
        str(images_dir),
        "--ImageReader.single_camera",
        "1",
        "--ImageReader.camera_model",
        "OPENCV",
    ]
    for flag, value in (
        (_pick_colmap_option(fe_help, "FeatureExtraction.max_image_size", "SiftExtraction.max_image_size", "ImageReader.max_image_size"), str(max_image_size)),
        (_pick_colmap_option(fe_help, "SiftExtraction.max_num_features", "FeatureExtraction.max_num_features"), str(max_num_features)),
        (_pick_colmap_option(fe_help, "FeatureExtraction.num_threads", "SiftExtraction.num_threads"), str(extract_threads)),
        (_pick_colmap_option(fe_help, "FeatureExtraction.use_gpu", "SiftExtraction.use_gpu"), str(use_gpu)),
    ):
        if flag:
            extract_cmd += [f"--{flag}", value]
    _run(extract_cmd)

    matcher_cmd_name = "exhaustive_matcher" if matcher == "exhaustive" else "sequential_matcher"
    fm_help = _colmap_help_text(matcher_cmd_name)
    match_cmd = [
        "colmap",
        matcher_cmd_name,
        "--database_path",
        str(db_path),
    ]
    if matcher != "exhaustive":
        match_cmd += ["--SequentialMatching.overlap", "16"]
    for flag, value in (
        (_pick_colmap_option(fm_help, "FeatureMatching.num_threads", "SiftMatching.num_threads"), str(match_threads)),
        (_pick_colmap_option(fm_help, "FeatureMatching.use_gpu", "SiftMatching.use_gpu"), str(use_gpu)),
    ):
        if flag:
            match_cmd += [f"--{flag}", value]
    _run(match_cmd)

    _run(
        [
            "colmap",
            "mapper",
            "--database_path",
            str(db_path),
            "--image_path",
            str(images_dir),
            "--output_path",
            str(sparse_dir),
            "--Mapper.num_threads",
            str(num_threads),
        ]
    )

    models = sorted(p for p in sparse_dir.iterdir() if p.is_dir())
    if not models:
        raise RuntimeError(
            "COLMAP mapper did not produce a valid sparse model. "
            "Check video overlap, motion blur, and lighting."
        )
    best_model = models[0]

    undist_dir = work_dir / "dense"
    undist_dir.mkdir(parents=True, exist_ok=True)
    _run(
        [
            "colmap",
            "image_undistorter",
            "--image_path",
            str(images_dir),
            "--input_path",
            str(best_model),
            "--output_path",
            str(undist_dir),
            "--output_type",
            "COLMAP",
            "--max_image_size",
            str(max_image_size),
        ]
    )
    return undist_dir


def run_reconstruction(
    images_dir: Path,
    work_dir: Path,
    matcher: str = "sequential",
    max_image_size: int = 1920,
    max_num_features: int = 12288,
    openmvs_resolution_level: int = 1,
    number_views_fuse: int = 2,
    decimate: float = 1.0,
    texture_size: int = 4096,
    threads: Optional[int] = None,
) -> ReconstructionResult:
    """Run full reconstruction using the best available backend on this host."""
    undist_dir = run_colmap_sfm(
        images_dir=images_dir,
        work_dir=work_dir,
        matcher=matcher,
        max_image_size=max_image_size,
        max_num_features=max_num_features,
        threads=threads,
    )

    # Prefer OpenMVS when installed (supports CPU-only dense MVS + texturing)
    interface_bin = _find_openmvs_bin("InterfaceCOLMAP")
    densify_bin = _find_openmvs_bin("DensifyPointCloud")
    mesh_bin = _find_openmvs_bin("ReconstructMesh")
    texture_bin = _find_openmvs_bin("TextureMesh")

    if interface_bin and densify_bin and mesh_bin and texture_bin:
        mvs_dir = work_dir / "openmvs"
        mvs_dir.mkdir(parents=True, exist_ok=True)
        mvs_threads = compute_safe_threads("mvs", max_image_size=max_image_size, requested_threads=threads)
        _run(
            [
                interface_bin,
                "-i",
                str(undist_dir),
                "-o",
                str(mvs_dir / "scene.mvs"),
                "--image-folder",
                str(undist_dir / "images"),
            ],
            cwd=mvs_dir,
        )
        _run(
            [
                densify_bin,
                str(mvs_dir / "scene.mvs"),
                "-o",
                str(mvs_dir / "scene_dense.mvs"),
                "--resolution-level",
                str(openmvs_resolution_level),
                "--number-views-fuse",
                str(number_views_fuse),
                "--max-threads",
                str(mvs_threads),
            ],
            cwd=mvs_dir,
        )
        _run(
            [
                mesh_bin,
                str(mvs_dir / "scene_dense.mvs"),
                "-o",
                str(mvs_dir / "scene_mesh.ply"),
                "--max-threads",
                str(mvs_threads),
            ],
            cwd=mvs_dir,
        )
        mesh_ply = mvs_dir / "scene_mesh.ply"
        _run(
            [
                texture_bin,
                str(mvs_dir / "scene.mvs"),
                "--mesh-file",
                str(mesh_ply),
                "-o",
                str(mvs_dir / "scene_textured"),
                "--export-type",
                "glb",
                "--resolution-level",
                str(openmvs_resolution_level),
                "--decimate",
                str(decimate),
                "--max-texture-size",
                str(texture_size),
                "--max-threads",
                str(mvs_threads),
            ],
            cwd=mvs_dir,
        )
        dense_ply = mvs_dir / "scene_dense.ply"
        textured_glb = mvs_dir / "scene_textured.glb"
        return ReconstructionResult(
            backend="colmap+openmvs",
            sparse_dir=undist_dir,
            dense_cloud=dense_ply if dense_ply.exists() else None,
            textured_obj=textured_glb if textured_glb.exists() else None,
            raw_mesh=textured_glb if textured_glb.exists() else mesh_ply,
        )

    # Fallback: COLMAP CUDA dense MVS when an NVIDIA GPU is present
    if has_nvidia_gpu():
        _run(
            [
                "colmap",
                "patch_match_stereo",
                "--workspace_path",
                str(undist_dir),
                "--workspace_format",
                "COLMAP",
                "--PatchMatchStereo.geom_consistency",
                "true",
            ]
        )
        fused_ply = undist_dir / "fused.ply"
        _run(
            [
                "colmap",
                "stereo_fusion",
                "--workspace_path",
                str(undist_dir),
                "--workspace_format",
                "COLMAP",
                "--input_type",
                "geometric",
                "--output_path",
                str(fused_ply),
            ]
        )
        mesh_ply = undist_dir / "meshed-poisson.ply"
        _run(
            [
                "colmap",
                "poisson_mesher",
                "--input_path",
                str(fused_ply),
                "--output_path",
                str(mesh_ply),
            ]
        )
        return ReconstructionResult(
            backend="colmap-cuda",
            sparse_dir=undist_dir,
            dense_cloud=fused_ply if fused_ply.exists() else None,
            raw_mesh=mesh_ply if mesh_ply.exists() else None,
        )

    # CPU-only COLMAP fallback: export sparse colored point cloud as PLY + Poisson mesh if available
    sparse_ply = undist_dir / "sparse_cloud.ply"
    _run(
        [
            "colmap",
            "model_converter",
            "--input_path",
            str(undist_dir / "sparse"),
            "--output_path",
            str(sparse_ply),
            "--output_type",
            "PLY",
        ]
    )
    return ReconstructionResult(
        backend="colmap-sparse-cpu",
        sparse_dir=undist_dir,
        dense_cloud=sparse_ply if sparse_ply.exists() else None,
        raw_mesh=None,
    )
