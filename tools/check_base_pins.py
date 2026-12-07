#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fail when a Dockerfile's `FROM` digest and `docker/versions.lock` disagree.

`offline_bases` in the lock is a record; the `FROM` lines are what the build reads; the
`docker pull` steps in CI are how an offline build gets the base into the store at all.
Those are three statements of one pin, and they drift silently: a digest bumped in the
lock and not in the Dockerfile leaves a document describing an image nobody builds, a
digest bumped in the Dockerfile and not in the lock leaves a record that says the old
image was used, and a pull that names another digest hands the build a base no file
pins. None of the three shows up in any other check — the build succeeds either way.

The rules:

- a `FROM` that names a digest must name the digest `offline_bases` records for that
  base, and it must be a base the lock records at all;
- a `FROM` of an external image must name a digest (a tag is a moving name);
- a `FROM` of `bendeda/...` is a prerequisite this repository builds, so a tag is
  what it has and it is not compared with `offline_bases`;
- a `docker pull` in a CI workflow must name that same digest: an offline build cannot
  pull, so the pull step is the only place the image enters the local store and a pull
  by tag or by another digest makes the build resolve something no file pins;
- every `offline_bases` entry must be a `FROM` in some Dockerfile, so a pin cannot
  rot in the lock after the Dockerfile stops using it;
- every `offline_bases` entry must also be pulled by some workflow that was scanned, for
  the same reason from the other side: a pin listed in the lock and named in a `FROM`,
  with no step putting it in the store, is a build that fails or, worse, resolves a stale
  image. The rule needs a workflow to look at, so a tree with none, or a run that names
  Dockerfiles only, does not trigger it.

`ARG` indirection is resolved from the `ARG` default (`ARG BASE=debian:...` then
`FROM ${BASE}`), because that is how the two offline Dockerfiles name their bases.
A `FROM` of a variable with no default cannot be checked offline, so it fails.

The workflow scan reads the `DEFAULT_WORKFLOWS` globs when no Dockerfile is named,
which is how CI and `pre-commit` call the guard. Naming Dockerfiles asks about those
files, so the scan is skipped then unless `--workflows` names a file to read.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

DEFAULT_LOCK = Path("docker/versions.lock")
DEFAULT_PATTERN = "docker/Dockerfile*"
DEFAULT_WORKFLOWS = (".github/workflows/*.yml", ".github/workflows/*.yaml")

DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
FROM = re.compile(r"^FROM\s+(?:--platform=\S+\s+)?(\S+)", re.IGNORECASE)
ARG = re.compile(r"^ARG\s+([A-Za-z_][A-Za-z0-9_]*)(?:=(.*))?$", re.IGNORECASE)
VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
PULL = re.compile(r"\bdocker\s+pull\s+((?:--\S+\s+)*\S+)")

# Images this repository builds itself. A tag is the only name they have: they are
# not in a registry, and `offline_bases` is about images a build may assume are present.
LOCAL_PREFIX = "bendeda/"


@dataclass(frozen=True)
class Base:
    path: Path
    line: int
    ref: str


def _code(line: str) -> str:
    """Drop a comment. A digest and a tag never contain `#`."""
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


def pull_lines(path: Path) -> list[Base]:
    """Every `docker pull` in a workflow file. A commented-out one is not a pull."""
    pulls: list[Base] = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = _code(raw)
        if not line:
            continue
        for match in PULL.finditer(line):
            pulls.append(Base(path, number, match.group(1)))
    return pulls


def compare(
    base: Base, recorded: dict[str, tuple[str, str]], lock: Path, problems: list[str], verb: str
) -> bool:
    """Check one ref against the lock. True only when it matches a recorded digest."""
    repo, digest = split_ref(base.ref)
    where = f"{base.path}:{base.line}"
    if digest is None:
        problems.append(f"{where}: {verb} {base.ref} names a tag, not a digest")
        return False
    if not DIGEST.match(digest):
        problems.append(f"{where}: {verb} {base.ref} has a malformed digest")
        return False
    if repo not in recorded:
        problems.append(f"{where}: {verb} {base.ref} pins a digest {lock} does not record")
        return False
    name, want = recorded[repo]
    if want != digest:
        problems.append(
            f"{where}: {verb} {base.ref} disagrees with offline_bases.{name} ({want})"
        )
        return False
    return True


def workflow_paths(asked: list[Path] | None, dockerfiles: list[Path]) -> list[Path]:
    """The workflow files to read for `docker pull` digests.

    The default globs are read for a whole-set run (CI, `pre-commit`, `make hygiene`).
    A run that names Dockerfiles is about those files; it reads workflows only when
    `--workflows` asks, so a fixture in a temporary directory is not compared with this
    repository's CI on the side.
    """
    if asked:
        return list(dict.fromkeys(asked))
    if dockerfiles:
        return []
    found: dict[Path, None] = {}
    for pattern in DEFAULT_WORKFLOWS:
        for path in sorted(Path().glob(pattern)):
            found.setdefault(path, None)
    return list(found)


def main(argv: list[str] | None = None) -> int:
    """Run the guard. `argv` excludes the program name, as `sys.argv[1:]` does."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dockerfiles", nargs="*", type=Path, help=f"default: {DEFAULT_PATTERN}")
    parser.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    parser.add_argument(
        "--workflows",
        type=Path,
        action="append",
        metavar="PATH",
        help="workflow to read `docker pull` digests from; repeatable. "
        f"default: {', '.join(DEFAULT_WORKFLOWS)} when no Dockerfile is named",
    )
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
            if digest is None and repo.startswith(LOCAL_PREFIX):
                local += 1
                continue
            if compare(base, recorded, args.lock, problems, "FROM"):
                pinned += 1

    # An offline build cannot pull, so these steps are the only way a base reaches the
    # store. A pull by tag, or by a digest the lock does not record, is the build using
    # an image no file describes — and it looks exactly like success.
    pulled = 0
    pulled_repos: set[str] = set()
    scanned = 0
    for path in workflow_paths(args.workflows, args.dockerfiles):
        if not path.exists():
            problems.append(f"{path}: not found")
            continue
        scanned += 1
        for pull in pull_lines(path):
            if compare(pull, recorded, args.lock, problems, "the pull"):
                pulled += 1
                pulled_repos.add(split_ref(pull.ref)[0])

    # Only when the whole set was scanned: a caller who named one Dockerfile asked about
    # that file, and every other base would look like a pin the tree has dropped.
    if not args.dockerfiles:
        for name, ref in locked.items():
            repo, _ = split_ref(ref)
            if repo not in seen:
                problems.append(
                    f"{args.lock}: offline_bases.{name} ({ref}) is no Dockerfile's FROM"
                )
        # A pin no workflow pulls is the same kind of rot from the other end: the lock and
        # the `FROM` agree, and the store the offline build reads was never told.
        if scanned:
            for name, ref in locked.items():
                repo, _ = split_ref(ref)
                if repo not in pulled_repos:
                    problems.append(
                        f"{args.lock}: offline_bases.{name} ({ref}) is no workflow's docker pull"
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
        f"{pulled} CI pull(s) match; "
        f"{local} local prerequisite(s) built here, not pinned by digest"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
