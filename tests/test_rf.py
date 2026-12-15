# SPDX-License-Identifier: Apache-2.0
"""Outcome replay: an arm re-run against its recorded results, compared at the run.

The interesting assertion is not that the arm runs twice. It is that the second run
reads a file whose bytes differ and still produces the recorded submission, because
the answer came from the store; and that a different call is a miss, not a fresh read.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from bendeda.budget import Limits
from bendeda.oracle import canonical_tar
from bendeda.proxy import AuditLog, Policy, Workspace, serve
from bendeda.replay import submission_digest
from bendeda.rf import load_expected, replay_outcome, replay_run, summarise

ROOT = Path(__file__).resolve().parents[1]
ARM = ROOT / "tests" / "fixtures" / "arm" / "proxy_arm.py"
POLICY = ROOT / "tests" / "fixtures" / "replay" / "policy.json"


class TestRf(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def tree(self, name: str, text: str) -> Path:
        root = self.root / name
        (root / "tasks" / "toy_counter" / "submission").mkdir(parents=True)
        (root / "tasks" / "a").write_text(text, encoding="utf-8")
        return root

    def record(self, text: str = "alpha") -> tuple[Path, Path, Path]:
        source = self.tree("recorded", text)
        policy = Policy.load(POLICY)
        events = self.root / "recorded-run" / "events.jsonl"
        results = self.root / "recorded-run" / "results"
        log = AuditLog(events, run_id="original", results_dir=results)
        server = serve(policy, log, port=0, workspace=Workspace(source, policy=policy))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            env = {
                **os.environ,
                "BENDEDA_PROXY_URL": f"http://127.0.0.1:{server.server_address[1]}",
            }
            completed = subprocess.run(
                [sys.executable, str(ARM)],
                cwd=source,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=60,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        return events, results, source

    def test_a_rerun_served_the_record_reproduces_the_submission(self) -> None:
        events, results, source = self.record("alpha")
        digest = submission_digest(source / "tasks" / "toy_counter" / "submission")
        self.assertEqual(
            (source / "tasks" / "toy_counter" / "submission" / "model.bend").read_text(
                encoding="utf-8"
            ),
            "// from alpha\n",
        )

        # The re-run's copy says `beta`. If its submission still matches, the read
        # came from the record rather than from the workspace it was handed.
        pristine = self.tree("pristine", "beta")
        payload = replay_outcome(
            events,
            Policy.load(POLICY),
            results,
            pristine,
            [sys.executable, str(ARM)],
            "tasks/toy_counter/submission",
            expected={"submission_sha256": digest, "S": 1, "V": 1},
            limits=Limits(calls=10),
            gate_names=["trace"],
            gates=lambda _root, _names: {"trace": True},
        )

        self.assertTrue(payload["rf"], payload)
        self.assertEqual(payload["served"], 2, "the record answered the read and the write")
        self.assertEqual(payload["misses"], [])
        self.assertEqual(payload["submission_sha256"], digest)
        self.assertEqual((payload["S"], payload["V"]), (1, 1))
        self.assertFalse((pristine / "tasks" / "toy_counter" / "submission" / "model.bend").exists())

    def test_a_call_the_record_never_answered_is_a_miss(self) -> None:
        events, results, _source = self.record("alpha")
        pristine = self.tree("pristine", "alpha")
        command = [
            sys.executable,
            "-c",
            (
                "import json, os, urllib.request as u;"
                "u.urlopen(u.Request(os.environ['BENDEDA_PROXY_URL'] + '/call',"
                " data=json.dumps({'tool': 'fs-read', 'resource': 'tasks/a',"
                " 'different': True}).encode(),"
                " headers={'Content-Type': 'application/json'}))"
            ),
        ]

        payload = replay_outcome(
            events,
            Policy.load(POLICY),
            results,
            pristine,
            command,
            "tasks/toy_counter/submission",
            expected={"submission_sha256": "0" * 64, "S": 1},
            limits=Limits(calls=10),
        )

        self.assertFalse(payload["rf"], payload)
        self.assertEqual(len(payload["misses"]), 1)
        self.assertEqual(payload["misses"][0]["resource"], "tasks/a")
        self.assertIsNone(payload["submission_sha256"])
        self.assertEqual(payload["S"], 0)

    def test_a_run_with_no_recorded_results_is_null(self) -> None:
        events = self.root / "submit-only" / "events.jsonl"
        events.parent.mkdir(parents=True)
        events.write_text(
            json.dumps(
                {
                    "t": "2026-01-01T00:00:00Z",
                    "run_id": "r",
                    "seq": 1,
                    "actor": "proxy",
                    "type": "tool_call",
                    "tool": "submit",
                    "args_sha256": "0" * 64,
                    "policy": {"decision": "allow", "rule": "submit", "reason": ""},
                    "detail": {"resource": "toy_counter/submission", "allowed": True},
                }
            )
            + "\n",
            encoding="utf-8",
        )
        pristine = self.tree("pristine", "alpha")

        payload = replay_outcome(
            events,
            Policy.load(POLICY),
            self.root / "no-results",
            pristine,
            [sys.executable, str(ARM)],
            "tasks/toy_counter/submission",
            expected={"submission_sha256": "0" * 64, "S": 1},
            limits=Limits(calls=10),
        )

        self.assertIsNone(payload["rf"], "no results to replay is not a faithful run")
        self.assertIn("nothing to replay", payload["reason"])
        self.assertEqual(payload["recorded_results"], 0)

    def test_rf_over_cells_excludes_unmeasured_cells_from_the_denominator(self) -> None:
        self.assertIsNone(summarise([])["rf"])
        data = summarise([{"rf": True}, {"rf": False}, {"rf": None}])
        self.assertEqual((data["cells"], data["measured"], data["reproduced"]), (3, 2, 1))
        self.assertEqual(data["rf"], 0.5)

    def test_the_cli_summarises_written_cells(self) -> None:
        from bendeda.cli import main

        for name, rf in (("a", True), ("b", False), ("c", None)):
            path = self.root / "cells" / name / "rf.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"rf": rf}), encoding="utf-8")

        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = main(["rf", "--summary", str(self.root / "cells")])

        self.assertEqual(code, 1, "one cell diverged, so the matrix did not reproduce")
        self.assertIn("RF 0.500", out.getvalue())

    def test_the_cli_reruns_and_writes_rf_json(self) -> None:
        from bendeda.cli import main

        events, results, source = self.record("alpha")
        digest = submission_digest(source / "tasks" / "toy_counter" / "submission")
        pristine = self.tree("pristine", "beta")
        expected = self.root / "cell.json"
        expected.write_text(
            json.dumps({"submission_sha256": digest, "S": 1, "V": 1}), encoding="utf-8"
        )
        out = self.root / "rf.json"

        with contextlib.redirect_stdout(io.StringIO()):
            code = main(
                [
                    "rf",
                    "--events",
                    str(events),
                    "--policy",
                    str(POLICY),
                    "--results",
                    str(results),
                    "--workspace",
                    str(pristine),
                    "--submission",
                    "tasks/toy_counter/submission",
                    "--expected",
                    str(expected),
                    "--max-calls",
                    "10",
                    "--out",
                    str(out),
                    "--json",
                    "--",
                    sys.executable,
                    str(ARM),
                ]
            )

        self.assertEqual(code, 0)
        payload = json.loads(out.read_text(encoding="utf-8"))
        self.assertTrue(payload["rf"], payload)
        self.assertEqual(payload["submission_sha256"], digest)

    def test_expected_reads_the_cell_fields(self) -> None:
        path = self.root / "cell.json"
        path.write_text(
            json.dumps({"submission_sha256": "a" * 64, "S": 1, "V": 0, "cell": "C0-x-s1"}),
            encoding="utf-8",
        )
        self.assertEqual(
            load_expected(path), {"submission_sha256": "a" * 64, "S": 1, "V": 0}
        )


def record_background_run(tmp: Path, text: str = "alpha") -> tuple[Path, Path, Path]:
    """Record one run of the fixture arm through a real proxy, as `bendeda run` would."""
    tmp.mkdir(parents=True, exist_ok=True)
    source = tmp / "recorded"
    (source / "tasks" / "toy_counter" / "submission").mkdir(parents=True)
    (source / "tasks" / "a").write_text(text, encoding="utf-8")
    policy = Policy.load(POLICY)
    events = tmp / "original" / "events.jsonl"
    results = tmp / "original" / "results"
    log = AuditLog(events, run_id="original", results_dir=results)
    server = serve(policy, log, port=0, workspace=Workspace(source, policy=policy))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        completed = subprocess.run(
            [sys.executable, str(ARM)],
            cwd=source,
            env={**os.environ, "BENDEDA_PROXY_URL": f"http://127.0.0.1:{server.server_address[1]}"},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    if completed.returncode:
        raise AssertionError(completed.stderr)
    return events, results, source


class TestReplayRun(unittest.TestCase):
    """RF over a run root: each cell replays from its own bundle, or is named unmeasured."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.runs = self.root / "runs"

    def bundle(
        self, label: str = "C0-toy_counter-s1", *, workspace: bool = True, tamper: bool = False
    ) -> Path:
        events, results, source = record_background_run(self.root / label)
        bundle = self.runs / "smoke" / label
        bundle.mkdir(parents=True)
        shutil.copy2(events, bundle / "events.jsonl")
        shutil.copytree(results, bundle / "results")
        good = canonical_tar(source)
        (bundle / "baseline.tar").write_bytes(good + b"\0" if tamper else good)
        data = {
            "cell": label,
            "task": "toy_counter",
            "arm": "C0",
            "seed": 1,
            # What the arm actually wrote, which is the bundle's own claim to carry.
            "submission": "tasks/toy_counter/submission",
            "submission_sha256": submission_digest(
                source / "tasks" / "toy_counter" / "submission"
            ),
            "S": 1,
            "V": None,
            "command": [sys.executable, str(ARM)],
            "visible_gates": [],
        }
        if workspace:
            data["workspace"] = {
                "source": str(source),
                "tar": "baseline.tar",
                "digest": hashlib.sha256(good).hexdigest(),
                "bytes": len(good),
                # An empty submission directory has no file for a tar to carry.
                "directories": [
                    "tasks",
                    "tasks/toy_counter",
                    "tasks/toy_counter/submission",
                ],
            }
        (bundle / "cell.json").write_text(json.dumps(data), encoding="utf-8")
        return bundle

    def test_a_cell_replays_from_the_baseline_in_its_bundle(self) -> None:
        bundle = self.bundle()

        data = replay_run(self.root / "runs", Policy.load(POLICY))

        self.assertEqual(data["cells"], 1)
        self.assertEqual(data["measured"], 1)
        self.assertEqual(data["reproduced"], 1)
        self.assertEqual(data["rf"], 1.0, data["unmeasured"])
        self.assertTrue((bundle / "rf.json").is_file())
        written = json.loads((bundle / "rf.json").read_text(encoding="utf-8"))
        self.assertEqual(written["cell"], "C0-toy_counter-s1")
        self.assertIsNone(written["V_reproduced"], "V was not named, so it is not a match")

    def test_a_bundle_without_a_baseline_is_unmeasured_not_skipped(self) -> None:
        self.bundle(workspace=False)

        data = replay_run(self.root / "runs", Policy.load(POLICY))

        self.assertEqual(data["cells"], 1)
        self.assertEqual(data["measured"], 0)
        self.assertIsNone(data["rf"])
        self.assertIn("baseline", data["unmeasured"][0]["reason"])

    def test_a_tampered_baseline_is_not_replayed(self) -> None:
        self.bundle(tamper=True)

        data = replay_run(self.root / "runs", Policy.load(POLICY))

        self.assertEqual(data["measured"], 0)
        self.assertIsNone(data["rf"])
        self.assertIn("does not match the digest", data["unmeasured"][0]["reason"])

    def test_a_diverged_cell_is_counted_against_the_run(self) -> None:
        self.bundle()
        other = self.bundle("C0-toy_counter-s2")
        data = json.loads((other / "cell.json").read_text(encoding="utf-8"))
        data["submission_sha256"] = "0" * 64
        (other / "cell.json").write_text(json.dumps(data), encoding="utf-8")

        report = replay_run(self.root / "runs", Policy.load(POLICY))

        self.assertEqual((report["cells"], report["measured"], report["reproduced"]), (2, 2, 1))
        self.assertEqual(report["rf"], 0.5)
        diverged = [b for b in report["bundles"] if b["rf"] is False]
        self.assertEqual(diverged[0]["cell"], "C0-toy_counter-s2")


if __name__ == "__main__":
    unittest.main()
