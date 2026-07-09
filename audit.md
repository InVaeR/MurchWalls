# Повторный аудит

## Диагноз: почему лагают именно эти три превью

Посмотрите на вывод `generate_preview.py` — строку `(захват X fps)`. У этих трёх обоев там наверняка **3–8 fps** вместо 24. Механизм `real_fps` честно сохраняет *скорость* анимации, но не может добавить кадры, которых нет — получается видео с корректной скоростью, но частотой 5 кадров/сек → «слайд-шоу».

Почему падает fps захвата — у каждого своя причина, но суть одна: **один кадр страницы рендерится дольше, чем 1/24 сек**:

| Обои | Узкое место |
|---|---|
| `universe-within` | Тяжёлый фрагментный шейдер на **SwiftShader** (программный WebGL в headless) — сотни мс на кадр |
| `ascii-perlin-crt` | WEBGL-canvas: загрузка 2D-буфера как текстуры + шейдер + **readback пикселей при скриншоте WebGL** |
| `matrix-rain` | `shadowBlur` на каждый ведущий символ (~60 переключений состояния тени за кадр) — очень дорого в софтверном растеризаторе headless Chromium |

Ускорять сами обои под захват — тупиковый путь. Правильное решение — **отвязать захват от реального времени**.

---

## Главный фикс: детерминированный захват через Playwright Clock

Playwright умеет подменять часы страницы (`Date`, `performance.now`, таймеры **и `requestAnimationFrame`**). Схема: заморозили время → прокрутили ровно на 1/fps → скриншот → повторить. Каждый кадр может рендериться хоть 2 секунды — в виртуальном времени между кадрами всегда ровно 41.6 мс. **Превью всегда идеально плавное 24 fps на любой машине, включая CI.**

### `tools/capture.py` (целиком)

```python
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
    img_format: str = "jpeg",   # jpeg — быстро, для превью; png — для generate_image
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
                "--enable-unsafe-swiftshader",   # WebGL в headless без GPU
                "--enable-webgl",
            ])
            try:
                page = await browser.new_page(
                    viewport={"width": width, "height": height}
                )
                # ВАЖНО: подменяем часы ДО загрузки страницы
                await page.clock.install()
                await page.goto(
                    f"http://127.0.0.1:{port}/wallpapers/{wallpaper_id}/index.html"
                )
                await page.evaluate("document.fonts.ready")

                # Диагностика WebGL (видно в логе, если что-то не так)
                gl = await page.evaluate("""() => {
                    const gl = document.createElement('canvas').getContext('webgl');
                    return gl ? gl.getParameter(gl.RENDERER) : 'NO WEBGL';
                }""")
                print(f"    [{wallpaper_id}] WebGL: {gl}")

                # Прогрев: ПРЫЖОК виртуального времени (без рендера
                # промежуточных кадров — мгновенно даже для warmup=25)
                await page.clock.fast_forward(int(warmup * 1000))
                await page.clock.run_for(50)   # пара rAF, чтобы кадр отрисовался

                step_ms = round(1000 / fps)
                for i in range(n_frames):
                    frame_path = out_dir / f"frame_{i:04d}.{ext}"
                    kwargs = {"path": str(frame_path), "type": img_format}
                    if img_format == "jpeg":
                        kwargs["quality"] = 90
                    await page.screenshot(**kwargs)
                    paths.append(frame_path)
                    if n_frames > 1:
                        await page.clock.run_for(step_ms)  # ровно 1/fps
            finally:
                await browser.close()
    finally:
        httpd.shutdown()
        httpd.server_close()

    return paths
```
Продолжаю с места разрыва:

Что изменилось и почему:

- **`page.clock.install()` + `run_for(step)`** — сердце фикса. `run_for` продвигает виртуальное время и **проматывает `requestAnimationFrame`**, т.е. p5.js честно рисует кадр за кадром, но темп задаём мы, а не скорость машины. `millis()` и `deltaTime` в p5 тоже основаны на `performance.now`, который подменён — значит `universe-within` (шейдер на `millis()`) и dt-based дождь двигаются синхронно и точно.
- **`fast_forward` для warmup** — прыжок времени без рендера промежуточных кадров. `warmup: 25` для universe-within теперь занимает миллисекунды, а не 25 секунд.
- **Убран `real_fps`** — он больше не нужен: захват детерминирован, каждый кадр отстоит ровно на 1/fps. Возвращаем снова просто `list[Path]`.
- **JPEG вместо PNG** — кодирование PNG-кадра 1280x720 в headless занимает заметное время; для превью, которое всё равно сожмётся в VP9 crf 36, JPEG q90 неотличим и в разы быстрее.
- **`--enable-unsafe-swiftshader`** — у вас в текущем `capture.py` стоит `--use-gl=angle`, который в headless на CI без GPU может не дать WebGL вовсе. SwiftShader медленный, но нам теперь **всё равно, сколько рендерится кадр** — виртуальное время это скрывает. Диагностическая строка `WebGL: ...` сразу покажет, что контекст есть.

⚠️ **Требование:** `page.clock` появился в Playwright 1.45. Зафиксируйте в `requirements.txt`:

```
playwright>=1.45
```

---

## Обновлённый `tools/generate_preview.py`

```python
"""Генерирует лёгкое превью-видео для галереи (детерминированный захват)."""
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
        "-framerate", str(fps),                    # снова честный фиксированный fps
        "-i", str(frames_dir / "frame_%04d.jpg"),  # ← .jpg!
        "-vf", f"scale=-2:{PREVIEW_H}",
        "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "36",
        "-pix_fmt", "yuv420p", "-an", str(preview),
    ], check=True)

    shutil.rmtree(frames_dir, ignore_errors=True)
    print(f"[OK] {preview.name} + {poster.name} для {wallpaper_id}")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("wallpaper", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--duration", type=float, default=4.0)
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
```

И правка в `generate_image.py` — сигнатура снова без кортежа, но с PNG:

```python
frames = await capture_frames(
    wallpaper_id, width, height,
    warmup=warmup, n_frames=1, img_format="png",
)
```

---

## Подводные камни виртуального времени (проверьте эти три обои)

**1. `matrix-rain` / `matrix-rain-cn` — спавн зависит от количества кадров.**
Смена символов у вас уже нормирована (`changeProbability * dt * 60` — отлично), но `checkAndCreateNewRainDrops` и позиции капель полностью dt-based, так что тут всё ок. Единственное: `frameRate(config.frameRate)` в p5 под виртуальными часами не имеет эффекта — draw вызывается на каждый `run_for`-тик rAF. Это нам и нужно.

**2. `matrix-code` — вот тут проблема.** Спавн и затухание **привязаны к кадрам**, а не ко времени:

```javascript
brightness[i] -= FADE_SPEED;          // за кадр
for (let s = 0; s < SPAWN_RATE; s++)  // за кадр
```

Под виртуальными часами rAF будет тикать со скоростью, которую задаёт Playwright, и в реальном Lively на 144 Гц символы гаснут в 2.4 раза быстрее, чем на 60 Гц. Переведите на dt — заодно превью станет каноничным:

```javascript
const FADE_SPEED = 180;        // ед. яркости в секунду (было 3/кадр × 60)
const SPAWN_RATE = 120;        // символов в секунду (было 2/кадр × 60)
const CHAR_CHANGE_RATE = 0.6;  // вероятность в секунду

let spawnAccum = 0;

function draw() {
  const dt = Math.min(deltaTime / 1000, 0.1);
  background(5, 10, 5, 150);

  spawnAccum += SPAWN_RATE * dt;
  while (spawnAccum >= 1) { spawnChar(); spawnAccum--; }

  // в цикле:
  if (Math.random() < CHAR_CHANGE_RATE * dt) chars[i] = randomChar();
  brightness[i] -= FADE_SPEED * dt;
  // ...
}
```

**3. Полупрозрачный trail-фон (`background(..., 90)` и `background(..., 150)`)** — эффект шлейфа у matrix-rain/matrix-code накапливается **по кадрам**, а не по времени. Под виртуальными часами это не ломается (rAF тикает с нашим fps=24 → шлейф чуть длиннее, чем на 60 fps, но визуально нормально). Просто знайте: это единственное, что в превью будет слегка отличаться от живых обоев. Лечится только экспоненциальным затуханием по dt, что для превью — оверкилл.

---

## Вторая часть вопроса: а не лагают ли обои и «вживую»?

Виртуальные часы починят *превью*, но `ascii-perlin-crt` и `matrix-rain` тяжёлые и в Lively. Раз жалоба на лаги — проверьте на слабом железе, и вот главные кандидаты на оптимизацию:

**`matrix-rain` — shadowBlur.** Каждый ведущий символ = включить тень → нарисовать → выключить. При ~64 колонках это 64 переключения state дорогого фильтра за кадр. Дешёвая замена — «двойная отрисовка» вместо тени:

```javascript
// char.js, show() для isLeading:
if (this.isLeading) {
  // fake glow: крупный полупрозрачный символ под основным
  fill(180, 255, 200, 60);
  textSize(config.textSize * 1.6);
  text(this.char, this.x, realY);
  textSize(config.textSize);

  fill(220, 255, 230);
  text(this.char, this.x, realY);
}
```

Визуально близко, стоит ~2 вызова text вместо shadow-фильтра. В `matrix-rain-cn` shadowBlur вообще 40 — там эффект будет ещё заметнее.

**`ascii-perlin-crt` — двойная цена.** ASCII-рендер в 2D-буфер (тысячи `text()`) + аплоад буфера как текстуры в WebGL каждый кадр. Быстрая победа: рендерить ASCII-сцену в **пониженном разрешении** — CRT-шейдер с кривизной, сканлайнами и шумом всё равно маскирует детализацию:

```javascript
const SCENE_SCALE = 0.5;   // буфер вдвое меньше экрана

sceneBuffer = createGraphics(windowWidth * SCENE_SCALE, windowHeight * SCENE_SCALE);
// CELL_H/CELL_W остаются, но cols/rows считаем от размера БУФЕРА:
cols = Math.floor(sceneBuffer.width / CELL_W);
rows = Math.floor(sceneBuffer.height / CELL_H);
```

Это в 4 раза меньше вызовов `text()` и в 4 раза меньший аплоад текстуры. Символы на экране станут крупнее — для CRT-стиля это даже плюс (или уменьшите `CELL_H` до 14, чтобы сохранить плотность).

**`universe-within`** — вживую на реальном GPU он лёгкий, лагало только превью на SwiftShader. После фикса часов трогать не нужно.

---

## Мелкие замечания по текущему коду (нашёл при повторном чтении)

1. **`matrix-rain-cn/index.html` и `matrix-rain/index.html`: порядок скриптов.** `sketch.js` подключён **до** `char.js` и `rain_drop.js`. Работает только потому, что p5 вызывает `setup()` после загрузки всех скриптов, а `class` в глобальной области видна. Но это хрупко — поменяйте порядок: сначала классы, потом sketch.

2. **`capture.py`: остался неиспользуемый `import socket` и `import asyncio`** (в новой версии выше уже убраны — проверьте при копировании).

3. **`ascii-perlin-geolines`: `frameRate(60)` в setup** — бесполезен под Lively (и мешает 144 Гц-мониторам получить плавность). Плюс у этого скетча анимация на `t += NOISE_SPEED` **за кадр** — на 144 Гц шум ползёт в 2.4 раза быстрее. Правильно: `t += NOISE_SPEED * 60 * Math.min(deltaTime / 1000, 0.1)`. То же в `ascii-perlin` и `ascii-perlin-crt`.

4. **`docs/doc.md` устарел** — нет `dots-geolines`, `.github/`, `LivelyProperties.json`. И `audit.md` в корне репозитория попадёт на GitHub Pages — либо в `docs/`, либо в `.gitignore`.

5. **CSS: остался мёртвый селектор** `.card-preview iframe` — iframe в карточках больше нет, можно удалить.

6. **GitHub Action + `[skip ci]`:** commit-message содержит `[skip ci]`, но пуш экшена в main всё равно триггерит деплой Pages (это отдельный workflow) — тут всё правильно, превью попадут на сайт. Одно «но»: если вы пушите изменение **только** в `index.html`/`style.css`, экшен не запустится (фильтр paths), и это тоже правильно. Всё ок, просто отмечаю, что логика согласована.

---

## Порядок действий

```bash
# 1. Обновить requirements.txt: playwright>=1.45
pip install -U playwright && playwright install chromium

# 2. Заменить capture.py и generate_preview.py, поправить generate_image.py
# 3. dt-фикс в matrix-code (FADE/SPAWN/CHANGE per-second)
# 4. dt-фикс t += NOISE_SPEED в трёх ascii-perlin-скетчах
# 5. Поменять порядок <script> в matrix-rain*/index.html

# 6. Перегенерировать:
python tools/generate_preview.py --all
# смотреть в лог: "WebGL: SwiftShader..." — значит шейдерные обои рендерятся

# 7. Проверить локально плавность:
python -m http.server
```

После этого все восемь превью будут идти ровными 24 fps независимо от того, на чём они собраны — на вашей машине или на голом CI-раннере. А заодно превью станут **воспроизводимыми**: два запуска дадут почти идентичные видео, что уменьшит бессмысленные diff-коммиты от GitHub Action.