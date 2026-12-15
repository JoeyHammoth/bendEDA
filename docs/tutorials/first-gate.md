# Your first gate: a law set that fails

Ten minutes, no Docker, no Bend install, no network after the install. You will run
one gate on a clean law package, watch the same gate reject a defective one, and see
what each exit code means.

The gate is `bendeda law lint`. It is pure Python.

## 1. Clone and install

Follow the quickstart in [`CONTRIBUTING.md`](../../CONTRIBUTING.md#development-setup):
clone the repository, create a virtual environment, activate it, then run
`pip install -e ".[dev]"`. Every command below runs from the repository root with
that environment active.

## 2. A package that passes

`tasks/seq/B1_fifo` is the repository's first task package. Lint it:

```console
$ python -m bendeda law lint tasks/seq/B1_fifo
tasks\seq\B1_fifo: 24 law(s), 0 finding(s)
  note: L006 not evaluated: no mutation report was supplied (`bendeda law mutate ... --out <file>` then `law lint --mutation <file>`)
law lint: 1 package(s), 24 law(s), 0 finding(s)
$ echo $?
0
```

Linux and macOS print `tasks/seq/B1_fifo` with forward slashes; the counts are the
same.

What did that check? Not whether the laws are true. `law lint` checks the law *set as
metadata and text*: every law has a priority, a name that follows the convention, a
requirement, a witness where one is needed, and a manifest and provenance that agree
with the files. Whether a law holds is the proof gate's job, and a law that proves is
not automatically a law that says something useful.

Read the note. Rule L006 asks whether any law survived every model mutant, and that
needs a mutation report (`bendeda law mutate ... --out <file>`). No report was
supplied, so L006 did not run, and the linter says so. Zero findings means "every
applicable rule ran and found nothing", not "every rule had something to say".

## 3. A package that fails

`tests/fixtures/law_packages/defective` is a seeded package: one defect per rule.
Lint it:

```console
$ python -m bendeda law lint tests/fixtures/law_packages/defective
tests\fixtures\law_packages\defective: 12 law(s), 16 finding(s)
  L001 LAWS.bend:18 [toy_f01_guard_unsat]: conditional law has no witness: nothing shows the hypothesis is reachable
  L002 LAWS.bend:26 [toy_s02_extra_in_file]: law is in the file but has no manifest entry
  L002 laws.manifest.yaml [toy_s03_absent_from_file]: manifest entry has no law in the file
  L003 laws.manifest.yaml [toy_f03_no_requirements]: law maps to no requirement
  L004 laws.manifest.yaml: requirement R3 has no law and is not declared conformance-only or oracle-only
  L005 LAWS.bend:18 [toy_f01_guard_unsat]: hypothesis `{0n == 1n : Nat}` is a false closed equation: the law holds vacuously
  L007 LAWS.bend:68: escape hatch PEH-01 (@unsafe): an unsafe definition opts out of the wall: its self-calls skip the descent check, its binder domains are accepted at any kind, and it may call an unfilled law or a definition below it
  L008 laws.manifest.yaml [toy_bad_name_9x]: name `toy_bad_name_9x` does not follow `toy_s09_<slug>`
  L009 LAWS.bend:56 [toy_s07_renamed_comm]: alpha-equivalent to `toy_s06_left_comm` (line 48)
  L010 LAWS.bend:72 [toy_s10_unknown_symbol]: `U32.frobnicate` is not defined in the package, Base, or the abstraction map
  L011 laws.manifest.yaml [toy_f02_no_translation]: class L-FUNC needs a translation or a declared reason it is model-level
  L012 laws.manifest.yaml [toy_s11_no_priority]: priority is None; expected one of ['core', 'extended', 'important']
  L013 LAWS.bend:40 [toy_s05_conjunction]: more than one equality: split the law so a failure names one requirement
  L014: the manifest records 000000000000... but LAWS.bend hashes to 2300e2565613...
  L015: provenance.yaml records 000000000000... but LAWS.bend hashes to 2300e2565613...
  L015: provenance.yaml records 000000000000... but model.bend hashes to d211fca1a0e1...
  note: L006 not evaluated: no mutation report was supplied (`bendeda law mutate ... --out <file>` then `law lint --mutation <file>`)
$ echo $?
1
```

The one-line summary goes to stderr:
`law lint: 1 package(s), 12 law(s), 16 finding(s) (L001x1, L002x2, ...)`. The finding
lines and the note go to stdout.

### One finding, in full: L014

Open `tests/fixtures/law_packages/defective/laws.manifest.yaml`. Near the end it has:

```yaml
hashes:
  LAWS.bend: "0000000000000000000000000000000000000000000000000000000000000000"
```

That is a sealed record of what the law file was supposed to be: sixty-four zeros.
The linter hashes the `LAWS.bend` that is actually in the directory and gets
`2300e2565613...`. The two do not match, so L014 fires: **a declared hash no longer
matches the file**. It is the defect the linter cannot fix and the reader cannot
ignore — the manifest says "these are the bytes that were linted and proved", and the
file on disk is different bytes. The result is a broken chain from claim to artifact.

### Three more, one line each

| Rule | What it caught | One line |
|---|---|---|
| L012 | `laws.manifest.yaml` `[toy_s11_no_priority]` | The entry's `priority` is `null`; a law must declare `core`, `extended` or `important`. |
| L013 | `LAWS.bend:40` `[toy_s05_conjunction]` | The law states more than one equality; split it so a failure names one requirement. |
| L015 | `provenance.yaml` | The provenance sidecar records the zero digest for both `LAWS.bend` and `model.bend`, so it exists but the chain it claims is broken. |

The rest of the lines report the other seeded rules, each in the same
`rule file:line [law]: what fired` shape: L001 a conditional law with no witness,
L002 a law missing from the manifest or the file, L003 a law mapped to no
requirement, L004 an uncovered requirement, L005 a vacuous hypothesis, L007 an
escape hatch, L008 a name off the convention, L009 a duplicate law, L010 an unknown
symbol, L011 a functional law with no translation. The rule table is in
[the law-lint research note](../research/2026-11-24-law-lint.md).

### The law that survives every mutant: L006

Section 3 ran the linter without `--mutation`, so L006 reported that it did not
run. The defective fixture also carries a mutation report,
`tests/fixtures/law_packages/defective/mutation.json`:

```json
{
  "laws": {
    "toy_s01_count_le_depth": {"killed_by": 0, "total": 6},
    "toy_s05_conjunction": {"killed_by": 2, "total": 6}
  }
}
```

Pass it to the same command:

```console
$ python -m bendeda law lint tests/fixtures/law_packages/defective --mutation tests/fixtures/law_packages/defective/mutation.json
tests\fixtures\law_packages\defective: 12 law(s), 17 finding(s)
  L001 LAWS.bend:18 [toy_f01_guard_unsat]: conditional law has no witness: nothing shows the hypothesis is reachable
  L002 LAWS.bend:26 [toy_s02_extra_in_file]: law is in the file but has no manifest entry
  L002 laws.manifest.yaml [toy_s03_absent_from_file]: manifest entry has no law in the file
  L003 laws.manifest.yaml [toy_f03_no_requirements]: law maps to no requirement
  L004 laws.manifest.yaml: requirement R3 has no law and is not declared conformance-only or oracle-only
  L005 LAWS.bend:18 [toy_f01_guard_unsat]: hypothesis `{0n == 1n : Nat}` is a false closed equation: the law holds vacuously
  L006 [toy_s01_count_le_depth]: law survived all 6 model mutants, so it does not constrain the model
  L007 LAWS.bend:68: escape hatch PEH-01 (@unsafe): an unsafe definition opts out of the wall: its self-calls skip the descent check, its binder domains are accepted at any kind, and it may call an unfilled law or a definition below it
  L008 laws.manifest.yaml [toy_bad_name_9x]: name `toy_bad_name_9x` does not follow `toy_s09_<slug>`
  L009 LAWS.bend:56 [toy_s07_renamed_comm]: alpha-equivalent to `toy_s06_left_comm` (line 48)
  L010 LAWS.bend:72 [toy_s10_unknown_symbol]: `U32.frobnicate` is not defined in the package, Base, or the abstraction map
  L011 laws.manifest.yaml [toy_f02_no_translation]: class L-FUNC needs a translation or a declared reason it is model-level
  L012 laws.manifest.yaml [toy_s11_no_priority]: priority is None; expected one of ['core', 'extended', 'important']
  L013 LAWS.bend:40 [toy_s05_conjunction]: more than one equality: split the law so a failure names one requirement
  L014: the manifest records 000000000000... but LAWS.bend hashes to 2300e2565613...
  L015: provenance.yaml records 000000000000... but LAWS.bend hashes to 2300e2565613...
  L015: provenance.yaml records 000000000000... but model.bend hashes to d211fca1a0e1...
$ echo $?
1
```

`killed_by` is how many mutants that law noticed, out of `total` mutants tried.
`toy_s01_count_le_depth` has `killed_by: 0`: it survived all six mutants, so
every mutated model still satisfies it. The law proves, and it constrains nothing.
That is L006, the model-insensitive law. `toy_s05_conjunction` killed two of six,
so L006 does not report it. The note from section 3 is gone because a report was
supplied, and the count rose from 16 findings to 17.

The report is what `bendeda law mutate` writes. The fixture report above is a
recorded result; this tutorial did not run `law mutate`. Producing a new report
runs the pinned Bend checker once per law per mutant, so it needs Bun and the
fetched compiler sources (`bendeda law mutate <task-dir> --local --out
mutation.json`) or the pinned image. Without a checker `law mutate` measures
nothing and exits `3`. `law lint` only reads a report; it never runs the checker.

## 4. Why the exit code matters

`bendeda` uses four exit codes on purpose:

| Code | Meaning |
|---|---|
| `0` | the command did what it says |
| `1` | a check ran and failed |
| `2` | usage error |
| `3` | the command is planned or could not run — it refuses to pretend |

`law lint` uses `0`, `1` and `3`: `3` means no task package was found, because a
missing package is not a clean package. Try a planned command to see `3`:

```console
$ python -m bendeda bundle verify .
bendeda bundle verify: not implemented yet
  planned : re-check laws, TF and gates in the pinned image
  lands in: Phase 2
  this command deliberately exits non-zero so nothing can mistake it for a pass.
$ echo $?
3
```

The explanation is printed to stderr. This is the rule the whole repository is built
on: a gate that did not run must not look like a gate that passed. A script that
checks "did it raise?" treats exit `3` as success; test for `0` explicitly instead.

## 5. Where to go next

```console
$ python -m bendeda validate --all
validate: 5 schema(s) valid, 1 task package(s) checked
$ python -m unittest tests.test_law_lint -v
...
Ran 21 tests in 0.405s

OK
```

- The full command reference, including exit codes for every subcommand:
  [Run the CLI](../wiki/Running-the-CLI.md).
- The short version of the project: [README](../../README.md).
- Every documentation page and which one owns a fact: [docs index](../README.md).
- The gates that need an image (`trace`, `formal`, `canary`, `tf run`) are described
  in [Run the CLI](../wiki/Running-the-CLI.md#what-works-today) and
  [offline builds](../offline-builds.md). Without the pinned images they skip, and a
  skip is never counted as a pass. How to contribute:
  [CONTRIBUTING](../../CONTRIBUTING.md).
