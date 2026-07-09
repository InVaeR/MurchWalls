"""Общий модуль для захвата кадров из HTML-обоев через Playwright.

Захват идёт в ВИРТУАЛЬНОМ времени (page.clock) — плавность превью
не зависит от скорости рендеринга страницы.
"""
import http.server
import socketserver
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
    img_format: str = "jpeg",
) -> list[Path]:
    """Сохраняет N кадров с шагом ровно 1/fps виртуального времени."""
    src = WALLPAPERS_DIR / wallpaper_id / "index.html"
    if not src.exists():
        raise FileNotFoundError(src)

    ext = "jpg" if img_format == "jpeg" else "png"
    out_dir = out_dir or (WALLPAPERS_DIR / wallpaper_id / ".frames")
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []

    port, httpd = _start_server()

    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(args=[
                "--enable-unsafe-swiftshader",
                "--enable-webgl",
            ])
            try:
                page = await browser.new_page(
                    viewport={"width": width, "height": height}
                )
                await page.clock.install()
                await page.goto(
                    f"http://127.0.0.1:{port}/wallpapers/{wallpaper_id}/index.html"
                )
                await page.evaluate("document.fonts.ready")

                gl = await page.evaluate("""() => {
                    const gl = document.createElement('canvas').getContext('webgl');
                    return gl ? gl.getParameter(gl.RENDERER) : 'NO WEBGL';
                }""")
                print(f"    [{wallpaper_id}] WebGL: {gl}")

                await page.clock.fast_forward(int(warmup * 1000))
                await page.clock.run_for(50)

                step_ms = round(1000 / fps)
                for i in range(n_frames):
                    frame_path = out_dir / f"frame_{i:04d}.{ext}"
                    kwargs = {"path": str(frame_path), "type": img_format}
                    if img_format == "jpeg":
                        kwargs["quality"] = 90
                    await page.screenshot(**kwargs)
                    paths.append(frame_path)
                    if n_frames > 1:
                        await page.clock.run_for(step_ms)
            finally:
                await browser.close()
    finally:
        httpd.shutdown()
        httpd.server_close()

    return paths
