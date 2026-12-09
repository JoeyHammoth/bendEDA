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

import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import threading
from pathlib import Path, PurePosixPath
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


def _unpack(blob: bytes, dest: Path) -> int:
    """Write a baseline tar under `dest`, refusing anything that is not a plain file.

    `canonical_tar` writes regular files only, so a bundle cannot carry a symlink or a
    device node; a tar that does is not one this repository wrote, and unpacking it is
    a path out of the workspace rather than a replay.
    """
    written = 0
    with tarfile.open(fileobj=io.BytesIO(blob)) as archive:
        for member in archive.getmembers():
            if not member.isreg():
                continue
            name = PurePosixPath(member.name)
            if not name.parts or name.is_absolute() or ".." in name.parts:
                raise ValueError(f"refusing member {member.name!r}")
            handle = archive.extractfile(member)
            target = dest.joinpath(*name.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(handle.read() if handle else b"")
            written += 1
    return written


def _limits(bundle: Path) -> Limits:
    """The allowance the run declared, so the re-run is held to the same one."""
    try:
        expected = json.loads((bundle / "expected.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return Limits()
    calls = int((expected.get("budgets") or {}).get("tool_calls") or 0)
    return Limits(calls=calls) if calls else Limits()


def replay_run(
    root: str | Path,
    policy: Policy,
    *,
    gate_names: Sequence[str] = (),
    gates: Callable[[Path, Sequence[str]], Mapping[str, bool]] | None = None,
    image: str = DEFAULT_IMAGE,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """Replay every cell bundle under a run root and report RF over the matrix.

    A bundle is replayed from what it carries: `baseline.tar` (checked against the
    digest `cell.json` records), the recorded `command`, and the recorded results. A
    bundle with no baseline is **unmeasured**, not skipped - reporting a number over
    the cells that happened to have a workspace would be a rate over a subset nobody
    chose. `gate_names` is empty by default because re-running the gates needs the
    simulator image; without it the comparison is the submission digest and `S`, and
    `V_reproduced` stays `null` rather than being reported as a match.
    """
    root = Path(root)
    bundles: list[dict[str, Any]] = []
    payloads: list[dict[str, Any]] = []
    unmeasured: list[dict[str, Any]] = []
    gates_named = tuple(gate_names)

    for cell_json in sorted(root.rglob("cell.json")):
        bundle = cell_json.parent
        try:
            data = json.loads(cell_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            unmeasured.append({"cell": str(bundle), "reason": f"cell.json: {exc}"})
            continue
        label = str(data.get("cell") or bundle.name)
        workspace = data.get("workspace") or {}
        tar_path = bundle / str(workspace.get("tar") or "baseline.tar")
        if not workspace or not tar_path.is_file():
            unmeasured.append({"cell": label, "reason": "the bundle has no baseline.tar"})
            continue
        blob = tar_path.read_bytes()
        recorded_digest = workspace.get("digest")
        if recorded_digest and hashlib.sha256(blob).hexdigest() != recorded_digest:
            unmeasured.append(
                {"cell": label, "reason": "baseline.tar does not match the digest cell.json records"}
            )
            continue
        command = data.get("command")
        if not command:
            unmeasured.append({"cell": label, "reason": "cell.json records no command to replay"})
            continue
        events = bundle / "events.jsonl"
        if not events.is_file():
            unmeasured.append({"cell": label, "reason": "the bundle has no events.jsonl"})
            continue

        work = Path(tempfile.mkdtemp(prefix="bendeda-rf-run-"))
        try:
            tree = work / "baseline"
            tree.mkdir()
            _unpack(blob, tree)
            for name in workspace.get("directories") or ():
                parts = PurePosixPath(str(name)).parts
                if not parts or PurePosixPath(str(name)).is_absolute() or ".." in parts:
                    raise ValueError(f"cell.json: refusing directory {name!r}")
                tree.joinpath(*parts).mkdir(parents=True, exist_ok=True)
            payload = replay_outcome(
                events,
                policy,
                bundle / "results",
                tree,
                list(command),
                str(data.get("submission") or "submission"),
                expected=data,
                limits=_limits(bundle),
                gates=gates,
                gate_names=gates_named,
                image=image,
                timeout=timeout,
            )
        except (OSError, ValueError, tarfile.TarError) as exc:
            unmeasured.append(
                {"cell": label, "reason": f"the baseline could not be unpacked: {exc}"}
            )
            continue
        finally:
            shutil.rmtree(work, ignore_errors=True)
        payload["cell"] = label
        (bundle / "rf.json").write_text(
            json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
        )
        payloads.append(payload)
        bundles.append({"cell": label, "rf": payload["rf"], "reason": payload["reason"]})

    data_out = summarise(payloads)
    data_out["cells"] = len(payloads) + len(unmeasured)
    data_out["bundles"] = bundles
    data_out["unmeasured"] = unmeasured + [
        {"cell": payload["cell"], "reason": payload["reason"]}
        for payload in payloads
        if payload["rf"] is None
    ]
    data_out["root"] = str(root)
    return data_out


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
