"""Генерирует лёгкое превью-видео для галереи (детерминированный захват).

Рендер в 1280x720 -> downscale в 360p webm + poster.jpg (первый кадр).

Примеры:
    python tools/generate_preview.py matrix-rain
    python tools/generate_preview.py --all --duration 4
"""
import argparse
import asyncio
import json
import shutil
import subprocess
from pathlib import Path

from build_index import build
from capture import capture_frames, list_wallpapers, WALLPAPERS_DIR

RENDER_W, RENDER_H = 1280, 720
PREVIEW_H = 360


def get_warmup(wid: str, default: float) -> float:
    meta_file = WALLPAPERS_DIR / wid / "meta.json"
    if meta_file.exists():
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        return float(meta.get("warmup", default))
    return default


async def make_preview(wallpaper_id: str, duration: float, fps: int, warmup: float):
    folder = WALLPAPERS_DIR / wallpaper_id
    n_frames = int(duration * fps)

    frames = await capture_frames(
        wallpaper_id, RENDER_W, RENDER_H,
        warmup=warmup, n_frames=n_frames, fps=fps,
        img_format="jpeg",
    )
    frames_dir = folder / ".frames"

    poster = folder / "poster.jpg"
    subprocess.run([
        "ffmpeg", "-y", "-i", str(frames[0]),
        "-vf", f"scale=-2:{PREVIEW_H}", "-q:v", "3", str(poster),
    ], check=True)

    preview = folder / "preview.webm"
    subprocess.run([
        "ffmpeg", "-y",
        "-framerate", str(fps),
        "-i", str(frames_dir / "frame_%04d.jpg"),
        "-vf", f"scale=-2:{PREVIEW_H}",
        "-r", str(fps),
        "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "36",
        "-pix_fmt", "yuv420p", "-an", str(preview),
    ], check=True)

    shutil.rmtree(frames_dir, ignore_errors=True)
    print(f"[OK] {preview.name} + {poster.name} для {wallpaper_id}")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("wallpaper", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--duration", type=float, default=4.0, help="секунд видео")
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--warmup", type=float, default=2.0)
    args = ap.parse_args()

    targets = list_wallpapers() if args.all else [args.wallpaper]
    if not targets or targets == [None]:
        ap.error("укажите id обоев или --all")

    for wid in targets:
        await make_preview(wid, args.duration, args.fps, get_warmup(wid, args.warmup))
    build()


if __name__ == "__main__":
    asyncio.run(main())
