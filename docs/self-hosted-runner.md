# The self-hosted tools runner (issue #12)

The `bend-and-eda` job runs the gates that need Bend and the OSS CAD Suite in the
same place: law lint, the canary suite and translation fidelity. It is skipped until
a runner exists, and the skip is deliberate — a gate that cannot run must not report
a pass.

## What is in the repository already

- `.github/workflows/ci.yml` job `bend-and-eda`, `runs-on: [self-hosted, linux, bendeda-tools]`.
- `if: vars.BENDEDA_TOOLS_RUNNER == 'true'` — the job stays skipped, never green,
  until the variable is set.
- The job body is `python tools/eda_gates.py`, run against an editable install of the
  checkout (never a globally installed CLI). The script runs `canary --image pinned`,
  `law lint tasks --recursive`, and `tf run` on one named package:

  ```bash
  python -m bendeda tf run tasks/seq/B1_fifo \
    --dut experiments/corpus/b1_fifo_rtl/submission/dut.sv \
    --spec experiments/corpus/b1_fifo_rtl/submission/dut.json \
    --traces 10000 --batch 512
  ```

  The package is named rather than discovered, because a task package ships no RTL of
  its own: the implementation is a submission. B1's corpus carries the reference
  submission both gate calibrations already use, so that is the design TF is measured
  against. A `--all` flag would have to invent that pairing; a CI job that invents it
  stops measuring what its name says.

- The job installs Bun and runs `tools/fetch_bend.py` first: `tf run`'s model side runs
  the pinned Bend sources through Bun, while the simulator side uses
  `bendeda/oss-cad:2026-11-20`. `canary --image pinned` needs neither, but the whole
  gate set is one job so there is one place to look when it is red.

- `make eda-gates` calls the same script after `bend-fetch`. Where `make` is absent
  (including the Windows host this was developed on), run
  `python tools/eda_gates.py` directly; it expects `BENDEDA_BUN` and
  `BENDEDA_BEND_CLI` to point at the pinned sources.

## The translation-fidelity controls on demand

`tf-control` is not a pull-request job and is not required: its mutant half exits 1 by
design, so a required check would block every merge, and a job that inverted the exit
code would report a pass for a run that never happened. It is `workflow_dispatch`-only
and measures both halves of B1's LA7 calibration in one job, on one image:

```bash
gh workflow run tf-control.yml -f traces=10000
```

The job builds `bendeda/oss-cad:2026-11-20` from the verified 20261120 archive with
`--network=none` (the same build the `oss-cad-image` job runs), runs the corpus reference
submission (exit 0 expected) and `m01_pop_keeps_count` (exit 1 required), then hands both
reports to `tools/compare_tf_controls.py`. That script refuses the pair unless the two
reports agree on task, traces, seed, cycles, `image_id` and the archive the image
records for itself (`image_archive`), and checks that the defect moves only the laws it
reaches. It uploads `tf-reference.json`, `tf-mutant.json` and
`tf-comparison.json` as the `tf-controls` artifact. Budget about fifteen minutes: the
image build is most of it, and it is not cached between runs.

GitHub's web interface only offers dispatch for a workflow that is on the default
branch, but the REST endpoint dispatches a branch ref, and that is how the path was
exercised before merge: `POST /actions/workflows/442942971/dispatches` with
`{"ref": "agent/eda-gates-dual-home"}` started run 47648839883 on the same commit. It
finished green in about four and a half minutes with the same numbers (reference mean
and min 1.0000; mutant mean 0.9107, min 0.1512; verdict `expected`) on a freshly built
image, so the pair does not depend on one machine's build. The earlier record, job
47646257359, was triggered from a throwaway branch carrying a `push` filter; both runs
are described in `docs/research/2026-11-28-tf-run-design.md`.

## What needs a host

Registration cannot be done from this repository; it needs a machine the owner
controls and a registration token.

1. On the host, install Docker, Python 3.12+, and the pinned images
   (`bendeda/bend:2.0.40`, `bendeda/oss-cad:2026-11-20`), or let the job build
   them once and cache them.
2. Register the runner with the labels the job asks for:

   ```bash
   # token from Settings -> Actions -> Runners -> New self-hosted runner
   ./config.sh --url https://github.com/JoeyHammoth/bendEDA \
     --token <REGISTRATION_TOKEN> \
     --labels self-hosted,linux,bendeda-tools \
     --unattended --replace
   sudo ./svc.sh install && sudo ./svc.sh start
   ```

3. Set the repository variable, which is what un-skips the job:

   ```bash
   gh variable set BENDEDA_TOOLS_RUNNER --body true
   ```

4. Run the job once by hand (`gh workflow run ci.yml`) and check that it *fails*
   when a gate is broken. A first run that passes proves the wiring, not the gate.

## Required checks and branch protection

The checks required on `main` (set on 2026-11-25):

| Check | Why |
|---|---|
| `tests (py3.12)`, `tests (py3.13)` | the package and the fixtures |
| `repository hygiene` | secrets, licence headers, whitespace, oracle absence, DCO |
| `locked-file guard` | a locked artifact cannot change without an amendment |
| `docs site` | the site's links and assets |
| `harness image (pinned Dockerfile)` | the sandbox image builds offline, and the `run` → `oracle score` → `score` chain runs on it |
| `oss-cad suite image (pinned)` | the simulator and prover image builds, and the trace gate judges real RTL in it |
| `bend and EDA gates` | the reason the runner exists — **not** required yet; see below |

Two checks run without being required. `external links (own hosts)`
(`.github/workflows/links.yml`) fetches the `github.com` and Pages links in the Markdown
a pull request touches, and every link the tree owns once a week on a schedule; adding
it to the required set is an owner action in branch protection, like the runner label.
`tf-control` is dispatch-only by design and can never be required.

Protection settings:

- no direct pushes to `main`;
- one owner review, and two reviews for `tasks/`, `prereg/` and `amendments/`
  (enforced by `CODEOWNERS`);
- dismiss stale approvals on push;
- require the checks above, and require branches to be up to date before merge.

The image jobs were left out of the original five, and that had a cost: PR #49 merged
with a red `harness image (pinned Dockerfile)` because the job was not required, and its
defect — the proxy could not write the events directory — was only found afterwards.
Both image jobs are required now, so that cannot repeat.

`bend and EDA gates` stays unrequired until the tools runner exists (#12): the job is
skipped while `BENDEDA_TOOLS_RUNNER` is unset, and a required check that reports
`skipped` on every pull request would be a check that says nothing.

Requiring `oss-cad suite image (pinned)` also removed its `paths` filter on
`pull_request`. A required job behind a path filter is unsatisfiable in practice: a
pull request that touches none of the paths never gets the status, so it waits forever.
A companion "gate" job that reports success when the build was skipped would be the
same false green in a different shape. The job now runs on every pull request, at the
cost of a 754 MB download and a suite build; `push` keeps the narrow filter because a
docs commit on `main` does not need a new simulator image.

Setting the list needs an admin token; a token with only `repo` and `project` scopes
cannot do it. The endpoint replaces the whole list, so the existing five have to be
repeated:

```bash
gh api -X PATCH repos/OWNER/REPO/branches/main/protection/required_status_checks \
  -f strict=true \
  -f 'contexts[]=tests (py3.12)' -f 'contexts[]=tests (py3.13)' \
  -f 'contexts[]=repository hygiene' -f 'contexts[]=docs site' \
  -f 'contexts[]=locked-file guard' \
  -f 'contexts[]=harness image (pinned Dockerfile)' \
  -f 'contexts[]=oss-cad suite image (pinned)'
```

`CODEOWNERS` still cannot enforce the owner review or the two-review rule for
`tasks/`, `prereg/` and `amendments/`, because branch protection reports
`reviews: null` until the repository is on a paid plan or made public. That limit is
written here rather than assumed.

## The failure this avoids

If the runner is absent and the job is allowed to run, GitHub queues it forever
or fails the pull request for the wrong reason. If the job is deleted, the gates
disappear silently. The skip-with-reason is the third option: the run shows
`skipped`, the reason is in the workflow file, and no document claims the gates
passed.
