# Разбор проблем

## 1. UNIVERSE-WITHIN — чёрное превью

Главная причина — в самом шейдере:

```glsl
// Плавное появление/исчезание каждые 230 секунд
float cycleT = mod(uTime, 230.0);
col *= S(0.0, 20.0, cycleT) * S(224.0, 200.0, cycleT);
```

Обои **разгораются 20 секунд** после запуска, а `warmup` в `generate_preview.py` по умолчанию — **2 секунды**. На момент захвата `smoothstep(0, 20, 2) ≈ 0.028`, т.е. картинка почти чёрная.

**Решения (любое из):**
- Запустить с большим прогревом: `python tools/generate_preview.py universe-within --warmup 25`
- Сдвинуть время в скетче, чтобы старт был «в середине цикла»:
  ```javascript
  universeShader.setUniform('uTime', millis() / 1000.0 + 30.0);
  ```
- Убрать fade-in из шейдера.

Вторая потенциальная проблема — WebGL в headless Chromium. Подстрахуйтесь флагами в `capture.py`:

```python
browser = await pw.chromium.launch(args=[
    "--use-angle=swiftshader",      # программный WebGL, работает везде
    "--enable-unsafe-swiftshader",
    "--enable-webgl",
])
```

Проверить, что WebGL действительно рендерится, можно так: если ascii-perlin-crt (тоже WEBGL) в превью живой — значит WebGL работает, и виноват только fade-in.

---

## 2. DOTS-GEOLINES — превью не отображается

Файлы `poster.jpg` и `preview.webm` **лежат в папке**, но в `manifest.json`:

```json
"hasPreview": false,
"hasPoster": false
```

Манифест устарел — вы сгенерировали превью **после** запуска `build_index.py`. Просто перезапустите:

```bash
python tools/build_index.py
```

Чтобы это не повторялось, вызывайте пересборку манифеста автоматически в конце `generate_preview.py`:

```python
from build_index import build
# ...в конце main():
build()
```

---

## 3. Превью выглядят ускоренными

Это баг в `capture.py`. Логика такая:

```python
await page.screenshot(...)                     # занимает 100–500 мс на 1920x1080!
await page.wait_for_timeout(int(interval * 1000))  # + ещё 1/fps
```

Реальный интервал между кадрами = **время скриншота + interval**, т.е. между кадрами в анимации проходит, скажем, 400 мс, а ffmpeg проигрывает их с шагом 1/24 ≈ 42 мс. Отсюда ускорение в разы.

**Фикс: измерять реальный fps захвата и передавать его в ffmpeg.**

В `capture.py`:

```python
import time

async def capture_frames(...) -> tuple[list[Path], float]:
    # ...
    start = time.monotonic()
    for i in range(n_frames):
        # планируем кадры по абсолютному времени
        target = start + i * interval
        now = time.monotonic()
        if n_frames > 1 and target > now:
            await page.wait_for_timeout(int((target - now) * 1000))
        frame_path = out_dir / f"frame_{i:04d}.png"
        await page.screenshot(path=str(frame_path), clip={...})
        paths.append(frame_path)

    elapsed = time.monotonic() - start
    real_fps = n_frames / elapsed if n_frames > 1 else fps
    # ...
    return paths, real_fps
```

В `generate_preview.py`:

```python
frames, real_fps = await capture_frames(...)

subprocess.run([
    "ffmpeg", "-y",
    "-framerate", f"{real_fps:.3f}",          # РЕАЛЬНАЯ скорость захвата
    "-i", str(frames_dir / "frame_%04d.png"),
    "-vf", f"scale=-2:{PREVIEW_H}",
    "-r", str(fps),                            # выходной fps
    ...
])
```

Также обратите внимание: превью получатся не 4 секунды, а `n_frames / real_fps` — можно скорректировать `n_frames`, замерив скорость первых кадров, но и так будет корректная скорость.

Дополнительно: скриншоты FullHD медленные. Если качества хватает, снимайте сразу в 1280x720 — скорость захвата вырастет заметно.

---

## 4. Превью «неровно лежат» в карточках

Две причины:

**а) Неточное соотношение сторон файла.** `scale=-2:480` из 1920x1080 даёт **854x480** (1920/1080·480 = 853.33, `-2` округляет). Это не ровно 16:9 → `object-fit: cover` чуть подрезает/масштабирует, плюс субпиксельные щели. Используйте высоту, дающую точное 16:9:

```python
PREVIEW_H = 360   # 640x360 — ровно 16:9
# или 540 → 960x540
```

**б) Раскладка.** Медиа лежит потоком, размеры контейнера дробные (grid `1fr`). Прибейте медиа абсолютным позиционированием:

```css
.card-preview {
  position: relative;
  aspect-ratio: 16 / 9;
  overflow: hidden;
  background: #000;
}

.preview-media {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
```

---

## Прочие замечания по проекту

1. **`capture.py`: нет обработки ошибок.** Если Playwright упадёт, `httpd.shutdown()` не вызовется. Оберните в `try/finally`.

2. **`matrix-rain` / `matrix-rain-cn`: скорость привязана к кадрам, а не ко времени.** `this.speed = px_per_sec / config.frameRate`, а `update()` игнорирует переданный `dt` (`rainDrop.update(dt)` вызывается, но сигнатура `update()` без параметров). На мониторе 120/144 Гц или при просадках FPS скорость будет неправильной. Особенно `matrix-rain-cn` с `frameRate: 120` — на 60 Гц дождь идёт вдвое медленнее задуманного. Исправление:
   ```javascript
   // Character
   update(dt) { this.y += this.speedPxPerSec * dt; ... }
   ```

3. **`generate_image.py`:** `(WALLPAPERS_DIR / wallpaper_id / ".frames").rmdir()` упадёт, если в папке что-то осталось. Используйте `shutil.rmtree(..., ignore_errors=True)`.

4. **`index.html`: XSS через manifest.** `w.title`, `w.desc`, `w.tags` вставляются через `innerHTML` без экранирования. Для своего манифеста не критично, но лучше экранировать или использовать `textContent`.

5. **Устаревшие манифесты — системная проблема.** Идеально — GitHub Action, который на push прогоняет `generate_preview.py --all` + `build_index.py` и коммитит результат. Тогда рассинхрон исключён.

6. **Внешние шрифты в обоях** (`fonts.cdnfonts.com`) — точка отказа: без сети matrix-rain откатится на Consolas молча. Положите `.woff` рядом в папку обоев — заодно и превью-захват станет стабильнее (шрифт может не успеть загрузиться за warmup).

7. **`dots-geolines`: пересоздание буфера при ресайзе** — старый `buffer` не удаляется (`buffer.remove()`), утечка памяти в Lively при смене разрешения.

8. **Мелочь:** в `preview.webm` при `preload="none"` постер задан, всё ок, но на мобильных hover не работает — видео никогда не проигрывается. Можно добавить `IntersectionObserver` для автоплея на тач-устройствах.

# Продолжение: готовые правки и дополнительные улучшения

## 5. Исправленный `tools/capture.py` (целиком)

```python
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
    port = httpd.server_address[1]           # без гонки за порт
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
                # ждём, пока шрифты реально загрузятся
                await page.evaluate("document.fonts.ready")
                await page.wait_for_timeout(int(warmup * 1000))

                interval = 1.0 / fps
                start = time.monotonic()

                for i in range(n_frames):
                    # планируем по абсолютному времени, а не "скриншот + пауза"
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
```

Что изменилось и почему:
- **`try/finally`** — сервер и браузер закрываются даже при ошибке.
- **Порт без гонки** — раньше между «узнали свободный порт» и «заняли его» кто-то мог влезть. Теперь `TCPServer(("127.0.0.1", 0))` сразу занимает.
- **`document.fonts.ready`** — matrix-rain больше не будет захвачен с Consolas вместо Matrix Code NFI.
- **Убран `clip=`** — viewport уже нужного размера, clip лишний и медленнее.
- **`real_fps`** — возвращаем фактическую скорость захвата для ffmpeg.

⚠️ Возвращаемый тип изменился на кортеж — не забудьте обновить `generate_image.py`:

```python
frames, _ = await capture_frames(wallpaper_id, width, height, warmup=warmup, n_frames=1)
```

---

## 6. Исправленный `tools/generate_preview.py` (ключевые места)

```python
import shutil
from build_index import build

RENDER_W, RENDER_H = 1280, 720   # быстрее захват, для 360p-превью хватает
PREVIEW_H = 360                   # 640x360 — ровно 16:9


async def make_preview(wallpaper_id: str, duration: float, fps: int, warmup: float):
    folder = WALLPAPERS_DIR / wallpaper_id
    n_frames = int(duration * fps)

    frames, real_fps = await capture_frames(
        wallpaper_id, RENDER_W, RENDER_H,
        warmup=warmup, n_frames=n_frames, fps=fps,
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
        "-framerate", f"{real_fps:.4f}",   # реальная скорость захвата
        "-i", str(frames_dir / "frame_%04d.png"),
        "-vf", f"scale=-2:{PREVIEW_H}",
        "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "36",
        "-pix_fmt", "yuv420p", "-an", str(preview),
    ], check=True)

    shutil.rmtree(frames_dir, ignore_errors=True)
    print(f"[OK] {preview.name} + {poster.name} для {wallpaper_id} "
          f"(захват {real_fps:.1f} fps)")


async def main():
    # ... как было ...
    for wid in targets:
        await make_preview(wid, args.duration, args.fps, args.warmup)
    build()   # манифест всегда актуален
```

Заметьте: убрал `-r str(fps)` из выходных параметров — если захват шёл на 12 fps, дублировать кадры до 24 бессмысленно, только вес растёт. Пусть webm играет с нативной скоростью.

Ещё нюанс: раз `duration` теперь означает «сколько кадров снять», а реальная длительность = `n_frames / real_fps`, можно сделать честную длительность — сначала снять 5 пробных кадров, замерить скорость, пересчитать `n_frames`. Но для превью это перфекционизм.

---

## 7. Фикс `--warmup` per-wallpaper через meta.json

Разным обоям нужен разный прогрев (universe-within — 25 сек, остальным — 2). Вместо ручного флага добавьте поле в `meta.json`:

```json
{
    "title": "UNIVERSE-WITHIN",
    "desc": "Пульсирующая сеть частиц (GLSL, по мотивам BigWings)",
    "tags": ["shader", "webgl", "particles"],
    "warmup": 25
}
```

И в `generate_preview.py`:

```python
import json

def get_warmup(wid: str, default: float) -> float:
    meta_file = WALLPAPERS_DIR / wid / "meta.json"
    if meta_file.exists():
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        return float(meta.get("warmup", default))
    return default

# в цикле:
for wid in targets:
    await make_preview(wid, args.duration, args.fps, get_warmup(wid, args.warmup))
```

Кстати, `meta.json` есть только у `ascii-perlin` и `dots-geolines` — остальные обои показываются в галерее с пустым описанием и без тегов. Заведите meta для всех.

---

## 8. Фикс скорости дождя в matrix-rain (dt-based)

`rain_drop.js` и `char.js` — общие для обеих версий, правки одинаковые:

```javascript
// char.js
class Character {
  constructor(x, y, speedPxPerSec, changeProbability, brightness, isLeading) {
    // ...
    this.speed = speedPxPerSec;   // теперь px/сек, без деления на frameRate
  }

  update(dt) {
    this.y += this.speed * dt;
    // вероятность смены символа тоже нормируем по времени:
    if (Math.random() < this.changeProbability * dt * 60) {
      this.char = this.getRandomMatrixChar();
    }
  }
}

// rain_drop.js
class RainDrop {
  constructor(x) {
    // ...
    this.speed = Math.random() * (config.maxSpeed - config.minSpeed)
               + config.minSpeed;   // px/сек, как есть
    // ...
  }

  update(dt) {
    for (let character of this.characters) character.update(dt);
  }
}
```

В `sketch.js` уже есть `let dt = deltaTime / 1000;` — но добавьте clamp, как в dots-geolines, иначе после сворачивания Lively дождь «телепортируется»:

```javascript
let dt = Math.min(deltaTime / 1000, 0.1);
```

После этого `frameRate: 120` в matrix-rain-cn можно оставить — визуальная скорость больше не зависит от него.

---

## 9. GitHub Action: превью и манифест собираются сами

`.github/workflows/build-previews.yml`:

```yaml
name: build previews

on:
  push:
    branches: [main]
    paths:
      - 'wallpapers/**'
      - 'tools/**'

permissions:
  contents: write

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'

      - name: Install deps
        run: |
          sudo apt-get update && sudo apt-get install -y ffmpeg
          pip install -r requirements.txt
          playwright install chromium --with-deps

      - name: Generate previews
        run: python tools/generate_preview.py --all

      - name: Commit results
        run: |
          git config user.name "github-actions"
          git config user.email "actions@github.com"
          git add wallpapers/*/preview.webm wallpapers/*/poster.jpg manifest.json
          git diff --staged --quiet || git commit -m "chore: rebuild previews [skip ci]"
          git push
```

Дальше можно оптимизировать (пересобирать только изменённые обои по `git diff`), но и так рассинхрон манифеста исчезнет навсегда.

---

## 10. Экранирование в галерее + автоплей на тач-устройствах

В `index.html`:

```javascript
function esc(s) {
    const d = document.createElement("div");
    d.textContent = s ?? "";
    return d.innerHTML;
}

// в шаблоне карточки:
// <span class="bright">${esc(w.title)}</span>
// <p class="dim">&gt; ${esc(getDisplayDesc(w.desc))}</p>
// ${(w.tags || []).map(t => `<span class="tag">#${esc(t)}</span>`).join(" ")}
```

Автоплей видимых видео на мобильных (hover там не существует):

```javascript
const isTouch = window.matchMedia("(hover: none)").matches;

if (isTouch) {
    const io = new IntersectionObserver((entries) => {
        for (const e of entries) {
            const v = e.target;
            if (e.isIntersecting) v.play().catch(() => {});
            else { v.pause(); v.currentTime = 0; }
        }
    }, { threshold: 0.4 });

    document.querySelectorAll(".card video").forEach(v => io.observe(v));
}
```

(вешать после того, как `init()` создал карточки — например, в конце `init()`).

Мелочь там же: анимация появления карточек задана только до `:nth-child(6)` — 7-я и 8-я появляются без задержки, скачком. Проще задать задержку из JS:

```javascript
card.style.animationDelay = `${index * 0.05}s`;
```

и убрать шесть `:nth-child` правил из CSS.

---

## 11. LivelyProperties — только у dots-geolines

`dots-geolines/sketch.js` имеет `livelyPropertyListener`, но в репозитории **нет `LivelyProperties.json`** — Lively не покажет панель настроек, и весь этот код мёртвый. Добавьте `wallpapers/dots-geolines/LivelyProperties.json`:

```json
{
  "cellSize": {
    "type": "slider", "text": "Размер ячейки",
    "min": 8, "max": 40, "step": 1, "value": 16
  },
  "maxCircleSize": {
    "type": "slider", "text": "Размер точек",
    "min": 4, "max": 30, "step": 1, "value": 12
  },
  "timeSpeed": {
    "type": "slider", "text": "Скорость",
    "min": 1, "max": 20, "step": 1, "value": 5
  },
  "numBands": {
    "type": "slider", "text": "Число полос",
    "min": 1, "max": 12, "step": 1, "value": 5
  },
  "bgColor":     { "type": "color", "text": "Фон",          "value": "#0a140a" },
  "darkColor":   { "type": "color", "text": "Тёмный цвет",  "value": "#14501e" },
  "brightColor": { "type": "color", "text": "Яркий цвет",   "value": "#78ff78" }
}
```

И раз уж настройки — фишка, стоит добавить такой же listener в ascii-perlin (цвета, скорость шума) — это дёшево и сильно повышает ценность обоев.

---

## 12. Производительность обоев (по убыванию важности)

**ascii-perlin / -crt / -geolines** — самые тяжёлые. На 4K это ~145×110 ≈ **16 000 вызовов `text()` + `fill()` за кадр**. Идеи:

1. Кэшировать глифы: отрендерить каждый символ CHARSET один раз в маленький `p5.Graphics` и рисовать через `image()` — но с покраской это неудобно. Лучше:
2. **Квантовать цвет** — вместо непрерывного `fill(v*R, v*G, v*B)` округлять `val` до, скажем, 16 уровней. Тогда можно предрендерить атлас «символ × уровень яркости» (10 символов × 16 уровней = 160 спрайтов) и рисовать `image()` из атласа. Это в разы быстрее текстового рендера.
3. Как минимум — пропускать `text()` когда символ пробел (`val` близко к 0): в тёмных зонах это экономит до трети вызовов бесплатно:
   ```javascript
   const ch = charmap(val);
   if (ch !== ' ') { fill(...); text(ch, x, y); }
   ```

**matrix-code** — `ctx.shadowBlur` на каждый символ это очень дорого в canvas 2D. Дешёвая альтернатива: рисовать символ дважды — сначала полупрозрачный крупный (fake glow), потом основной. Или группировать по интенсивности свечения и менять `shadowBlur` реже.

**dots-geolines** — при ресайзе:
```javascript
function windowResized() {
    resizeCanvas(windowWidth, windowHeight);
    buffer.remove();          // ← освобождаем старый
    buffer = createGraphics(width, height);
    // ...
}
```

**Общее для всех обоев под Lively** — стоит останавливать рендер, когда обои не видны (Lively это транслирует через visibility):

```javascript
document.addEventListener("visibilitychange", () => {
    if (document.hidden) noLoop();
    else loop();
});
```

Это то, за что владельцы ноутбуков скажут спасибо.

---

## Итоговый порядок действий

```bash
# 1. Правки кода: capture.py, generate_preview.py, generate_image.py (кортеж!)
# 2. dt-фикс в matrix-rain и matrix-rain-cn
# 3. meta.json для всех обоев (+ warmup: 25 для universe-within)
# 4. CSS: .preview-media absolute; JS: esc(), animationDelay, IntersectionObserver
# 5. Перегенерация:
python tools/generate_preview.py --all      # манифест соберётся сам
# 6. Проверить локально: python -m http.server → открыть галерею
# 7. Закоммитить + настроить GitHub Action
```

Если после всего этого universe-within всё равно чёрный в превью — значит SwiftShader не завёлся; тогда добавьте в `capture.py` диагностический лог:

```python
gl = await page.evaluate("""() => {
    const c = document.createElement('canvas');
    const gl = c.getContext('webgl');
    return gl ? gl.getParameter(gl.RENDERER) : 'NO WEBGL';
}""")
print(f"    WebGL renderer: {gl}")
```

— и станет сразу видно, есть ли WebGL в headless-окружении.
