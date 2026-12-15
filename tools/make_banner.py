#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Render the repository banner from site/theme.json, and detect a stale one.

The banner is committed rather than fetched at view time: GitHub serves it from
the repository, so a third-party host cannot fail in front of a reader. This
script exists so the artwork can be regenerated when the name, tagline or palette
changes, and so `--check` can fail CI when a committed SVG drifts from the
manifest.

Palettes are hex because SVG renderers do not reliably parse `oklch()`. The site
itself uses `oklch()` tokens at the same hues. Every colour pair that carries text
is checked against WCAG 2.x AA before anything is written, so a palette edit that
would fail contrast fails here instead of on the rendered page.
"""

from __future__ import annotations

import json
import sys
import xml.dom.minidom
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / ".github" / "assets"
MANIFEST = ROOT / "site" / "theme.json"

SANS = "ui-sans-serif, system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace"

# Starting values for the aurora preset, then tuned to the palette the site has
# used since its first commit (violet #8b7bff, cyan #46e0c8). Not validated brand
# colours: contrast is asserted below on every run.
PALETTES = {
    "aurora": {
        "dark": {
            "bg": "#07090f",
            "fg": "#e8ecf5",
            "muted": "#96a0b5",
            "accent": "#8b7bff",
            "accent2": "#46e0c8",
        },
        "light": {
            "bg": "#fbfbff",
            "fg": "#14142b",
            "muted": "#55556f",
            "accent": "#5a45cf",
            "accent2": "#0a7d74",
        },
    },
}


def _linear(value: int) -> float:
    channel = value / 255
    return channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4


def luminance(hex_colour: str) -> float:
    number = int(hex_colour.lstrip("#"), 16)
    return (
        0.2126 * _linear((number >> 16) & 255)
        + 0.7152 * _linear((number >> 8) & 255)
        + 0.0722 * _linear(number & 255)
    )


def contrast(a: str, b: str) -> float:
    first, second = sorted((luminance(a), luminance(b)), reverse=True)
    return (first + 0.05) / (second + 0.05)


def assert_contrast(palette: dict[str, str], label: str) -> list[str]:
    checks = [
        ("fg/bg", contrast(palette["fg"], palette["bg"]), 4.5),
        ("muted/bg", contrast(palette["muted"], palette["bg"]), 4.5),
        ("accent/bg", contrast(palette["accent"], palette["bg"]), 3.0),
        ("accent2/bg", contrast(palette["accent2"], palette["bg"]), 3.0),
    ]
    notes = []
    for name, value, minimum in checks:
        if value < minimum:
            raise SystemExit(f"{label}: {name} contrast {value:.2f} is below {minimum}")
        notes.append(f"{label} {name} {value:.2f}:1")
    return notes


def esc(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _rng(seed: int):
    """Deterministic pseudo-random, so regenerating does not churn the diff."""

    def step() -> float:
        nonlocal seed
        seed = (seed * 1664525 + 1013904223) & 0xFFFFFFFF
        return seed / 2**32

    return step


def motif(palette: dict[str, str], width: int, height: int) -> str:
    """Sparse particle field on the right: the site's Stage, flattened to SVG."""
    rng = _rng(42)
    scale = height / 320
    pieces = [
        "<defs>",
        f'<radialGradient id="glow" cx="82%" cy="34%" r="62%">',
        f'<stop offset="0" stop-color="{palette["accent"]}" stop-opacity="0.34"/>',
        f'<stop offset="0.55" stop-color="{palette["accent2"]}" stop-opacity="0.10"/>',
        f'<stop offset="1" stop-color="{palette["accent"]}" stop-opacity="0"/>',
        "</radialGradient>",
        "</defs>",
        f'<rect width="{width}" height="{height}" fill="url(#glow)"/>',
    ]
    for _ in range(74):
        cx = width * 0.5 + rng() * width * 0.48
        cy = height * (0.08 + rng() * 0.84)
        radius = (0.7 + rng() * 2.1) * scale
        colour = palette["accent"] if rng() > 0.45 else palette["accent2"]
        opacity = 0.18 + rng() * 0.62
        pieces.append(
            f'<circle cx="{cx:.0f}" cy="{cy:.0f}" r="{radius:.2f}" '
            f'fill="{colour}" opacity="{opacity:.2f}"/>'
        )
    # A faint ladder: four hairlines the particles sit on, one per conformance rung.
    for index in range(4):
        y = height * (0.22 + index * 0.18)
        pieces.append(
            f'<path d="M{width * 0.52:.0f} {y:.0f}H{width - 48}" '
            f'stroke="{palette["muted"]}" stroke-opacity="0.10"/>'
        )
    return "".join(pieces)


def banner(scheme: str, width: int = 1280, height: int = 320) -> str:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    preset = manifest["character"]["preset"]
    if preset not in PALETTES:
        raise SystemExit(f"no banner palette for preset {preset!r}; add one before using it")
    palette = PALETTES[preset][scheme]
    assert_contrast(palette, f"{preset}/{scheme}")

    name = manifest["site"]["name"]
    tagline = manifest["site"]["tagline"]
    stem, tail = name[:4], name[4:]
    title_size = min(round(height * 0.27), 150)
    tagline_size = round(height * 0.072)
    kicker_size = round(height * 0.045)
    chain_size = max(11, round(height * 0.035))
    x = 72 if height <= 320 else 96

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="{esc(name)}: {esc(tagline)}">'
        f"<title>{esc(name)} — {esc(tagline)}</title>"
        f'<rect width="{width}" height="{height}" fill="{palette["bg"]}"/>'
        f"{motif(palette, width, height)}"
        # Bracket rules: the project's own motif of a measured, bounded claim.
        f'<path d="M{x} {height * 0.18:.0f}h28" stroke="{palette["accent2"]}" stroke-width="3"/>'
        f'<text x="{x + 38}" y="{height * 0.18 + 5:.0f}" font-family="{MONO}" '
        f'font-size="{kicker_size}" letter-spacing="2.4" fill="{palette["accent2"]}">'
        f"AGENTIC EDA · PRE-REGISTERED STUDY</text>"
        f'<text x="{x}" y="{height * 0.60:.0f}" font-family="{SANS}" font-size="{title_size}" '
        f'font-weight="700" letter-spacing="-2">'
        f'<tspan fill="{palette["fg"]}">{esc(stem)}</tspan>'
        f'<tspan fill="{palette["accent"]}">{esc(tail)}</tspan></text>'
        f'<text x="{x}" y="{height * 0.60 + tagline_size * 1.75:.0f}" font-family="{SANS}" '
        f'font-size="{tagline_size}" fill="{palette["muted"]}">{esc(tagline)}</text>'
        f'<path d="M{x} {height - 52}h{(width - 2 * x) * 0.42:.0f}" '
        f'stroke="{palette["muted"]}" stroke-opacity="0.35"/>'
        f'<text x="{x}" y="{height - 27}" font-family="{MONO}" font-size="{chain_size}" '
        f'fill="{palette["muted"]}">LAWS.bend → model.bend → ref_model.sv → RTL</text>'
        f"</svg>\n"
    )


def assets() -> dict[Path, str]:
    drawings = {
        OUT / "banner-dark.svg": banner("dark"),
        OUT / "banner-light.svg": banner("light"),
        # 1280x640: the shape GitHub asks for when a social preview is uploaded by hand.
        OUT / "social-preview.svg": banner("dark", 1280, 640),
        # 1200x630: the Open Graph image the site advertises.
        ROOT / "site" / "assets" / "og.svg": banner("dark", 1200, 630),
    }
    # A malformed SVG renders as a browser error page, and the PNG rasterised from
    # it would be wrong without the generator noticing.
    for path, text in drawings.items():
        xml.dom.minidom.parseString(text)
    return drawings


def main(argv: list[str]) -> int:
    check = "--check" in argv
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for scheme in ("dark", "light"):
        for note in assert_contrast(
            PALETTES[manifest["character"]["preset"]][scheme], scheme
        ):
            print(f"contrast {note}")
    OUT.mkdir(parents=True, exist_ok=True)
    stale: list[Path] = []
    for path, text in assets().items():
        if check:
            current = path.read_text(encoding="utf-8") if path.exists() else None
            if current != text:
                stale.append(path)
            continue
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        print(f"wrote {path.relative_to(ROOT).as_posix()}")

    if check:
        if stale:
            for path in stale:
                print(
                    f"banner: {path.relative_to(ROOT).as_posix()} is stale; "
                    "run python tools/make_banner.py",
                    file=sys.stderr,
                )
            return 1
        print(f"banner: current ({len(assets())} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
