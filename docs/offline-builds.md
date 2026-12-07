# Offline image builds (issue #6, criterion 1)

**Decision.** "Builds offline" means `docker build --network=none` succeeds: no
container in the build has a route off the machine. Base images are pulled once,
before the build, and pinned by digest in `docker/versions.lock`. An archive a
Dockerfile needs is **staged in the build context** and verified against its pinned
sha256, rather than downloaded during the build.

That is the strictest definition the tooling allows, and the only one a person can
check: either the build complains about network access or it does not.

## What meets it today

| Image | Offline | Why |
|---|---|---|
| `harness` | **yes** | no `apt-get`, no `pip install`; Node copied from its pinned image |
| `bend` | **yes** | the release archive is staged, so the build skips `curl` and `apt` entirely |
| `oss-cad` | **yes** | Debian's packages arrive in a digest-pinned prerequisite image; the suite itself comes from a staged archive |

### The bases are pinned where they are used

A digest in a lockfile does not constrain a build. Until 2026-12-07 the three base
images were recorded by digest in `docker/versions.lock` while the Dockerfiles still
said `FROM debian:bookworm-slim`, `FROM python:3.12-slim-bookworm` and
`FROM node:20-bookworm-slim` — so the tag could move and the lock would go on
describing an image the build no longer used. All three now name the digest in the
`FROM` line, and CI pulls those digests before it starts the offline build, so the
build finds them in the local store instead of reaching for a registry it does not
have:

```console
$ docker build --network=none -f docker/Dockerfile.harness -t bendeda/harness:0.0.1 .
#14 DONE 3.5s
$ docker run --rm bendeda/harness:0.0.1 --version
bendeda 0.0.1
$ docker build --network=none -f docker/Dockerfile.bend -t bendeda/bend:2.0.40 .
$ docker run --rm bendeda/bend:2.0.40 version
bend 2.0.40
```

A tag-based `FROM` would have let the same command pull a newer Debian point release
and produce a different image under the same tag. What is pinned is what runs.

Two statements of one pin can still drift, so `tools/check_base_pins.py` reads them
both and fails when they disagree: a `FROM` digest that is not the one `offline_bases`
records, a `FROM` of an external image that names a tag instead of a digest, an `ARG`
with no default behind a `FROM` (nothing to check offline), and a pin left in the lock
after no Dockerfile uses it. A `FROM bendeda/...` is a prerequisite this repository
builds, so a tag is what it has and the guard leaves it alone. The `docker pull` steps in
CI are the third statement of the same pin, and they are checked the same way: a pull by
tag, a pull of a digest the lock does not record, or a lock entry no workflow pulls all
fail, because an offline build cannot pull and that step is the only way a base reaches
the store. It runs in the hygiene job and in `pre-commit`; `tests/test_check_base_pins.py`
covers each drift path and runs the guard over this repository's own files.

### Harness

```console
$ docker build --network=none -f docker/Dockerfile.harness -t bendeda/harness:0.0.1 .
#14 DONE 27.7s
$ docker run --rm bendeda/harness:0.0.1 --version
bendeda 0.0.1
$ docker run --rm --entrypoint node bendeda/harness:0.0.1 --version
v20.20.2
```

Two trades: Node comes from `node:20-bookworm-slim` rather than bookworm's package,
and the package is on `PYTHONPATH` because installing it would need a PEP 517 backend
from the network (the `tests` job runs `pip install -e .` instead).

### Bend

```console
$ curl -fsSL -o docker/archives/bend-2.0.40-linux-x64.tar.gz \
    https://github.com/bendlang/bend/releases/download/v2.0.40/bend-2.0.40-linux-x64.tar.gz
$ sha256sum docker/archives/bend-2.0.40-linux-x64.tar.gz
c9ff8d67bd903fb6ad9a26b43d8a62c01021de82a44d55ce4a3dcd4732113d6b   (matches docker/versions.lock)
$ docker build --network=none -f docker/Dockerfile.bend -t bendeda/bend:2.0.40 .
#10 DONE 22.7s
$ docker run --rm bendeda/bend:2.0.40 version
bend 2.0.40
```

`docker/Dockerfile.bend` mounts `docker/archives/` and prefers a staged archive: when it
is present, the build runs no `curl`, installs no CA bundle and does no `apt-get`. The
digest check runs on both paths, so a staged file is verified rather than trusted.
`docker/archives/*.tar.gz` is gitignored; the directory keeps a README.

**Reproducing it (2026-12-07).** Two `--no-cache` builds produced the same layers
(`sha256:60622903...`, `sha256:8e42c239...`, `sha256:db7a96bb...` and the empty diff
`sha256:5f70bf18...`), 249,715,124 bytes, and `bend 2.0.40` inside the result. The
extraction layer's digest is the one the 36 MB probe in the suite section produced from the
same archive, which is the cross-check that the layer is measuring the archive rather than
the clock. Three changes got it there: the archive is bind-mounted instead of copied (a
`COPY` layer is stamped with the build clock), the extraction and the mtime rewrite share
the `RUN` (a layer's tar keeps the mtimes its files had when that step finished), and
`/work` is made by the `useradd` `RUN` rather than by `WORKDIR`, which would have added a
layer after the last normalisation.

### Why not a mirror on an internal Docker network

The earlier plan was a mirror container on `docker network create --internal` and a
build attached to it. The Dockerfile side worked — `BEND_BASE_URL`, `BEND_PROTO` and
`OSS_CAD_BASE_URL`, `OSS_CAD_PROTO` exist and default to TLS on github.com — but the
build side does not:

```console
$ docker build --network=bendeda-offline --build-arg BEND_BASE_URL=http://bendeda-mirror:8000 .
ERROR: failed to build: network mode "bendeda-offline" not supported by buildkit
       — you can define a custom network for your builder using the network
       driver-opt in buildx create
```

BuildKit accepts only `default`, `none` and `host`. The documented workaround is a
`docker-container` builder created with `--driver-opt network=<name>`, but that builder
must pull its own base images, which an internal network forbids — so it moves the
problem rather than solving it. Staging the archive in the context is strictly
stronger: the build has no HTTP client at all.

The two `*_PROTO` arguments stay, because they are what would make a mirror work if a
future builder can attach to one; with a staged archive they are unused.

### OSS CAD Suite

The suite cannot install its own prerequisites offline — `g++`, `make`, `zlib` and
`readline` come from Debian's archive, and a mirror of release tarballs cannot supply
packages — so the image is split in two:

| Image | Network | Why |
|---|---|---|
| `bendeda/oss-cad-base:2026-11-20` (`docker/Dockerfile.oss-cad-base`) | needed, built once | the apt packages; a prerequisite, not a published artifact |
| `bendeda/oss-cad:2026-11-20` (`docker/Dockerfile.oss-cad`) | **none** | the suite itself, from a staged archive |

```console
$ curl -fsSL -o docker/archives/oss-cad-suite-linux-x64-20261120.tgz \
    https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-11-20/oss-cad-suite-linux-x64-20261120.tgz
$ sha256sum docker/archives/oss-cad-suite-linux-x64-20261120.tgz
6e200a57cb7cc47a8a1a4772e3feda3777917edcb3fa5e8ee5743d962d265a7e   (754,324,403 bytes; matches docker/versions.lock)
$ docker build -f docker/Dockerfile.oss-cad-base -t bendeda/oss-cad-base:2026-11-20 .
#6 DONE 52.3s
$ docker build --network=none -f docker/Dockerfile.oss-cad -t bendeda/oss-cad:2026-11-20 .
#11 DONE 232.3s
$ docker run --rm bendeda/oss-cad:2026-11-20 yosys -V
Yosys 0.71+59 (git sha1 d9358f38c, Release, Clang /usr/bin/clang++ 21.1.8)
$ docker run --rm bendeda/oss-cad:2026-11-20 verilator --version
Verilator 5.055 devel rev v5.054-340-g53a72711e (mod)
```

The 232 s is mostly the 754 MB archive crossing the daemon's build context, not
compilation; the unpacked image is 5.35 GB. What matters is the second line: the build
that produced those binaries had no route off the machine.

With the image present, `tests.test_vector_path` runs its Verilator DUT instead of
skipping it — 27 tests, OK, 114.9 s — which is the check that the tools work rather than
merely answer `--version`.

A `--network=none` build cannot pull, so the base image is a prerequisite that must be
built first; `docker/versions.lock` records the pinned inputs. The base is pinned by
Debian digest rather than by tag, because `debian:bookworm-slim` is a moving name.

**Reproducing the base (2026-12-07).** Two `--no-cache` builds of
`Dockerfile.oss-cad-base` minutes apart used to disagree at the `apt-get install` layer:
installed files carry the install time as their mtime. The layer now deletes apt's logs
and `/var/cache/ldconfig/aux-cache`, rewrites every mtime newer than
`SOURCE_DATE_EPOCH=1795132800` (2026-11-20T00:00:00Z) to that value, and fails the build
if any path is left newer instead of claiming a reproducibility it does not have. On
this development host (Docker 29.9.3, containerd snapshotter) two builds two minutes
apart then produced the same two layers (`sha256:60622903...` and
`sha256:614f4a96...`), the same config, and the same 518,079,933-byte size. The image
*id* still differs (`0a8a9cf5...` against `d98e8ecc...`), because the id covers the
build's creation time too; that is why a `tf run` report records the id for a within-job
binding and the archive digest for what actually produced the simulator.

The pair was built again the same day, from a fresh `apt-get` fetch: the same two layers
and 518,079,933 bytes in both, with ids `779f775f...` and `b4ca95fc...`. One other build of
those two layers read 518,084,029 bytes. Four reads of one number and one of another over
identical layer content is the case the recorded-and-not-compared rule exists for.

Before that fix the same pair differed at layer 1 while keeping the same size. Exporting
both filesystems and hashing all 9,435 entries located one content difference,
`/var/cache/ldconfig/aux-cache`, whose body is the mtimes of the libraries `ldconfig`
saw; the eleven other differing entries were the container runtime's own mounts
(`/etc/hosts`, `/dev`, `.dockerenv`), which are not in any image layer.

**The suite image itself (2026-12-07).** One `--no-cache` build of
`docker/Dockerfile.oss-cad` over the staged 754,324,403-byte archive completed with seven
layers — the first two are the toolchain base's (`sha256:60622903...`,
`sha256:ddb4aa62...`, which is what `docker image inspect` reports for
`bendeda/oss-cad-base:2026-11-20`), then `sha256:0959f2fd...`, `sha256:b8222f3a...`,
`sha256:9989e108...`, `sha256:04d816ed...` and the empty diff `sha256:5f70bf18...` —
config `sha256:e2c3987c...`, 7,254,825,958 bytes unpacked, and `yosys 0.71+59` answers
inside it. That list describes the *old* Dockerfile's shape, so the comparison it left owed
was two builds of the new one, not a diff against this list; the paragraphs below run it.
A second build's steps complete, but exporting a second 7.2 GB image stalls at `exporting layers` with the builder at ~0 % CPU and no
further writes: four times, the last of them with
`--output type=oci,dest=…,tar=false`, which skips the image store and writes blobs into a
directory. The store is therefore not the cause, and a different exporter is not the
remedy. Export size is what the limit follows — the 516 MB toolchain base exports in
105.9 s and a 116 MB probe in 3.6 s on the same daemon.

The layer question does not need that export to be answered, and answering it corrected
what this note said first. Pairs of `--no-cache` builds of a probe — the digest-pinned
Debian base, a real `tar -xzf` of the 36 MB Bend release archive into `/opt/bend`, the
same `find` the images use to rewrite every mtime newer than `SOURCE_DATE_EPOCH` — gave
this rule:

| Shape | Two builds | Size |
|---|---|---|
| `COPY docker/archives/`, rewrite in a later RUN | the extract layer differs too | — |
| `COPY docker/archives/`, rewrite in the same RUN | the extract and `useradd` layers match; the `COPY` layer still differs | 322,024,812 |
| `RUN --mount=type=bind`, rewrite in the same RUN | **identical** (`sha256:60622903...`, `sha256:8e42c239...`, `sha256:e2297f0b...`) | 249,703,542 |

A layer's tar carries the mtimes its files had when that step finished, so a rewrite in a
*later* RUN does not reach back into an earlier one. That is why the copy is not the whole
story, and why the toolchain base above is reproducible: its rewrite is in the same RUN as
`apt-get install`. A layer is reproducible when the step that writes a file also
normalises it, and a `COPY` can never do that because it is its own instruction.

So the fix has two halves, both now in `docker/Dockerfile.oss-cad`: the archive is
bind-mounted at `/archives` instead of copied, and the extraction, the tool checks and the
rewrite share one `RUN`. The mount is read-only and newer than the epoch, so it is pruned
from the walk — an unpruned one fails with `touch: setting times of '/archives': Read-only
file system`, which is how that was found. Mounting also removes the 754 MB that the old
`rm -rf /opt/archives` only hid behind a whiteout.

Then the suite image itself was built twice, and the comparison this note had left owed was
read: two `--no-cache` builds of the mounted shape gave the same five layers —
`sha256:60622903...` and `sha256:ddb4aa62...` (the base's two), `sha256:18fa5ec1...`,
`sha256:aca937f8...` and the empty diff `sha256:5f70bf18...` — at 3,894,190,659 and
3,894,190,649 bytes over the 2026-11-24 base, with `yosys 0.71+59`, `verilator 5.055` and
the archive marker inside both. That base was rebuilt on 2026-12-07 and its apt layer moved,
so this list was re-measured over a fresh base and now sits under `superseded`; the list the
check compares against is the fresh-base one, described below. The image ids still differ, because the id covers the config and the config carries
the build time; the layer list is what a rebuild can promise. Both exports finished (553.0 s
and 601.5 s) where four attempts at the 7.2 GB shape stalled, so the size limit is now
measured from both sides instead of inferred from a 516 MB base and a 116 MB probe. A report
still ties two runs by the archive digest, since the id does not survive a rebuild.

`docker/Dockerfile.bend` was given the same shape separately, and its layer list is measured
the same way (see the Bend section above).

The lock pins the archive, and the digest check enforces that; the Dockerfile pins the
Debian input and the build clock. Publishing either image is still gated on criterion
3's GPL/LGPL notice review — building one locally, with the packages named in
`Dockerfile.oss-cad-base`, is what this change can honestly claim.

## Reproducing the checks

CI enforces all three paths: `harness-image` pulls its two base images by digest and
builds with `--network=none`; `bend-image` pulls the Debian digest, stages the release
archive and builds with `--network=none`; `oss-cad-image` stages the suite archive,
builds the toolchain base, then builds the suite with `--network=none`. The commands
above are the same ones, run locally.

`tools/check_image_reproducible.py` answers the layer question for one image without an
export: it builds the Dockerfile twice with `--no-cache` (and, unless told otherwise,
`--network=none`), reads each result's `RootFS.Layers`, and compares them. Exit `0` means
the lists are identical, `1` names the layer that differs with both digests, and `3` means
it could not measure — no daemon, no Dockerfile, or a build that failed. `make
reproduce-images` runs it for the Bend image, the one small enough to build twice here;
the suite image is meant for a host where a 6.5 GB build finishes.

`--baseline docker/layers.lock` adds a second question to the two builds: does the result
still match the list that was measured before? Two builds agreeing only says the Dockerfile
is deterministic today, and a change that quietly re-baselined itself would pass that. The
record is keyed by Dockerfile and holds `layers` (the pass condition) and `size`, which is
printed but not compared because it covers the config, which carries the build time — the
suite's two builds over the 2026-11-24 base were 3,894,190,659 and 3,894,190,649 bytes with
identical layers, and over a fresh base both were 3,873,853,706.
`--write-baseline` writes a new record, and only after the two builds agree. The suite's
five layers and the seven the `COPY` shape produced (under `superseded`) are in the same
file.

`--image NAME` asks the same baseline question about an image that already exists, without
building anything, which is what CI does with the suite image it has just built. That image's
record says `"base_layers": 2`: the first two layers are the toolchain base's, and a base
rebuilt from Debian's archive has a different apt layer as soon as the archive's package
versions move (a fresh base on 2026-12-07 gave `sha256:614f4a96...` and 518,084,029 bytes
where an earlier one gave `sha256:ddb4aa62...` and 516,039,631). They are recorded, so the
list reads as the image's, and not compared. Neither is `size`, and this pair is why: the
same two layers read 518,079,933 bytes in four builds and 518,084,029 in a fifth, so the
figure is not a function of the layer content alone. The
layers after the base's are the record's pass condition.

That second layer list is also the one place the size question was answered. The suite's
`Size` fell from 7,254,825,958 to 3,873,853,706 bytes when the archive stopped being
copied (3,894,190,659 over the 2026-11-24 base, so the base moves this figure too),
and only the archive's 754,324,403 are attributable by name. `docker image inspect`'s `.Size`
is not the sum of the layers `docker history` reports — the stored 2026-11-24 image reads
5,351,124,644 while its sixteen history entries sum to 3,739,721,790 — so the rest cannot be
split into layer-sized parts from the digests that survive the image, and it stays
unattributed rather than explained.
