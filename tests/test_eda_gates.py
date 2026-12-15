# SPDX-License-Identifier: Apache-2.0
"""The one gate list `bend-and-eda` and `make eda-gates` share (issue #12)."""

from __future__ import annotations

import contextlib
import io
import sys
import unittest
import unittest.mock
from types import SimpleNamespace

from tools import eda_gates


class TestGateList(unittest.TestCase):
    def test_the_three_gates_run_in_order(self) -> None:
        commands = eda_gates.commands()
        self.assertEqual([command[3] for command in commands], ["canary", "law", "tf"])
        self.assertEqual(commands[0][3:], ["canary", "--image", "pinned"])
        self.assertEqual(commands[1][3:], ["law", "lint", "tasks", "--recursive"])
        self.assertTrue(all(command[1:3] == ["-m", "bendeda"] for command in commands))
        self.assertTrue(all(command[0] == sys.executable for command in commands))

    def test_translation_fidelity_names_the_design_it_measures(self) -> None:
        tf = eda_gates.commands()[2]
        self.assertEqual(tf[3:6], ["tf", "run", "tasks/seq/B1_fifo"])
        self.assertIn("experiments/corpus/b1_fifo_rtl/submission/dut.sv", tf)
        self.assertIn("experiments/corpus/b1_fifo_rtl/submission/dut.json", tf)
        self.assertEqual(tf[tf.index("--traces") + 1], "10000")
        self.assertEqual(tf[tf.index("--batch") + 1], "512")

    def test_a_dry_run_prints_the_gates_and_runs_nothing(self) -> None:
        output = io.StringIO()
        with unittest.mock.patch("tools.eda_gates.subprocess.run") as run, \
                contextlib.redirect_stdout(output):
            self.assertEqual(eda_gates.main(["--dry-run"]), 0)
        run.assert_not_called()
        self.assertEqual(len(output.getvalue().splitlines()), 3)

    def test_the_first_failing_gate_is_the_return_code(self) -> None:
        results = iter([
            SimpleNamespace(returncode=0),
            SimpleNamespace(returncode=7),
            SimpleNamespace(returncode=0),
        ])
        with unittest.mock.patch(
            "tools.eda_gates.subprocess.run",
            side_effect=lambda *args, **kwargs: next(results),
        ) as run, contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(eda_gates.main([]), 7)
        self.assertEqual(run.call_count, 2, "the third gate never ran")

    def test_every_gate_runs_from_the_repository_root(self) -> None:
        with unittest.mock.patch(
            "tools.eda_gates.subprocess.run",
            return_value=SimpleNamespace(returncode=0),
        ) as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(eda_gates.main([]), 0)
        self.assertEqual(run.call_count, 3)
        self.assertTrue(
            all(call.kwargs["cwd"] == eda_gates.ROOT for call in run.call_args_list)
        )

    def test_an_unknown_argument_runs_nothing(self) -> None:
        stderr = io.StringIO()
        with unittest.mock.patch("tools.eda_gates.subprocess.run") as run, \
                contextlib.redirect_stderr(stderr):
            self.assertEqual(eda_gates.main(["--all"]), 2)
        run.assert_not_called()
        self.assertIn("--all", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
