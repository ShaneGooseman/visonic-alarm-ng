"""Save Camera PIR burst JPEG frames and compose animated clips in Home Assistant media."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
from pathlib import Path

_LOGGER = logging.getLogger(__name__)


def _sanitize_segment(value: str | tuple[str, ...] | None) -> str:
    """Return a filesystem-safe path segment."""
    if isinstance(value, tuple):
        value = value[0] if value else ""
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (str(value) if value else "").strip()).strip("_")
    return cleaned or "camera"


def save_camera_burst_frame(
    media_root: str,
    zone: int,
    location: str | tuple[str, ...] | None,
    image_id: int,
    jpg_data: bytes,
    burst_stamp: str,
) -> Path:
    """Write a Camera PIR JPEG frame to disk and update the burst GIF/MP4 clip."""
    zone_dir = f"zone_{zone:02d}_{_sanitize_segment(location)}"
    burst_dir = Path(media_root) / "visonic" / zone_dir / burst_stamp
    burst_dir.mkdir(parents=True, exist_ok=True)

    frame_path = burst_dir / f"img_{image_id:02d}.jpg"
    frame_path.write_bytes(jpg_data)

    frame_paths = sorted(burst_dir.glob("img_*.jpg"))
    if len(frame_paths) >= 2:
        _build_gif(frame_paths, burst_dir / "animation.gif")
        _build_mp4(burst_dir, burst_dir / "video.mp4")

    return burst_dir


def _build_gif(frame_paths: list[Path], gif_path: Path) -> None:
    """Compose an animated GIF from valid JPEG frames using Pillow."""
    try:
        from PIL import Image
    except ImportError:
        return

    images = []
    for path in frame_paths:
        try:
            with Image.open(path) as img:
                images.append(img.convert("RGB"))
        except Exception as err:
            _LOGGER.debug("Skipping unreadable frame %s for GIF: %s", path.name, err)

    if len(images) < 2:
        return

    try:
        images[0].save(
            gif_path,
            save_all=True,
            append_images=images[1:],
            duration=500,
            loop=0,
        )
    except Exception as err:
        _LOGGER.debug("Failed to write burst GIF %s: %s", gif_path, err)
    finally:
        for im in images:
            im.close()


def _build_mp4(burst_dir: Path, mp4_path: Path) -> None:
    """Compose an MP4 video from burst JPEG frames if ffmpeg is installed."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return
    try:
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-loglevel",
                "error",
                "-framerate",
                "2",
                "-pattern_type",
                "glob",
                "-i",
                "img_*.jpg",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(mp4_path),
            ],
            cwd=str(burst_dir),
            timeout=15,
            check=False,
            capture_output=True,
        )
    except Exception as err:
        _LOGGER.debug("Failed to build burst MP4 %s: %s", mp4_path, err)
