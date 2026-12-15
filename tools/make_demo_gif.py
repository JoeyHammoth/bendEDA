#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Render the animated quick-start demo from the captured transcript.

The frames are drawn from `docs/demos/quickstart.txt`, the same file
`tools/make_demo.py` turns into the static SVG card, so the moving demo cannot show
an output the tool did not produce. This script needs a Chrome binary to rasterise a
frame and Pillow to write the GIF; if either is missing it exits 3 and says what to
install, because a renderer that is absent is not a passing demo.

The GIF is committed and is deliberately **not** checked in CI: GIF bytes depend on
the encoder, so `--check` would fail on a machine with a different Pillow build. The
static card is the reproducible one; this is the readable one.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.make_banner import MONO, PALETTES  # noqa: E402
from tools.make_demo import HEADER, LINE_HEIGHT, PADDING, WIDTH, lines  # noqa: E402

OUT = ROOT / ".github" / "assets" / "demo-quickstart.gif"
FIRST_HOLD_MS = 900
ROW_STEP_MS = 420
LAST_HOLD_MS = 2400

CHROME_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
)


def chrome() -> str:
    for name in ("CHROME_PATH", "CHROME"):
        value = os.environ.get(name)
        if value and Path(value).exists():
            return value
    for candidate in CHROME_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    for name in ("google-chrome", "chromium", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return ""


def page(rows: list[tuple[str, str]], upto: int) -> str:
    """One frame: the header, the first `upto` rows, and the footnote."""
    palette = PALETTES["aurora"]["dark"]
    body = []
    for kind, text in rows[:upto]:
        if kind == "command":
            body.append(
                f'<div class="line"><span class="p">$ </span>{esc(text)}</div>'
            )
        else:
            cls = "ok" if kind == "success" else "out"
            body.append(f'<div class="line {cls}">{esc(text)}</div>')
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
  html,body{{margin:0;padding:0;background:{palette["bg"]};}}
  .card{{position:relative;width:{WIDTH}px;height:__HEIGHT__px;box-sizing:border-box;
    background:{palette["bg"]};font-family:{MONO};overflow:hidden;}}
  .bar{{height:{HEADER}px;display:flex;align-items:center;gap:18px;
    padding:0 {PADDING}px;border-bottom:1px solid {palette["muted"]}33;
    color:{palette["muted"]};font-size:13px;}}
  .dot{{width:9px;height:9px;border-radius:50%;background:{palette["muted"]};opacity:.55;}}
  .bar .spacer{{flex:1}}
  .rows{{padding:12px {PADDING}px 0;}}
  .line{{color:{palette["muted"]};font-size:17px;line-height:{LINE_HEIGHT}px;white-space:pre;}}
  .line .p{{color:{palette["accent2"]};}}
  .line.ok{{color:{palette["accent2"]};}}
  .line:has(.p){{color:{palette["fg"]};}}
  .foot{{position:absolute;bottom:8px;left:{PADDING}px;
    color:{palette["muted"]};opacity:.7;font-size:11px;font-family:{MONO};}}
</style></head><body><div class="card">
  <div class="bar"><span class="dot"></span><span class="dot"></span><span class="dot"></span>
    <span>bendeda &mdash; quickstart</span><span class="spacer"></span>
    <span>python 3.12 &middot; no toolchain</span></div>
  <div class="rows">{"".join(body)}</div>
  <div class="foot">captured 2026-12-14 &middot; docs/demos/quickstart.txt</div>
</div></body></html>
"""


def esc(text: str) -> str:
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )


def shoot(binary: str, html: Path, png: Path, profile: Path, height: int) -> None:
    subprocess.run(
        [
            binary,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--force-device-scale-factor=1",
            f"--user-data-dir={profile}",
            f"--window-size={WIDTH},{height}",
            f"--screenshot={png}",
            html.as_uri(),
        ],
        check=True,
        capture_output=True,
        # A headed Chrome that never exits would hang the build; a frame is a
        # screenshot of one static page and takes about two seconds.
        timeout=90,
    )


def main(argv: list[str]) -> int:
    try:
        from PIL import Image  # noqa: PLC0415
    except ImportError:
        print(
            "demo gif: Pillow is missing; install it with "
            "`pip install pillow`, or keep the static SVG card.",
            file=sys.stderr,
        )
        return 3
    binary = chrome()
    if not binary:
        print(
            "demo gif: no Chrome binary found; set CHROME_PATH to one, or keep the "
            "static SVG card.",
            file=sys.stderr,
        )
        return 3

    rows = lines()
    # One line box per row, plus the footnote band under the last one.
    height = HEADER + 12 + len(rows) * LINE_HEIGHT + 26
    durations = [FIRST_HOLD_MS] + [ROW_STEP_MS] * (len(rows) - 1) + [LAST_HOLD_MS]

    frames = []
    with tempfile.TemporaryDirectory(prefix="bendeda-demo-") as tmp:
        tmpdir = Path(tmp)
        profile = tmpdir / "profile"
        for upto in range(len(rows) + 1):
            html = tmpdir / f"frame-{upto}.html"
            png = tmpdir / f"frame-{upto}.png"
            drawing = page(rows, upto).replace("__HEIGHT__", str(height))
            html.write_text(drawing, encoding="utf-8")
            shoot(binary, html, png, profile, height)
            print(f"frame {upto}/{len(rows)}", flush=True)
            if not png.exists():
                print(f"demo gif: Chrome wrote no frame for {upto}", file=sys.stderr)
                return 3
            frames.append(Image.open(png).convert("RGB"))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(
        OUT,
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=0,
        optimize=True,
    )
    print(f"wrote {OUT.relative_to(ROOT).as_posix()} ({len(frames)} frames)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
