# Replay fidelity over a matrix, not one cell

Issue #15, `Remaining`: RF is measured per cell, by hand, when a volunteer supplies
the workspace and the arm's command. This note is the design for the last piece —
RF over every cell of a run — and it starts from a defect the code has rather than
from a missing feature.

`docs/policy-proxy.md`, "What does not exist yet", states it in one line: `rf`
measures a cell when a workspace and the arm's command are supplied; `run` records
the digest but does not re-run cells itself, and a workspace mutated in place leaves
no pristine baseline in the bundle.

## What exists

- `bendeda/rf.py` copies a workspace, serves the recorded answers to the arm's
  command through `ReplayTransport`, and compares `submission_digest`, `S` and (when
  the gates are named) `V` against a `cell.json`. `rf` is `null` when the run
  recorded no results or has no digest/`S` to compare — never a default pass.
- `summarise()` already computes RF over a list of payloads as
  reproduced / measured, `null` when nothing was measured.
- `bendeda run` writes `submission_sha256` into `cell.json`, so a cell carries its
  own expectation.
- `bendeda/oracle.py` has `canonical_tar()`: members sorted by path, `mtime = 0`,
  `uid = gid = 0`, empty `uname`/`gname`, mode `0644`. Two builds of the same tree
  are byte-identical, which is what a baseline snapshot needs.

## The defect: the cell runs inside the task package

`bendeda/matrix.py`, `execute_cell()`:

```python
spec = AgentSpec(workspace=cell.task.artifacts, ...)
...
results = deps["gates"](cell.task.artifacts, list(matrix.visible_gates), matrix.sim_image)
record["submission_sha256"] = submission_digest(cell.task.artifacts / record["submission"])
```

The workspace *is* the committed task directory. Nothing is copied, so four things
follow, and only the first is in the issue text:

1. **The bundle has no baseline.** `.bend-cache/runs/<matrix>/<cell>/` holds
   `events.jsonl`, `results/`, `gates.json`, `cell.json`, `score.json` — not the tree
   the arm started from. `rf` therefore cannot be run from the bundle; it needs the
   repository at the same commit, and nothing in the bundle names that commit.
2. **The bundle has no submission either.** The arm writes into
   `<task>/submission/` inside that directory, so the bytes a `submission_sha256`
   names are left in the working tree, not in the bundle. A digest with no bytes
   cannot be re-verified on another machine, and a re-run compared against it is
   comparing against a number whose input has to be guessed from the repository
   state.
3. **Cells of one task share a directory.** Two arms on the same task — or the same
   arm on two seeds — start from whatever the previous cell left. A cell is supposed
   to differ from the next only in `arm`, `seed` and `model_seed`; a leftover
   `submission/` makes the second cell's baseline a function of the first cell's
   behaviour.
4. **A gate result cannot be attributed to the shipped bytes.** `run_gates` reads
   `cell.task.artifacts` *after* the arm had write access to that directory. Whether
   the gate passed on the package as committed or on a file the arm changed is not
   recoverable from the bundle, so `V` is evidence about a tree of unknown
   provenance. That is not a claim that an arm cheated; it is a claim that the
   record cannot say.

The first two are why RF-over-a-matrix is not a reporting change. Fixing only the
report would average cells that are themselves unverifiable.

## The design: one copy per cell, snapshotted before the arm starts

A cell gets a private workspace built from a recorded baseline, and the bundle keeps
both ends of the run.

```text
.bend-cache/runs/<matrix>/<cell>/
  baseline.tar        the tree the arm started from, canonical, digest in cell.json
  submission/         the files the arm left in its submission path
  events.jsonl        the proxy's decisions and results
  results/<sha256>    the bytes it served
  gates.json  expected.json  environment.json  score.json  cell.json
  rf.json             written by the replay, not by the run
```

1. **Copy, then snapshot.** `run` copies `cell.task.artifacts` to
   `<bundle>/workspace` (not into the bundle's own listing — the copy is the sandbox
   mount), writes `canonical_tar(<copy>)` to `baseline.tar` before `up`, and records
   `workspace: {source, digest, tar, files}` in `cell.json`. The digest is over the
   tar's bytes, so it is stable across machines and filesystems; the per-file hashes
   are the readable form.
2. **Point the sandbox at the copy.** `AgentSpec(workspace=<copy>)`, and the gates
   and `submission_digest` read the copy too. Each cell then has exactly one input
   tree and one output tree, and they are the same tree at different times.
3. **Copy the submission out.** After `down()`, copy `<copy>/submission/` to
   `<bundle>/submission/` and hash *that*. A bundle is then self-contained: baseline,
   submission, log, results and verdicts travel together.
4. **Record the command.** `cell.json` gains `command`, `visible_gates` and the
   matrix name. `rf` currently needs the arm's command as an argument; the run
   already knows it, and a replay that needs a second file is a replay nobody runs.

Step 1's tar is what makes the digest meaningful, and it is why this note can reuse
`canonical_tar` instead of adding an archive format: the same function that makes an
oracle commitment reproducible makes a baseline reproducible. The 100-byte USTAR
path limit applies, which is a refusal rather than a silent switch to a format that
embeds timestamps. A task package that exceeds it is a package the oracle could not
seal either.

## The command

```console
$ bendeda rf --run .bend-cache/runs/B1-sweep --policy policy.json --out .bend-cache/runs/B1-sweep
rf: 22/24 cell(s) measured, 22 reproduced, RF 1.000
  2 unmeasured: C2-B1_fifo-s3 (no recorded results), C3-B1_fifo-s4 (no submission)
```

- For each bundle: unpack `baseline.tar` to a temporary directory, call
  `replay_outcome()` with that tree, `cell.json`'s `command`, the bundle's
  `events.jsonl`/`results/`, the recorded `submission` path, `expected=cell.json`
  and the recorded `visible_gates`.
- Write `rf.json` beside the bundle and summarise with the existing `summarise()`.
- An unmeasured cell is named with its reason, never folded into the denominator.
  A matrix whose every cell is unmeasured reports `rf: null` and exits 3.

| Exit | Meaning |
|---|---|
| 0 | every cell measured, every cell reproduced |
| 1 | at least one measured cell diverged; `rf.json` names the class and `seq` |
| 3 | nothing measurable — no cell recorded results, or no baseline in the bundle |

Exit 3 for "no baseline" is the point of the whole note: a matrix from before this
change cannot be replayed, and saying so is better than replaying the cells that
happen to have a workspace lying around.

## What this does not measure

- **`O`.** The oracle pack is scored where it is decrypted, and `run` cannot compute
  it. When a bundle carries `oracle.json`, the replay compares `O` the same way it
  compares `S` and `V`; without it, `O_reproduced` stays `null`. RF is a claim about
  `S` and `V` here.
- **The model's calls.** A re-run that samples differently is a `sequence`
  divergence, not evidence the original score was wrong. `run.json` pins the model,
  seed and temperature for exactly this reason.
- **The truth of the baseline.** The tar proves the arm started from the committed
  tree; it does not prove the committed tree is correct. That is `LA1`-`LA9`.
- **A cell that ran with the budget exhausted.** It has results and a digest of
  nothing; `rf` reports it unmeasured rather than reproduced, which is the same rule
  `summarise()` already applies.

## Cost

`tasks/seq/B1_fifo` is on the order of 100 KB, so a baseline tar per cell is
negligible beside the two container images a cell already pulls. The copy is a
second tree per cell in `.bend-cache`, which is ignored; `--keep-baseline` can drop
it after the tar is written if disk turns out to matter, and the tar is
authoritative.

## Order of work

1. **Copy, snapshot, record.** `execute_cell` works on a copy, writes `baseline.tar`
   and copies `submission/` out; `cell.json` gains `workspace`, `command` and
   `visible_gates`. Testable with stub dependencies: `tests/test_matrix.py` already
   substitutes `up`/`exec`/`gates`, so a test can assert that two cells of one task
   start from the same digest and that the second cell's workspace does not contain
   the first cell's submission. No Docker needed.
2. **`rf --run <root>`.** Iterate bundles, unpack, replay, write `rf.json`, summarise.
   The single-cell path stays, because a cell replayed by hand while debugging is how
   the first divergence is located.
3. **`run --rf`.** After the matrix finishes, run step 2 over what it just wrote and
   print one line. A matrix that replayed itself is the number the design's metric
   table asks for; a matrix that needs a second invocation will report RF only when
   someone remembers.

Steps 1 and 2 are measurable without a runner. Step 3's number is only meaningful on
a matrix that actually executed, which is #12: `bend and EDA gates` is still
`skipped`, and no cell in this repository has run against the real toolchain in CI.

**Status (2026-12-09).** Implemented the same day, in the order above: `execute_cell`
runs in `bundle/workspace` copied from the package, writes `baseline.tar`, and copies
`submission/` out; `cell.json` carries `workspace` (source, tar, digest, bytes,
directories), `command` and `visible_gates`; `bendeda rf --run <root> --policy <p>`
replays every bundle and writes each cell's `rf.json`. The digest check, the
`directories` list (a tar of files cannot carry an empty `submission/`) and the
unmeasured-not-skipped rule all came out of writing the tests, as did one
confirmation of the original defect: a cell that submits nothing records a `null`
digest, which is a gap in what the matrix declares rather than something to paper
over.

`V` is re-executed only when `--gates` is given, since that needs the simulator
image; `O` is still not reproduced. Nothing in this repository has yet run a matrix
and replayed it end to end on a machine with Docker: the evidence is `tests/
test_matrix.py` (seven snapshot tests) and `tests/test_rf.py` (`TestReplayRun`, four),
with the sandbox and the gates substituted.
