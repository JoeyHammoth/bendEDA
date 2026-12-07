#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a Dockerfile twice and compare the two images' layer lists.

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

Exit codes: 0 identical, 1 the layer lists differ, 3 the comparison could not be made
(no Docker, no Dockerfile, or a build that failed) — a check that could not run is not a
pass.

`BENDEDA_DOCKER` overrides the command (`"python fake-docker.py"`), which is how the
tests drive it without a daemon. The images it leaves behind are tagged
`<tag>:a` and `<tag>:b`; remove them with `docker rmi` when the measurement is recorded.
"""

from __future__ import annotations

import argparse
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


def docker_command() -> list[str]:
    """The Docker command, resolved when it is used so a test can set the variable.

    Split with POSIX rules everywhere except Windows, where those rules would eat the
    backslashes in an interpreter path (`C:\\Python\\python.exe` becomes `C:Python...`).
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
    args = parser.parse_args(argv)

    if not args.dockerfile.exists():
        print(f"no such Dockerfile: {args.dockerfile}", file=sys.stderr)
        return EXIT_UNMEASURABLE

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
    if first == second:
        size = run(
            [*docker_command(), "image", "inspect", "--format", "{{.Size}}", f"{args.tag}:a"],
            args.timeout,
        ).stdout.strip()
        print(f"identical: every layer digest matches ({size} bytes)")
        return EXIT_IDENTICAL

    print(f"{args.dockerfile}: the two builds have different layer lists", file=sys.stderr)
    for index in range(max(len(first), len(second))):
        left = first[index] if index < len(first) else "(absent)"
        right = second[index] if index < len(second) else "(absent)"
        print(f"  layer {index + 1}: {'same' if left == right else 'DIFFERS'}", file=sys.stderr)
        if left != right:
            print(f"    a: {left}", file=sys.stderr)
            print(f"    b: {right}", file=sys.stderr)
    print(
        "A layer is reproducible when the step that writes a file also normalises it; a "
        "COPY of an archive never can.",
        file=sys.stderr,
    )
    return EXIT_DIFFERENT


if __name__ == "__main__":
    raise SystemExit(main())
