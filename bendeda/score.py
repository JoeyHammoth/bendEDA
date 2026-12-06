# SPDX-License-Identifier: Apache-2.0
"""`S`, `V` and `O` for a recorded run (issue #15).

The design document defines the three verdicts (§5.4): `S` is 1 iff the agent
submitted before budget exhaustion or a crash; `V` is 1 iff `S` is 1 and every gate
in the arm's visible set passes on the submitted artifacts; `O` is 1 iff `S` is 1 and
every oracle component passes. An infrastructure failure does not score zero — it
voids the run, which is re-run and recorded in `run.json.excluded`.

What is replayed here is the *outcome*, not the tool results. The audit log is
re-decided against its policy, `S` is recomputed from the events, and `V`/`O` come
from the results the harness recorded for the submitted artifacts. A gate with no
recorded result is **not** a pass: the verdict stays absent, the run is incomplete,
and the CLI exits 3 rather than printing a zero somebody would average.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from bendeda import replay as replay_module
from bendeda.budget import Limits, classify, read_log
from bendeda.proxy import Policy

SUBMIT_EVENT = "submit"
CRASH_EVENT = "crash"


@dataclass(frozen=True)
class Score:
    scored: bool
    S: int | None
    V: int | None
    O: int | None
    reason: str

    @property
    def complete(self) -> bool:
        return self.scored and None not in (self.S, self.V, self.O)

    def as_json(self) -> dict[str, Any]:
        return {
            "scored": self.scored,
            "S": self.S,
            "V": self.V,
            "O": self.O,
            "complete": self.complete,
            "reason": self.reason,
        }


def _verdict(
    results: Mapping[str, bool] | None,
    expected: Sequence[str] | None,
    noun: str,
) -> tuple[int | None, str]:
    """A verdict, or `None` when the results cannot support one.

    Missing results are the interesting case: `all([])` is true, so a plain `all()`
    turns an unrecorded gate into a silent pass. Comparing against the arm's declared
    set first is what makes a partial record incomplete instead of green.
    """
    if results is None:
        return None, f"no {noun} results recorded"
    if expected is not None:
        missing = sorted(set(expected) - set(results))
        if missing:
            return None, f"no result for {', '.join(missing)}"
    if not results:
        return 1, f"the {noun} set is empty, so the condition is vacuous"
    failed = sorted(name for name, ok in results.items() if not ok)
    if failed:
        return 0, f"{noun} failed: {', '.join(failed)}"
    return 1, f"all {len(results)} {noun} passed"


def submitted(events: Sequence[dict[str, Any]]) -> bool:
    """A submission counts only when the proxy allowed it.

    A refused `submit` is still one JSONL line with `tool: submit`, and counting any
    such line made a policy that forbids submission look like an arm that submitted —
    which turned a refused call into `S=1` in the first matrix run. The decision is
    read from the event schema's `policy` block, which is where the proxy writes it.
    """
    for event in events:
        if event.get("tool") != SUBMIT_EVENT:
            continue
        policy = event.get("policy")
        decision = policy.get("decision") if isinstance(policy, dict) else None
        if str(decision).lower() == "allow":
            return True
    return False


def score(
    events: Sequence[dict[str, Any]],
    limits: Limits,
    gates: Mapping[str, bool] | None = None,
    oracle: Mapping[str, bool] | None = None,
    expected_gates: Sequence[str] | None = None,
) -> Score:
    """The three verdicts, with exclusion taking the run out of the score entirely."""
    outcome = classify(events, limits)
    if not outcome.scored:
        return Score(False, None, None, None, outcome.reason)
    if outcome.score is not None:
        # Exhaustion is a result: the arm spent its allowance, so S=0 and V=O=0.
        return Score(True, 0, 0, 0, outcome.reason)
    if any(event.get("tool") == CRASH_EVENT for event in events):
        return Score(True, 0, 0, 0, "the agent crashed before submitting")
    if not submitted(events):
        return Score(True, 0, 0, 0, "no permitted submission was recorded before the log ended")

    visible, visible_reason = _verdict(gates, expected_gates, "visible gates")
    oracle_verdict, oracle_reason = _verdict(oracle, None, "oracle components")
    return Score(
        True,
        1,
        visible,
        oracle_verdict,
        f"submitted; {visible_reason}; {oracle_reason}",
    )


@dataclass(frozen=True)
class Bundle:
    """One run's directory: what was configured, what happened, what was judged."""

    root: Path
    run: dict[str, Any]
    events: list[dict[str, Any]]
    gates: dict[str, bool] | None
    oracle: dict[str, bool] | None
    recorded: dict[str, Any] | None
    declared: list[str] | None = None
    declared_budgets: dict[str, int] | None = None
    oracle_provenance: dict[str, Any] | None = None

    @property
    def limits(self) -> Limits:
        budgets = self.run.get("budgets") or self.declared_budgets or {}
        return Limits(calls=int(budgets.get("tool_calls", 400)))

    @property
    def expected_gates(self) -> list[str] | None:
        """The arm's declared gate set, from run.json or the matrix's expected.json.

        The second source exists because a pilot cell has no schema-valid `run.json`
        (its artifacts may be a fixture, and `task` must name a real task), while the
        completeness check still has to know which gates were promised.
        """
        gates = self.run.get("visible_gates")
        if isinstance(gates, list):
            return [str(name) for name in gates]
        return self.declared


#: What `oracle record` writes beside the components, so a score names its scorer.
PROVENANCE_KEYS = ("host", "scheme", "commitment_root", "pack_version")


def _booleans(path: Path, key: str) -> dict[str, bool] | None:
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: expected an object, got {type(data).__name__}")
    values = data.get(key, data)
    if not isinstance(values, dict):
        raise ValueError(f"{path.name}: {key} must be an object of name -> boolean")
    out: dict[str, bool] = {}
    for name, ok in values.items():
        if not isinstance(ok, bool):
            raise ValueError(f"{path.name}: {name} is {type(ok).__name__}, not a boolean")
        out[str(name)] = ok
    return out


def _oracle(path: Path) -> tuple[dict[str, bool] | None, dict[str, Any] | None]:
    """The components `O` reads, plus who produced them.

    The two are read together because they share a file: a hand-written oracle.json
    that is only a name -> boolean map has no provenance and must not be refused for
    the absence, while a recorded one must not lose the host and root that make `O`
    attributable.
    """
    if not path.is_file():
        return None, None
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: expected an object, got {type(data).__name__}")
    values = data.get("components", data)
    if not isinstance(values, dict):
        raise ValueError(f"{path.name}: components must be an object of name -> boolean")
    out: dict[str, bool] = {}
    for name, ok in values.items():
        if not isinstance(ok, bool):
            raise ValueError(f"{path.name}: {name} is {type(ok).__name__}, not a boolean")
        out[str(name)] = ok
    provenance = {
        key: data[key] for key in PROVENANCE_KEYS if data.get(key) is not None and key in data
    }
    return out, provenance or None


def load(root: str | Path) -> Bundle:
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f"not a run bundle: {root}")
    events_path = root / "events.jsonl"
    if not events_path.is_file():
        raise ValueError(f"no events.jsonl in {root}; a run without a tool log cannot be scored")
    run: dict[str, Any] = {}
    run_path = root / "run.json"
    if run_path.is_file():
        data = json.loads(run_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("run.json: expected an object")
        run = data
    declared: list[str] | None = None
    declared_budgets: dict[str, int] | None = None
    expected_path = root / "expected.json"
    if expected_path.is_file():
        data = json.loads(expected_path.read_text(encoding="utf-8"))
        names = data.get("visible_gates") if isinstance(data, dict) else data
        if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
            raise ValueError("expected.json: visible_gates must be a list of names")
        declared = list(names)
        budgets = data.get("budgets") if isinstance(data, dict) else None
        if budgets is not None:
            if not isinstance(budgets, dict):
                raise ValueError("expected.json: budgets must be an object")
            declared_budgets = {str(k): int(v) for k, v in budgets.items()}
    oracle_components, oracle_provenance = _oracle(root / "oracle.json")
    recorded: dict[str, Any] | None = None
    outcome_path = root / "outcome.json"
    if outcome_path.is_file():
        data = json.loads(outcome_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("outcome.json: expected an object")
        recorded = data
    return Bundle(
        root=root,
        run=run,
        events=read_log(events_path),
        gates=_booleans(root / "gates.json", "gates"),
        oracle=oracle_components,
        recorded=recorded,
        declared=declared,
        declared_budgets=declared_budgets,
        oracle_provenance=oracle_provenance,
    )


@dataclass(frozen=True)
class ScoreReport:
    score: Score
    replay: replay_module.ReplayReport | None
    reproduced: bool | None
    notes: tuple[str, ...] = ()
    oracle: dict[str, Any] | None = None

    def as_json(self) -> dict[str, Any]:
        payload = self.score.as_json()
        payload["replay"] = self.replay.as_json() if self.replay is not None else None
        payload["outcome_reproduced"] = self.reproduced
        if self.notes:
            payload["notes"] = list(self.notes)
        if self.oracle:
            # `O` is a verdict about a pack; a score that does not name the pack is
            # unattributable, so the provenance travels with the verdict.
            payload["oracle"] = dict(self.oracle)
        return payload

    def exit_code(self) -> int:
        """0 scored, 1 decisions diverged, 2 excluded (re-run), 3 incomplete."""
        if self.replay is not None and not self.replay.ok:
            return 1
        if not self.score.scored:
            return 2
        if not self.score.complete:
            return 3
        return 0


def report(bundle: Bundle, policy: Policy | None = None) -> ScoreReport:
    """Replay the decisions, recompute the verdicts, and compare with what was recorded."""
    replayed = None
    notes: list[str] = []
    if policy is not None:
        # The allowance is part of what the log has to follow from: a `budget` refusal
        # is reproduced from it rather than read as a policy disagreement.
        replayed = replay_module.replay(bundle.root / "events.jsonl", policy, bundle.limits)
        if not replayed.ok:
            notes.append("the tool log does not follow from its policy, so the outcome is not evidence")
    scored = score(
        bundle.events,
        bundle.limits,
        bundle.gates,
        bundle.oracle,
        bundle.expected_gates,
    )
    reproduced: bool | None = None
    if bundle.recorded is not None:
        reproduced = all(
            bundle.recorded.get(key) == getattr(scored, key) for key in ("S", "V", "O")
        )
        if not reproduced:
            notes.append("the recorded outcome does not follow from the log")
    return ScoreReport(
        scored, replayed, reproduced, tuple(notes), oracle=bundle.oracle_provenance
    )
