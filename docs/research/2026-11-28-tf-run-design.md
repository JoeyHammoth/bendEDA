# What `tf run` has to compute

Issue: LA7 (`bendeda tf run`, Phase 1.7). This note is the design, not the
implementation, and was written while `bendeda/cli.py` still routed `tf run` to
`_todo`. Writing the design first is the point of the followup — the metric decides
the harness, and a harness written before the metric is a number looking for a
definition. Steps 1-4 now exist; the status paragraphs at the end record what each
one measured and the limits that carry forward.

## The metric, as specified

> For each translated law `l` with SVA `s_l`: generate `N_tr = 10,000` random traces
> plus traces from mutated models; compute the verdict of `l` on the Bend model and of
> `s_l` on the corresponding cycle-accurate reference trace; `TF_l = agreement
> fraction`; report mean and minimum over laws. Admission thresholds: mean ≥ 0.999 and
> min ≥ 0.99, plus human review of each translation with agreement kappa ≥ 0.8.

(`bend2-agentic-eda-research-design.md` §10.3, LA7 in Appendix I.) Two things in that
sentence are load-bearing and easy to lose: the unit is **the law**, not the run, and
the quantity is **agreement**, not truth. A translation that is too weak and one that
is too strong are the same size of defect here, and both are disagreements.

## Why the unit is the law

A per-pack number ("the SVA agrees with the model 99.7% of the time") hides the case
that matters: eighteen accurate translations and one that never fires because its
antecedent is unreachable. Averaging is exactly the operation that buries it. So the
report is a row per law — exercised, agreed, disagreed, first disagreement — and the
two summaries (mean, min) are computed over rows that were exercised at all.

The witnesses (`FIFO-W-01..03`) are not rows. They are covers, not claims: the
manifest marks them `L-WIT` and gives `translation_reason`, and a cover has no
verdict to agree with. B1 therefore has 19 rows, not 22.

## The three pieces that do not exist yet

### 1. A per-trace verdict on the model, without a prover

Every law in `LAWS.bend` is closed: its free variables are the `for` binders, and a
trace binds all of them. `fifo_f07_pop_full_next_head` quantifies `a` and `b`; a trace
at a full queue supplies both, because they are the model's state at that cycle.
Instantiated, the law is a ground equation, and its verdict is a boolean that the
compiled model can compute.

That distinction has to survive into the CLI. The **checker** proves the symbolic law
once (`ALL PROOFS CHECK`, LA1); the **compiled model** evaluates one instance of it per
trace. Using `bend` 10,000 times per law would be 190,000 checker invocations to answer
a question the checker already answered symbolically, and it would report per-trace
*proof* where there is per-trace *evaluation*. The pinned JS output from `model.mjs` is
the evaluator the trace gate already relies on (L1's vector path, issue #7), and it is
the right one here.

The trust statement that follows: `tf run` shares the compiler with L1. A compiler bug
that mis-executes `step` moves the model's verdict and not the RTL's, so it shows up as
a disagreement — which is the safe direction — but a bug that mis-executes both sides
of a law identically would not. That is why TF is reported beside the checker's proof
of the source, never instead of it.

### 2. A per-trace verdict on the SVA, at assertion granularity

The pack's assertions are immediate assertions in a clocked block — ordinary
`if (...) assert (...)` in the subset the pinned Yosys parses — so an
assertion-enabled Verilator run of `dut.sv` + `props_locked.sv` over the same stimulus
reports which assertion fired at which cycle. That is the RTL-side verdict, one cycle
at a time, with names.

Not SymbiYosys: 10,000 traces would be 10,000 proofs, and a BMC run over free inputs
answers a different question (does a counterexample exist) than a simulation of one
trace (does this trace violate it). The proof stays the gate's job; the simulation is
the metric's.

One simulation per trace carries every assertion at once, so the cost is 10,000
simulations for the whole law set, not 10,000 × 19. The per-law plan then decides
*which* (cycle, assertion) pairs count as that law's verdict — nothing is re-run to
separate the laws.

### 3. A stimulus recipe per law, declared and reviewable

Uniform random stimulus does not exercise this law set evenly. At depth 2 a random op
stream is full about a third of the time, so most laws get sampled; a depth-8 task
would not, and `fifo_f07` needs `level = Full` *and* `pop` alone *and* a distinguishable
`a ≠ b`. A law the stimulus never exercises contributes vacuous agreement — both sides
"hold" because nothing happened — and a vacuous row is the failure this metric exists to
catch.

So each translated law carries a `fidelity_plan` in `laws.manifest.yaml`'s
`translation` map, beside `sva` and `template`:

```yaml
translation:
  sva: p_pop_full_next_head
  template: miter_ref_model_v1
  fidelity_plan:
    level: Full            # the model state class the law's hypothesis names
    ops: [Pop, PushPop]    # the decoded operations it is about
    observe: [dout]        # the output the law's right-hand side constrains
    window: 1              # cycles from the operation to the observation
    distinct: [a, b]       # binders the stimulus must keep apart to be non-vacuous
```

Three constraints on this format, each with a reason:

- **It is declared, not derived.** The map from a law to its assertion is the
  translation; deriving the plan from the assertion would test the translation against
  itself. The plan is a second, smaller statement of what the law is about — which is
  also what makes it reviewable, and what the kappa in the admission rule is applied
  to.
- **It names model state, not RTL signals.** `level: Full` is the model's `Full{}`;
  `abs.yaml` decides that `count_q == D` means Full. A plan written in RTL signal names
  would bake the abstraction map into the plan and stop being independent of the
  translation it is checking.
- **`distinct` exists because an equality can be satisfied by coincidence.** `dout ==
  second_d` holds trivially when both are zero; `fifo_f07` is only exercised when the
  trace keeps `a ≠ b`. This is the same defect the corpus found in the locked pack
  (two variants passed it because the ordering law read the design's own register), one
  layer down.

`bendeda law translate` is the command that emits the plan (§9's CLI table says so:
"emit TF test plan"); `tf run` consumes it. Until `law translate` exists, `tf run` has
nothing to read that it did not invent.

## What the report says, and what it must refuse to say

```json
{
  "task": "B1_fifo",
  "traces": 10000,
  "seed": 20261128,
  "laws": [
    {"id": "FIFO-F-07", "sva": "p_pop_full_next_head",
     "exercised": 3012, "agreed": 3012, "disagreed": 0, "tf": 1.0},
    {"id": "FIFO-F-10", "sva": "p_pushpop_full_head",
     "exercised": 0, "agreed": 0, "disagreed": 0, "tf": null,
     "note": "the plan's stimulus never reached Full with a push/pop pair"}
  ],
  "tf_mean": null,
  "tf_min": null,
  "exit": 1
}
```

- `tf` is `null`, not `1.0`, when `exercised` is 0, and a `null` row makes the run's
  verdict a failure rather than a pass on the rows that did run. A metric that divides
  by zero and calls the quotient perfect is the stub's failure mode with arithmetic.
- A disagreement is reported with the trace id and the cycle, so it can be replayed
  with `bendeda`'s existing determinism: same seed, same trace, same two verdicts.
- The exit codes follow the gate convention already in place: 0 thresholds met, 1 below
  threshold (a finding about the package), 3 nothing measured. This note is what the
  implementation has to satisfy to exit 0.

## What this does not measure

- **Unreachable cells.** A translation that omits `PushPop` entirely, and a plan that
  never asks for `PushPop`, agree perfectly on every trace both are given. `tf run`
  cannot see the hole; the plan's review is what closes it. This is why the admission
  rule pairs the numeric thresholds with a human kappa: TF bounds the translation's
  behaviour where it was exercised.
- **Mutated-model traces.** The definition includes them. They need the mutant model
  compiled and its verdicts computed — the mutation report already exists
  (`bendeda law mutate`), the compiled mutant does not. First implementation can run
  random traces only and say so in the report rather than silently claim the full
  definition.
- **Multi-cycle laws.** `bv/OPEN.md` defers the FSM helpers `step`, `run` and
  `trace_equal` to Phase 1 (tracked under BendBV, #8) because Bend 2.0.40 has no
  polymorphic fold usable across state types. Every B1 law is one-step, so the plan's
  `window` is `1` throughout and a `run`-based law (`L-LIVE-k`, `L-PROT`) cannot yet be
  stated, let alone translated. The plan format carries `window` from day one so that
  the first multi-cycle law does not need a format change.
- **Vacuity of the RTL side.** Whether an assertion's antecedent is reachable under the
  assumptions is VR, a separate metric in §10.3. `tf run` reports `exercised` on the
  *model* side; conflating the two would let an unreachable assertion pass as
  untested-but-fine.

## Order of work

1. `laws.manifest.yaml` gains `translation.fidelity_plan` for B1's 19 transferable
   laws, and lint L011 checks its shape (known level, operation and signal vocabulary,
   non-empty `ops` and `observe`, `window ≥ 1`). This is documentation plus one rule, and
   it can land before any simulator runs.
2. A per-trace model evaluator: one `model.mjs` compile, N evaluations, a row per
   (law, trace) with the verdict and the binders it used. Testable without Docker.
3. An assertion-observing bench over the pack: Verilator with assertions enabled,
   reporting `(assertion, cycle)` pairs for one trace. Testable against the corpus — the
   known-bad variants must fire the assertion the corpus already names.
4. `tf run` joins the two and reports. The first real number it can produce is B1's,
   and the corpus's ten behaviourally broken entries are the negative control: a TF of
   1.0 on an entry the pack rejects is a defect in the plan, not a faithful translation.

Steps 1 and 2 do not need Verilator or Docker; step 3 does. That split is deliberate:
the metric's definition should be pinned and lintable before a container is involved, so
that a disagreement found later is about a translation and not about a build.

**Status (2026-11-28).** Steps 1 and 2 are in. Step 1:
`tasks/seq/B1_fifo/laws.manifest.yaml` declares a `fidelity_plan` for all 19 translated
laws, and L011 validates the shape of any plan a package declares (it does not require
one yet, because nothing reads a plan and the corpora carry copies of the manifest).

Step 2: `bendeda/tf.py` renders one judge per law from the law's own claim, compiles the
module once, and evaluates it per cycle through `tools/law_eval.mjs`. The plan gates the
rows, so an invariant is checked at every cycle while `fifo_f04` is checked only on `Full`
with a push (287 of 8,000 cycles in the recorded run). Against the reference model every
law is exercised and none disagrees; a model whose pop-from-full returns the design's head
instead of the second element is caught by FIFO-F-07 and by no other law. FIFO-F-11 is
evaluated on every pre-state, because `reset` is a model function and not a trace
operation; the RTL side will need `rst_n` actually asserted to observe it (step 3).

Steps 1 and 2 produce no TF number, because a number computed from one side is agreement
with itself.

**Step 3 (2026-11-28).** `bendeda/tf_rtl.py` compiles the pack with Verilator's
`--assert -DFORMAL` in the pinned `oss-cad` image and runs one trace per process,
reporting the assertion Verilator names and the cycle the pack judged. Against the
corpus: `as_shipped` is clean over an eight-cycle trace, `m01_pop_keeps_count` fires
`p_pop_full_count` at trace cycle 2, and `v06_lifo_shift` fires
`p_pop_full_next_head` at cycle 2 — the assertions the corpus already names, read
from the simulator's own message rather than from a second statement of the pack.
`tests/test_tf_rtl.py` holds that, and its Docker-backed test skips with the reason
where the image is absent.

Two limits carry into step 4. A failed assertion stops the simulation, so a trace
yields at most its first `(assertion, cycle)` pair; separate processes keep each
trace's first failure its own. And `p_reset_empty` needs `rst_n` asserted mid-run,
which the trace alphabet does not yet produce, so FIFO-F-11 would be an unexercised
row — a `null`, not agreement — until a reset is part of the stimulus.

**Step 4 (2026-12-06).** `bendeda/tf_run.py` joins the two sides: one row per law,
`tf = agreed / comparable`, where a comparable instance is a (law, trace, cycle) both
sides observed. A failed assertion stops the simulation, so cycles after it are
excluded for the other laws rather than counted as agreement; at the failing cycle
only the assertion that fired is observable, so another law there is excluded too. An
assertion that fires where the plan does not name the law is reported as `unplanned`
and fails the run rather than being averaged in: on the reference design that is a
plan or translation defect, on a broken design it can be the design diverging from
the model upstream.

`Reset` is now in the trace alphabet on both sides — the driver applies the model's
`reset`, and the bench drives `rst_n` from one extra stimulus bit after the declared
ports — so FIFO-F-11 is exercised: 17 comparable cycles in a 40-trace run, all
agreeing on the reference. The invariant plans name `Reset` too, because an invariant
is about every state, and without it those rows would silently drop the reset cycles.

The corpus's `m01_pop_keeps_count` is the negative control: over 40 traces of 8 cycles
FIFO-F-06 has 10 disagreements in 12 comparable cycles (`tf = 0.167`), the run's mean
is 0.898 and it exits 1; the reference exits 0 on every law it exercises. FIFO-F-16's
`unplanned` firing in that run is the mutant's state, not the reference's, having
diverged before the cycle the plan names.

The command now performs the 10,000-trace admission run by default. A batch is one
container per `--batch` traces (default 512), and every trace inside it is still its
own simulator process, so a failed assertion stops only its trace and the cycle is
attributed as before. Two costs made the earlier 200-trace default: container starts,
and every process reading the whole run's stimulus through a bind mount. A batch
copies the built binary inside the container, gives each trace its own eight-word
stimulus file, and copies the results back once, which takes a simulation from about
0.45 s to about 0.01 s.

Measured on the reference: 10,000 traces x 8 cycles, seed 20261128, all 19 laws
exercised, 343,068 comparable law-cycles, no disagreement and no unplanned firing;
mean 1.0000, min 1.0000, exit 0.

**Mutated-model traces (2026-12-06).** The compiled mutant now exists
(`mutant/m01_pop_keeps_count/dut.sv`), so the other half of the definition is
measurable. Over 500 traces x 8 cycles, seed 20261128, the run exits 1 with mean
0.9141 and min 0.1791: FIFO-F-06 has 24 agreed and 110 disagreed in 134 comparable
cycles (`tf = 0.179`), FIFO-F-16 has 18 agreed and 77 disagreed in 95 (`tf = 0.189`),
and the other 17 laws are 1.0000 on every comparable cycle. That is the shape the
mutation predicts — a pop from full keeps the occupancy at depth, so only the two
laws about the full/pop count see it — and it shows both sides of a useful gate:
the two count laws fail, the rest do not fire on a defect outside their claim.

Both mutant rows also report unplanned firings (11 and 10). On the mutant that is
the design diverging from the model upstream of the cycle the plan names, not a
translation defect; the run reports it and cannot yet tell the two apart from the
trace alone. The 500-trace run was a cost-driven substitute; the admission-scale
control is below.

**The 10,000-trace mutant control, measured (2026-12-06).** A first attempt with
`--traces 10000 --batch 250` on this Windows host was stopped before it wrote a
report: the cost was file I/O, not simulation, because ten stimulus or result copies
through the Docker Desktop bind mount took 1.58 s (about 0.16 s per file) while ten
8-cycle simulator processes took 0.025 s in total. On a native Linux filesystem the
control finished in minutes with `--batch 512`, and it now reads: 10,000 traces x 8 cycles, seed 20261128, 19/19 laws exercised, 274,236
comparable law-cycles, mean 0.9107, min 0.1512, exit 1. FIFO-F-06 has 384 agreed and
2,156 disagreed in 2,540 comparable cycles (`tf = 0.1512`, 310 unplanned);
FIFO-F-16 has 289 agreed and 1,619 disagreed in 1,908 (`tf = 0.1515`, 209
unplanned); the other 17 laws are 1.0000 on every comparable cycle. That is the same
shape as the 500-trace run, at the size the definition specifies: two count laws
fail, the rest do not fire on a defect outside their claim.

The run used `bendeda/oss-cad:2026-11-20` at
`sha256:b913eeab1feee5edeb74fc88c52d46d49dee2c67a6c2a7dae27c43e4b20b615b` (the digest
recorded in its report). The control is exit 1 by design — a green gate on this mutant
would be the defect — so it was executed once for the record rather than added to the
per-pull-request CI jobs.

**Both controls in one job (2026-12-06).** The mutant control above and the reference
10,000-trace run before it were recorded on different hosts, so their reports cite
different `image_id`s: the pair shared a command and a seed, not a toolchain. The
`tf-control` workflow builds the pinned suite image once, runs both halves against it,
and hands the two reports to `tools/compare_tf_controls.py`, which refuses the pair
unless task, traces, seed, cycles and image agree, then checks that the two controls
have the opposite shapes they are supposed to have. Measured in one `ubuntu-latest`
job, 10,000 traces x 8 cycles, seed 20261128, image
`sha256:1002428704...` (the digest both reports record): the reference exits 0 with mean
1.0000 and min 1.0000 over 343,068 comparable law-cycles, the mutant exits 1 with mean
0.9107 and min 0.1512 over 274,236, and the comparison's verdict is `expected` with no
problems. The mutant's numbers are identical to the run above, measured in a different
build of the same image — the metric is deterministic in seed and trace count, which is
what makes the pair comparable at all.

The workflow is `workflow_dispatch`-only, because the mutant exits 1 by design and a
required per-pull-request check would either block every merge or lie about the run.
The first record was triggered from a throwaway branch that added a `push` filter,
because the web interface offers dispatch only for a workflow on the default branch;
that branch was deleted afterwards. The REST endpoint is not so restricted: dispatching
`{"ref": "agent/eda-gates-dual-home"}` against workflow `442942971` started run
`47648839883` at `7938a9b` before the merge, and it finished green in about four and a
half minutes with the identical numbers — reference mean and min 1.0000 over 343,068
comparable law-cycles, mutant mean 0.9107 and min 0.1512 over 274,236, FIFO-F-06 at
0.1512 and FIFO-F-16 at 0.1515, verdict `expected` — on a freshly built image at
`sha256:ec024ea6...`. The numbers survive a different build of the image, so the pair
measures the design and not the container.

The two reports and the comparison document of the first run are attached to the draft
release `evidence/tf-controls-2026-12-06`; publishing it is the repository owner's call,
not the agent's. The record itself is run `47646257359`
(<https://github.com/JoeyHammoth/bendEDA/actions/runs/47646257359>) and its dispatched
rerun `47648839883`
(<https://github.com/JoeyHammoth/bendEDA/actions/runs/47648839883>).

A third dispatch, `47656309985`
(<https://github.com/JoeyHammoth/bendEDA/actions/runs/47656309985>), is the first whose
reports carry `image_archive`: 10,000 traces x 8 cycles against
`bendeda/oss-cad:2026-11-20@sha256:c528b321...`, which records
`oss-cad-suite-linux-x64-20261120.tgz` at `6e200a57...` — the digest
`docker/versions.lock` pins. Reference 1.0000/1.0000, mutant 0.9107/0.1512, verdict
`expected` with no problems: the marker names the inputs and leaves the metric where it
was.

**Why two builds' `image_id`s differ (2026-12-06).** A report's `image_id` is
`docker image inspect --format '{{.Id}}'`, not a digest of the filesystem. Measured on
the development host (Docker 29.9.3, containerd snapshotter), a bare
`FROM debian:bookworm-slim` built twice seconds apart produced two ids (`4e8f6f07...`
and `6bab256a...`) over an identical layer set and an identical config: the id also
covers the build's own identity, so it cannot match across builds. The suite's toolchain
base was not reproducible either — the paragraph below records what changed on
2026-12-07 — so two `--no-cache` builds of `docker/Dockerfile.oss-cad-base` minutes
apart disagreed at layer 1, the `apt-get install` layer (`40105453...` against
`a1a2e05d...`, image sizes 516,260,756 and 516,260,842 bytes), because the installed
files carried the install time as their mtime. The suite image was built `FROM` that
base in every job, so its layers moved with it; the four ids the recorded runs cite
(`41aa2359...`, `b913eeab...`, `1002428704...`, `ec024ea6...`) are four builds of one
Dockerfile.

That is why the comparison treats `image_id` as a within-job binding and nothing more:
both halves share one build, so a mismatch there means the pair is not an experiment,
while across builds the tie is the seed, the trace count and the metric. The mutant's
numbers have now repeated across three builds (mean 0.9107, min 0.1512) and the
reference has returned 1.0000/1.0000 in all three.

**What a report names instead (2026-12-07).** An id that cannot survive a rebuild is the
wrong fact to cite, so the report now carries a second one that can: `image_archive`,
the archive name and sha256 that `docker/Dockerfile.oss-cad` writes into the image and
`tf run` reads back out of it with `docker run --entrypoint cat`. Two builds of one
Dockerfile now agree on the archive and disagree on the id, which is what "the same
simulator" should have meant; `tools/compare_tf_controls.py` refuses a pair whose
`image_archive` differs, and an image built before the marker reports `null` rather than
repeating the repository's pin as if the image had confirmed it.

The toolchain base is reproducible as well. Pinned by Debian digest and with every mtime
newer than `SOURCE_DATE_EPOCH` normalised — apt's logs and `ldconfig`'s aux-cache
removed for the same reason — two `--no-cache` builds two minutes apart produced
identical layers (`sha256:60622903...`, `sha256:614f4a96...`), identical config and the
same 518,079,933-byte size. Their ids still differ (`0a8a9cf5...`, `d98e8ecc...`)
because the id covers the build's creation time; `docs/offline-builds.md` records the
measurement and the one file that used to differ inside the layer. Two more builds of those
layers, from a fresh apt fetch the same day, read 518,079,933 again, and one other build
read 518,084,029 — so `size` is not a content digest: it tracks the config, and the figure
is printed rather than compared.

**The suite image's layers, measured (2026-12-07).** As the Dockerfile was first written
the suite image's own layer was neither measured nor reproducible. One `--no-cache` build
produced seven layers — the base's two (`sha256:60622903...`, `sha256:ddb4aa62...`), then
the suite's own `sha256:0959f2fd...`, `sha256:b8222f3a...`, `sha256:9989e108...`,
`sha256:04d816ed...` and the empty diff, with config `sha256:e2c3987c...` and 7,254,825,958
bytes — and four attempts to export a second 7.2 GB image stalled at `exporting layers`
with the builder idle, the last of them to an OCI layout rather than the image store, so
the store was not the cause. A cheaper experiment answered the layer question without that
export: two builds of a Dockerfile whose only step is `COPY docker/archives/` differ at
that layer (`sha256:32c1c1b8...`/`sha256:45f9da10...`), and the two tars differ only in the
mtimes of the directories Docker creates. A `COPY` is therefore a layer no later step can
normalise, so the archive is now bind-mounted and the extraction, the tool checks and the
mtime rewrite share one `RUN`. The suite built twice over one fresh base then gave one
list — `sha256:60622903...`, `sha256:614f4a96...`, `sha256:b2843921...`, `sha256:aca937f8...`,
`sha256:5f70bf18...` (empty) at 3,873,853,706 bytes — which is what `docker/layers.lock`
records, with the two base layers exempted by `base_layers: 2` because a base rebuilt from
Debian's archive moves them. The cross-build tie a report cites is the archive digest, a
property of the inputs; the layer list is what a rebuild promises, and it is now measured
rather than argued.

### Reproducing the 10,000-trace mutant control

The same pair is what the `tf-control` workflow runs on demand: dispatch it, and the
job builds the image, runs both halves in it, compares them, and uploads the three
documents as artifacts — no local filesystem copy of the suite required. Run it locally
from a checkout whose workspace lives on a native Linux filesystem (not a bind-mounted
Windows directory, which is where the 0.16 s-per-file cost came from):

```bash
python tools/fetch_bend.py
# Bun 1.4.5 on PATH, and the pinned sources fetched above:
export BENDEDA_BUN=bun
export BENDEDA_BEND_CLI=.bend-cache/bend-2.0.40/bend2/main.ts

python -m bendeda tf run tasks/seq/B1_fifo \
  --dut experiments/corpus/b1_fifo_rtl/mutant/m01_pop_keeps_count/dut.sv \
  --spec experiments/corpus/b1_fifo_rtl/submission/dut.json \
  --traces 10000 --batch 512 \
  --out .bend-cache/tf_mutant_10000.json
```

The measured result is the control above: exit 1, mean 0.9107, min 0.1512, with
FIFO-F-06 and FIFO-F-16 below 0.2 and the other 17 laws at 1.0000. A run on a
bind-mounted Windows workspace reproduces the same verdicts, but the result copy costs
about 0.16 s per file there, which is why this command belongs on a native filesystem.
