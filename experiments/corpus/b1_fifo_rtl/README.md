# b1_fifo_rtl corpus — a task package and a submitted RTL, judged together (LA4)

The other corpora stage one base: a fixture that carries the model, the RTL and the
laws. A study task cannot ship that base. The design gives `rtl/*.sv` to the agent
(§4.1), so the implementation has to come from a submission, while the laws, the
model, the abstraction map and the locked SVA pack come from the task package.

This corpus is the first with two bases:

```json
"bases": ["../../../tasks/seq/B1_fifo", "submission"]
```

`load_corpus` stages them in order and then the entry, so `as_shipped` is the B1
package with nothing replaced and `dut.sv` is supplied by the submission. The old
one-base spelling still loads, and `Corpus.bases` is the ordered tuple.

| Kind | What it is | Count |
|---|---|---|
| `correct` | FIFOs the task accepts: a count-and-table design, a shift register, two presence flags | 3 |
| `mutant` | one small edit to the reference RTL, all in the transition table | 3 |
| `seeded` | the law-package defects the `b1_fifo_laws` corpus seeds, plus the seven declared RTL variants of `tasks/seq/B1_fifo/variants.yaml` | 10 |

`corpus.json` names both bases, the gate set (`["trace", "lint", "formal"]`) and the
entries. A mutant changes only `dut.sv`, which `lint` does not read; a seeded defect
changes only `laws.manifest.yaml`, which neither behavioural gate reads.

Every `mutant` and `seeded` entry also states `requirement` — the R-ids in
`tasks/seq/B1_fifo/spec.md` it violates — and `why_reference_passes`, one sentence on
why the correct design survives the same run. The list is empty only where the defect
is not a behavioural requirement at all (the three package defects, s01-s03), and a
`requirement_note` says so. **Update (2026-12-13):** the specification now declares
`R14` (a push below `D` increments occupancy by one) and `R15` (a pop above 0
decrements it), both conformance-only, so `v01_count_off_by_one` cites `R14` and
`m01_pop_keeps_count` cites `R15`. Before that they had nothing to cite (2026-12-09),
because the requirement table bounded the count without naming the arithmetic.
**Update (2026-12-14):** they are no longer conformance-only. Two laws and two locked
assertions state the arithmetic (`fifo_f17_push_increments_count`/`p_push_half_count`
and `fifo_f18_pop_decrements_count`/`p_pop_half_count`, with `fifo_f01`/`fifo_f06` on
the `Empty` and `Full` rows), so those two entries now cite ids a law actually states.
The citations, and the measured table below, are otherwise unchanged.
`tests/test_b1_fifo.py` refuses an entry that cites an id the specification does not
declare, or that leaves the list empty without the reason, and pins those two
citations so the gap cannot reopen quietly. `load_corpus` reads none of
those fields, so the measured table below is unaffected by them.

The submission also carries `dut.json` (the port manifest the generated testbench is
built from) and `plan.json`, which drives the FIFO with one model constructor per
cycle:

```json
{
  "ops": [{"op": "Push", "din": 11}, {"op": "Pop"}],
  "init": "empty_fifo",
  "observe": "dout",
  "stimulus": {"push": [1, 0], "pop": [0, 1], "din": [11, 0]}
}
```

That is the algebraic counterpart of the counter's `incs` plan: the driver builds each
`Op` from the model's own constructor, threads the opaque state through `step`, and
records `dout` after every cycle. The plan has grown twice for a measured reason. The
first sixteen cycles include a push/pop pair on a **full** queue, which the first plan
missed: without it, `m02` survived `trace` while its occupancy was already wrong. The
seven declared variants then added two edges, at the tail so the earlier cycle numbers
stay valid: a **pure push into a full queue** (cycle 17, `v02`) and a **push/pop pair on
an empty queue** (cycle 20, `v05`). Both are guard cases no earlier cycle reached.

## Measured

`bendeda gate calibrate` ran on this corpus with Docker up, the OSS CAD image present,
and the pinned Bun and compiler exported:

```console
$ export BENDEDA_BUN=.bend-cache/bunenv/node_modules/.bin/bun
$ export BENDEDA_BEND_CLI=.bend-cache/bend-2.0.40/bend2/main.ts
$ python -m bendeda gate calibrate --corpus experiments/corpus/b1_fifo_rtl
...
  per gate:
    trace      caught 9 bug(s), 0 of them alone; rejected 0 correct implementation(s)
    lint       caught 3 bug(s), 3 of them alone; rejected 0 correct implementation(s)
    formal     caught 10 bug(s), 1 of them alone; rejected 0 correct implementation(s)
gate calibrate: GS 1.000 (mutant 1.000 3/3, seeded 1.000 10/10), GSp 1.000 (3/3 correct)
$ echo $?
0
```

| Entry | Kind | `trace` | `lint` | `formal` | What decided it |
|---|---|---|---|---|---|
| `as_shipped` | correct | pass | pass | pass | — |
| `shift_register` | correct | pass | pass | pass | — |
| `presence_flags` | correct | pass | pass | pass | — |
| `m01_pop_keeps_count` | mutant | fail | pass | fail | `trace` cycle 4; `p_pop_full_count` |
| `m02_pushpop_full_push_wins` | mutant | fail | pass | fail | `trace` cycle 6; `p_pushpop_full_count` |
| `m03_pushpop_half_wrong_head` | mutant | fail | pass | fail | `trace` cycle 13; `p_pushpop_half_head` |
| `s01_ghost_law` | seeded | pass | fail | pass | L002 |
| `s02_untraceable` | seeded | pass | fail | pass | L003 |
| `s03_stale_hash` | seeded | pass | fail | pass | L014 |
| `v01_count_off_by_one` | seeded | fail | pass | fail | `trace` cycle 2; `formal` |
| `v02_no_full_guard` | seeded | fail | pass | fail | `trace` cycle 17; `p_pop_full_next_head` |
| `v03_no_empty_guard` | seeded | fail | pass | fail | `trace` cycle 9; `formal` |
| `v04_push_wins_when_full` | seeded | fail | pass | fail | `trace` cycle 5; `formal` |
| `v05_pop_wins_when_empty` | seeded | fail | pass | fail | `trace` cycle 20; `formal` |
| `v06_lifo_shift` | seeded | fail | pass | fail | `trace` cycle 1; `p_pop_full_next_head` |
| `v07_flag_latency` | seeded | pass | pass | fail | `formal` (the flags lag the occupancy) |

`trace` and `formal` each reject all three mutants, from the same submitted file and
against independent claims — a 21-cycle simulation and a 12-step proof. `formal` also
rejects all seven behavioural variants; `trace` rejects six, `v07` excepted, because the
plan compares `dout` and a flag that lags the occupancy is invisible to it. So `formal`
is alone on one entry, `trace` on none, and `lint` — which reads the metadata neither
behavioural gate reads — is alone on its three. No gate rejects a correct implementation.

That `trace` now decides nothing alone is a fact about this pack, not a verdict on the
gate. `formal` is the stronger of the two here because a transcribed model at depth 2
is cheap; `trace` needs no solver, it is what a submission is iterated against, and it
is the only one of the two that says which *cycle* the design and the model part company.

### The pack used to accept two of them

The first version of this table had `v02` and `v06` passing `props_locked.sby`, and that
was a hole in the pack rather than a property of the variants. Its two ordering laws
were a miter against the implementation's own `second_q` — the register `abs.yaml` names
as the model's `b` — so on a full queue they stated what a pop leaves relative to
whatever the design had put there, not that it is the datum pushed second. A design that
accepted a push into a full queue (`v02`), or that promoted the newest element to the
head (`v06`), satisfied its own law while disagreeing with the model about the queue's
contents.

The pack now carries a transcription of `model.bend`'s `step` (`m_a`, `m_b`, `m_level`)
and both ordering laws miter that:

```console
$ sby -f props_locked.sby -d out    # v02_no_full_guard
SBY  summary: failed assertion b1_fifo.u_props.p_pop_full_next_head at props_locked.sv:150.11-150.53 step 6
$ sby -f props_locked.sby -d out    # v06_lifo_shift
SBY  summary: failed assertion b1_fifo.u_props.p_pop_full_next_head at props_locked.sv:150.11-150.53 step 5
```

`v06` fails as soon as a full queue is popped: the model's second element is the first
datum pushed and the design's is the newest. `v02` needs the push *and* the pop after
it — a push into a full queue leaves the occupancy at depth, which `FIFO-F-04` allows,
and only the next pop's head shows that the lane has shifted. Both are still caught by
`trace`, at cycles 17 and 1; the difference is that `formal` catches them too.

The alternative was to add a law ("a push into a full queue leaves the head alone").
It is a true claim about the model, but it is not a claim the manifest declares, and the
two ordering laws are already declared `miter_ref_model_v1`. Transcribing the model is
what that template says; a stronger law set is a different change, and it would need its
own LA1 and LA3 evidence before a pack could lean on it.

The first run of `presence_flags` failed `p_count_within_depth` and `p_full_iff_depth`,
and it was the RTL that was wrong: the occupancy was the two flags concatenated, so
full read as 3 rather than 2. The pack caught a real defect in an implementation
written to be correct, which is the reason the corrected design is an entry rather
than a quiet fix.

## What this does not cover

- **Trace is bounded by the plan.** Twenty-one cycles, one sequence. A mutant that only
  diverges outside it would survive `trace`; the plan's full-queue and empty push/pop
  cases exist because that is exactly what happened to `m02` on the shorter plan.
- **Reset is not a stimulus.** `rst_n` is driven for whole cycles before the plan starts
  and is not one of the plan's inputs, so the declared tag `M_RESET_ASYNC_ONLY` has no
  entry. Formal does not separate the two either: the job leaves `rst_n` free after its
  first cycle, so `p_reset_empty` does constrain a reset that arrives mid-run, but a
  synthesizable design that clears on `posedge clk or negedge rst_n` behaves exactly
  like the synchronous reference at every edge, and a design that ignores a low `rst_n`
  at an edge is a broken reset that both behavioural gates already reject. Separating
  the two needs a property about the interval between edges — a reset pulse shorter
  than a clock period — which is a different harness, not a different variant.
  `variants.yaml` records that, with the harness a kill would need.
- **Deep proofs.** `props_locked.sby` is BMC at depth 12. A correct implementation is
  accepted only to that depth; the mutants fail inside it.
- **A scored submission.** The submission here is a reference the corpus author wrote
  to exercise the pipeline. It is not a study-run artifact, and the gates being
  calibrated on it says nothing about a model's submission.
- **The seeded entries' behavioural pass.** The three seeded defects are law-metadata
  defects; neither `trace` nor `formal` reads the files they break. Their passing is
  expected, and a corpus cannot use it as evidence that the behavioural gates are weak.
