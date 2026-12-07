#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a Dockerfile twice, compare the two images' layer lists, and check them against a record.

A layer list is the part of "this image is reproducible" that can be read without
exporting the image. Exporting is what stalls on a host with a small disk or a slow
store — a 7.2 GB image stalled four times here — while `docker image inspect
--format '{{json .RootFS.Layers}}'` needs nothing but the local store.

The comparison is exact and per layer, so it also says where two builds part company:

```console
$ python tools/check_image_reproducible.py docker/Dockerfile.bend
build 1: 4 layer(s)
build 2: 4 layer(s)
identical: every layer digest matches (249,715,124 bytes)
```

Two builds agreeing only says the Dockerfile is deterministic today. `--baseline FILE`
also compares the result against a recorded list, so a Dockerfile change cannot silently
re-baseline itself, and `--write-baseline FILE` is how a deliberate change records a new
one. `docker/layers.lock` is that file for this repository:

```console
$ make reproduce-images
$ python tools/check_image_reproducible.py docker/Dockerfile.bend --write-baseline docker/layers.lock
```

The file is JSON so the check can read and write it:

```json
{"note": "...", "images": {"docker/Dockerfile.bend": {"layers": ["sha256:..."], "size": 249715124, "measured": "2026-12-07"}}}
```

The record is keyed by the Dockerfile path as given on the command line. Only `layers` is
compared: two builds of the same layer list can differ in `size` by a few kilobytes,
because the size covers the config, which carries the build time. `size` is recorded and printed
for a reader, not used as a pass condition. A key other than `images` (this repository
keeps a superseded shape under `superseded`) is left untouched.

An entry may say `"base_layers": N`, which means the first N layers belong to the `FROM`
image and are not this Dockerfile's to promise. They are still recorded, so the list reads
as the image's; only the layers after them are compared. The suite image needs this: its
base is rebuilt from Debian's archive, whose package versions move, so the apt layer is a
different digest a week later while the layers this Dockerfile writes do not move. The
count comes from the entry unless `--base-layers` overrides it, and a count longer than
the record is unmeasurable rather than a pass.

`--image NAME` asks the other question this file exists for: does an image that already
exists match the record? It inspects one image and compares it, without building anything,
which is how CI checks the suite image it has just built. It needs `--baseline`, and it
cannot write one: a record is written only when two builds agree.

Exit codes: 0 identical, and the record matches when one is named; 1 the two builds differ
or the result no longer matches the record; 3 the comparison could not be made (no Docker,
no Dockerfile, an image that cannot be inspected, a build that failed, or no record for
this Dockerfile) — a check that could not run is not a pass.

`BENDEDA_DOCKER` overrides the command (`"python fake-docker.py"`), which is how the
tests drive it without a daemon. The images it leaves behind are tagged `<tag>:a` and
`<tag>:b`; remove them with `docker rmi` when the measurement is recorded.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

EXIT_IDENTICAL = 0
EXIT_DIFFERENT = 1
EXIT_UNMEASURABLE = 3

DEFAULT_TIMEOUT = 3600

BASELINE_NOTE = (
    "Written by tools/check_image_reproducible.py --write-baseline; compared by "
    "--baseline. Keyed by the Dockerfile path. Only `layers` is a pass condition: `size` "
    "covers the config, which carries the build time, so two builds of one layer list can "
    "differ in it by a few kilobytes."
)


def docker_command() -> list[str]:
    """The Docker command, resolved when it is used so a test can set the variable.

    Split with POSIX rules everywhere except Windows, where those rules would eat the
    backslashes in an interpreter path (`C:\\\\Python\\\\python.exe` becomes `C:Python...`).
    """
    return shlex.split(os.environ.get("BENDEDA_DOCKER", "docker"), posix=(os.name != "nt"))


def run(argv: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    """Run a command, turning the two ways it cannot into an ordinary non-zero result."""
    try:
        return subprocess.run(
            argv, capture_output=True, text=True, timeout=timeout, check=False
        )
    except FileNotFoundError as error:
        return subprocess.CompletedProcess(argv, 127, "", f"{argv[0]}: {error.strerror}")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(
            argv, 124, "", f"{argv[0]}: no answer after {timeout}s"
        )


def _tail(text: str, lines: int = 15) -> str:
    kept = [line for line in text.splitlines() if line.strip()][-lines:]
    return "\n".join(kept)


def layers(image: str, timeout: int) -> list[str] | None:
    """The image's layer diff_ids, or None when the daemon cannot answer."""
    result = run(
        [*docker_command(), "image", "inspect", "--format", "{{json .RootFS.Layers}}", image],
        timeout,
    )
    if result.returncode != 0:
        print(f"{image}: docker image inspect failed\n{_tail(result.stderr)}", file=sys.stderr)
        return None
    try:
        value = json.loads(result.stdout or "[]")
    except json.JSONDecodeError:
        print(f"{image}: docker image inspect did not print JSON", file=sys.stderr)
        return None
    return [str(layer) for layer in value]


def size(image: str, timeout: int) -> int | None:
    """The image's recorded size in bytes, or None when it cannot be read as one."""
    result = run(
        [*docker_command(), "image", "inspect", "--format", "{{.Size}}", image], timeout
    )
    text = result.stdout.strip()
    return int(text) if result.returncode == 0 and text.isdigit() else None


def key_for(dockerfile: Path) -> str:
    """The record's key: the path as given, with POSIX separators and no leading `./`."""
    text = dockerfile.as_posix()
    return text[2:] if text.startswith("./") else text


def load_baseline(path: Path) -> dict | None:
    """The baseline as a dict; `{}` when the file does not exist, None when it is unusable."""
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        print(f"{path}: not a readable baseline ({error})", file=sys.stderr)
        return None
    if not isinstance(value, dict):
        print(f"{path}: a baseline must be a JSON object", file=sys.stderr)
        return None
    return value


def recorded(baseline: dict, key: str) -> list[str] | None:
    """The layers recorded for `key`, or None when the record is absent or malformed."""
    images = baseline.get("images")
    entry = images.get(key) if isinstance(images, dict) else None
    value = entry.get("layers") if isinstance(entry, dict) else None
    if not isinstance(value, list) or not all(isinstance(layer, str) for layer in value):
        return None
    return list(value)


def base_layers_of(baseline: dict, key: str) -> int | None:
    """How many recorded layers the `FROM` image contributes; 0 when the entry omits it.

    None means the entry says something that is not a whole, non-negative number, which is
a record this tool cannot read rather than a count of zero.
    """
    images = baseline.get("images")
    entry = images.get(key) if isinstance(images, dict) else None
    value = entry.get("base_layers", 0) if isinstance(entry, dict) else 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def report_difference(
    first: list[str], second: list[str], left: str, right: str, offset: int = 0
) -> None:
    """Print which layers two lists disagree on, without printing all the ones they share."""
    for index in range(max(len(first), len(second))):
        a = first[index] if index < len(first) else "(absent)"
        b = second[index] if index < len(second) else "(absent)"
        print(f"  layer {index + 1 + offset}: {'same' if a == b else 'DIFFERS'}", file=sys.stderr)
        if a != b:
            print(f"    {left}: {a}", file=sys.stderr)
            print(f"    {right}: {b}", file=sys.stderr)


def check_baseline(
    path: Path,
    key: str,
    measured: list[str],
    built_size: int | None,
    base_layers: int | None = None,
) -> int:
    baseline = load_baseline(path)
    if baseline is None:
        return EXIT_UNMEASURABLE
    expected = recorded(baseline, key)
    if expected is None:
        print(
            f"{path}: no layer record for {key}; record one with --write-baseline",
            file=sys.stderr,
        )
        return EXIT_UNMEASURABLE
    skip = base_layers_of(baseline, key) if base_layers is None else base_layers
    if skip is None:
        print(f"{path}: {key} has a `base_layers` that is not a whole number", file=sys.stderr)
        return EXIT_UNMEASURABLE
    if skip > min(len(expected), len(measured)):
        print(
            f"{path}: {key} says the first {skip} layer(s) are the base image's, but the "
            f"record has {len(expected)} and this build {len(measured)}",
            file=sys.stderr,
        )
        return EXIT_UNMEASURABLE
    if expected[skip:] != measured[skip:]:
        print(f"{path}: {key} no longer matches its record", file=sys.stderr)
        report_difference(expected[skip:], measured[skip:], "recorded", "measured", skip)
        print(
            "Either the Dockerfile changed on purpose — record the new list with "
            "--write-baseline and say why — or a step that writes a file stopped "
            "normalising its mtimes.",
            file=sys.stderr,
        )
        return EXIT_DIFFERENT
    entry = baseline["images"][key]
    was = entry.get("size") if isinstance(entry.get("size"), int) else None
    note = f", recorded {was:,} bytes" if was is not None else ""
    if built_size is not None and was is not None and built_size != was:
        note += f" (this build: {built_size:,}; size is not compared)"
    scope = (
        f"{len(expected) - skip} layer(s) after the base image's {skip}"
        if skip
        else f"{len(expected)} layer(s)"
    )
    print(f"baseline: {scope} match {path} under {key}{note}")
    return EXIT_IDENTICAL


def write_baseline(
    path: Path,
    key: str,
    measured: list[str],
    built_size: int | None,
    base_layers: int | None = None,
) -> int:
    baseline = load_baseline(path)
    if baseline is None:
        return EXIT_UNMEASURABLE
    images = baseline.setdefault("images", {})
    if not isinstance(images, dict):
        print(f"{path}: `images` is not an object", file=sys.stderr)
        return EXIT_UNMEASURABLE
    entry: dict[str, object] = {"layers": measured}
    # A caller that does not restate the count keeps the one the entry already had, so
    # rewriting a record does not quietly drop the reason its first layers are exempt.
    kept = base_layers_of(baseline, key) or 0
    count = kept if base_layers is None else base_layers
    if count:
        entry["base_layers"] = count
    if built_size is not None:
        entry["size"] = built_size
    entry["measured"] = datetime.date.today().isoformat()
    images[key] = entry
    baseline.setdefault("note", BASELINE_NOTE)
    try:
        path.write_text(json.dumps(baseline, indent=2) + "\n", encoding="utf-8")
    except OSError as error:
        print(f"{path}: cannot write the baseline ({error})", file=sys.stderr)
        return EXIT_UNMEASURABLE
    print(f"recorded {key}: {len(measured)} layer(s) in {path}")
    return EXIT_IDENTICAL


def build(dockerfile: Path, tag: str, context: Path, build_args: list[str], network: str, timeout: int) -> bool:
    argv = [
        *docker_command(),
        "build",
        "--no-cache",
        f"--network={network}",
        "-f",
        str(dockerfile),
        "-t",
        tag,
        *build_args,
        str(context),
    ]
    print(f"building {tag} ...", flush=True)
    result = run(argv, timeout)
    if result.returncode != 0:
        print(f"build of {tag} failed (exit {result.returncode})", file=sys.stderr)
        print(_tail(result.stdout + result.stderr), file=sys.stderr)
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dockerfile", type=Path)
    parser.add_argument("--context", type=Path, default=Path("."))
    parser.add_argument("--tag", default="bendeda/reproduce-check")
    parser.add_argument(
        "--build-arg",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="passed through to both builds; repeatable",
    )
    parser.add_argument(
        "--network",
        default="none",
        help="the build's network mode (default: none, the offline build's claim)",
    )
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="per build, seconds")
    parser.add_argument(
        "--image",
        metavar="NAME",
        help="inspect this image instead of building; needs --baseline",
    )
    parser.add_argument(
        "--base-layers",
        type=int,
        default=None,
        metavar="N",
        help="how many leading layers the FROM image contributes (default: the record's count)",
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--baseline",
        type=Path,
        metavar="FILE",
        help="also compare the result against the record for this Dockerfile",
    )
    action.add_argument(
        "--write-baseline",
        type=Path,
        metavar="FILE",
        help="record this build's layers for this Dockerfile, then exit 0",
    )
    args = parser.parse_args(argv)

    if not args.dockerfile.exists():
        print(f"no such Dockerfile: {args.dockerfile}", file=sys.stderr)
        return EXIT_UNMEASURABLE

    if args.base_layers is not None and args.base_layers < 0:
        print("--base-layers must be zero or more", file=sys.stderr)
        return EXIT_UNMEASURABLE

    key = key_for(args.dockerfile)

    if args.image is not None:
        if args.write_baseline is not None:
            print(
                "--image inspects one image; a baseline is written only when two builds agree",
                file=sys.stderr,
            )
            return EXIT_UNMEASURABLE
        if args.baseline is None:
            print(
                "--image compares one image and needs a record to compare it with: "
                "pass --baseline",
                file=sys.stderr,
            )
            return EXIT_UNMEASURABLE
        found = layers(args.image, args.timeout)
        if found is None:
            return EXIT_UNMEASURABLE
        print(f"{args.image}: {len(found)} layer(s)", flush=True)
        return check_baseline(
            args.baseline, key, found, size(args.image, args.timeout), args.base_layers
        )

    measured: list[list[str]] = []
    for suffix in ("a", "b"):
        image = f"{args.tag}:{suffix}"
        if not build(args.dockerfile, image, args.context, args.build_arg, args.network, args.timeout):
            return EXIT_UNMEASURABLE
        found = layers(image, args.timeout)
        if found is None:
            return EXIT_UNMEASURABLE
        print(f"build {suffix}: {len(found)} layer(s)", flush=True)
        measured.append(found)

    first, second = measured
    if first != second:
        print(f"{args.dockerfile}: the two builds have different layer lists", file=sys.stderr)
        report_difference(first, second, "a", "b")
        print(
            "A layer is reproducible when the step that writes a file also normalises it; a "
            "COPY of an archive never can.",
            file=sys.stderr,
        )
        return EXIT_DIFFERENT

    built_size = size(f"{args.tag}:a", args.timeout)
    shown = f"{built_size:,}" if built_size is not None else "unknown"
    print(f"identical: every layer digest matches ({shown} bytes)")

    if args.write_baseline is not None:
        return write_baseline(
            args.write_baseline, key, first, built_size, args.base_layers
        )
    if args.baseline is not None:
        return check_baseline(args.baseline, key, first, built_size, args.base_layers)
    return EXIT_IDENTICAL


if __name__ == "__main__":
    raise SystemExit(main())
