"""Общий модуль для захвата кадров из HTML-обоев через Playwright."""
import asyncio
import http.server
import socket
import socketserver
import time
from pathlib import Path
from threading import Thread

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
WALLPAPERS_DIR = ROOT / "wallpapers"


def list_wallpapers() -> list[str]:
    return sorted(
        p.name for p in WALLPAPERS_DIR.iterdir()
        if p.is_dir() and (p / "index.html").exists()
    )


class _HTTPHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, fmt, *args):
        pass


def _start_server() -> tuple[int, socketserver.TCPServer]:
    httpd = socketserver.TCPServer(("127.0.0.1", 0), _HTTPHandler)
    port = httpd.server_address[1]
    Thread(target=httpd.serve_forever, daemon=True).start()
    return port, httpd


async def capture_frames(
    wallpaper_id: str,
    width: int,
    height: int,
    *,
    warmup: float = 1.5,
    n_frames: int = 1,
    fps: int = 30,
    out_dir: Path | None = None,
) -> tuple[list[Path], float]:
    """Сохраняет N кадров PNG. Возвращает (пути, реальный fps захвата)."""
    src = WALLPAPERS_DIR / wallpaper_id / "index.html"
    if not src.exists():
        raise FileNotFoundError(src)

    out_dir = out_dir or (WALLPAPERS_DIR / wallpaper_id / ".frames")
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []

    port, httpd = _start_server()
    real_fps = float(fps)

    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(args=[
                "--use-angle=swiftshader",
                "--enable-unsafe-swiftshader",
                "--enable-webgl",
                "--disable-frame-rate-limit",
            ])
            try:
                page = await browser.new_page(
                    viewport={"width": width, "height": height}
                )
                await page.goto(
                    f"http://127.0.0.1:{port}/wallpapers/{wallpaper_id}/index.html"
                )
                await page.evaluate("document.fonts.ready")
                await page.wait_for_timeout(int(warmup * 1000))

                interval = 1.0 / fps
                start = time.monotonic()

                for i in range(n_frames):
                    target = start + i * interval
                    delay = target - time.monotonic()
                    if n_frames > 1 and delay > 0:
                        await page.wait_for_timeout(int(delay * 1000))

                    frame_path = out_dir / f"frame_{i:04d}.png"
                    await page.screenshot(path=str(frame_path))
                    paths.append(frame_path)

                elapsed = time.monotonic() - start
                if n_frames > 1 and elapsed > 0:
                    real_fps = (n_frames - 1) / elapsed
            finally:
                await browser.close()
    finally:
        httpd.shutdown()
        httpd.server_close()

    return paths, real_fps
