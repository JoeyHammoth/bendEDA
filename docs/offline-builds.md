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
builds, so a tag is what it has and the guard leaves it alone. It runs in the hygiene
job and in `pre-commit`; `tests/test_check_base_pins.py` covers each drift path and
runs the guard over this repository's own files.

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

`docker/Dockerfile.bend` copies `docker/archives/` and prefers a staged archive:
when it is present, the build runs no `curl`, installs no CA bundle and does no
`apt-get`. The digest check runs on both paths, so a staged file is verified rather
than trusted. `docker/archives/*.tar.gz` is gitignored; the directory keeps a README.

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

Before that fix the same pair differed at layer 1 while keeping the same size. Exporting
both filesystems and hashing all 9,435 entries located one content difference,
`/var/cache/ldconfig/aux-cache`, whose body is the mtimes of the libraries `ldconfig`
saw; the eleven other differing entries were the container runtime's own mounts
(`/etc/hosts`, `/dev`, `.dockerenv`), which are not in any image layer.

**The suite image itself (2026-12-07).** One `--no-cache` build of
`docker/Dockerfile.oss-cad` over the staged 754,324,403-byte archive completed with seven
layers — the first is the toolchain base's `sha256:60622903...`, the suite's own
`sha256:ddb4aa62...` — config `sha256:e2c3987c...` and 7,254,825,958 bytes unpacked, and
`yosys 0.71+59` answers inside it. A second build's steps complete, but exporting a
second 7.2 GB image stalls at `exporting layers` with the builder at ~0 % CPU and no
further writes: four times, the last of them with
`--output type=oci,dest=…,tar=false`, which skips the image store and writes blobs into a
directory. The store is therefore not the cause, and a different exporter is not the
remedy. Export size is what the limit follows — the 516 MB toolchain base exports in
105.9 s and a 116 MB probe in 3.6 s on the same daemon.

The layer question does not need that export to be answered. Two builds of a Dockerfile
whose only step is `COPY docker/archives/` on the same digest-pinned base produce
different layers: `sha256:32c1c1b8...` and `sha256:45f9da10...`. Unpacking both, the
staged file is identical and keeps its own mtime (`2026-11-20 11:00` in both), and the
two directories Docker creates carry each build's wall clock — `opt/` at 14:15 and 14:23,
`opt/archives/` at 14:15 and 14:21 — which is the whole of the difference. A third build
left the staged file at the build's own clock and produced a third digest; the pair that
agreed on the file's mtime already disagrees, so the directory entries are enough on
their own.

The consequence is exact rather than a measurement gap: **as written, the suite image
cannot have an identical layer list across two builds**, whatever the exporter does,
because the `COPY` of the archive is a layer that no normalisation reaches. The fix is
not a bigger host or a longer wait: `RUN --mount=type=bind`, mounting `docker/archives`
at `/opt/archives`, keeps the archive out of the image altogether — it also removes
the 754 MB that the later `rm -rf /opt/archives` only hides — and leaves the `RUN`
layers, which already rewrite every mtime newer than `SOURCE_DATE_EPOCH`. That change is
recorded here rather than made in this pull request: it changes the shipped image, and
the run that would show its layer list is the export this host stalls on. What is
measured is the toolchain base above; the cross-build tie a report cites is the archive
digest, not a layer comparison.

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
