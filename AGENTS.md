# AGENTS.md

How to change this repository without breaking the thing it is measuring. Written
for coding agents; humans new to the project should read [`CONTRIBUTING.md`](CONTRIBUTING.md)
and the [README](README.md) first.

## What this repository is

A pre-registered study, not a product. The protocol
([`bend2-agentic-eda-research-design.md`](bend2-agentic-eda-research-design.md)) is
normative; the harness in `bendeda/` measures whether agent-written Bend 2 laws and
proof gates predict what a hidden oracle says. A test that is skipped must never
read as a pass, and a number must never exist without the bundle, script and commit
that produced it.

## Commands

Python 3.12+; nothing else is needed for the harness, its tests or the site. Three
optional tools cover the assets: Node 22+ and a Chrome binary for `tools/check_layout.mjs`,
and Pillow (a dev extra) for the README GIF. Each exits 3, not 0, when its tool is
missing — a check that could not run is not a pass.

```bash
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

python -m unittest discover -s tests -v           # the full suite
python -m unittest tests.test_law_lint -v         # one module
bendeda validate --all                            # schemas and task packages
```

Hygiene is run per tool in CI; `make` is optional and may not exist on Windows:

```bash
python tools/check_whitespace.py .
python tools/check_license_headers.py .
python tools/check_links.py .
python tools/check_site.py site                   # every local href/src resolves
node tools/check_layout.mjs                       # layout at 1440/1280/980/375, both themes
python tools/make_demo_gif.py                     # redraw the README GIF (Chrome + Pillow)
python tools/make_banner.py --check               # banner matches site/theme.json
python tools/check_locked.py --base origin/main --labels ""   # locked artifacts
python tools/check_oracle_absence.py .            # no plaintext oracle anywhere
```

Bend, SymbiYosys and the EDA gates need Docker images that are absent on most
machines. Their tests **skip with a recorded reason**; that is not a green suite, and
a change must say so in its summary rather than imply the gates ran.

## Boundaries

- **Never commit oracle plaintext, keys or credentials.** `oracle_sealed/` holds
  ciphertext, a commitment and a public canary only. `.env` is off limits.
- **Never edit a locked artifact** (`locked/LOCKED.json` entries, `tasks/*/props_locked.sv`
  and the laws they pin) without an `amendment` label and a dated record under
  `amendments/`. The guard is `tools/check_locked.py`.
- **Do not edit `docs/releases/`** to make a number agree with a run; a release note
  is a historical record and `tools/check_release_numbers.py` exists to catch the mismatch.
- **`docs/wiki/Decision-Log.md` is append-only history**: new dated entries at the top,
  and a stale claim is annotated with a date, never silently rewritten.
- **Do not weaken a check to make it pass.** No skipped tests, no suppressed contracts,
  no `# noqa`/`type: ignore`/CodeQL suppressions to silence a real finding. Fix the cause,
  or report the failure.
- **Stay inside the repository.** Do not read or modify files outside it, and do not
  add a runtime service: everything here runs offline, and GitHub Pages is static.

## Commits

- One logical change per commit, conventional subject (`fix:`, `feat:`, `docs:`, `chore:`).
- Every commit carries a DCO sign-off (`git commit -s`); CI enforces it.
- No AI co-author trailers or "generated with" footers in this repository.
- Do not merge, tag, publish a release or push to the wiki without the repository
  owner's approval; humans are release approvers and incident adjudicators here.

## How a change lands

The work moves in increments, and every increment is traceable from issue to board to
pull request to merge. In order:

1. **Issue first.** Anything larger than a typo gets an issue from
   `.github/ISSUE_TEMPLATE/`, stating the claim the repository can make afterwards.
2. **One branch per issue**, named `<type>/<short-slug>` (`feat/`, `docs/`, `fix/`,
   `chore/`), cut from `main`. When the work depends on an unmerged pull request,
   cut from that branch and name the base in the pull request; GitHub retargets it
   when the base merges. Never commit to `main`.
3. **Small signed-off commits** on the branch; the `dco` check enforces the sign-off.
   The subject says what changed and why in one line, the body says what was measured
   and what was not.
4. **One pull request per branch**, filled from `.github/PULL_REQUEST_TEMPLATE.md`:
   the summary, the claim, the evidence, the checklist, the merge danger.
5. **The board moves with the work.** Both the issue and the pull request live on the
   bendEDA project board (user project 8, private): Status `Todo`
   when opened, `In Progress` when work starts, `Done` when the pull request merges.
   An item that is not on the board is not in flight, and a pull request whose
   Status stayed `Todo` was never worked on.
6. **Squash-merge** only when the checks are green and the owner approves; delete
   the branch.

Two tokens in `.env` do this, and `.env` is gitignored: `personal_project_token_two`
for the repository and `projects_token` for the board. Never print, echo or commit
either one. The board is a user project (number 8), so the Actions job token cannot
reach it; `python tools/board.py` does, using `projects_token` from `.env` (or
`PROJECTS_TOKEN` in the environment when it is set):

```bash
set -a; . ./.env; set +a
GH_TOKEN="$personal_project_token_two" gh issue create --title "..." --body-file body.md
GH_TOKEN="$personal_project_token_two" gh pr create --base main --fill --label "type: docs"
python tools/board.py set 85 "In Progress"    # add the issue or PR, or move it
python tools/board.py show                     # every item and its Status
```

## Documentation surfaces

One fact, one home. When you change something, update the surface that owns it
(`docs/README.md` has the full table):

| You changed | Update |
|---|---|
| a command, flag or exit code | the CLI tables in `README.md` and `site/index.html`, then `docs/wiki/Running-the-CLI.md` |
| a metric or threshold | `bendeda/metrics/core.py`, then the protocol's §10 table |
| a decision, or a decision reversed | `docs/wiki/Decision-Log.md`, newest first, with what it cost |
| a directory that moved | `docs/wiki/Repository-Map.md` |
| the site's name, tagline or palette | `site/theme.json`, then `python tools/make_banner.py` |
| a demo command or its output | `docs/demos/quickstart.sh` re-capture, then both `tools/make_demo.py` and `tools/make_demo_gif.py` |

The README is the front door, the site is the reference, the wiki is the notice
board, and this file is the workshop manual. Do not copy content between them; link.

## Definition of done

1. The affected tests pass, and any suite that could not run is named in the summary.
2. Hygiene is clean: whitespace, licence headers, relative links, site integrity,
   banner currency, locked files, oracle absence.
3. Every claim you added is traceable to a command you ran or a file you read; no
   invented versions, metrics or badges.
4. Docs are updated in the surface that owns the fact, including `site/theme.json`
   when the identity changes.
5. The commit is signed off and scoped to one change.
6. The work is tracked: an issue exists, the branch is pushed, the pull request
   follows the template, and both the issue and the pull request are on the
   bendEDA project board (user project 8) with a Status that matches reality.
