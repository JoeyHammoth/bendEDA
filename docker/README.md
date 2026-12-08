# Containers

The study needs three environments, and they are deliberately separate:

| Image | Contains | Used by |
|---|---|---|
| `harness` | Python, `bendeda`, Node (for `model.mjs`) | runner, gates, analysis |
| `bend` | pinned Bend 2 release | L0 proofs, `bend_vectors`, model execution |
| `oss-cad` | pinned OSS CAD Suite: Yosys, SBY, MCY, Verilator, Icarus, nextpnr | lint, sim, formal, mutation |

Phase 0 requires that each image builds **offline from a lockfile** and records
`bend version`, the OSS CAD Suite release and the image digest in every run.
All three images build offline (`docker build --network=none`) and in CI, and a
matrix cell writes those facts to `environment.json` beside its score:

- **Recorded in every gate report.** `bendeda canary --out` and
  `bendeda law mutate --out` carry an `environment` block (issue #6, criterion 2):
  the checker, and — when the checker runs in a container — the digest the daemon
  resolved (`docker image inspect`, so a rebuilt tag cannot pass for the pinned
  image) and the version the image prints for itself (`docker run <image> version`).
  A local source run says `image: none (local source pin)` rather than borrowing a
  digest it never used. The module is `bendeda/provenance.py`; the record is
  asserted in `tests/test_provenance.py`. A matrix cell writes the same facts to
  `environment.json` in its bundle — `bendeda` version, `bend_release`, the agent and
  simulator image digests, and both proxy legs (`networks.internal` and
  `networks.egress`) — asserted in `tests/test_matrix.py`.
- **The harness image now builds offline.** `docker build --network=none -f
  docker/Dockerfile.harness` succeeds: Node is copied from
  `node:20-bookworm-slim` instead of installed with `apt-get`, and the package is
  put on `PYTHONPATH` because installing it would need a build backend fetched
  from the network. Two people are traded for that: the image no longer proves
  `pip install` works (the `tests` job does that instead), and Node is the upstream
  build rather than the distribution's.
- **The `bend` image also builds offline**, by staging the release archive in
  `docker/archives/` (gitignored) and building with `--network=none`; the pinned
  sha256 is checked on both the staged and the downloaded path. The archive is
  bind-mounted rather than copied, and two `--no-cache` builds then produce the same
  layer list and 249,715,124 bytes (2026-12-07, `docs/offline-builds.md`). The mirror
  route was abandoned because BuildKit cannot be attached to a custom network — the
  error and the reasoning are in `docs/offline-builds.md`.
- **`oss-cad` builds offline too, from two images.** `docker/Dockerfile.oss-cad-base`
  carries the apt packages (`g++`, `make`, `zlib`, `readline`) and is built once with a
  network; `docker/Dockerfile.oss-cad` starts from it and bind-mounts the 754 MB suite
  from a staged archive, so the suite's own build runs `--network=none` and the archive
  never becomes a layer (2026-12-07; `docs/offline-builds.md`). Measured 2026-11-24:
  base `#6 DONE 52.3s`, suite `#11 DONE 232.3s`, `yosys 0.71+59`, `verilator 5.055`,
  `iverilog 14.0`, and `tests.test_vector_path` runs its Verilator DUT instead of
  skipping. Publishing either image still waits on criterion 3.

## Pinned versions (2026-11-21)

| Image | Pin | Digest verified | Built |
|---|---|---|---|
| `bend` | release 2.0.40, tag commit `624dd9f`; base `debian:bookworm-slim@sha256:e67eeead…` | **yes** — linux-x64 archive `c9ff8d67…` matches both the GitHub asset digest and the installer's embedded hash | **yes**, by the `bend-image` CI job; also **offline** (`--network=none`) with the archive staged in `docker/archives/` |
| `oss-cad` | release 2026-11-20, archive `6e200a57…` | **yes** — the release publishes a sha256 per asset; re-checked at build | **yes**, offline (`--network=none`) from a staged archive, in CI too; suite `sha256:41aa2359…` |
| `oss-cad-base` | debian bookworm + the apt packages | n/a | **yes**, once, with a network; `sha256:5fbcdb42…`; a prerequisite, not published (criterion 3) |
| `harness` | `python:3.12-slim-bookworm@sha256:b1233897…` + `node:20-bookworm-slim@sha256:2cf067cf…` | n/a (the bases are named by digest in the Dockerfile) | **yes**, offline (`--network=none`) and in CI |

The three digests in `docker/versions.lock` (`offline_bases`) are also the `FROM` lines,
and the references CI pulls before an offline build, so the pin has three statements and
one value. `python tools/check_base_pins.py` is what keeps them one fact: it fails on a
`FROM` digest the lock does not record, a `docker pull` by tag or by another digest, a tag
where an external base belongs, a lock entry no Dockerfile uses any more, and a lock entry
no workflow pulls at all. An offline
build cannot pull, so that step is the only way the image reaches the store — which is why
it is checked rather than assumed to agree.

A local build on 2026-11-25 resolved to `sha256:c58a8810…` (346,138,690 bytes), after
`bendeda/score.py`, `bendeda/replay.py` and `bendeda/matrix.py` changed; the smoke and
budget cells' `environment.json` name it, and the digest matches `docker image inspect`
byte for byte. The harness image is rebuilt from the working tree, so two builds of one commit
can differ: its digest identifies the image a run used rather than pinning one. `oss-cad`
(`sha256:41aa2359…`) came back identical across rebuilds because it is built from the
staged release archive — that is the difference between a record and a pin, and the
`up` check compares package contents rather than digests for exactly this reason.

`docker/versions.lock` is the human record; `docker/bend-sources.sha256` is the
machine-checked one, consumed by `python tools/fetch_bend.py`. The Bend *source*
is pinned as well as the release, because a machine without a Linux binary (or
without Docker) can run the compiler at the same commit under Bun:

```bash
python tools/fetch_bend.py                  # fetch + verify 5 files at v2.0.40
BENDEDA_BEND_CLI=.bend-cache/bend-2.0.40/bend2/main.ts \
  python -m bendeda conformance compile --model experiments/fixtures/toy_counter/model.bend --out out/model.mjs
```

```bash
# build: CI stages the archives first and builds harness, bend and the suite with
# --network=none; see docker/archives/README.md for the two staged files
docker build -f docker/Dockerfile.harness      -t bendeda/harness:0.0.1 .
docker build -f docker/Dockerfile.bend         -t bendeda/bend:2.0.40 .
docker build -f docker/Dockerfile.oss-cad-base -t bendeda/oss-cad-base:2026-11-20 .
docker build -f docker/Dockerfile.oss-cad      -t bendeda/oss-cad:2026-11-20 .
```

`make reproduce-images` builds `docker/Dockerfile.bend` twice with `--no-cache`, compares the
two layer lists (`tools/check_image_reproducible.py`), and then compares the result against
`docker/layers.lock` - one record per Dockerfile, which the same tool writes with
`--write-baseline` when a Dockerfile change is meant to move the list. The `oss-cad-image`
job checks the suite image it has just built the same way, with `--image`: that record says
`base_layers: 2`, because the first two layers are the toolchain base's and the base is
rebuilt from Debian's archive on every run. A beaten list is kept under `superseded` in
that file rather than deleted, and `python tools/check_layer_citations.py .` (part of `make
hygiene`) fails when a sentence in a document quotes one of those digests or sizes with
nothing beside it to say it moved. The marker has to sit in the citation's own sentence - a
date in its heading or in a bold lead-in counts - and a sentence that lists a live digest
alongside a superseded one needs the date, since a tense word cannot say which half moved.
It reads `*.md`, `*.lock` and the comments in every `Dockerfile*`: a comment is the only
part of a Dockerfile that describes the record instead of consuming it, since a `FROM` line
pins a base image and a `RUN` line is an instruction the build reads literally.

## Rules

1. **Do not commit prebuilt images.** Dockerfiles and build scripts only, until a
   licence review of redistributing a GPL/LGPL toolchain is done. If images are
   later published, they must ship upstream licence texts and source references.
2. **Pin by digest**, not by tag. A run that cannot name its image digest cannot be
   reproduced.
3. **The agent container never mounts the oracle volume and has no network.**
   The policy proxy is a separate process, not a library inside the agent.
4. **No credentials in any image.** Local models need none.

## Why Bend runs in Linux

Bend's released support is macOS and Linux. Windows contributors use WSL2 or the
devcontainer; the pipeline asserts nothing about native Windows behaviour.
