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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bendeda.budget import EXCLUDED_EVENT, Limits
from bendeda.proxy import BLOCK, Policy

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
