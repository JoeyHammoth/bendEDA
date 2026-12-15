# SPDX-License-Identifier: Apache-2.0
"""`tf run`: join the model and RTL verdicts into one TF number per law.

Step 4 of `docs/research/2026-11-28-tf-run-design.md`. Steps 1-3 produced the plan,
the model-side evaluator and the assertion-observing bench; none of them is a TF
number, because a number from one side is agreement with itself. This module is
where the two verdicts are compared.

The unit of comparison is a (law, trace, cycle) instance where both sides spoke:

- the model side was exercised, by the plan's own gate (`bendeda.tf._gated`); and
- the RTL side was still running. A failed assertion stops the simulation, so a
  later cycle of that trace has no RTL verdict and is neither agreement nor
  disagreement. The cycle the failure is attributed to is included for that law
  only: a second assertion failing on the same edge is not visible, so another
  law at that cycle is unobserved too.

Agreement is `model_holds == not rtl_violated`. A translation that is too weak
(model says no, RTL says yes) and one that is too strong (model says yes, RTL fires)
are the same size of defect, and both are disagreements.

Nothing here re-runs either side to separate the laws: one simulation per trace
carries every assertion, and the plan decides which cycles count as a law's
verdict. A law that no comparable cycle exercised gets `tf: null`, not `1.0` — an
unexercised row is the failure this metric exists to catch, and a metric that
divides by zero and calls the quotient perfect is the stub's failure mode with
arithmetic.

Two things this deliberately does not claim. The tf is over random traces only;
the definition includes mutated-model traces, and the compiled mutant does not
exist yet. And it says nothing about laws the plan never asks for: a translation
that omits a case, and a plan that never requests it, agree perfectly on every
trace both are given. That hole is the plan review's job, which is why admission
pairs these numbers with a human kappa.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from bendeda import tf as model_side
from bendeda import tf_rtl
from bendeda.conformance.vector_path import DEFAULT_IMAGE, load_spec, validate_spec
from bendeda.laws.manifest import Manifest

EXIT_OK = 0
EXIT_FINDING = 1
EXIT_NOTHING_MEASURED = 3

#: The plan's model operations, decoded onto the design's port values. `Reset` is
#: both push and pop low; the bench's extra reset bit carries that it is asserted.
OPS: dict[str, tuple[int, int]] = {
    "Push": (1, 0),
    "Pop": (0, 1),
    "PushPop": (1, 1),
    "Idle": (0, 0),
    "Reset": (0, 0),
}

#: Admission thresholds from LA7 (§10.3). A run below either is a finding about
#: the package, not a harness error.
THRESHOLD_MEAN = 0.999
THRESHOLD_MIN = 0.99


@dataclass
class LawRow:
    id: str
    sva: str
    exercised: int = 0
    agreed: int = 0
    disagreed: int = 0
    unplanned: int = 0
    first_disagreement: dict[str, Any] | None = None
    note: str | None = None

    @property
    def tf(self) -> float | None:
        return self.agreed / self.exercised if self.exercised else None

    def as_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "sva": self.sva,
            "exercised": self.exercised,
            "agreed": self.agreed,
            "disagreed": self.disagreed,
            "unplanned": self.unplanned,
            "tf": self.tf,
            "first_disagreement": self.first_disagreement,
            "note": self.note,
        }


@dataclass
class JoinReport:
    task: str
    traces: int
    cycles: int
    seed: int
    rows: list[LawRow] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    untranslated: list[str] = field(default_factory=list)
    image: str = DEFAULT_IMAGE
    image_id: str | None = None
    #: The archive the simulator image was built from, when the image records one.
    #: `None` means the image does not say, which is not the same as "no archive".
    image_archive: dict[str, str] | None = None

    @property
    def mean(self) -> float | None:
        values = [row.tf for row in self.rows if row.tf is not None]
        return sum(values) / len(values) if values else None

    @property
    def minimum(self) -> float | None:
        values = [row.tf for row in self.rows if row.tf is not None]
        return min(values) if values else None

    def exit_code(self) -> int:
        """0 thresholds met, 1 a finding, 3 nothing measured."""
        if self.problems:
            return EXIT_NOTHING_MEASURED
        if not self.rows:
            return EXIT_NOTHING_MEASURED
        if any(row.exercised == 0 for row in self.rows):
            return EXIT_FINDING
        if any(row.disagreed or row.unplanned for row in self.rows):
            return EXIT_FINDING
        if self.untranslated:
            return EXIT_FINDING
        mean, minimum = self.mean, self.minimum
        if mean is None or minimum is None:
            return EXIT_NOTHING_MEASURED
        if mean < THRESHOLD_MEAN or minimum < THRESHOLD_MIN:
            return EXIT_FINDING
        return EXIT_OK

    def as_json(self) -> dict[str, Any]:
        return {
            "task": self.task,
            "traces": self.traces,
            "cycles": self.cycles,
            "seed": self.seed,
            "image": self.image,
            "image_id": self.image_id,
            "image_archive": self.image_archive,
            "laws": [row.as_json() for row in self.rows],
            "untranslated": list(self.untranslated),
            "tf_mean": self.mean,
            "tf_min": self.minimum,
            "thresholds": {"mean": THRESHOLD_MEAN, "min": THRESHOLD_MIN},
            "problems": list(self.problems),
            "ok": self.exit_code() == EXIT_OK,
            "exit": self.exit_code(),
        }


def signals_for(
    records: Sequence[Sequence[Mapping[str, Any]]], spec
) -> tuple[list[dict[str, list[int]]], list[list[int]]]:
    """Decode model operations into the per-port stimulus the bench drives.

    One source of truth for the trace (the model's op stream), so the two sides
    are given the same stimulus rather than two generated streams that have to be
    kept in step by hand. A port key the decoder does not know is refused: guessing
    which bit is `push` would make the RTL side a different experiment.
    """
    spec = validate_spec(spec)
    keys = [item["key"] for item in spec["inputs"] if item["stimulus"] != "const"]
    unknown = [key for key in keys if key not in ("push", "pop", "din")]
    if unknown:
        raise ValueError(
            f"the port manifest drives {unknown}; tf run only decodes the FIFO "
            "vocabulary (push, pop, din)"
        )
    traces: list[dict[str, list[int]]] = []
    resets: list[list[int]] = []
    for trace in records:
        signal: dict[str, list[int]] = {key: [] for key in keys}
        reset: list[int] = []
        for cycle in trace:
            op = str(cycle.get("op"))
            if op not in OPS:
                raise ValueError(f"trace cycle {cycle.get('cycle')}: unknown model operation {op!r}")
            push, pop = OPS[op]
            values = {"push": push, "pop": pop, "din": int(cycle.get("din") or 0)}
            for key in keys:
                signal[key].append(values[key])
            reset.append(1 if op == "Reset" else 0)
        traces.append(signal)
        resets.append(reset)
    return traces, resets


def join(model: model_side.Report, bench: tf_rtl.BenchReport) -> JoinReport:
    """Compare both sides on every instance where each has a verdict."""
    report = JoinReport(
        task=model.task,
        traces=model.traces,
        cycles=model.cycles,
        seed=model.seed,
        problems=list(model.problems),
        image=bench.image,
        image_id=bench.image_id,
        image_archive=bench.image_archive,
    )
    report.untranslated = sorted(set(bench.declared) - {judge.sva for judge in model.judges})
    if len(bench.verdicts) != len(model.records):
        report.problems.append(
            f"the bench produced {len(bench.verdicts)} trace verdict(s) for "
            f"{len(model.records)} model trace(s)"
        )
        return report

    by_sva = {judge.sva: judge for judge in model.judges}
    for judge, source in zip(model.judges, model.rows):
        row = LawRow(judge.id, judge.sva)
        for index, cycles in enumerate(model.records):
            verdict = bench.verdicts[index]
            failure = verdict.failure
            stop = failure.cycle if failure else None
            for cycle in cycles:
                number = int(cycle.get("cycle"))
                if model_side._gated(judge, cycle) is not None:
                    continue
                # The simulation stopped before this cycle, so the RTL side never
                # judged it. At the failing cycle only the assertion that fired is
                # known; another law failing on the same edge is not observable.
                if failure is not None and stop is not None:
                    if number > stop:
                        continue
                    if number == stop and failure.assertion != judge.sva:
                        continue
                rtl_violated = (
                    failure is not None and failure.assertion == judge.sva and number == stop
                )
                holds = (cycle.get("verdicts") or {}).get(judge.fn)
                if holds not in (True, False):
                    row.disagreed += 1
                    if row.first_disagreement is None:
                        row.first_disagreement = {
                            "trace": index,
                            "cycle": number,
                            "model": holds,
                            "rtl": "unavailable",
                            "reason": "the model evaluator returned no boolean",
                        }
                    row.exercised += 1
                    continue
                row.exercised += 1
                if bool(holds) != (not rtl_violated):
                    row.disagreed += 1
                    if row.first_disagreement is None:
                        row.first_disagreement = {
                            "trace": index,
                            "cycle": number,
                            "model": bool(holds),
                            "rtl": "violated" if rtl_violated else "held",
                            "binders": {
                                "din": cycle.get("din"),
                                "head": cycle.get("head"),
                                "second": cycle.get("second"),
                            },
                        }
                else:
                    row.agreed += 1

        # A firing outside the plan is a finding about the plan or the translation,
        # not agreement: the model made no verdict there to agree with.
        for index, verdict in enumerate(bench.verdicts):
            failure = verdict.failure
            if failure is None or failure.assertion != judge.sva:
                continue
            number = failure.cycle
            cycle = (
                model.records[index][number]
                if number is not None and 0 <= number < len(model.records[index])
                else None
            )
            if cycle is None or model_side._gated(judge, cycle) is not None:
                row.unplanned += 1
                if row.note is None:
                    row.note = (
                        f"{failure.assertion} fired at trace {index} cycle {number} where the "
                        "plan does not exercise the law"
                    )
        if row.exercised == 0:
            row.note = row.note or (
                f"no comparable cycle: the plan's stimulus never reached "
                f"{judge.plan.get('level')} with {judge.plan.get('ops')}"
            )
        row.note = row.note or source.note
        report.rows.append(row)
    return report


def run(
    task: str | Path,
    *,
    dut: str | Path,
    spec: str | Path | Mapping[str, Any],
    traces: int = 10000,
    cycles: int = 8,
    seed: int = 20261128,
    image: str = DEFAULT_IMAGE,
    docker: str = "docker",
    reset_cycles: int = 2,
    build_timeout: int = 900,
    run_timeout: int = 300,
    batch_size: int = 512,
) -> JoinReport:
    """Evaluate the model, simulate the same traces, and join the verdicts.

    `traces` defaults to the 10,000 the admission rule asks for. The batch
    transport starts one container per `batch_size` traces while each trace keeps
    its own simulator process, so a full run is a few container starts rather than
    10,000. The report carries the count it actually used, so a smaller run cannot
    be read as an admission run.
    """
    root = Path(task)
    model = model_side.evaluate(
        root, traces=traces, cycles=cycles, seed=seed, include_cycles=True
    )
    props = root / "props_locked.sv"
    if not model.records:
        return JoinReport(
            task=model.task,
            traces=model.traces,
            cycles=model.cycles,
            seed=model.seed,
            problems=list(model.problems) or ["the model side produced no cycle to join"],
        )
    try:
        spec_data = validate_spec(load_spec(spec))
        signals, resets = signals_for(model.records, spec_data)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        model.problems.append(f"cannot build the RTL stimulus: {exc}")
        return JoinReport(
            task=model.task,
            traces=model.traces,
            cycles=model.cycles,
            seed=model.seed,
            problems=list(model.problems),
        )

    bench = tf_rtl.run_assertions(
        Path(dut),
        props,
        spec_data,
        signals,
        resets=resets,
        image=image,
        docker=docker,
        reset_cycles=reset_cycles,
        build_timeout=build_timeout,
        run_timeout=run_timeout,
        batch_size=batch_size,
    )
    report = join(model, bench)
    try:
        report.untranslated = sorted(
            set(bench.declared)
            - set(tf_rtl.law_by_assertion(Manifest.load(root / "laws.manifest.yaml")))
        )
    except (OSError, ValueError):
        pass
    return report
