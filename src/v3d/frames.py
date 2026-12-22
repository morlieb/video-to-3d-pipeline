"""Video inspection, HDR-to-SDR handling, frame extraction, and sharpness filtering."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

import numpy as np
from PIL import Image


HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}


@dataclass
class VideoInfo:
    width: int
    height: int
    fps: float
    duration: float
    pix_fmt: str
    color_transfer: str
    is_hdr: bool


def probe_video(video_path: Path) -> VideoInfo:
    if not shutil.which("ffprobe"):
        raise RuntimeError("ffprobe not found in PATH. Install ffmpeg first.")
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height,r_frame_rate,pix_fmt,color_transfer,duration:format=duration",
        "-of",
        "json",
        str(video_path),
    ]
    res = subprocess.run(cmd, check=True, capture_output=True, text=True)
    data = json.loads(res.stdout)
    stream = (data.get("streams") or [{}])[0]
    fmt = data.get("format") or {}

    fps_raw = stream.get("r_frame_rate", "30/1")
    if "/" in fps_raw:
        num, den = fps_raw.split("/", 1)
        fps = float(num) / max(float(den), 1.0)
    else:
        fps = float(fps_raw)

    duration = float(stream.get("duration") or fmt.get("duration") or 0.0)
    transfer = str(stream.get("color_transfer") or "").lower()
    return VideoInfo(
        width=int(stream.get("width") or 0),
        height=int(stream.get("height") or 0),
        fps=round(fps, 3),
        duration=round(duration, 3),
        pix_fmt=str(stream.get("pix_fmt") or ""),
        color_transfer=transfer,
        is_hdr=transfer in HDR_TRANSFERS,
    )


def _laplacian_variance(image_path: Path) -> float:
    """Compute a focus/sharpness score using Laplacian variance."""
    try:
        import cv2  # type: ignore

        img = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
        if img is None:
            return 0.0
        return float(cv2.Laplacian(img, cv2.CV_64F).var())
    except ImportError:
        with Image.open(image_path) as im:
            gray = np.asarray(im.convert("L"), dtype=np.float32)
        if gray.shape[0] < 3 or gray.shape[1] < 3:
            return 0.0
        lap = (
            gray[:-2, 1:-1]
            + gray[2:, 1:-1]
            + gray[1:-1, :-2]
            + gray[1:-1, 2:]
            - 4.0 * gray[1:-1, 1:-1]
        )
        return float(lap.var())


def extract_sharp_frames(
    video_path: Path,
    output_dir: Path,
    sample_fps: float = 2.0,
    max_frames: int = 90,
    max_image_size: int = 1920,
    convert_hdr: bool = True,
) -> Tuple[VideoInfo, List[Path]]:
    """Extract evenly spaced, sharpness-filtered keyframes from a video."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg not found in PATH. Install ffmpeg first.")

    info = probe_video(video_path)
    raw_dir = output_dir / "_raw_frames"
    raw_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Extract slightly denser candidates so we can keep the sharpest frame per window
    candidate_fps = max(sample_fps * 2.0, 2.0)
    filters = [f"fps={candidate_fps:.4f}"]
    if max_image_size > 0:
        # Scale down only if larger than max_image_size, keeping aspect ratio and even dimensions
        filters.append(
            f"scale='if(gt(iw,ih),min({max_image_size},iw),-2)':'if(gt(iw,ih),-2,min({max_image_size},ih))'"
        )
    if info.is_hdr and convert_hdr:
        # Safe fallback SDR conversion (works even when libzimg is absent)
        filters.append("format=yuv420p")

    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(video_path),
        "-vf",
        ",".join(filters),
        "-q:v",
        "2",
        str(raw_dir / "frame_%05d.jpg"),
    ]
    subprocess.run(cmd, check=True)

    candidates = sorted(raw_dir.glob("frame_*.jpg"))
    if not candidates:
        raise RuntimeError("No frames were extracted from the input video.")

    scored = [(path, _laplacian_variance(path)) for path in candidates]
    target = min(max_frames, len(scored))

    # Split into `target` contiguous time windows and pick the sharpest frame from each window
    selected: List[Path] = []
    window_size = len(scored) / target
    for idx in range(target):
        start = int(idx * window_size)
        end = int((idx + 1) * window_size)
        end = max(end, start + 1)
        best_path, _score = max(scored[start:end], key=lambda item: item[1])
        dst = output_dir / f"img_{idx + 1:04d}.jpg"
        shutil.copy2(best_path, dst)
        selected.append(dst)

    shutil.rmtree(raw_dir, ignore_errors=True)
    return info, selected
