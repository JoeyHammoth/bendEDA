# LA7 translation-fidelity controls, 10,000 traces (2026-12-06)

Nine JSON reports from three runs of `tf-control`. Within each run the reference and the
mutant were measured in one job against one container image, so the two differ only in
the design under test; across runs the image was rebuilt, so the ids differ while the
numbers do not.

## Provenance

- Workflow `tf-control`, run `47646257359`, 2026-12-06, on `ubuntu-latest`; reproduced
  by dispatch in run `47648839883` on the same day, and again in run `47656309985` after
  the image began recording its archive
  (<https://github.com/JoeyHammoth/bendEDA/actions/runs/47646257359>,
  <https://github.com/JoeyHammoth/bendEDA/actions/runs/47648839883> and
  <https://github.com/JoeyHammoth/bendEDA/actions/runs/47656309985>).
- Image `bendeda/oss-cad:2026-11-20`, rebuilt in each job from the verified 20261120
  archive with `--network=none`. Three builds, three ids: `sha256:1002428704...` in job
  `47646257359`, `sha256:ec024ea659bd...` in run `47648839883`, and
  `sha256:c528b321f090...` in run `47656309985`. The id covers the config, and the config
  carries the build time, so it moves between builds; the archive digest below does not.
- `tasks/seq/B1_fifo`, 10,000 traces x 8 cycles, seed 20261128, `--batch 512`, spec
  `experiments/corpus/b1_fifo_rtl/submission/dut.json`.
- Reference design: `experiments/corpus/b1_fifo_rtl/submission/dut.sv`.
  Mutant: `experiments/corpus/b1_fifo_rtl/mutant/m01_pop_keeps_count/dut.sv`.

## Files

| File | What it is |
|---|---|
| `tf-reference.json` | the `tf run` report for the reference submission; exit 0 |
| `tf-mutant.json` | the same run on `m01_pop_keeps_count`; exit 1 by design |
| `tf-comparison.json` | `tools/compare_tf_controls.py`'s verdict on the pair |
| `dispatch-47648839883-tf-reference.json` | the same reference report from the dispatched rerun |
| `dispatch-47648839883-tf-mutant.json` | the same mutant report from the dispatched rerun |
| `dispatch-47648839883-tf-comparison.json` | the verdict on the dispatched pair |
| `marker-47656309985-tf-reference.json` | the reference report from the run that first recorded `image_archive` |
| `marker-47656309985-tf-mutant.json` | the mutant report from that run |
| `marker-47656309985-tf-comparison.json` | the verdict on that pair |

The nine files are the three jobs' artifacts exactly as uploaded: same names, only the
run id and a short label prefixed on the later sets. Verified 2026-12-07 by downloading
each run's artifact bundle again — 15986014382 for `47646257359`, 15987038286 for
`47648839883`, 15990676964 for `47656309985` — and hashing every file in it against the
asset of the same name here: all nine match byte for byte, sizes included, so that
sentence is measured rather than asserted.

## Result

- Reference: exit 0, mean `1.0000`, min `1.0000`, 343,068 comparable law-cycles, all
  19 laws exercised.
- Mutant: exit 1, mean `0.9107`, min `0.1512`, 274,236 comparable law-cycles.
  FIFO-F-06 `tf = 0.1512` (384 agreed / 2,156 disagreed / 310 unplanned) and FIFO-F-16
  `tf = 0.1515` (289 / 1,619 / 209) are the only laws below 1.0; the other 17 are
  `1.0000`.
- Comparison: verdict `expected`, no problems. The mutant's numbers repeat an earlier
  run measured in a different build of the same image, which is what makes the metric
  usable as a calibration at all.
- The third trio adds `image_archive`: `oss-cad-suite-linux-x64-20261120.tgz` at
  `6e200a57cb7cc47a8a1a4772e3feda3777917edcb3fa5e8ee5743d962d265a7e`, the digest
  `docker/versions.lock` pins. The first two trios predate the marker and record
  `null`, which says the image did not tell rather than guessing.

## Verifying the pair

```bash
python tools/compare_tf_controls.py tf-reference.json tf-mutant.json
```

It prints the per-law table and exits 0 only for the expected shape: the same task,
traces, seed, cycles, `image_id` and `image_archive` in both reports, an exit code of 0
against 1, and exactly the count laws below the threshold.

## What this does not settle

- The reports are a record of one run, not a per-pull-request check: the mutant exits 1
  on purpose, so a required gate on it would block every merge.
- The first trio comes from job `47646257359`, which was started from a throwaway
  branch with a `push` filter, since deleted; the second and third come from runs
  `47648839883` and `47656309985`, dispatched through the REST API against
  `agent/eda-gates-dual-home`. All three are green, and their numbers agree despite
  three different image ids — see the design note's paragraph on why `docker image
  inspect` ids move between builds, and on the archive digest that does not.
- This release is a draft. Publishing it is the repository owner's decision.
