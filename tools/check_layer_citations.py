#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fail when a document quotes a layer shape `docker/layers.lock` calls superseded
without saying that it is the old one.

`docker/layers.lock` holds one live record per Dockerfile, and under `superseded` the shapes
a Dockerfile had before a change, kept because a baseline deleted once it is beaten cannot
show what changed. Prose cites those values with eight hex characters and a comma-grouped
size (`sha256:ddb4aa62...`, `3,894,190,659`), and a citation of a dead shape reads exactly
like a citation of the live one: this repository got that wrong three times in one round —
a research note called the old base's apt layer "the suite's own layer", a paragraph said a
measurement was "still owed" after it had been taken, and a Dockerfile comment implied the
size was a property of the layer set. None of those is a broken link or a wrong number; each
is a stale value still wearing the present tense.

So the rule here is narrow on purpose: a paragraph that cites a digest or size the lock keeps
only under `superseded` must also mark it as historical — a date (2026-11-24), or one of
*superseded, before, earlier, previous, formerly, former, old, no longer, was, were, had*.
The marker is a coarse signal. A paragraph can contain "was" for its own reasons and pass
while still misleading a reader; what the guard makes impossible is quoting the dead shape
with nothing at all to say it moved.

Digest citations are matched by prefix against the recorded lists, so an image id
(`sha256:41aa2359...`) is not a layer citation even though it looks like one. Sizes are
matched both comma-grouped (as prose writes them) and bare (as the JSON records them).

Files read: `*.md` and `*.lock` among the tracked files, minus `docker/layers.lock` itself,
which is the source. Exit 0 prints what it checked, 1 names the paragraph and the value.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools._files import resolve  # noqa: E402

DEFAULT_LOCK = Path("docker/layers.lock")
SUFFIXES = {".md", ".lock"}

# A layer citation: either an explicit `sha256:` prefix, or a bare run of hex that is long
# enough to be an abbreviation of a digest. Only the second kind needs the prefix test
# against the record below — the first is taken at face value.
DIGEST = re.compile(r"(?:sha256:)?\b([0-9a-f]{8,64})\b")
DATE = re.compile(r"\b(?:19|20)\d\d-\d\d-\d\d\b")
PAST = re.compile(
    r"\b(?:superseded|before|earlier|previous(?:ly)?|former(?:ly)?|old|no\s+longer|"
    r"was|were|had)\b",
    re.IGNORECASE,
)


def _digests(entry: dict) -> set[str]:
    return {layer.removeprefix("sha256:") for layer in entry.get("layers", [])}


def load_record(path: Path) -> tuple[set[str], set[str], set[int], set[int]]:
    """(live digests, superseded-only digests, live sizes, superseded-only sizes)."""
    record = json.loads(path.read_text(encoding="utf-8"))
    live: set[str] = set()
    live_sizes: set[int] = set()
    for entry in record.get("images", {}).values():
        live |= _digests(entry)
        if "size" in entry:
            live_sizes.add(int(entry["size"]))
    gone: set[str] = set()
    gone_sizes: set[int] = set()
    for entry in record.get("superseded", {}).values():
        gone |= _digests(entry)
        if "size" in entry:
            gone_sizes.add(int(entry["size"]))
    return live, gone - live, live_sizes, gone_sizes - live_sizes


def paragraphs(text: str) -> list[tuple[int, str]]:
    """Blank-line-delimited blocks, with the line the block starts on."""
    blocks: list[tuple[int, str]] = []
    start = 1
    current: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if line.strip():
            if not current:
                start = number
            current.append(line)
        elif current:
            blocks.append((start, "\n".join(current)))
            current = []
    if current:
        blocks.append((start, "\n".join(current)))
    return blocks


def stale_citations(
    block: str, live: set[str], gone: set[str], live_sizes: set[int], gone_sizes: set[int]
) -> list[str]:
    """The superseded values this block quotes, without a historical marker beside them."""
    found: list[str] = []
    for match in DIGEST.finditer(block):
        token = match.group(1)
        if len(token) < 8 or not all(c in "0123456789abcdef" for c in token):
            continue
        if any(digest.startswith(token) for digest in live):
            continue
        if any(digest.startswith(token) for digest in gone):
            found.append(f"sha256:{token}")
    for size in sorted(gone_sizes):
        for rendering in {f"{size:,}", str(size)}:
            if rendering in block:
                found.append(rendering)
                break
    if not found:
        return []
    if DATE.search(block) or PAST.search(block):
        return []
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("targets", nargs="*", help="files or directories; default: tracked")
    parser.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    args = parser.parse_args(argv)

    if not args.lock.exists():
        print(f"layer citation guard: no {args.lock}", file=sys.stderr)
        return 1
    try:
        live, gone, live_sizes, gone_sizes = load_record(args.lock)
    except (json.JSONDecodeError, OSError) as error:
        print(f"layer citation guard: {args.lock} does not parse ({error})", file=sys.stderr)
        return 1
    if not gone:
        # Nothing superseded means nothing to guard; say so rather than print a pass that
        # could not have failed.
        print(f"layer citation guard: {args.lock} records no superseded shape")
        return 0

    paths = [
        path
        for path in resolve(args.targets)
        if path.suffix in SUFFIXES and path.resolve() != args.lock.resolve()
    ]
    if not paths:
        print("layer citation guard: no Markdown or lock file to read", file=sys.stderr)
        return 1

    problems: list[str] = []
    citing = 0
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for line, block in paragraphs(text):
            stale = stale_citations(block, live, gone, live_sizes, gone_sizes)
            if not stale:
                continue
            citing += 1
            problems.append(
                f"{path}:{line}: quotes {', '.join(sorted(set(stale)))}, which only the "
                "superseded record holds, with nothing to say it moved"
            )

    if problems:
        print(
            "layer citation guard: a document quotes a shape docker/layers.lock superseded",
            file=sys.stderr,
        )
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        print(
            "Name the date or the base it belongs to, or quote the live record instead.",
            file=sys.stderr,
        )
        return 1

    print(
        f"layer citation guard: {len(paths)} file(s) read; {len(gone)} superseded digest(s) "
        f"and {len(gone_sizes)} superseded size(s) marked historical where cited"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
