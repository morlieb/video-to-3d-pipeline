"""Image-folder input preparation (sorting, resizing, optional sharpness filtering)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import List, Sequence, Tuple

from PIL import Image, ImageOps

from .frames import _laplacian_variance


SUPPORTED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}


def find_images(input_path: Path) -> List[Path]:
    """Return sorted image files inside a directory (non-recursive)."""
    if input_path.is_file() and input_path.suffix.lower() in SUPPORTED_IMAGE_EXTS:
        return [input_path]
    if not input_path.is_dir():
        return []
    return sorted(
        p
        for p in input_path.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_IMAGE_EXTS
    )


def prepare_images(
    images: Sequence[Path],
    output_dir: Path,
    max_frames: int = 0,
    max_image_size: int = 0,
    drop_blurry_percent: float = 0.0,
) -> Tuple[int, List[Path]]:
    """Copy/normalize input photos into output_dir with optional sharpness & cap filtering.

    Applies EXIF orientation automatically so portrait smartphone photos keep
    correct camera orientation for Structure from Motion.
    """
    if not images:
        raise RuntimeError("No supported image files found.")

    output_dir.mkdir(parents=True, exist_ok=True)
    candidates = list(images)
    total_found = len(candidates)

    if drop_blurry_percent > 0 and len(candidates) > 10:
        scored = [(p, _laplacian_variance(p)) for p in candidates]
        keep_count = max(10, int(len(scored) * (1.0 - min(drop_blurry_percent, 0.5))))
        top_set = {p for p, _ in sorted(scored, key=lambda x: x[1], reverse=True)[:keep_count]}
        candidates = [p for p in candidates if p in top_set]

    if max_frames > 0 and len(candidates) > max_frames:
        # Evenly sample while preserving sequential order
        step = len(candidates) / max_frames
        candidates = [candidates[int(i * step)] for i in range(max_frames)]

    prepared: List[Path] = []
    for idx, src in enumerate(candidates, start=1):
        dst = output_dir / f"img_{idx:04d}.jpg"
        try:
            with Image.open(src) as im:
                im = ImageOps.exif_transpose(im)
                if im.mode != "RGB":
                    im = im.convert("RGB")
                if max_image_size > 0 and max(im.size) > max_image_size:
                    im.thumbnail((max_image_size, max_image_size), Image.Resampling.LANCZOS)
                im.save(dst, format="JPEG", quality=95)
        except Exception:
            shutil.copy2(src, dst)
        prepared.append(dst)

    return total_found, prepared
