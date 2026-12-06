# SPDX-License-Identifier: Apache-2.0
"""Outcome replay: an arm re-run against its recorded results, compared at the run.

The interesting assertion is not that the arm runs twice. It is that the second run
reads a file whose bytes differ and still produces the recorded submission, because
the answer came from the store; and that a different call is a miss, not a fresh read.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from bendeda.budget import Limits
from bendeda.proxy import AuditLog, Policy, Workspace, serve
from bendeda.replay import submission_digest
from bendeda.rf import load_expected, replay_outcome, summarise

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


if __name__ == "__main__":
    unittest.main()
