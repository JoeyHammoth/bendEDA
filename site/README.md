# Documentation site

Static, dependency-free, deployed to GitHub Pages by `.github/workflows/pages.yml`
on every push to `main` that touches `site/`.

**Live:** <https://joeyhammoth.github.io/bendEDA/>

```text
site/
  index.html        the page: problem, ladder, quickstart, CLI reference, metrics, authorship, status
  theme.json        theme manifest: preset, hues, mood, stage kind, repoDocs choices
  styles.css        design tokens, base rules, components, motion — one file, sectioned
  app.js            theme toggle, copy-to-clipboard, CLI filter, scrollspy — all optional
  404.html          GitHub Pages serves this for unknown paths
  llms.txt          canonical sources for downstream tools
  assets/icons/     Icons8 PNGs, 96 px except the 256 px hero art (see provenance below)
  assets/og.png     Open Graph card, rendered from assets/og.svg
```

## Why no static-site generator

The protocol document is the source of truth and it already lives in git as
Markdown. A generator would add a build dependency and a second rendering of the
same facts. The site instead says the small number of things a *user of the CLI*
needs, and links to the repository for everything canonical.

That is a deliberate deviation from `SITE_STYLE_GUIDE.md` §2.1, whose default is
Astro + Starlight. The guide allows keeping an existing approach with a written
reason; this is it, and `docs/OVERHAUL_AUDIT.md` records it. Everything the guide
otherwise requires — tokens, one preset, light and dark, motion rules, reduced
motion, a 404, no runtime third-party requests, a static poster instead of a
canvas — is implemented in the hand-written page, so a later move to a generator
would be a port rather than a redesign.

## Theme

One preset, `aurora` (dark, luminous, developer-native), declared in `theme.json`
and applied as `data-preset` on `<html>`. Identity comes from hue overrides rather
than a second base look:

| Token | Value | Why |
|---|---|---|
| `--hue` | 283 | the violet (`#8b7bff`) the site has used since its first commit |
| `--hue-2` | 182 | the cyan (`#46e0c8`) that pairs with it |
| `--font-sans` | system UI stack | no webfont request; the page is readable before anything loads |
| `--font-mono` | `ui-monospace` stack | code and command names |
| motifs | `grain`, `soft-glow`, `grid-lines` | the same three on every section |

Dark is the default and light is first-class. The theme toggle writes
`localStorage["bendeda-theme"]`; a tiny inline script applies the stored or system
preference before first paint, so there is no flash. `?theme=light` or
`?theme=dark` forces one for a shared link or a screenshot without storing it.
Without JavaScript the page stays dark and every piece of content is still
reachable: the ladder is native `<details>`, the CLI table is a table, and nothing
is hidden behind a handler.

Contrast was measured with the banner generator's WCAG check (text ≥ 4.5:1,
accent ≥ 3:1 in both themes) before the palette was committed; see
`.github/assets/`.

## Local preview

```bash
python -m http.server 8000 --directory site
# then open http://localhost:8000
```

`python tools/check_site.py site` validates that every local `href`/`src`
resolves and that no page still contains a template marker. It runs in CI before
the artifact is uploaded, so a broken link cannot be deployed silently.

## Banner and Open Graph cards

The repository banner, the social preview and the site's Open Graph image are
rendered from `theme.json` by one script, so a name, tagline or palette change
updates all three:

```bash
python tools/make_banner.py           # rewrite the SVG sources
python tools/make_banner.py --check   # fail if a committed SVG is stale (CI)
```

The script asserts WCAG contrast for every text pair before writing, and prints
the measured ratios. `assets/og.png` and `.github/assets/social-preview.png` are
rasterised from their SVGs with headless Chrome; the SVGs are the source of truth
and are committed beside the PNGs.

## Asset provenance

Icons are from **Icons8** (fluent style), retrieved through the Icons8 MCP server
configured in `.agents/mcp.json` on 2026-11-21, and committed locally so the page
has no runtime third-party dependency and no hotlinking:

| File | Icons8 id | Used for |
|---|---|---|
| `circuit.png` | `TQdcIw079dPL` | brand mark, favicon |
| `integrated-circuit.png` | `rCrXcG8V0lsD` | hero illustration |
| `command-line.png` | `9hLY0P1ixONa` | quickstart |
| `spec-lock.png` | `TkUmhIuENHBp` | spec-lock concept, hero chip |
| `open-book.png` | `39FLspc26r4c` | links, authorship callout |
| `law.png` | `Njg6Q8UV6MHS` | laws concept |
| `pipeline.png` | `hWpn2wTeNAje` | conformance chain |
| `tree.png` | `E43SDB7hSZLx` | plugin surface |
| `ai-chip.png` | `VMAmthbSYf7P` | agentic problem card |
| `check-all.png` | `IJNt9jGwqy9N` | proof-check status |

Icons8's free-use terms require attribution unless a licence is purchased; the
footer credits Icons8, and this table records the exact ids so any asset can be
replaced or re-licensed later. Icons are design furniture here: nothing on the
page depends on an image to be understood.

All icons except `integrated-circuit.png` are stored at 96 px. They render at 20–30
CSS px, so the 256 px originals they were downloaded at only cost bytes; the ten
files went from 52 KiB to 38 KiB. Below-the-fold images carry `loading="lazy"` and
`decoding="async"`, which Lighthouse asked for. The headline gradient is static for
the same reason: an animated gradient angle repainted the whole heading every frame.
`docs/OVERHAUL_AUDIT.md` §6.2 records the measurements.
