<!-- SPDX-License-Identifier: Apache-2.0 -->
# Review: what each claim rests on

A reviewer should not have to trust the prose to check it. Every factual claim the
overhaul added to `README.md`, `site/`, the wiki or the banner is listed here with
the command or file that settles it. Claims that cannot be settled on a machine
without Docker, Bend or a corpus run say so.

Checked 2026-12-14 on `agent/eda-gates-dual-home`.

## 1. Tool facts

| Claim | Where it appears | What settles it | Result |
|---|---|---|---|
| the version string is `bendeda 0.0.1` | README quick start, site hero card, demo card | `python -m bendeda --version` | `bendeda 0.0.1` |
| `validate --all` accepts 5 schemas and 1 task package | README quick start, demo card, wiki | `python -m bendeda validate --all` | `validate: 5 schema(s) valid, 1 task package(s) checked` |
| the suite is 525 tests, and all pass | README quick start, demo card | `python -m unittest discover -s tests` | `Ran 525 tests in 63.660s`, `OK (skipped=17)` |
| 17 tests skip, and they are the Docker-bound ones | README quick start note | the skip text in the same run | 17 skips, each printing its missing image or simulator |
| the CLI has 18 top-level commands | site CLI section, wiki repository map | `python -m bendeda --help` | 18: init, task, validate, law, tf, canary, gate, run, runner, proxy, replay, rf, score, oracle, report, bundle, conformance, serve |
| the site's table lists 26 commands, and its count is computed | site CLI section | rows in `site/index.html`; `#cli-count` is set from them in `site/app.js` | 26 rows, 1 header row; the label counts the rows |
| commands marked `planned` exit 3 rather than pass | README, site, AGENTS.md | `bendeda --help` footer; the stub contract in `bendeda/` | help says so; stubs print intent and exit 3 |

A duration in a captured transcript (`122.264s`) is that run's wall time. The counts
are the stable part: today's run of the same suite took 63.660s and still reported
525 tests, `skipped=17`.

## 2. Repository facts

| Claim | Where it appears | What settles it | Result |
|---|---|---|---|
| B1_fifo has 24 laws | wiki Home, site ladder L1 | `tasks/seq/B1_fifo/LAWS.bend` | 24 `law` lines |
| L1 is `working`, L0 is `planned` | site ladder, README ladder table | the ladder table in `README.md` and `bendeda/conformance/` | unchanged from the README; the site had said the opposite before |
| the lock is empty until `prereg-v1` | site hero card `LOCKED .json` | `locked/LOCKED.json` | no preregistration entry yet |
| `oracle_sealed/` holds ciphertext, a commitment and a canary only | README, AGENTS.md | `tools/check_oracle_absence.py .` | clean |

## 3. Planning figures (not measurements)

| Claim | Where it appears | What settles it | Note |
|---|---|---|---|
| 5 arms, C0–C4 | site hero stats | design document §3, the arm table | a plan, not a result |
| 1,800 planned runs | site hero stats | design document, "Total Track A scale": 12 tasks x 5 arms x 3 models x 10 seeds | arithmetic in the protocol; no runs exist |
| 0 human law authors | site hero stats | design document, Appendix J (the no-human-author amendment) | a rule the study follows |
| FAR and HFP are pre-registered endpoints | site hero card | design document §10 metric table | no value is claimed: the earlier "0.31 → 0.08" card was removed |

Nothing on either page quotes a measured result. There are none before
`prereg-v1`, and inventing one is the failure the project studies.

## 4. Design and theme facts

| Claim | Where it appears | What settles it | Result |
|---|---|---|---|
| one preset, `aurora`, with hues 283 and 182 | `site/theme.json`, banner | `python tools/make_banner.py --check` | `banner: current (4 files)` |
| text contrast is at least 4.5:1 in both themes | audit §6 | the ratios `tools/make_banner.py` prints | lowest text pair 6.98:1; lowest accent pair 4.85:1 |
| the banner is 1280×320 and the social card 1200×630 | GitHub limits | the committed SVGs | measured: both match |
| the demo card matches the transcript | README | `python tools/make_demo.py --check` | `demo: current` |

## 5. Quality gates

| Gate | What settles it | Result |
|---|---|---|
| accessibility, best practices, SEO | `npx @lhci/cli@0.17.0 autorun` | 100 on `index.html` for all three; 100/100 and SEO 63 on `404.html`, whose `noindex` is deliberate and exempt from the SEO assertion |
| the SEO assertion covers a page added later | a negative run on a copy with the meta description deleted | failed at 0.92 with exit 1, so the budget is live |
| layout at four widths, both themes | `node tools/check_layout.mjs` | 6 views ok; an injected `.hero-stage { left: 400px }` failed it |
| local links resolve | `python tools/check_links.py .` | clean, 63 files |
| site integrity | `python tools/check_site.py site` | clean, 2 pages |
| licence headers, whitespace | `tools/check_license_headers.py .`, `tools/check_whitespace.py .` | clean |

## 6. What this review cannot settle

- **The wiki's rendering.** The published wiki is a separate repository; it was
  cloned read-only and all 12 pages differ from `docs/wiki/`, so it is stale. How it
  looks on GitHub is not checked.
- **The wiki job.** `wiki-sync.yml` has never run, because a workflow can be
  dispatched only from `main`. The other new job, `accessibility and performance`,
  passed on pull request #86.
- **The GIF.** It was read as still frames; nobody watched it play.
- **The EDA gates.** Bend, SymbiYosys and the gate images are absent here, so the 17
  skips stand: this is not a green gate run, and no page says it is.
