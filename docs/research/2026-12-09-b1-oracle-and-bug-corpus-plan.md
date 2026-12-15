# B1's oracle pack and bug corpus: what "independent" has to mean

Issue #14 asks for the first complete task package: LAA writes the model and laws,
RPA writes the reference proofs, OAA writes the oracle and the seeded bugs, PA
writes the C2 pack from the spec alone, AA audits. `tasks/seq/B1_fifo` has the LAA
and RPA artifacts and a C2 pack; it has **no OAA artifact at all**, and three gates
are skipped for that reason:

| Gate | Now | Blocked on |
|---|---|---|
| LA4 design discrimination | pass (corpus) | a corpus, but not an independent one |
| LA5 implementation neutrality | partial | three FIFOs from one session |
| LA6 coverage and parity | skip | C2 is provisional, and parity would be confounded |
| LA9 independence | skip | one session wrote every artifact |

`variants.yaml` says `implemented: false` and `oracle.commitment: none yet`. This
note is the plan those four skips need, and it separates two artifacts that are
usually written as one sentence: the **oracle pack** and the **seeded-bug corpus**
answer different questions and fail independence differently.

## Two artifacts, two questions

- **The oracle pack** answers "is the behaviour right, in cases the agent was not
  shown?" It is the hidden half of `O`. It must be authored from `spec.md` alone,
  sealed before the run, and committed by hash before the arm starts.
- **The bug corpus** answers "is the gate set worth anything?" It is the corpus LA4
  calibrates over, and it is the thing `gate calibrate` reports GS/GSp against.
  Independence here is about *plausible* bugs, not secret ones — a corpus the LAA's
  own laws were tuned against measures the laws' authors, not the gates.

`experiments/corpus/b1_fifo_rtl` today has 3 correct implementations, 3 mutants and
10 seeded entries, and LA4 passes 1.000 over it. That number is real and it is not
evidence of independence: the same session wrote the FIFOs, the seeded bugs and the
law set. Recording it as "LA4 pass (corpus)" is the honest form; reporting it as a
calibration of the gate set is not.

## The oracle pack

### What it contains

```text
oracle_b1/
  spec.md                 the same text the agent gets, for the pack's own context
  checks/                 one property file per requirement the pack scores
  traces/                 legal traces: stimulus, and the output they must produce
  score.py                reads a submission, writes {"components": {...}, "passed": bool}
  MANIFEST.json           the components and their digests (what `oracle seal` hashes)
```

`score.py` is the contract: `bendeda oracle score` verifies the pack against its
commitment, runs that script in the pack's directory, and records the result. A pack
whose script needs the network, the model, or the law set is not a sealed oracle —
the scoring host may have none of them.

### What independence is enforced against

OAA's forbidden reads are the artifacts whose knowledge would turn the oracle into a
restatement of the model:

```yaml
forbidden_reads: ["model.bend", "LAWS.bend", "PROOF_ref.bend", "props_locked.sv",
                  "abs.yaml", "experiments/corpus/**", "tasks/**/submission/**"]
```

This is the first package where that list can be **logged** rather than attested.
The policy proxy exists (Phase 2, #36/#43); it records one line per decision with the
rule that fired, and `replay` re-decides the log. `provenance.yaml`'s
`forbidden_reads_attested` becomes `forbidden_reads_logged` with the run's
`events.jsonl` beside it. That is a measured claim — "no allow decision in this run
names a forbidden path" — and it is much stronger than the current attestation, which
is a comment saying `oracle/**` was not read.

What it still is not: a guarantee. The proxy logs what went through it. An OAA run
that used a shell outside the sandbox is outside the log, which is why `runner
check` exists and why the run id in `provenance.yaml` has to be one this repository
can re-examine.

### The order that makes the commitment mean something

1. OAA authors the pack; nothing is sealed yet.
2. `bendeda oracle seal oracle_b1 --recipient <key> --out oracle_sealed` writes the
   ciphertext and `commitment.json` (per-component hashes and one Merkle root).
3. The commitment is committed to the repository **before** any arm runs. It is
   published as a commit, so its time comes from the commit; a signature is a Phase 3
   decision, not this one.
4. `variants.yaml` stops saying `none yet` and names the root.
5. The pack is scored on the host that holds the key, through `oracle score`, and its
   answer is recorded in the cell.

Step 3 is the one that is easy to skip and fatal to skip. A commitment published
after the runs is a description of the oracle, not a preregistration of it.

## The bug corpus

### What exists, and what is missing

`experiments/corpus/b1_fifo_rtl/corpus.json` already has the right shape: one or
more base directories, a gate set, and one entry per variant that holds only the
files it replaces. Eight declared tags, seven entries, one — `M_RESET_ASYNC_ONLY` —
recorded as unobservable with the reason. That last one is the pattern the new corpus
should copy: a tag that cannot be separated by the harness is a declared limit, not a
missing file.

Missing:

- **An author who is not the law author.** The corpus is the gate set's exam; the
  person who wrote the laws should not also write the exam.
- **A generator.** `variants.yaml` declares `generator: variants: f(task, seed) ->
  {rtl_parameters, context_hash, mutant_tags}` and `implemented: false`. Seven
  hand-derived entries are not a function of a seed, so the guarantee "the same seed
  always yields the same RTL parameters and mutant set" is currently a sentence
  rather than a property.
- **Bugs the gates do *not* catch, recorded as such.** A corpus of ten entries that
  all fail is a corpus with no discriminating power left to measure. `v07_flag_latency`
  is the useful class: `formal` rejects it, `trace` passes it. Naming which gate is
  blind to which bug is what GS per gate is for, and a corpus with a known survivor
  says more than one with a perfect score.

### What an entry has to state

Each seeded entry already carries `tag`, `site`, `killed_by` and `observed`. Two
additions make it auditable rather than decorative:

- `requirement`: the R-id the bug violates. A seeded bug that violates no stated
  requirement is a bug about the implementation, which LA5 covers, not LA4.
- `why_reference_passes`: one sentence. If the reference implementation also fails the
  entry, the entry is testing the harness, not the gates.

### How many, and which

The design's corpus is not a fixed count, but LA4's rate is only as meaningful as its
denominator. The plan: at least one seeded entry per requirement R1-R15 that the
trace or formal gates can express (R14 and R15 became ids on 2026-12-13; the two
behavioural entries below are what cover them), plus the three mutant classes
(constructor choice, branch swap, literal). B1 has 15 requirements and currently 10
seeded entries; the ones with no entry are named in the corpus, not implied.

## Independence, measured

`LA9` is the gate that cannot be argued into existence. What this plan can measure:

| Claim | Evidence |
|---|---|
| the oracle was not written from the model | proxy log for the OAA run: no allow decision on a forbidden path |
| the C2 pack was written from the spec | proxy log for the PA run, plus `props_c2.sv` naming no model symbol |
| the corpus is independent | a different `run_id` from `LAWS.bend`'s, in `provenance.yaml` |
| the reference proofs are independent | RPA's `run_id` differs from the laws' |

That is the minimum, and it is weaker than two humans: two runs of the same model in
the same session with the same context are not two authors. `provenance.yaml` should
say which it was — `runs_shared_context: true|false` — rather than letting
`review.independence` be filled with a number nobody measured.

## What this unblocks, and what it does not

- **LA4** moves from "pass on a self-authored corpus" to "pass on a corpus authored
  from the spec", and its GS/GSp become a claim about the gates.
- **LA6** becomes reportable once C2 exists from a separate PA run: parity
  `|LC(C2) - LC(C3)| <= 0.05` is confounded by same-session authorship, not by the
  metric.
- **`O`** in #15 becomes computable on the scoring host, because there is a pack to
  score.
- **LA3** stays a same-session number until a second law author exists; this plan
  does not fix that, and `README.md` already says so.
- **Locking** still needs LA1-LA9 *and* a Conductor. `locked/LOCKED.json` stays empty
  after this plan's artifacts land unless an audit run happens too.

## What still needs a human

The tools runner (#12). None of the measurements above has run in CI: `bend and EDA
gates` is `skipped` until the `bendeda-tools` runner is registered and
`BENDEDA_TOOLS_RUNNER=true` is set. Every gate in the table at the top of this note
was measured locally, on this machine, by the same session that wrote the package.
The plan does not change that, and it should not be reported as if it had.

## Order of work

1. **Corpus first.** It needs no key and no host: an independent author writes entries
   against `spec.md`, `gate calibrate` scores them, and the result is a GS/GSp number
   with a named denominator. It is also the fastest way to find a gate that is inert
   on the requirements the reference happens to satisfy.
2. **Then the oracle pack.** It needs a recipient key and a scoring host, and its
   commitment must land before the run that uses it. Doing it second means the corpus
   has already exercised the gates the pack will be scored beside.
3. **Then the C2 run and parity.** It needs the corpus's gate set to be stable;
   otherwise LC(C2) and LC(C3) are measured against different coverage.
4. **Then the audit and `LOCKED.json`.** Only if steps 1-3 produce the artifacts a
   Conductor would sign, which is not this issue's decision.

**Status (2026-12-09).** The corpus half of the plan is partly implemented, the oracle
half not at all.

`experiments/corpus/b1_fifo_rtl/corpus.json` now carries `requirement`,
`requirement_note` (only where the list is empty) and `why_reference_passes` on every
mutant and seeded entry, and `tests/test_b1_fifo.py` refuses an entry that cites an
R-id the specification does not declare, or that leaves the list empty without the
reason. Writing them found a real gap in the package: **no requirement id covers the
occupancy arithmetic**. Behaviour item 2 says a push increases the occupancy by one
and item 3 says a pop decreases it, but the requirement table bounds the count (R1)
and constrains the guards, so `v01_count_off_by_one` and `m01_pop_keeps_count`
violate a stated behaviour with nothing to cite — the same shape as the R13 omission
the README already records. This plan does not add R14/R15: that is a specification
change, and it would move the manifest's coverage claim with it. (Settled 2026-12-13:
the specification now declares both ids, conformance-only, and no law was added - see
the update at the end of this note.)

Not measured: `gate calibrate` was not re-run. Docker Desktop's Linux engine was not
running on this machine, so the three gates that need the image would have skipped and
the run would have exited 3 — a non-result, not a pass. The table in
`experiments/corpus/b1_fifo_rtl/README.md` is the earlier measured one, and it still
holds for the entries' behaviour because `load_corpus` reads only `id`, `kind`,
`artifacts` and `note`; the new fields are documentation plus a test, not an input the
gates read.

Still open: no oracle pack, no independently authored entry, `variants.yaml` says
`implemented: false`, `locked/LOCKED.json` is empty, and nothing here has run in CI
while #12 is unregistered.

**Update (2026-12-13).** The R14/R15 question above is settled in the specification.
`tasks/seq/B1_fifo/spec.md` declares R14 (a push with no pop below `D` increments
occupancy by one) and R15 (a pop with no push above 0 decrements it); the manifest and
the twelve corpus copies that overlay it list both under
`conformance_only_requirements` beside R12, and `v01_count_off_by_one` /
`m01_pop_keeps_count` cite them instead of a note saying no id exists. No law,
assertion or proof was added. The honest consequence is a smaller coverage claim than
omission gave: the law set does not state the arithmetic, and the trace gate is what
covers it. Measured, with `lint` because it is the gate that needs no image:
`gate calibrate --gates lint` on `experiments/corpus/b1_fifo_laws` gives GS 1.000
(mutant 3/3, seeded 3/3) and GSp 1.000 (3/3), every entry failing exactly its labelled
rule; on `experiments/corpus/b1_fifo_rtl` it catches the same three package defects and
no behavioural entry (GS 0.231 for that gate alone), matching the three-gate table's
lint column. `law lint` on the package: 22 laws, 0 findings. Not measured: `trace` and
`formal` after the change - Docker is still down, so the rtl corpus table's behavioural
columns are the earlier run, and the moved `spec.md` hash does not enter them because
neither gate reads the manifest.

**Update (2026-12-14).** The exemption above lasted one day. `LAWS.bend` now states
the arithmetic: `fifo_f17_push_increments_count` and `fifo_f18_pop_decrements_count`
cover the `Half` row, `fifo_f01`/`fifo_f06` carry R14/R15 on the `Empty` and `Full`
rows, and `conformance_only_requirements` is `[R12]` again. The denominator is still
R1-R15; two of its ids simply moved from "exempt" to "stated by a law". Every file
that declares a digest of `spec.md`, `LAWS.bend` or `props_locked.sv` moved with them,
including the two corpus entries that carry their own law file, so the lint corpus is
unchanged: GS 1.000 / GSp 1.000 on `b1_fifo_laws` with each entry failing its labelled
rule, and only the same three package defects on `b1_fifo_rtl` (GS 0.231 for `lint`
alone, GSp 1.000). Still not measured: `trace` and `formal` after either change -
Docker is down - so the behavioural columns remain the earlier run, and the two new
laws are proven and elaborated but not trace-measured.
