# Overhaul audit: site, README and wiki

This is the Phase 0 audit and the record of what the documentation overhaul changed,
for both surfaces the style guide covers: the GitHub Pages site (§1–17) and the
repository documentation (§19). It is dated, not descriptive: where this file and
the repository disagree, the repository is right and this file is stale.

Audit date: **2026-12-14**.

## 1. Inventory and current stack

| Surface | Source | Rendered by | Notes |
|---|---|---|---|
| Docs site | `site/index.html`, `site/styles.css`, `site/app.js` | `.github/workflows/pages.yml` → GitHub Pages, static upload | one page, plus a new `404.html` and `llms.txt` |
| Site assets | `site/assets/icons/*.png`, `site/assets/og.*` | committed | Icons8 PNGs; no runtime third-party request |
| README | `README.md` | GitHub | the front door; also the badge row and banner |
| Repository art | `.github/assets/banner-*.svg`, `social-preview.*`, `og.svg` | GitHub | generated from `site/theme.json` by `tools/make_banner.py` |
| Wiki | `docs/wiki/*.md` | GitHub wiki (separate repository) | published manually by `.github/workflows/wiki-sync.yml` |
| Contributor docs | `docs/README.md`, `CONTRIBUTING.md`, `SUPPORT.md`, `SECURITY.md`, `GOVERNANCE.md` | GitHub | content map only; no rewrite |
| Agent manual | `AGENTS.md` | GitHub | new: commands, boundaries, doc surfaces, definition of done |
| Demo source | `docs/demos/quickstart.{txt,sh,tape}`, `docs/demos/README.md` | GitHub | the transcript is captured, the card is generated from it |

No page or section was deleted. URL map is unchanged: `https://joeyhammoth.github.io/bendEDA/`
still serves `site/index.html`, every anchor (`#problem`, `#ladder`, `#quickstart`,
`#cli`, `#metrics`, `#authorship`, `#status`) is preserved, and the wiki page names
are unchanged. New paths are additive: `/404.html` and `/llms.txt`.

## 2. Theme manifest and rationale

Filled in `site/theme.json`, which is the machine-readable equivalent of the
guide's `site.config.ts` (this project has no build step to import a TS module).

| Field | Value | Why |
|---|---|---|
| `character.archetype` | `luminous` | the site sells a CLI harness; the research reading happens in the protocol and the wiki |
| `character.preset` | `aurora` | dev-tool default, dark-first; the project's identity was already this |
| `character.modifiers` | `grain`, `glow` | the two motifs the site already used; at most two |
| `accentHue` / `accent2Hue` | 283 / 182 | the violet `#8b7bff` and cyan `#46e0c8` from the first commit |
| `stage.kind` | `none` | a WebGL scene would not explain a proof protocol better than the ladder; the hero is a CSS-only gradient mesh plus proof-status cards |
| `motion.intensity` | `medium` | scroll reveals and micro-interactions; nothing that delays reading |
| `repoDocs.badges` | ci, license, docs, status, protocol | five badges, each pointing at something real |
| `repoDocs.wiki` | `synced` | wiki kept, because the decision log is community-readable history |

**Why `aurora` and not `paper`.** The guide's selection table points research and
long-form at `paper`. This repository is a research *programme with a CLI*, and its
audience arrives through the harness, not through an article; `paper` would also
invert the project's established dark identity. `aurora` is the guide's documented
default all-rounder for developer tools, and the editorial voice survives in the
prose. Recorded here because the guide asks for a written reason when deviating.

## 3. Verified facts (phase D1)

Every claim below was checked in this workspace before it was written; "fixed"
means the old text was wrong and the new text says what the command actually does.

| Claim | Verification | Outcome |
|---|---|---|
| Python versions CI runs | `.github/workflows/ci.yml` matrix | **fixed**: README said "3.14 is what CI runs"; the matrix is 3.12 and 3.13, and `requires-python` is `>=3.12` |
| `bendeda --version` output | ran it | `bendeda 0.0.1`, now quoted in the quick start |
| Full command list | `bendeda --help`, `law/tf/gate/oracle/runner/proxy/serve --help` | **fixed**: `rf`, `oracle record` and `runner up` existed but were missing from the README table; the site table was missing `runner`, `proxy`, `rf`, `score` and `serve` |
| L1 rung state | README ladder table, `conformance trace` evidence | **fixed**: the site said L1 "planned" while the README said working |
| L0 rung state | README ladder table | kept "planned"; the draft B1 laws do check, but the harness gate and lock are what Phase 0 owes — the rung body now says that instead of implying the proofs do not run |
| Command count on the site | rows in the table | **fixed**: the page said "17 commands"; the table now has 26 rows and the count is computed from the rows |
| "LAWS.bend locked, hash 9f2ac1…" hero card | `tasks/seq/B1_fifo`, `locked/LOCKED.json` | **fixed**: B1 is a draft and the lock is empty until `prereg-v1`; the card says so |
| "FAR 0.31 → 0.08" hero card | no runs exist | **removed**: it read as a result. There is no result before `prereg-v1`, and inventing one is the failure this project studies |
| Wiki: "its 19 laws are proved" | `tasks/seq/B1_fifo/LAWS.bend` | **fixed**: 24 laws, dated 2026-12-14 |
| Wiki: "cli.py all 16 commands" | `bendeda --help` | **fixed**: 18 top-level commands |
| Wiki "state as of" date | repository history | **fixed**: 2026-11-24 → 2026-12-14, and the open items still name #6 and #12 |
| Banner/social preview | generated and rendered | committed at 1280×320 and 1280×640; social preview PNG is 263 KB, under the 1 MB limit |
| Quick-start transcript | ran the three commands | `bendeda 0.0.1`; `validate: 5 schema(s) valid, 1 task package(s) checked`; `Ran 525 tests in 122.264s`, `OK (skipped=17)`. The card states the skips rather than hiding them |
| Narrow layout | 375 px-wide iframe render plus a JS overflow probe | no page-level horizontal overflow; the only wide elements are inside `.table-wrap` and `pre`, which scroll. Two layout fixes came out of it (§6.1) |

Not verifiable here, and therefore not claimed anywhere: the published wiki's rendering
(the wiki repository is not cloned in this workspace) and Playwright visual regression.
Lighthouse and axe were not available in the first pass and were run in the second
(§6.2); real browser screenshots were taken in both passes.

## 4. What moved, and what stayed

- **The CLI table stays in the README.** The guide says a README should not carry a
  full API reference. `docs/README.md` names the README CLI table as an update
  surface when a command changes, and the table is the front door for a CLI. Kept,
  with the site carrying the same table filterable. This is a deliberate deviation.
- **The ladder, metrics and authorship sections stay on the site** and are now also
  reachable from the README by link (the README links the ladder, the wiki and the
  protocol rather than restating them).
- **Wiki content is preserved**, with a one-sentence purpose and a canonical-source
  line added to each page, and the three stale facts above corrected. The decision
  log keeps every dated entry, including the reversals.

## 5. Deviations, with reasons

| Guide default | What this repository does | Reason |
|---|---|---|
| Astro + Starlight (§2.1) | hand-written static HTML, CSS and JS | no build dependency, no second rendering of Markdown that already lives in git; documented in `site/README.md` since the first version of the site |
| "Preserve the legacy source on a branch" | not done | the change is additive/restyling in one repository; git history holds the previous version and nothing was deleted |
| Wiki banner on `Home.md` (§19.8) | no banner | the asset's absolute URL would 404 until this branch merges; a broken image is worse than no image |
| Demo recorded as a GIF (§19.6) | a GIF drawn from the captured transcript, plus a ready-to-run `.tape` | VHS, `ttyd` and `ffmpeg` are not installed here, so `tools/make_demo_gif.py` rasterises the transcript with Chrome and assembles the frames with Pillow. It is a drawing of a real run, not a screen recording, and the README says so. The tape is kept for a machine with VHS, because only VHS records the CLI itself |
| Pagefind search, Lenis, Motion, GSAP, Three.js | not used | one page; the ladder is native `<details>`, reveals are CSS scroll-driven animations, the hero is CSS-only. Adding any of them would cost bytes for no reader benefit |
| Lighthouse CI budgets (§12.4) | accessibility, best practices and SEO are errors at 1.0; performance is a warning at 0.8 | the site's accessibility promise is absolute, so it fails the build; a static page's performance score moves with the runner, and a red build on a number nobody controls teaches people to ignore it. `lighthouserc.json` holds both |

## 6. Accessibility and performance posture

- Content is server-rendered HTML; every enhancement (theme toggle, filter, copy
  buttons, scrollspy) is optional. With JavaScript disabled the page keeps both
  themes' content, the ladder is fully readable, and the CLI table is a table.
- `prefers-reduced-motion` disables scroll reveals and view transitions;
  `prefers-color-scheme` seeds the theme and the toggle overrides it. The headline
  gradient is static for every visitor (§6.2).
- Status is never colour-only: each chip carries the word (`working`, `planned`,
  `research`), and the ladder uses `<details>` so the state is in text.
- No webfonts, no images required for meaning, no runtime third-party requests except
  the shields.io badge images in the README (their links still work if the images do not).
- Contrast was measured, not eyeballed: `tools/make_banner.py` asserts and prints
  WCAG ratios for both banner themes (lowest text pair 6.98:1; lowest accent pair 4.85:1).
  The site's tokens use the same hues at adjusted lightness in each theme.

### 6.1 Browser checks (2026-12-14)

Rendered in headless Chrome at 1280×1200 and 1280×3400 in both themes, and at 375 px
through a 375-wide iframe (headless Chrome refuses a window narrower than ~485 CSS px,
so the iframe is how a true phone viewport was obtained).

What changed as a result:

1. **Hero order on narrow screens.** The Stage was ordered above the headline, so a
decorative chip pushed the claim below the fold. Copy now comes first at every width.
2. **Floating card sat on the viewport edge** at 375 px (`right: -0.5rem`). Pulled inside.
3. **Theme was not testable at a fixed width**, so `?theme=light|dark` now forces a theme
   for a link or a screenshot without persisting it.

Not run in this pass: Lighthouse and axe-core (see §6.2 for the second pass), Playwright.

### 6.2 Lighthouse and axe (2026-12-14, second pass)

Run with `npx lighthouse@12` against `python -m http.server`, headless Chrome 158,
default mobile emulation and 4× CPU throttle. `@axe-core/cli` would not start — its
bundled ChromeDriver 154 refuses Chrome 158 — so automated a11y came from
Lighthouse's `accessibility` category, which runs the same axe-core engine.

| Page | Accessibility | Best practices | SEO | Performance |
|---|---|---|---|---|
| `index.html` | 100 | 100 | 100 | 62–70 |
| `404.html` | 100 | 100 | 63 | not measured |

Four changes came out of it:

1. **The headline gradient no longer animates.** It animated a registered custom
   property (`@property --angle`), which repainted the whole heading every frame; the
   gradient is now fixed at 215°. Main-thread work fell from 10.5 s to 7.5 s.
2. **The hero glow lost its second blur.** A radial gradient already soft, behind a
   `filter: blur(6px)` that cost a large paint layer.
3. **Icons are 96 px, not 256 px.** Every icon except the 220 px hero chip renders at
   20–30 CSS px; the ten files went from 52 KiB to 38 KiB.
4. **Seven below-fold images** carry `loading="lazy" decoding="async"`, and `404.html`
   gained a meta description (SEO 54 → 63).

What this does not claim:

- The remaining `404` SEO finding is the intended `<meta name="robots" content="noindex">`.
- The performance score is not a verdict on the site. `uses-text-compression` and
  `uses-long-cache-ttl` fail because the measurement server neither gzips nor sends
  cache headers; GitHub Pages does both. Variance on this machine is wide: two runs of
  the same page gave FCP 0.9 s and 2.5 s, TBT 2.6 s and 3.3 s. I claim the main-thread
  drop, which is the mechanism the fix targets, and I do not claim a score gain from
  one pair of runs.
- No budget is enforced in CI, so nothing here prevents a regression; §5 records that
  deviation.

### 6.3 Layout gate (2026-12-14)

`tools/check_layout.mjs` drives the installed Chrome over the DevTools protocol with
Node built-ins, so the repository gains no `package.json`. It sets a device metric
override per view — which is how a real 375 px viewport is reached, without the iframe
workaround §6.1 needed — then reads geometry and computed style:

| Page | View | Width | Result |
|---|---|---|---|
| `index.html` | desktop dark | 1440 | ok |
| `index.html` | desktop light | 1280 | ok |
| `index.html` | tablet dark | 980 | ok |
| `index.html` | phone light | 375 | ok |
| `404.html` | desktop dark | 1440 | ok |
| `404.html` | phone light | 375 | ok |

The 404 page has no Stage, so that one assertion is skipped there and the rest apply:
a wrong page is still a page someone lands on. Covering it needed `?theme=` on
`404.html` too, which it now has — the page could be forced into a theme but not be
told which one to use, so its theme was whatever the browser preferred.

A fault was injected to prove the gate can fail: `.hero-stage { left: 400px }` produced
horizontal scroll of 1712 px in a 1440 px viewport, and the run exited 1. Restored
afterwards, and the run went green again.

The first version of this check reported two failures at 375 px that were its own
fault, not the page's: the section nav scrolls sideways on purpose, so its links
legitimately sit past the viewport inside that scroller. The probe now skips any
element inside a scroll container, which is the difference between a finding and a
misreading.

## 7. Automation added

| Piece | What it guarantees |
|---|---|
| `tools/make_banner.py` | the banner, social preview and Open Graph art are regenerable from one manifest, and contrast is asserted |
| `tools/make_banner.py --check` in the `docs site` CI job | a committed SVG that disagrees with `theme.json` fails the build |
| `tools/make_demo.py` + `--check` in the same job | the README terminal card is drawn from `docs/demos/quickstart.txt`, and a stale card fails the build |
| `tools/check_site.py` (existing) | every local `href`/`src` resolves, including the new 404 page |
| `.github/workflows/wiki-sync.yml` | publishing the wiki is deliberate, and a run with no usable token fails loudly instead of skipping |
| `tools/make_demo_gif.py` | the moving demo is drawn from the same transcript; it exits 3, not 0, when Chrome or Pillow is missing |
| `lighthouserc.json` + the `accessibility` CI job | accessibility, best practices and SEO cannot regress below 100 on either page; performance warns below 80. The SEO assertion covers every page except `404.html`, including pages added later, and a run against a copy with the meta description deleted failed at 0.92 — the budget is live, not decorative |
| `tools/check_layout.mjs` | both pages at 1440, 1280, 980 and 375 px in both themes: no horizontal scroll, headline above the Stage, anchors resolve, images sized, header inside the viewport |

## 8. Definition of Done

| Item | State |
|---|---|
| All original pages, sections and anchors exist | yes — one page, all anchors, plus a 404 |
| Every original URL resolves | yes — no path changed |
| Banner, badges, quick start verified | yes — the command output in the quick start was run |
| One preset, at most two modifiers, justified | yes — §2 |
| Light and dark both defined | yes — token sets in `site/styles.css` |
| Contrast checked | yes — banner script; site tokens are the same hues at theme-specific lightness |
| Reduced motion and no-JS paths | yes — CSS-only fallbacks, native `<details>` |
| Diagram has a text equivalent | yes — the README Mermaid diagram is followed by a paragraph naming each edge |
| Wiki pages start with purpose + canonical link | yes — all nine pages state their job; eight open with a canonical-source blockquote, and `Home.md` names the design document as authoritative in its first paragraph |
| Browser render checked | yes — 1280 dark/light and a 375 px iframe, with the three fixes in §6.1 |
| Lighthouse / axe | **yes (second pass)** — accessibility 100 on both pages, §6.2, with four fixes applied |
| Layout gate | **yes** — `tools/check_layout.mjs` (Node built-ins + Chrome, no `package.json`) holds four widths and both themes to geometry, and fails CI |
| Pixel baselines | **no** — no screenshot diffs; glyph rasterisation differs between this machine and the runner, so a pixel gate would fail on fonts rather than on changes |
