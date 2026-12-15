#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Render the README's terminal card from a captured transcript.

The transcript in `docs/demos/quickstart.txt` is produced by running the real
commands (`docs/demos/quickstart.sh`), so the card cannot claim an output the tool
did not produce. This script only draws it. `--check` fails CI when the committed
SVG no longer matches the transcript, which is the failure mode a screenshot has
and a generated asset does not.
"""

from __future__ import annotations

import sys
import xml.dom.minidom
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.make_banner import MONO, SANS, PALETTES, assert_contrast, esc  # noqa: E402

TRANSCRIPT = ROOT / "docs" / "demos" / "quickstart.txt"
OUT = ROOT / ".github" / "assets" / "demo-quickstart.svg"

WIDTH = 980
LINE_HEIGHT = 28
PADDING = 26
HEADER = 48


def lines() -> list[tuple[str, str]]:
    """Return (kind, text) pairs: command, output, or success."""
    rows: list[tuple[str, str]] = []
    for raw in TRANSCRIPT.read_text(encoding="utf-8").splitlines():
        line = raw.rstrip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("$ "):
            rows.append(("command", line[2:]))
        elif line.startswith("OK") or line.startswith("FAILED"):
            rows.append(("success", line))
        else:
            rows.append(("output", line))
    if not rows:
        raise SystemExit("demo: the transcript is empty")
    return rows


def svg() -> str:
    palette = PALETTES["aurora"]["dark"]
    assert_contrast(palette, "aurora/dark (demo)")
    rows = lines()
    height = HEADER + PADDING + len(rows) * LINE_HEIGHT + 8
    body: list[str] = []

    for index, (kind, text) in enumerate(rows):
        y = HEADER + PADDING + index * LINE_HEIGHT
        if len(text) > 96:
            text = text[:95] + "…"
        # The card is static on purpose: an SVG that animates itself is frozen or
        # dropped once it is served as an image, and a half-drawn card is worse than
        # a still one. The moving version is a GIF, drawn by tools/make_demo_gif.py.
        if kind == "command":
            body.append(
                f'<text x="{PADDING}" y="{y}" font-family="{MONO}" font-size="17">'
                f'<tspan fill="{palette["accent2"]}">$ </tspan>'
                f'<tspan fill="{palette["fg"]}">{esc(text)}</tspan></text>'
            )
        else:
            colour = palette["accent2"] if kind == "success" else palette["muted"]
            body.append(
                f'<text x="{PADDING + 16}" y="{y}" font-family="{MONO}" '
                f'font-size="17" fill="{colour}">{esc(text)}</text>'
            )

    # Chrome: the same three dots and title the site's terminal blocks use.
    dots = "".join(
        f'<circle cx="{PADDING + 10 + i * 18}" cy="{HEADER / 2}" r="4.5" '
        f'fill="{palette["muted"]}" opacity="0.55"/>'
        for i in range(3)
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" '
        f'viewBox="0 0 {WIDTH} {height}" role="img" '
        f'aria-label="bendEDA quick start: bendeda 0.0.1, validate --all passes, the test suite ends in OK">'
        f"<title>bendEDA quick start</title>"
        f'<rect width="{WIDTH}" height="{height}" rx="12" fill="{palette["bg"]}"/>'
        f'<rect width="{WIDTH}" height="{HEADER}" rx="12" fill="{palette["fg"]}" opacity="0.04"/>'
        f'<path d="M0 {HEADER}h{WIDTH}" stroke="{palette["muted"]}" stroke-opacity="0.25"/>'
        f"{dots}"
        f'<text x="{PADDING + 70}" y="{HEADER / 2 + 5}" font-family="{MONO}" font-size="13" '
        f'fill="{palette["muted"]}">bendeda — quickstart</text>'
        f'<text x="{WIDTH - PADDING}" y="{HEADER / 2 + 5}" font-family="{MONO}" font-size="13" '
        f'fill="{palette["muted"]}" text-anchor="end" opacity="0.7">'
        f"{esc('python 3.12 · no toolchain')}</text>"
        + "".join(body)
        + f'<text x="{PADDING}" y="{height - 8}" font-family="{SANS}" font-size="11" '
        f'fill="{palette["muted"]}" opacity="0.7">'
        f"captured 2026-12-14 · docs/demos/quickstart.txt</text>"
        f"</svg>\n"
    )


def main(argv: list[str]) -> int:
    check = "--check" in argv
    drawing = svg()
    xml.dom.minidom.parseString(drawing)
    if check:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != drawing:
            print(
                "demo: the terminal card is stale; run python tools/make_demo.py",
                file=sys.stderr,
            )
            return 1
        print("demo: current")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(drawing)
    print(f"wrote {OUT.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
