#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Compare a release note's figures and file table against the artifacts it describes.

A release note in `docs/releases/` makes two kinds of claim a reader cannot check without
the assets: that the figures it prints are the ones the reports contain, and that the files
it lists are the files the release holds. Both went wrong once in this repository: the
draft's `README.md` described one job and one image digest while the release held three runs
and nine files, and the numbers it printed were the first run's rather than the note's own.
Nothing in git could see that, because the reports live on the release and never in the tree.

So this reads the artifacts. `--assets` points at a directory holding the release's JSON
reports (`gh release download <tag> --dir <dir>`; the draft downloads too). It then:

- requires every `*.json` in that directory to be named in the note's file table, and every
  `.json` name in that table to exist in the directory, which is how "the note describes one
  trio" and "the release holds three" are found;
- requires every figure the note prints to be one the reports record. A figure is a
  comma-grouped count (`343,068`) or a four-decimal number (`0.9107`) - the two renderings
  `tf run` and `tools/compare_tf_controls.py` produce - and the record it must match is a
  report field, a per-law field, or the sum of the laws' `exercised`.

That second rule is one-directional on purpose: the note may leave a recorded figure out,
and it may print a number no report carries only if it is not a count or a measurement. Hex
digests, run ids, dates, trace counts written as prose and thresholds are not read as
figures, so the check is not a proofread - it is the subset a value can be checked against.

Exit 0 means the note and these artifacts agree. Exit 1 names the figure or the file that
does not. Exit 3 means there was nothing to compare, because the artifacts are on the
release rather than in the tree: it is a release-time check, not a CI step, and it must not
report a pass it did not earn. Run it before publishing, against a freshly downloaded
directory rather than a scratch copy of unknown age.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools._files import resolve  # noqa: E402

NOTE_DIR = Path("docs/releases")
TABLE_ROW = re.compile(r"^\|\s*`([^`]+\.json)`\s*\|")
FIGURE = re.compile(r"\b\d{1,3}(?:,\d{3})+\b|\b\d+\.\d{4}\b")
FENCE = re.compile(r"^\s*(```|~~~)")


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _float(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def recorded_figures(report: dict) -> set[str]:
    """The figures a report prints, in the renderings the note is allowed to quote."""
    found: set[str] = set()
    for key in ("traces", "seed", "cycles", "exit"):
        number = _int(report.get(key))
        if number is not None:
            found.add(f"{number:,}")
    for key in ("tf_mean", "tf_min"):
        number = _float(report.get(key))
        if number is not None:
            found.add(f"{number:.4f}")
    laws = report.get("laws")
    if not isinstance(laws, list):
        return found
    exercised = 0
    for law in laws:
        if not isinstance(law, dict):
            continue
        count = _int(law.get("exercised"))
        if count is not None:
            exercised += count
        for key in (
            "agreed",
            "disagreed",
            "unplanned",
            "exercised",
            "reference_exercised",
            "mutant_exercised",
        ):
            number = _int(law.get(key))
            if number is not None:
                found.add(f"{number:,}")
        for key in ("tf", "reference_tf", "mutant_tf"):
            number = _float(law.get(key))
            if number is not None:
                found.add(f"{number:.4f}")
    if exercised:
        found.add(f"{exercised:,}")
    return found


def table_names(note: str) -> list[tuple[int, str]]:
    """(line, file name) for each row of the note's file table."""
    names: list[tuple[int, str]] = []
    for number, line in enumerate(note.splitlines(), start=1):
        match = TABLE_ROW.match(line.strip())
        if match:
            names.append((number, match.group(1)))
    return names


def prose(note: str) -> list[tuple[int, str]]:
    """(line, text) for the note's prose, with fenced command blocks left out."""
    lines: list[tuple[int, str]] = []
    inside = False
    for number, line in enumerate(note.splitlines(), start=1):
        if FENCE.match(line):
            inside = not inside
            continue
        if not inside:
            lines.append((number, line))
    return lines


def problems(note: str, path: Path, assets: list[Path], reports: list[dict]) -> list[str]:
    found: list[str] = []
    listed = table_names(note)
    recorded_names = {name for _, name in listed}
    on_release = {asset.name for asset in assets}
    for name in sorted(on_release - recorded_names):
        found.append(
            f"{path}: the release holds {name}, which the note's file table does not list"
        )
    for line, name in listed:
        if name not in on_release:
            found.append(
                f"{path}:{line}: the note lists {name}, which is not in the artifacts compared"
            )

    supported: set[str] = set()
    for report in reports:
        supported |= recorded_figures(report)
    for line, text in prose(note):
        for figure in FIGURE.finditer(text):
            if figure.group(0) not in supported:
                found.append(
                    f"{path}:{line}: prints {figure.group(0)}, which no report in the "
                    "artifacts records"
                )
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("notes", nargs="*", help="release notes; default: docs/releases/*.md")
    parser.add_argument(
        "--assets",
        type=Path,
        default=None,
        help="directory holding the release's JSON reports, downloaded from the release",
    )
    args = parser.parse_args(argv)

    notes = (
        [Path(note) for note in args.notes]
        if args.notes
        else [path for path in resolve([str(NOTE_DIR)]) if path.suffix == ".md"]
    )
    if not notes:
        print(f"release numbers: no release note in {NOTE_DIR}", file=sys.stderr)
        return 1
    absent = [str(note) for note in notes if not note.is_file()]
    if absent:
        print(f"release numbers: no such note: {', '.join(absent)}", file=sys.stderr)
        return 1

    if args.assets is None or not args.assets.is_dir():
        where = "no --assets directory" if args.assets is None else f"no {args.assets} directory"
        print(
            f"release numbers: {where}, so nothing was compared; the reports live on the "
            "release, not in the tree",
            file=sys.stderr,
        )
        return 3

    assets = sorted(path for path in args.assets.glob("*.json") if path.is_file())
    if not assets:
        print(f"release numbers: no *.json in {args.assets}, so nothing was compared", file=sys.stderr)
        return 3
    reports: list[dict] = []
    for asset in assets:
        try:
            reports.append(json.loads(asset.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError) as error:
            print(f"release numbers: {asset} does not parse ({error})", file=sys.stderr)
            return 1

    found: list[str] = []
    for note in notes:
        found.extend(problems(note.read_text(encoding="utf-8"), note, assets, reports))

    if found:
        print(
            "release numbers: a release note disagrees with the artifacts it describes",
            file=sys.stderr,
        )
        for problem in found:
            print(f"  {problem}", file=sys.stderr)
        print(
            "Quote the figure the reports record, or list the file the release holds.",
            file=sys.stderr,
        )
        return 1

    figures = sum(
        len(list(FIGURE.finditer(text)))
        for note in notes
        for _, text in prose(note.read_text(encoding="utf-8"))
    )
    print(
        f"release numbers: {len(notes)} note(s) against {len(assets)} artifact(s); "
        f"{figures} figure(s) cited, each one a report records"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
