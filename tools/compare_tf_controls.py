# SPDX-License-Identifier: Apache-2.0
"""Compare the reference and mutant translation-fidelity controls (LA7).

Two `tf run` reports only mean something together when they describe the same
experiment: same task, trace count, seed, cycle count, simulator image and the archive
that image was built from. The image checks are the ones that earn their keep, because
two reports from two hosts with two builds share a command, not a toolchain — and the
RTL side of this metric is a verdict the image produced.

The expected shape is asymmetric, and the asymmetry is the point:

* the reference must meet the admission thresholds (exit 0, `ok` true, mean and min
  above the bar);
* the mutant must fail them (exit 1, `ok` false), and fail them on the laws its
  defect reaches while the rest stay at 1.0000.

A comparison in which the mutant passes, or the reference fails, is not a comparison:
it is one of the two controls being broken, so the tool exits 1 instead of printing a
table that hides it. Exit 2 is a usage error — a missing or unreadable report, not a
measurement.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Fields that have to match for the two reports to be the same experiment.
#
# `image_archive` is the archive digest the image records for itself. It is `None` in a
# report whose image predates that marker, and two `None`s agree: the rule is that the
# pair must not disagree about which archive it ran, not that a report must name one.
SAME_EXPERIMENT = ("task", "traces", "seed", "cycles", "image_id", "image_archive")


def compare(reference: dict, mutant: dict) -> dict:
    """The comparison document, plus every reason it is not the expected shape."""
    problems: list[str] = []

    for field in SAME_EXPERIMENT:
        if reference.get(field) != mutant.get(field):
            problems.append(
                f"{field} differs: reference {reference.get(field)!r}, "
                f"mutant {mutant.get(field)!r}"
            )

    thresholds = reference.get("thresholds") or {}
    mean_bar = thresholds.get("mean")
    min_bar = thresholds.get("min")
    if mean_bar is None or min_bar is None:
        problems.append("the reference report carries no admission thresholds")

    if reference.get("exit") != 0 or reference.get("ok") is not True:
        problems.append(
            "the reference control did not pass: "
            f"exit {reference.get('exit')}, ok {reference.get('ok')!r}"
        )
    if mutant.get("exit") != 1 or mutant.get("ok") is not False:
        problems.append(
            "the mutant control did not fail: "
            f"exit {mutant.get('exit')}, ok {mutant.get('ok')!r}"
        )

    ref_laws = {law["id"]: law for law in reference.get("laws", [])}
    mut_laws = {law["id"]: law for law in mutant.get("laws", [])}
    only_reference = sorted(set(ref_laws) - set(mut_laws))
    only_mutant = sorted(set(mut_laws) - set(ref_laws))
    if only_reference or only_mutant:
        problems.append(
            "the reports do not cover the same laws: "
            f"only in the reference {only_reference}, only in the mutant {only_mutant}"
        )

    rows = []
    for law_id in sorted(set(ref_laws) & set(mut_laws)):
        ref_law = ref_laws[law_id]
        mut_law = mut_laws[law_id]
        ref_tf = ref_law.get("tf")
        mut_tf = mut_law.get("tf")
        rows.append(
            {
                "id": law_id,
                "sva": ref_law.get("sva"),
                "reference_tf": ref_tf,
                "mutant_tf": mut_tf,
                "delta": (
                    None
                    if ref_tf is None or mut_tf is None
                    else round(ref_tf - mut_tf, 6)
                ),
                "reference_exercised": ref_law.get("exercised"),
                "mutant_exercised": mut_law.get("exercised"),
            }
        )

    if mean_bar is not None and min_bar is not None:
        ref_mean = reference.get("tf_mean")
        ref_min = reference.get("tf_min")
        if ref_mean is None or ref_min is None or ref_mean < mean_bar or ref_min < min_bar:
            problems.append(
                "the reference control is below the admission bar: "
                f"mean {ref_mean}, min {ref_min}, bar mean {mean_bar}, min {min_bar}"
            )
        reached = [
            row["id"]
            for row in rows
            if row["mutant_tf"] is not None and row["mutant_tf"] < min_bar
        ]
        if not reached:
            problems.append(
                f"no law falls below the mutant's bar of {min_bar}: "
                "the defect was not reached by this stimulus"
            )

    for role, laws in (("reference", ref_laws), ("mutant", mut_laws)):
        unexercised = sorted(
            law_id for law_id, law in laws.items() if not law.get("exercised")
        )
        if unexercised:
            problems.append(f"the {role} control left laws unexercised: {unexercised}")

    return {
        "task": reference.get("task"),
        "traces": reference.get("traces"),
        "seed": reference.get("seed"),
        "cycles": reference.get("cycles"),
        "image_id": reference.get("image_id"),
        "image_archive": reference.get("image_archive"),
        "thresholds": {"mean": mean_bar, "min": min_bar},
        "reference": {
            "exit": reference.get("exit"),
            "mean": reference.get("tf_mean"),
            "min": reference.get("tf_min"),
        },
        "mutant": {
            "exit": mutant.get("exit"),
            "mean": mutant.get("tf_mean"),
            "min": mutant.get("tf_min"),
        },
        "verdict": "unexpected" if problems else "expected",
        "problems": problems,
        "laws": rows,
    }


def _cell(value: float | None) -> str:
    return "null" if value is None else f"{value:.4f}"


def format_table(comparison: dict) -> str:
    archive = comparison.get("image_archive") or {}
    lines = [
        f"{comparison['task']}: {comparison['traces']} traces x "
        f"{comparison['cycles']} cycles, seed {comparison['seed']}",
        f"image {comparison['image_id']}",
        "archive "
        + (
            f"{archive.get('name')} {archive.get('sha256')}"
            if archive
            else "not recorded by this image"
        ),
        "",
        f"{'law':<12} {'sva':<32} {'reference':>9} {'mutant':>9} {'delta':>9}",
    ]
    for row in comparison["laws"]:
        lines.append(
            f"{row['id']:<12} {str(row['sva']):<32} "
            f"{_cell(row['reference_tf']):>9} {_cell(row['mutant_tf']):>9} "
            f"{_cell(row['delta']):>9}"
        )
    reference = comparison["reference"]
    mutant = comparison["mutant"]
    lines += [
        "",
        f"mean  reference {_cell(reference['mean'])}  "
        f"mutant {_cell(mutant['mean'])}  delta {_cell(_delta(reference['mean'], mutant['mean']))}",
        f"min   reference {_cell(reference['min'])}  "
        f"mutant {_cell(mutant['min'])}  delta {_cell(_delta(reference['min'], mutant['min']))}",
        f"verdict: {comparison['verdict']}",
    ]
    return "\n".join(lines)


def _delta(reference: float | None, mutant: float | None) -> float | None:
    if reference is None or mutant is None:
        return None
    return reference - mutant


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    paths: list[Path] = []
    out: Path | None = None
    index = 0
    while index < len(argv):
        argument = argv[index]
        if argument == "--out":
            if index + 1 >= len(argv):
                print("compare: --out needs a path", file=sys.stderr)
                return 2
            out = Path(argv[index + 1])
            index += 2
            continue
        if argument.startswith("-"):
            print(f"compare: unknown argument {argument}", file=sys.stderr)
            return 2
        paths.append(Path(argument))
        index += 1

    if len(paths) != 2:
        print(
            "usage: compare_tf_controls.py REFERENCE.json MUTANT.json "
            "[--out COMPARISON.json]",
            file=sys.stderr,
        )
        return 2

    reports = []
    for path in paths:
        try:
            reports.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"compare: cannot read {path}: {exc}", file=sys.stderr)
            return 2

    comparison = compare(*reports)
    print(format_table(comparison))

    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(comparison, indent=1) + "\n", encoding="utf-8")

    for problem in comparison["problems"]:
        print(f"compare: {problem}", file=sys.stderr)
    return 0 if comparison["verdict"] == "expected" else 1


if __name__ == "__main__":
    raise SystemExit(main())
