# SPDX-License-Identifier: Apache-2.0
"""Run the three Bend/EDA gates in the order the tools runner uses.

`make` is absent from the Windows host this repository is developed on, and the
`bend-and-eda` CI job needs the same three commands. Keeping them in one place means
the local target and the runner job cannot drift into three slightly different gate
sets.

The pinned Bun and compiler sources are prerequisites, not steps of this script:
`tools/fetch_bend.py` stages them, and `BENDEDA_BUN` / `BENDEDA_BEND_CLI` must point
at the pinned copy. The simulator side uses `bendeda/oss-cad:2026-11-20` through
Docker. Every artefact this writes goes under `.bend-cache/`.

The translation-fidelity package and design are named explicitly. A task package
ships no RTL of its own (the implementation is a submission), so B1 is measured
against the corpus's reference submission; a `--all` would have to invent that
pairing rather than read it from the package.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

COMMANDS: tuple[tuple[str, ...], ...] = (
    ("canary", "--image", "pinned"),
    ("law", "lint", "tasks", "--recursive"),
    (
        "tf", "run", "tasks/seq/B1_fifo",
        "--dut", "experiments/corpus/b1_fifo_rtl/submission/dut.sv",
        "--spec", "experiments/corpus/b1_fifo_rtl/submission/dut.json",
        "--traces", "10000",
        "--batch", "512",
    ),
)


def commands(python: str = sys.executable) -> list[list[str]]:
    """The gate commands, each run as `python -m bendeda ...`."""
    return [[python, "-m", "bendeda", *parts] for parts in COMMANDS]


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    unknown = [arg for arg in argv if arg != "--dry-run"]
    if unknown:
        print(f"eda gates: unknown argument(s): {' '.join(unknown)}", file=sys.stderr)
        return 2
    dry_run = "--dry-run" in argv
    for command in commands():
        print("+ " + " ".join(command), flush=True)
        if dry_run:
            continue
        completed = subprocess.run(command, cwd=ROOT)
        if completed.returncode != 0:
            print(
                f"eda gates: {command[3]} exited {completed.returncode}",
                file=sys.stderr,
            )
            return completed.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
