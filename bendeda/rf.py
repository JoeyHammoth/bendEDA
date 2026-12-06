# SPDX-License-Identifier: Apache-2.0
"""Replay fidelity: run the arm again against its recorded results (issue #15).

RF is defined on the *run*, not the call: a re-run whose 200 calls all replay but
whose submission differs was not reproduced, and averaging per-call agreement would
hide that. So this module does two things in order — serve the recorded answers to a
second execution of the arm's command, then compare the submission digest and the
`S`/`V` verdicts the first run recorded.

What is compared comes from the caller. A `cell.json` from `bendeda run` carries
`submission_sha256`, `S` and `V`; without an expectation the answer is `null`, not
a pass. A run that recorded no tool calls is also `null`: it has no results to
replay, and counting it as faithful is the stub's error with arithmetic.

The re-run gets a copy of the workspace it is given. Reads are answered from the
record, even for a file the copy no longer matches, because that is the question:
does the recorded answer reproduce the outcome? Writes are applied to the copy, so
the gates can run and the submission can be hashed.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from bendeda.budget import Limits, read_log
from bendeda.proxy import AuditLog, Policy, Workspace, serve
from bendeda.replay import (
    RecordedResults,
    ReplayTransport,
    read_events,
    recorded_calls,
    submission_digest,
)
from bendeda.score import score as score_events

DEFAULT_TIMEOUT = 600.0
DEFAULT_IMAGE = "bendeda/oss-cad:2026-11-20"


def _gates_on(artifacts: Path, names: Sequence[str], image: str) -> dict[str, bool]:
    """The real gate runner, imported late: Docker is optional to import this module."""
    from bendeda.gates import run_gates, verdicts

    return verdicts(run_gates(artifacts, list(names), {"image": image}))


def _match(observed: Any, expected: Any) -> bool | None:
    """Equal, different, or not comparable because one side recorded nothing."""
    if observed is None or expected is None:
        return None
    return observed == expected


def _verdict(
    *, recorded: int, submission: bool | None, S: bool | None, V: bool | None
) -> tuple[bool | None, str]:
    if recorded == 0:
        return None, "the recorded run received no tool results, so there is nothing to replay"
    if submission is None or S is None:
        return None, "the recorded run has no submission digest or S to compare against"
    if submission is False:
        return False, "the re-run's submission digest differs"
    if S is False:
        return False, "the re-run scored a different S"
    if V is False:
        return False, "the re-run scored a different V"
    return True, "the submission digest and S match" + ("" if V is None else ", and V matches")


def replay_outcome(
    events_path: str | Path,
    policy: Policy,
    results_dir: str | Path,
    workspace: str | Path,
    command: Sequence[str],
    submission: str,
    *,
    expected: Mapping[str, Any] | None = None,
    limits: Limits | None = None,
    gates: Callable[[Path, Sequence[str]], Mapping[str, bool]] | None = None,
    gate_names: Sequence[str] = (),
    image: str = DEFAULT_IMAGE,
    timeout: float = DEFAULT_TIMEOUT,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Serve the recorded results to `command`, then compare what came out.

    `workspace` is copied first: the arm writes, and the copy is the thing that is
    hashed and gated. The proxy announces itself through `BENDEDA_PROXY_URL`, which
    is the only address the arm's driver needs to know.
    """
    limits = limits or Limits()
    recorded = RecordedResults.load(events_path, results_dir)
    recorded_events, problems = read_events(events_path)
    if problems:
        raise ValueError(f"{events_path}: {problems[0]}")
    work = Path(tempfile.mkdtemp(prefix="bendeda-rf-"))
    server = None
    thread = None
    try:
        tree = work / "workspace"
        shutil.copytree(Path(workspace), tree)
        log = AuditLog(work / "events.jsonl", run_id="replay", results_dir=work / "results")
        transport = ReplayTransport(recorded, Workspace(tree, policy=policy))
        server = serve(policy, log, port=0, max_calls=limits.calls, workspace=transport)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address[:2]
        environment = {
            **os.environ,
            **(env or {}),
            "BENDEDA_PROXY_URL": f"http://{host}:{port}",
        }
        code = 0
        output = ""
        try:
            completed = subprocess.run(
                list(command),
                cwd=tree,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=timeout,
            )
            code = int(completed.returncode)
            output = (completed.stdout or "") + (completed.stderr or "")
        except subprocess.TimeoutExpired:
            code, output = -1, f"the arm did not finish within {timeout} seconds"
        except OSError as exc:
            code, output = -1, f"the arm could not start: {exc}"
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        events = read_log(work / "events.jsonl")
        gate_map: dict[str, bool] | None = None
        if gate_names:
            gate_map = dict((gates or _gates_on)(tree, list(gate_names)))
        verdict = score_events(
            events,
            limits,
            gates=gate_map,
            expected_gates=list(gate_names) or None,
        )
        digest = submission_digest(tree / submission)
        expected = dict(expected or {})
        expected_digest = expected.get("submission_sha256")
        expected_S = expected.get("S")
        expected_V = expected.get("V")
        submission_ok = _match(digest, expected_digest)
        S_ok = _match(verdict.S, expected_S)
        V_ok = _match(verdict.V, expected_V) if gate_names else None
        rf, reason = _verdict(
            recorded=len(recorded),
            submission=submission_ok,
            S=S_ok,
            V=V_ok,
        )
        return {
            "rf": rf,
            "reason": reason,
            "recorded_results": len(recorded),
            "recorded_calls": recorded_calls(recorded_events),
            "calls": sum(
                1
                for event in events
                if event.get("tool") != "infra" and event.get("type") != "tool_result"
            ),
            "served": transport.served,
            "misses": transport.misses,
            "submission": submission,
            "submission_sha256": digest,
            "expected_submission_sha256": expected_digest,
            "submission_reproduced": submission_ok,
            "S": verdict.S,
            "V": verdict.V,
            "O": verdict.O,
            "expected_S": expected_S,
            "expected_V": expected_V,
            "S_reproduced": S_ok,
            "V_reproduced": V_ok,
            "gates": gate_map,
            "exit_code": code,
            "output": output[-2000:],
        }
    finally:
        if server is not None:
            if thread is not None and thread.is_alive():
                server.shutdown()
                thread.join(timeout=5)
            server.server_close()
        shutil.rmtree(work, ignore_errors=True)


def summarise(payloads: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """RF over cells: reproduced / measured, with no measured cell reported as null."""
    measured = [payload for payload in payloads if payload.get("rf") is not None]
    reproduced = [payload for payload in measured if payload.get("rf")]
    value = (len(reproduced) / len(measured)) if measured else None
    return {
        "cells": len(payloads),
        "measured": len(measured),
        "reproduced": len(reproduced),
        "rf": value,
    }


def load_expected(path: str | Path) -> dict[str, Any]:
    """A `cell.json` (or any object with the three fields); missing keys stay null."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected an object with submission_sha256, S and V")
    return {
        "submission_sha256": data.get("submission_sha256"),
        "S": data.get("S"),
        "V": data.get("V"),
    }
