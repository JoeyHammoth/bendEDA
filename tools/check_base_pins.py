#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fail when a Dockerfile's `FROM` digest and `docker/versions.lock` disagree.

`offline_bases` in the lock is a record; the `FROM` lines are what the build reads.
Those are two statements of one pin, and they drift silently: a digest bumped in the
lock and not in the Dockerfile leaves a document describing an image nobody builds,
and a digest bumped in the Dockerfile and not in the lock leaves a record that says
the old image was used. Neither shows up in any other check — the build succeeds
either way.

The rules:

- a `FROM` that names a digest must name the digest `offline_bases` records for that
  base, and it must be a base the lock records at all;
- a `FROM` of an external image must name a digest (a tag is a moving name);
- a `FROM` of `bendeda/...` is a prerequisite this repository builds, so a tag is
  what it has and it is not compared with `offline_bases`;
- every `offline_bases` entry must be a `FROM` in some Dockerfile, so a pin cannot
  rot in the lock after the Dockerfile stops using it.

`ARG` indirection is resolved from the `ARG` default (`ARG BASE=debian:...` then
`FROM ${BASE}`), because that is how the two offline Dockerfiles name their bases.
A `FROM` of a variable with no default cannot be checked offline, so it fails.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

DEFAULT_LOCK = Path("docker/versions.lock")
DEFAULT_PATTERN = "docker/Dockerfile*"

DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
FROM = re.compile(r"^FROM\s+(?:--platform=\S+\s+)?(\S+)", re.IGNORECASE)
ARG = re.compile(r"^ARG\s+([A-Za-z_][A-Za-z0-9_]*)(?:=(.*))?$", re.IGNORECASE)
VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")

# Images this repository builds itself. A tag is the only name they have: they are
# not in a registry, and `offline_bases` is about images a build may assume are present.
LOCAL_PREFIX = "bendeda/"


@dataclass(frozen=True)
class Base:
    path: Path
    line: int
    ref: str


def _code(line: str) -> str:
    """Drop a Dockerfile comment. A digest and a tag never contain `#`."""
    return line.split("#", 1)[0].strip()


def split_ref(ref: str) -> tuple[str, str | None]:
    """`debian:bookworm-slim@sha256:...` -> (`debian`, `sha256:...`)."""
    head, at, digest = ref.partition("@")
    repo = head.split(":")[0]
    return repo, (digest if at else None)


def locked_bases(lock: Path) -> dict[str, str]:
    """Read the `offline_bases` block without a YAML parser: it is two levels deep."""
    bases: dict[str, str] = {}
    inside = False
    for raw in lock.read_text(encoding="utf-8").splitlines():
        line = _code(raw)
        if raw.startswith("offline_bases:"):
            inside = True
            continue
        if not inside:
            continue
        if line and not raw[:1].isspace():
            break
        if not line:
            continue
        name, _, value = line.partition(":")
        bases[name.strip()] = value.strip().strip('"').strip("'")
    return bases


def _substitute(ref: str, args: dict[str, str]) -> str | None:
    missing = False

    def replace(match: re.Match[str]) -> str:
        nonlocal missing
        value = args.get(match.group(1) or match.group(2))
        if not value:
            missing = True
            return match.group(0)
        return value

    resolved = VARIABLE.sub(replace, ref)
    return None if missing else resolved


def from_lines(path: Path) -> tuple[list[Base], list[str]]:
    """Every `FROM` in the file, with `ARG` defaults substituted."""
    args: dict[str, str] = {}
    found: list[Base] = []
    problems: list[str] = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = _code(raw)
        if not line:
            continue
        if match := ARG.match(line):
            name = match.group(1)
            default = match.group(2)
            args[name] = default.strip().strip('"').strip("'") if default else ""
            continue
        if match := FROM.match(line):
            ref = _substitute(match.group(1), args)
            if ref is None:
                problems.append(
                    f"{path}:{number}: FROM {match.group(1)} names a variable with no ARG default"
                )
                continue
            found.append(Base(path, number, ref))
    return found, problems


def main(argv: list[str] | None = None) -> int:
    """Run the guard. `argv` excludes the program name, as `sys.argv[1:]` does."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dockerfiles", nargs="*", type=Path, help=f"default: {DEFAULT_PATTERN}")
    parser.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    # Intermixed, so `check_base_pins.py docker/Dockerfile.bend --lock other.lock`
    # reads the way it is typed; plain `parse_args` refuses a positional after an
    # option once the `nargs="*"` list has been closed.
    args = parser.parse_intermixed_args(argv)

    if not args.lock.exists():
        print(f"base pin guard: no {args.lock}", file=sys.stderr)
        return 1
    locked = locked_bases(args.lock)
    if not locked:
        # An empty block would make every rule below vacuous, which is a pass that
        # checked nothing.
        print(f"base pin guard: {args.lock} has no offline_bases block", file=sys.stderr)
        return 1

    paths = args.dockerfiles or sorted(Path().glob(DEFAULT_PATTERN))
    if not paths:
        print(f"base pin guard: no Dockerfile matches {DEFAULT_PATTERN}", file=sys.stderr)
        return 1

    recorded: dict[str, tuple[str, str]] = {}
    for name, ref in locked.items():
        repo, digest = split_ref(ref)
        if digest is None or not DIGEST.match(digest):
            print(
                f"base pin guard: {args.lock} offline_bases.{name} is not a digest pin ({ref})",
                file=sys.stderr,
            )
            return 1
        recorded[repo] = (name, digest)

    problems: list[str] = []
    pinned = 0
    local = 0
    seen: set[str] = set()
    for path in paths:
        if not path.exists():
            problems.append(f"{path}: not found")
            continue
        bases, found = from_lines(path)
        problems.extend(found)
        for base in bases:
            repo, digest = split_ref(base.ref)
            seen.add(repo)
            if digest is None:
                if repo.startswith(LOCAL_PREFIX):
                    local += 1
                    continue
                problems.append(f"{path}:{base.line}: FROM {base.ref} names a tag, not a digest")
                continue
            if not DIGEST.match(digest):
                problems.append(f"{path}:{base.line}: FROM {base.ref} has a malformed digest")
                continue
            if repo not in recorded:
                problems.append(
                    f"{path}:{base.line}: FROM {base.ref} pins a digest {args.lock} does not record"
                )
                continue
            name, want = recorded[repo]
            if want != digest:
                problems.append(
                    f"{path}:{base.line}: FROM {base.ref} disagrees with "
                    f"offline_bases.{name} ({want})"
                )
                continue
            pinned += 1

    # Only when the whole set was scanned: a caller who named one Dockerfile asked about
    # that file, and every other base would look like a pin the tree has dropped.
    if not args.dockerfiles:
        for name, ref in locked.items():
            repo, _ = split_ref(ref)
            if repo not in seen:
                problems.append(
                    f"{args.lock}: offline_bases.{name} ({ref}) is no Dockerfile's FROM"
                )

    if problems:
        print(
            f"base pin guard: a Dockerfile and {args.lock} disagree", file=sys.stderr
        )
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        print("Change the FROM line and the lock together, or drop the pin.", file=sys.stderr)
        return 1

    print(
        f"base pin guard: {pinned} pinned base(s) match {args.lock}; "
        f"{local} local prerequisite(s) built here, not pinned by digest"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
