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
measurement was "still owed" after it had been taken, and the note in `docker/layers.lock`
and `tools/check_image_reproducible.py`'s docstring both implied `size` was a property of the
layer set. None of those is a broken link or a wrong number; each is a stale value still
wearing the present tense.

So the rule is narrow on purpose: a sentence that cites a digest or size the lock keeps only
under `superseded` must also mark it as historical — a date (2026-11-24), or one of
*superseded, before, earlier, previous, formerly, former, old, no longer, was, were, had*.

The marker has to sit in the same sentence as the citation, not merely somewhere in the
paragraph. That locality is the whole point, and the first version of this guard lacked it:
a note that listed the 2026-11-24 base's apt layer among the suite's own was saved by the
words "the *old* Dockerfile's shape" two sentences later, and a lock comment that listed a
dead layer set beside the live one was saved by `superseded` at the end of the same sentence
naming a different key. So a sentence that cites a live digest *and* a superseded one needs
a date rather than a tense word: it reads as one image's layer list, and half of it moved. A
date in the heading above the paragraph counts too, because `docs/wiki/Decision-Log.md` dates
an entry by its heading and its log is history by construction - but a date elsewhere in the
same block does not, because a lock file's comments are one block with no blank lines in it
and a `2026-12-07` twenty lines above a dead layer list says nothing about that list.

The marker is still a coarse signal. A sentence can contain "was" for its own reasons and
pass while misleading a reader; what the guard makes impossible is quoting the dead shape
with nothing at all to say it moved. A claim that carries no value by design — "the
comparison is still owed", "two builds differ by a few bytes" — is outside what matching
recorded numbers can catch, and those two sentences were this round's other drift.

Digest citations are matched by prefix against the recorded lists, so an image id
(`sha256:41aa2359...`) is not a layer citation even though it looks like one. Sizes are
matched both comma-grouped (as prose writes them) and bare (as the JSON records them).

Files read: `*.md`, `*.lock` and every `Dockerfile*` among the tracked files, minus
`docker/layers.lock` itself, which is the source. A Dockerfile is read for its comments and
nothing else, because that is the only place in one that makes a claim about the record: a
`FROM ...@sha256:` line pins a base image rather than describing a layer shape, and a `RUN`
line is an instruction the build reads literally. Exit 0 prints what it checked, 1 names the
paragraph and the value.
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
DOCKERFILE = re.compile(r"^(?:Dockerfile(?:\..*)?|.*\.Dockerfile)$")
COMMENT = re.compile(r"^\s*#")

# A layer citation: either an explicit `sha256:` prefix, or a bare run of hex that is long
# enough to be an abbreviation of a digest. Only the second kind needs the prefix test
# against the record below — the first is taken at face value.
DIGEST = re.compile(r"(?:sha256:)?\b([0-9a-f]{8,64})\b")
DATE = re.compile(r"\b(?:19|20)\d\d-\d\d-\d\d\b")
HEADING = re.compile(r"^\s{0,3}#{1,6}\s")
# A sentence ends at a full stop, but not at the ellipsis that abbreviates a digest: every
# `sha256:ddb4aa62...` would otherwise end one, and a date three words earlier would fall
# outside the citation's sentence.
SENTENCE = re.compile(r"(?<!\.\.)(?<=[.!?])\s+")
LEAD_IN = re.compile(r"^(\*\*[^*]+\*\*)")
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


def paragraphs(text: str) -> list[tuple[int, str, str | None]]:
    """Blank-line-delimited blocks, with the line each starts on and the date of the heading
    above it, because a dated section is how a log says when its paragraph was measured."""
    found: list[tuple[int, str, str | None]] = []
    start = 1
    current: list[str] = []
    heading_date: str | None = None
    for number, line in enumerate(text.splitlines(), start=1):
        if HEADING.match(line):
            match = DATE.search(line)
            heading_date = match.group(0) if match else None
        if line.strip():
            if not current:
                start = number
            current.append(line)
        elif current:
            found.append((start, "\n".join(current), heading_date))
            current = []
    if current:
        found.append((start, "\n".join(current), heading_date))
    return found


def comment_blocks(text: str) -> list[tuple[int, str, None]]:
    """Runs of consecutive `#` lines, with the line each run starts on.

    Only comments are read. `FROM debian@sha256:...` pins a base image; it is not prose
    about a layer shape, and the digest it names is in neither list. A `RUN` line is an
    instruction the build reads literally, so a value in it is doing work rather than
    describing one.
    """
    found: list[tuple[int, str, None]] = []
    start = 1
    current: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if COMMENT.match(line):
            if not current:
                start = number
            current.append(COMMENT.sub("", line, count=1))
        elif current:
            found.append((start, "\n".join(current), None))
            current = []
    if current:
        found.append((start, "\n".join(current), None))
    return found


def stale_citations(
    block: str,
    heading_date: str | None,
    live: set[str],
    gone: set[str],
    live_sizes: set[int],
    gone_sizes: set[int],
) -> list[str]:
    """The superseded values this block quotes in a sentence that does not say they moved."""
    found: list[str] = []
    sentences = SENTENCE.split(block)
    # `**The suite image's layers, measured (2026-12-07).**` is a heading written inline, and
    # prose dates a paragraph that way; it dates the block, not only its own sentence.
    first_line = block.splitlines()[0].strip() if block.splitlines() else ""
    lead = LEAD_IN.match(first_line)
    lead_date = bool(lead and DATE.search(lead.group(1)))
    for sentence in sentences:
        cited_live: list[str] = []
        cited_gone: list[str] = []
        for match in DIGEST.finditer(sentence):
            token = match.group(1)
            if len(token) < 8 or not all(c in "0123456789abcdef" for c in token):
                continue
            if any(digest.startswith(token) for digest in live):
                cited_live.append(token)
            elif any(digest.startswith(token) for digest in gone):
                cited_gone.append(token)
        stale = [f"sha256:{token}" for token in cited_gone]
        for size in sorted(gone_sizes):
            for rendering in {f"{size:,}", str(size)}:
                if rendering in sentence:
                    stale.append(rendering)
                    break
        if not stale:
            continue
        if heading_date or lead_date or DATE.search(sentence):
            continue
        # A sentence that carries a live digest beside the dead one reads as one layer
        # list, so only a date can excuse it; a tense word cannot say which half moved.
        if PAST.search(sentence) and not (cited_gone and cited_live):
            continue
        found.extend(stale)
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
        if path.resolve() != args.lock.resolve()
        and (path.suffix in SUFFIXES or DOCKERFILE.match(path.name))
    ]
    if not paths:
        print("layer citation guard: no Markdown, lock or Dockerfile to read", file=sys.stderr)
        return 1

    problems: list[str] = []
    citing = 0
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        blocks = comment_blocks(text) if DOCKERFILE.match(path.name) else paragraphs(text)
        for line, block, heading_date in blocks:
            stale = stale_citations(block, heading_date, live, gone, live_sizes, gone_sizes)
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
