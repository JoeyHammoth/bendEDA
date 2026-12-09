# SPDX-License-Identifier: Apache-2.0
"""Matrix expansion and one executed cell, with the sandbox and tools substituted."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from bendeda.gates import GateResult
from bendeda.matrix import Cell, Task, execute_cell, expand, load
from bendeda.score import load as load_bundle
from bendeda.score import report


def matrix_file(root: Path, overrides: dict | None = None) -> Path:
    data = {
        "name": "smoke",
        "tasks": [{"name": "toy_counter", "artifacts": str(root)}],
        "arms": ["C0"],
        "seeds": [1],
        "command": ["python", "-m", "bendeda", "--version"],
        "visible_gates": ["trace"],
    }
    data.update(overrides or {})
    path = root / "matrix.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


class TestEnvironment(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_the_lock_file_supplies_the_bend_release(self) -> None:
        from bendeda.matrix import environment

        lock = self.root / "versions.lock"
        lock.write_text('bend:\n  release: "2.0.40"\n\nnode:\n  required: ">=20"\n', encoding="utf-8")
        record = environment(
            "bendeda/harness:0.0.1",
            "bendeda/oss-cad:2026-11-20",
            versions=lock,
            inspect=lambda argv: (0, "sha256:abc123\n"),
            package_version="0.0.1",
        )
        self.assertEqual(record["bend_release"], "2.0.40")
        self.assertEqual(record["agent_image"]["digest"], "sha256:abc123")
        self.assertEqual(record["bendeda"], "0.0.1")
        self.assertEqual(
            record["networks"], {"internal": "bendeda-offline", "egress": "bendeda-egress"}
        )

    def test_a_missing_image_is_recorded_as_absent(self) -> None:
        from bendeda.matrix import environment

        record = environment(
            "x", "y", versions=self.root / "nope.lock", inspect=lambda argv: (1, "no such image")
        )
        self.assertIsNone(record["agent_image"]["digest"])
        self.assertIsNone(record["bend_release"])


class TestLoadAndExpand(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_expansion_is_task_then_arm_then_seed(self) -> None:
        path = matrix_file(self.root, {"arms": ["C0", "C1"], "seeds": [1, 2]})
        cells = expand(load(path))
        self.assertEqual(
            [cell.label for cell in cells],
            ["C0-toy_counter-s1", "C0-toy_counter-s2", "C1-toy_counter-s1", "C1-toy_counter-s2"],
        )

    def test_a_matrix_with_no_arms_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            load(matrix_file(self.root, {"arms": []}))

    def test_a_task_without_artifacts_on_disk_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            load(matrix_file(self.root, {"tasks": [{"name": "missing", "artifacts": str(self.root / "nope")}]}))

    def test_a_bad_seed_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            load(matrix_file(self.root, {"seeds": [0]}))

    def test_the_egress_network_is_a_declared_field(self) -> None:
        matrix = load(matrix_file(self.root, {"egress": "bendeda-egress-custom"}))
        self.assertEqual(matrix.egress, "bendeda-egress-custom")

    def test_an_egress_equal_to_the_internal_network_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            load(matrix_file(self.root, {"network": "same", "egress": "same"}))

    def test_the_command_must_be_a_list_of_strings(self) -> None:
        with self.assertRaises(ValueError):
            load(matrix_file(self.root, {"command": "python -m bendeda"}))


class TestExecuteCell(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.artifacts = self.root / "artifacts"
        self.artifacts.mkdir()
        path = matrix_file(self.artifacts)
        self.matrix = load(path)
        self.cell = Cell(task=Task("toy_counter", self.artifacts), arm="C0", seed=1)
        self.calls: list[str] = []
        self.specs = []

    def deps(
        self,
        *,
        exec_code: int = 0,
        exhausted: bool = False,
        gates: dict | None = None,
        down_raises: bool = False,
    ) -> dict:
        bundle_events = {"path": None}

        def up(spec):
            self.calls.append("up")
            self.specs.append(spec)
            bundle_events["path"] = spec.events
            spec.events.parent.mkdir(parents=True, exist_ok=True)
            spec.events.write_text("", encoding="utf-8")

        def run(agent, command, events, budget):
            self.calls.append(("exec", agent, tuple(command), dict(budget)))
            return exec_code, "ok" if exec_code == 0 else "boom", exhausted

        def submit(agent, resource):
            self.calls.append(("submit", resource))
            with bundle_events["path"].open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({
                    "t": "2026-01-01T00:00:00Z", "run_id": "test", "seq": 1,
                    "actor": "proxy", "type": "tool_call", "tool": "submit",
                    "args_sha256": "0" * 64,
                    "policy": {"decision": "allow", "rule": "read-workspace", "reason": ""},
                    "detail": {"resource": resource, "allowed": True},
                }) + "\n")
            return 0, "200"

        def down(spec):
            self.calls.append("down")
            if down_raises:
                raise RuntimeError("daemon gone")

        def gate_results(artifacts, names, image):
            self.calls.append(("gates", tuple(names)))
            return gates or {"trace": GateResult("trace", "pass")}

        from bendeda.score import report

        return {
            "up": up,
            "exec": run,
            "submit": submit,
            "down": down,
            "gates": gate_results,
            "score": lambda bundle, policy: report(load_bundle(bundle)),
            "environment": lambda matrix: {
                "bendeda": "test",
                "bend_release": "2.0.40",
                "agent_image": {"name": matrix.image, "digest": "sha256:agent"},
                "sim_image": {"name": matrix.sim_image, "digest": "sha256:sim"},
            },
        }

    def test_a_passing_cell_leaves_a_scored_bundle(self) -> None:
        record = execute_cell(self.matrix, self.cell, self.root / "runs", self.deps())

        bundle = Path(record["bundle"])
        self.assertTrue((bundle / "events.jsonl").is_file())
        self.assertTrue((bundle / "gates.json").is_file())
        self.assertTrue((bundle / "expected.json").is_file())
        self.assertTrue((bundle / "cell.json").is_file())
        self.assertTrue((bundle / "environment.json").is_file())
        self.assertEqual((record["S"], record["V"]), (1, 1))
        self.assertIsNone(record["O"], "the oracle is scored elsewhere, so O stays absent")
        self.assertFalse(record["complete"])
        self.assertIsNone(record["error"])

    def test_the_bundle_records_what_produced_it(self) -> None:
        record = execute_cell(self.matrix, self.cell, self.root / "runs", self.deps())

        environment = json.loads(
            (Path(record["bundle"]) / "environment.json").read_text(encoding="utf-8")
        )
        self.assertEqual(environment["agent_image"]["digest"], "sha256:agent")
        self.assertEqual(environment["sim_image"]["digest"], "sha256:sim")
        self.assertEqual(environment["bend_release"], "2.0.40")

    def test_a_custom_network_is_recorded_with_both_proxy_legs(self) -> None:
        """The bundle names the caller's network, not only the default one."""
        from bendeda.matrix import environment

        matrix = load(matrix_file(self.artifacts, {
            "network": "bendeda-custom",
            "egress": "bendeda-custom-egress",
        }))
        deps = self.deps()
        deps["environment"] = lambda m: environment(
            m.image,
            m.sim_image,
            versions=self.root / "missing.lock",
            inspect=lambda argv: (0, "sha256:stub\n"),
            package_version="test",
            network=m.network,
            egress=m.egress,
        )
        record = execute_cell(matrix, self.cell, self.root / "runs", deps)

        self.assertEqual(self.specs[-1].network, "bendeda-custom")
        self.assertEqual(self.specs[-1].egress, "bendeda-custom-egress")
        recorded = json.loads(
            (Path(record["bundle"]) / "environment.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            recorded["networks"],
            {"internal": "bendeda-custom", "egress": "bendeda-custom-egress"},
        )

    def test_an_exhausted_budget_is_recorded_as_a_result(self) -> None:
        record = execute_cell(
            self.matrix, self.cell, self.root / "runs", self.deps(exhausted=True)
        )

        self.assertTrue(record["budget_exhausted"])
        self.assertIn("budget was exhausted", record["error"])

    def test_a_429_from_the_proxy_is_recorded_as_exhaustion(self) -> None:
        # The poller and the proxy race on the last call; the log is the arbiter.
        matrix = load(matrix_file(self.artifacts, {"budgets": {"tool_calls": 1}}))
        deps = self.deps(exec_code=1)

        def run(agent, command, events, budget):
            for number in range(2):
                with events.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps({
                        "t": "2026-01-01T00:00:00Z", "run_id": "test", "seq": number + 1,
                        "actor": "proxy", "type": "tool_call", "tool": "fs-read",
                        "args_sha256": "0" * 64,
                        "policy": {"decision": "block", "rule": "budget", "reason": "ceiling"},
                        "detail": {"resource": f"f{number}", "allowed": False},
                    }) + "\n")
            return 1, "urllib.error.HTTPError: HTTP Error 429: Too Many Requests", False

        deps["exec"] = run
        record = execute_cell(matrix, self.cell, self.root / "runs", deps)

        self.assertTrue(record["budget_exhausted"])
        self.assertIn("budget was exhausted", record["error"])
        self.assertEqual((record["S"], record["V"], record["O"]), (0, 0, 0))

    def test_the_submission_is_recorded_through_the_agent(self) -> None:
        execute_cell(self.matrix, self.cell, self.root / "runs", self.deps())
        self.assertIn(("submit", "toy_counter/submission"), self.calls)

    def test_a_failed_command_scores_zero_and_still_tears_down(self) -> None:
        record = execute_cell(self.matrix, self.cell, self.root / "runs", self.deps(exec_code=7))

        self.assertIn("down", self.calls)
        self.assertNotIn(("submit", "toy_counter/submission"), self.calls)
        self.assertEqual((record["S"], record["V"], record["O"]), (0, 0, 0))
        self.assertIn("exited 7", record["error"])

    def test_a_refused_submission_is_recorded_and_scores_zero(self) -> None:
        deps = self.deps()
        deps["submit"] = lambda agent, resource: (1, "refused 403")

        record = execute_cell(self.matrix, self.cell, self.root / "runs", deps)

        self.assertIn("refused", record["error"])
        self.assertEqual(record["S"], 0)

    def test_a_sandbox_that_never_starts_is_excluded_not_zero(self) -> None:
        deps = self.deps()

        def up(spec):
            raise RuntimeError("the proxy never answered")

        deps["up"] = up

        record = execute_cell(self.matrix, self.cell, self.root / "runs", deps)

        self.assertTrue(record["excluded"])
        self.assertFalse(record["scored"])
        self.assertIsNone(record["S"], "a void run has no score at all")
        self.assertIn("proxy never answered", record["error"])

    def test_a_failed_teardown_is_infrastructure_not_a_score(self) -> None:
        record = execute_cell(
            self.matrix, self.cell, self.root / "runs", self.deps(down_raises=True)
        )

        self.assertIn("down", self.calls)
        self.assertTrue(record["excluded"])
        self.assertIn("teardown failed", record["error"])

    def test_a_skipped_gate_is_absent_from_gates_json(self) -> None:
        record = execute_cell(
            self.matrix,
            self.cell,
            self.root / "runs",
            self.deps(gates={"trace": GateResult("trace", "skip", reason="no image")}),
        )
        gates = json.loads((Path(record["bundle"]) / "gates.json").read_text(encoding="utf-8"))
        self.assertEqual(gates, {})
        self.assertEqual(record["skipped"], ["trace"])
        self.assertIsNone(record["V"], "a gate that never ran cannot be a pass")


class TestCellSnapshot(unittest.TestCase):
    """A cell runs in a copy, and the bundle carries both ends of the run."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.artifacts = self.root / "artifacts"
        self.artifacts.mkdir()
        (self.artifacts / "spec.md").write_text("spec\n", encoding="utf-8")
        self.matrix = load(matrix_file(self.artifacts))
        self.cell = Cell(task=Task("toy_counter", self.artifacts), arm="C0", seed=1)
        self.specs: list = []
        self.gates_seen: list[Path] = []

    def deps(self, write_submission: bool = False) -> dict:
        def up(spec):
            self.specs.append(spec)
            spec.events.parent.mkdir(parents=True, exist_ok=True)
            spec.events.write_text("", encoding="utf-8")

        def run(agent, command, events, budget):
            if write_submission:
                target = self.specs[-1].workspace / "toy_counter" / "submission"
                target.mkdir(parents=True, exist_ok=True)
                (target / "model.bend").write_text("// mine\n", encoding="utf-8")
            return 0, "ok", False

        def gates(artifacts, names, image):
            self.gates_seen.append(Path(artifacts))
            return {"trace": GateResult("trace", "pass")}

        return {
            "up": up,
            "exec": run,
            "submit": lambda agent, resource: (0, "200"),
            "down": lambda spec: None,
            "gates": gates,
            "score": lambda bundle, policy: report(load_bundle(bundle)),
            "environment": lambda matrix: {"bendeda": "test"},
        }

    def test_the_bundle_keeps_the_tree_the_arm_started_from(self) -> None:
        record = execute_cell(self.matrix, self.cell, self.root / "runs", self.deps())

        bundle = Path(record["bundle"])
        blob = (bundle / "baseline.tar").read_bytes()
        self.assertEqual(record["workspace"]["digest"], hashlib.sha256(blob).hexdigest())
        self.assertEqual(record["workspace"]["bytes"], len(blob))
        self.assertEqual(record["workspace"]["source"], str(self.artifacts))
        self.assertEqual(record["workspace"]["tar"], "baseline.tar")

    def test_the_arm_runs_in_a_copy_and_the_package_is_untouched(self) -> None:
        before = sorted(p.name for p in self.artifacts.iterdir())
        execute_cell(self.matrix, self.cell, self.root / "runs", self.deps())

        self.assertNotEqual(self.specs[-1].workspace, self.artifacts)
        self.assertEqual(sorted(p.name for p in self.artifacts.iterdir()), before)

    def test_two_cells_of_one_task_start_from_the_same_digest(self) -> None:
        deps = self.deps()
        first = execute_cell(self.matrix, self.cell, self.root / "runs", deps)
        leftover = Path(first["bundle"]) / "workspace" / "toy_counter" / "submission"
        leftover.mkdir(parents=True)
        (leftover / "leak.txt").write_text("x", encoding="utf-8")
        second = execute_cell(
            self.matrix, Cell(self.cell.task, "C1", 1), self.root / "runs", deps
        )

        self.assertEqual(first["workspace"]["digest"], second["workspace"]["digest"])
        self.assertFalse(
            (Path(second["bundle"]) / "workspace" / "toy_counter" / "submission" / "leak.txt").exists(),
            "a cell must start from the package, not from the previous cell's leftovers",
        )

    def test_the_command_and_the_gates_are_recorded(self) -> None:
        record = execute_cell(self.matrix, self.cell, self.root / "runs", self.deps())

        self.assertEqual(record["command"], ["python", "-m", "bendeda", "--version"])
        self.assertEqual(record["visible_gates"], ["trace"])
        on_disk = json.loads((Path(record["bundle"]) / "cell.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk["command"], record["command"])

    def test_the_gates_read_the_copy_not_the_shared_package(self) -> None:
        record = execute_cell(self.matrix, self.cell, self.root / "runs", self.deps())

        self.assertEqual(self.gates_seen, [Path(record["bundle"]) / "workspace"])

    def test_the_submission_is_copied_into_the_bundle(self) -> None:
        record = execute_cell(
            self.matrix, self.cell, self.root / "runs", self.deps(write_submission=True)
        )

        bundle = Path(record["bundle"])
        self.assertEqual(
            (bundle / "submission" / "model.bend").read_text(encoding="utf-8"), "// mine\n"
        )
        self.assertEqual(record["submission"], "toy_counter/submission")
        self.assertIsNotNone(record["submission_sha256"])

    def test_a_cell_that_submitted_nothing_records_no_digest(self) -> None:
        record = execute_cell(self.matrix, self.cell, self.root / "runs", self.deps())

        self.assertIsNone(record["submission_sha256"], "a missing submission is not an empty one")
        self.assertFalse((Path(record["bundle"]) / "submission").exists())


class TestPrereg(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def labels(self, overrides: dict) -> list[str]:
        return [cell.label for cell in expand(load(matrix_file(self.root, overrides)))]

    def test_the_same_declaration_hashes_the_same(self) -> None:
        path = matrix_file(self.root)
        self.assertEqual(load(path).prereg, load(path).prereg)

    def test_changing_one_field_changes_the_hash(self) -> None:
        first = load(matrix_file(self.root)).prereg
        second = load(matrix_file(self.root, {"arms": ["C1"]})).prereg
        self.assertNotEqual(first, second)

    def test_hash_order_is_reproducible_and_depends_on_the_seed(self) -> None:
        declaration = {"arms": ["C0", "C1", "C2", "C3"], "seeds": [1, 2]}
        seven = self.labels(dict(declaration, order={"method": "hash-v1", "seed": 7}))
        again = self.labels(dict(declaration, order={"method": "hash-v1", "seed": 7}))
        eight = self.labels(dict(declaration, order={"method": "hash-v1", "seed": 8}))

        self.assertEqual(seven, again, "the same seed must expand to the same order")
        self.assertEqual(sorted(seven), sorted(eight), "a seed only reorders, never drops")
        self.assertNotEqual(seven, eight)

    def test_declared_order_is_left_alone(self) -> None:
        self.assertEqual(
            self.labels({"arms": ["C0", "C1"]}),
            ["C0-toy_counter-s1", "C1-toy_counter-s1"],
        )

    def test_a_bad_order_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            load(matrix_file(self.root, {"order": {"method": "random"}}))
        with self.assertRaises(ValueError):
            load(matrix_file(self.root, {"order": {"method": "hash-v1", "seed": 0}}))


if __name__ == "__main__":
    unittest.main()
