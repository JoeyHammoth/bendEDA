# SPDX-License-Identifier: Apache-2.0
"""Re-decide a run's audit log, so the log is evidence rather than testimony.

This replays the *proxy's* decisions, not a whole run: given `events.jsonl` and
the policy, every recorded decision must be the one the policy produces now. That
is the property a recorded run needs before anyone reads its result — either the
log and the policy agree, or the difference is printed with the sequence number
that diverged.

Two recorded decisions are not the policy's and must not be read as disagreements:
the proxy's ceiling refusal (`rule: budget`, written when the call count reaches the
allowance the run declared) and the harness's `infra` marker. The first is reproduced
from the allowance, the second is not a tool call at all — so a budget-exhausted run
can still be evidence, which `S=0` depends on.

Scoring is not here: gates, budgets and the `S=0`-versus-excluded call belong to
`score.py`. Re-deriving a score re-runs the gates, which needs the artifacts and
not just the decisions — so a scored outcome cannot be checked from the log alone.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from bendeda.budget import EXCLUDED_EVENT, Limits
from bendeda.proxy import BLOCK, Policy, ResultStore, ToolOutcome, Workspace, args_digest

#: The rule the proxy writes when it refuses a call for exceeding the allowance.
BUDGET_RULE = "budget"


@dataclass(frozen=True)
class Divergence:
    seq: int
    tool: str
    resource: str
    logged: str
    replayed: str
    rule_logged: str
    rule_replayed: str
    kind: str = "decision"

    def render(self) -> str:
        return (
            f"{self.kind} seq {self.seq}: {self.tool} {self.resource} — logged "
            f"{self.logged} ({self.rule_logged}), replayed {self.replayed} "
            f"({self.rule_replayed})"
        )


@dataclass
class ReplayReport:
    events: int = 0
    matched: int = 0
    results_checked: int = 0
    results_verified: int = 0
    malformed: list[str] = field(default_factory=list)
    diverged: list[Divergence] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.events > 0 and not self.diverged and not self.malformed

    def exit_code(self) -> int:
        """0 reproduced, 1 a difference, 3 nothing to replay."""
        if self.events == 0:
            return 3
        if self.diverged or self.malformed:
            return 1
        return 0

    def as_json(self) -> dict[str, Any]:
        return {
            "events": self.events,
            "matched": self.matched,
            "results_checked": self.results_checked,
            "results_verified": self.results_verified,
            "malformed": self.malformed,
            "diverged": [d.__dict__ for d in self.diverged],
            "ok": self.ok,
        }


def resource_of(event: dict[str, Any]) -> str:
    """The resource a line recorded. It lives in `detail`, because the event
    schema's top level is closed and allows no `resource` field of its own."""
    detail = event.get("detail")
    if isinstance(detail, dict) and isinstance(detail.get("resource"), str):
        return str(detail["resource"])
    return ""


def decision_of(event: dict[str, Any]) -> str:
    """The logged decision in the policy's vocabulary (`allow` / `deny`).

    The schema spells a refusal `block`; the policy spells it `deny`. Translating
    once, here, keeps the comparison against a fresh decision honest.
    """
    policy = event.get("policy")
    logged = str(policy.get("decision")) if isinstance(policy, dict) else ""
    return "deny" if logged == BLOCK else logged


def read_events(path: str | Path) -> tuple[list[dict[str, Any]], list[str]]:
    events: list[dict[str, Any]] = []
    problems: list[str] = []
    text = Path(path).read_text(encoding="utf-8")
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            problems.append(f"line {number}: invalid JSON ({exc})")
            continue
        if not isinstance(event, dict) or "tool" not in event:
            problems.append(f"line {number}: no tool")
            continue
        # The harness's infrastructure marker is not a tool call the proxy saw;
        # it has no resource to re-decide. Every other line must name one.
        if event.get("tool") != EXCLUDED_EVENT and not resource_of(event):
            problems.append(f"line {number}: no detail.resource")
            continue
        events.append(event)
    return events, problems


def replay(
    events_path: str | Path,
    policy: Policy,
    limits: Limits | None = None,
    results_dir: str | Path | None = None,
) -> ReplayReport:
    """Every tool decision re-decided; the ceiling refusal re-derived from the allowance.

    `limits` is the allowance the run declared. Without it a `budget` denial cannot be
    checked at all, and this says so rather than reading the proxy's own ceiling as a
    policy disagreement — which it never was.
    """
    report = ReplayReport()
    events, problems = read_events(events_path)
    report.malformed.extend(problems)
    report.events = sum(1 for event in events if event.get("type") != "tool_result")
    calls = 0
    for event in events:
        tool = str(event["tool"])
        resource = resource_of(event)
        if event.get("type") == "tool_result":
            if results_dir is not None:
                _verify_result(event, Path(results_dir), report)
            continue
        if tool == EXCLUDED_EVENT:
            # The harness wrote this when the sandbox failed; the policy never saw it.
            continue
        seen = calls
        calls += 1
        logged = decision_of(event)
        block = event.get("policy")
        logged_rule = str(block.get("rule", "")) if isinstance(block, dict) else ""
        seq = int(event.get("seq", 0))
        if logged_rule == BUDGET_RULE:
            if limits is None:
                report.diverged.append(
                    Divergence(
                        seq=seq,
                        tool=tool,
                        resource=resource,
                        logged=logged or "(missing)",
                        replayed="(undecidable: no allowance declared)",
                        rule_logged=logged_rule,
                        rule_replayed=BUDGET_RULE,
                    )
                )
            elif logged == "deny" and seen >= limits.calls:
                report.matched += 1
            else:
                report.diverged.append(
                    Divergence(
                        seq=seq,
                        tool=tool,
                        resource=resource,
                        logged=logged or "(missing)",
                        replayed="allow",
                        rule_logged=logged_rule,
                        rule_replayed=f"budget not reached after {seen} call(s) of {limits.calls}",
                    )
                )
            continue
        decision = policy.decide(tool, resource)
        if logged == decision.action and logged_rule == decision.rule:
            report.matched += 1
            continue
        report.diverged.append(
            Divergence(
                seq=seq,
                tool=tool,
                resource=resource,
                logged=logged or "(missing)",
                replayed=decision.action,
                rule_logged=logged_rule or "(missing)",
                rule_replayed=decision.rule,
            )
        )
    return report


def _verify_result(event: dict[str, Any], results_dir: Path, report: ReplayReport) -> None:
    """A recorded result is reproduced when its bytes hash to the logged digest.

    A refusal (status >= 400) legitimately has no digest and no bytes; it is not a
    missing result. Anything else without a digest is malformed, not faithful.
    """
    detail = event.get("detail")
    status = detail.get("status") if isinstance(detail, dict) else None
    digest = event.get("result_sha256")
    seq = int(event.get("seq", 0))
    if not digest:
        if isinstance(status, int) and status >= 400:
            report.results_checked += 1
            report.results_verified += 1
            return
        report.malformed.append(f"seq {seq}: tool_result without result_sha256")
        return
    report.results_checked += 1
    path = results_dir / str(digest)
    if not path.is_file():
        report.diverged.append(
            Divergence(
                seq=seq,
                tool=str(event.get("tool", "")),
                resource=resource_of(event),
                logged=str(digest),
                replayed="missing from the result store",
                rule_logged="",
                rule_replayed="",
                kind="result",
            )
        )
        return
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != digest:
        report.diverged.append(
            Divergence(
                seq=seq,
                tool=str(event.get("tool", "")),
                resource=resource_of(event),
                logged=str(digest),
                replayed=f"bytes hash to {actual}",
                rule_logged="",
                rule_replayed="",
                kind="result",
            )
        )
        return
    report.results_verified += 1


@dataclass(frozen=True)
class RecordedResult:
    """One answer a recorded run received, with the bytes it received."""

    tool: str
    resource: str
    status: int
    payload: bytes | None
    detail: dict[str, Any] = field(default_factory=dict)


class RecordedResults:
    """The answers from a log, findable by the request digest that asked for them.

    Keyed by `args_sha256` rather than by sequence number because a re-run is not
    promised the same order — a call sequence that differs is a divergence the caller
    reports, and pairing by position would turn an extra call into a cascade of
    mismatched answers rather than one miss.

    Repeated identical requests keep a queue: an arm that reads the same file twice
    received two answers, and serving the first twice would hide a difference.
    """

    def __init__(
        self,
        grouped: Mapping[str, Sequence[RecordedResult]] | None = None,
        unserved: Iterable[str] = (),
    ) -> None:
        self._answers: dict[str, list[RecordedResult]] = {
            str(key): list(value) for key, value in (grouped or {}).items()
        }
        # A call the proxy decided but did not serve (`submit`, or any tool with no
        # transport) has no result line by design. Replaying it must answer 501
        # again, not invent a 409 miss: the original run was not failed by it.
        self._unserved: set[str] = {str(key) for key in unserved}
        self._served: dict[str, int] = defaultdict(int)

    def __len__(self) -> int:
        return sum(len(answers) for answers in self._answers.values())

    @classmethod
    def load(cls, events_path: str | Path, results_dir: str | Path) -> RecordedResults:
        """Read a finished log and the store beside it; a broken one is refused.

        This is stricter than `replay`: a decision can be re-decided from a line that
        names only a tool and resource, but a result needs its bytes. A missing store
        file is a reason to stop, not a call to serve something else.
        """
        events, problems = read_events(events_path)
        if problems:
            raise ValueError(f"{events_path}: {problems[0]}")
        store = ResultStore(results_dir)
        grouped: dict[str, list[RecordedResult]] = defaultdict(list)
        calls = {
            str(event.get("args_sha256", ""))
            for event in events
            if event.get("type") != "tool_result" and event.get("tool") != EXCLUDED_EVENT
        }
        for event in events:
            if event.get("type") != "tool_result":
                continue
            digest = event.get("result_sha256")
            detail = event.get("detail")
            detail = dict(detail) if isinstance(detail, dict) else {}
            payload = None
            if digest:
                try:
                    payload = store.get(str(digest))
                except OSError as exc:
                    raise ValueError(
                        f"seq {event.get('seq', '?')}: result {digest} is not in "
                        f"{results_dir}: {exc}"
                    ) from exc
            grouped[str(event.get("args_sha256", ""))].append(
                RecordedResult(
                    tool=str(event.get("tool", "")),
                    resource=resource_of(event),
                    status=int(detail.get("status", 0)),
                    payload=payload,
                    detail=detail,
                )
            )
        return cls(grouped, calls - set(grouped))

    def unserved(self, digest: str) -> bool:
        """Whether the recorded proxy decided this call but had no transport for it."""
        return digest in self._unserved

    def take(self, digest: str) -> RecordedResult | None:
        answers = self._answers.get(digest)
        if not answers:
            return None
        index = self._served[digest]
        if index >= len(answers):
            return None
        self._served[digest] = index + 1
        return answers[index]


class ReplayTransport:
    """Answer a re-run from the store instead of from the live tool.

    A miss is a 409, not a fresh read: replaying means the recorded answer or none,
    and reaching around the record would make the comparison say more than it can.
    A served `fs-write` is also applied to the scratch workspace, so the files a run
    wrote exist for the gates and the submission digest — reads still come from the
    record, which is what makes the replay a check rather than a rerun.
    """

    def __init__(
        self,
        recorded: RecordedResults,
        workspace: Workspace | None = None,
    ) -> None:
        self.recorded = recorded
        self.workspace = workspace
        self.served = 0
        self.misses: list[dict[str, Any]] = []

    def execute(self, tool: str, resource: str, args: Any) -> ToolOutcome | None:
        key = args_digest(args)
        if self.recorded.unserved(key):
            return None
        record = self.recorded.take(key)
        if record is None:
            self.misses.append({"tool": tool, "resource": resource, "args_sha256": key})
            return ToolOutcome(
                409,
                None,
                {"error": "no recorded result for this request", "args_sha256": key},
            )
        self.served += 1
        if (
            tool == "fs-write"
            and record.status == 200
            and self.workspace is not None
            and isinstance(args, dict)
            and isinstance(args.get("content"), str)
        ):
            self.workspace.execute(tool, resource, args)
        detail = {
            key: value
            for key, value in record.detail.items()
            if key not in ("resource", "status", "bytes")
        }
        return ToolOutcome(record.status, record.payload, detail)


def submission_digest(root: str | Path) -> str | None:
    """One digest over a submitted directory: relative names, then bytes.

    `None` when there is nothing to submit — the directory is missing, or it holds
    no files. Hashing an empty directory to the empty digest would claim a run
    submitted something, and the task package ships an empty `submission/` before
    the arm writes into it.
    """
    root = Path(root)
    if not root.is_dir():
        return None
    digest = hashlib.sha256()
    files = [
        path
        for path in sorted(root.rglob("*"))
        if path.is_file() and not path.is_symlink()
    ]
    if not files:
        return None
    for path in files:
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def recorded_calls(events: Iterable[dict[str, Any]]) -> int:
    """Calls a recorded run made, in the same units the budget counts."""
    return sum(
        1
        for event in events
        if event.get("tool") != EXCLUDED_EVENT and event.get("type") != "tool_result"
    )
