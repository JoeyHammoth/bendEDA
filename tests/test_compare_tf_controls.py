# SPDX-License-Identifier: Apache-2.0
"""The reference/mutant control comparison that gates the tf-control job."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from tools import compare_tf_controls

IMAGE = "sha256:" + "a" * 64
ARCHIVE = {
    "name": "oss-cad-suite-linux-x64-20261120.tgz",
    "sha256": "6e200a57cb7cc47a8a1a4772e3feda3777917edcb3fa5e8ee5743d962d265a7e",
}


def report(
    *,
    exit_code: int = 0,
    ok: bool = True,
    image_id: str = IMAGE,
    image_archive: dict[str, str] | None = ARCHIVE,
    traces: int = 10000,
    laws: list[dict] | None = None,
) -> dict:
    """A report shaped like `bendeda tf run --out` writes one."""
    laws = laws or [
        {"id": "L-1", "sva": "p_one", "exercised": 100, "agreed": 100, "tf": 1.0},
        {"id": "L-2", "sva": "p_two", "exercised": 100, "agreed": 100, "tf": 1.0},
    ]
    tfs = [law["tf"] for law in laws if law["tf"] is not None]
    return {
        "task": "B1_fifo",
        "traces": traces,
        "seed": 20261128,
        "cycles": 8,
        "image_id": image_id,
        "image_archive": image_archive,
        "exit": exit_code,
        "ok": ok,
        "tf_mean": sum(tfs) / len(tfs) if tfs else None,
        "tf_min": min(tfs) if tfs else None,
        "thresholds": {"mean": 0.999, "min": 0.99},
        "laws": laws,
    }


def broken_law_row(tf: float = 0.15) -> list[dict]:
    return [
        {"id": "L-1", "sva": "p_one", "exercised": 100, "agreed": 15, "tf": tf},
        {"id": "L-2", "sva": "p_two", "exercised": 100, "agreed": 100, "tf": 1.0},
    ]


class TestCompare(unittest.TestCase):
    def test_the_expected_pair_is_expected(self) -> None:
        comparison = compare_tf_controls.compare(
            report(),
            report(exit_code=1, ok=False, laws=broken_law_row()),
        )
        self.assertEqual(comparison["verdict"], "expected", comparison["problems"])
        self.assertEqual(comparison["problems"], [])
        self.assertAlmostEqual(comparison["reference"]["mean"], 1.0)
        self.assertAlmostEqual(comparison["mutant"]["min"], 0.15)
        broken = next(row for row in comparison["laws"] if row["id"] == "L-1")
        self.assertAlmostEqual(broken["delta"], 0.85)
        untouched = next(row for row in comparison["laws"] if row["id"] == "L-2")
        self.assertEqual(untouched["delta"], 0.0)

    def test_two_images_are_not_one_experiment(self) -> None:
        comparison = compare_tf_controls.compare(
            report(),
            report(exit_code=1, ok=False, image_id="sha256:" + "b" * 64,
                   laws=broken_law_row()),
        )
        self.assertEqual(comparison["verdict"], "unexpected")
        self.assertTrue(
            any("image_id differs" in problem for problem in comparison["problems"]),
            comparison["problems"],
        )

    def test_two_archives_are_not_one_experiment(self) -> None:
        # The image ids match but the images say they were built from different
        # archives: one of the two reports is about a different simulator.
        other = dict(ARCHIVE, sha256="b" * 64)
        comparison = compare_tf_controls.compare(
            report(),
            report(exit_code=1, ok=False, image_archive=other, laws=broken_law_row()),
        )
        self.assertEqual(comparison["verdict"], "unexpected")
        self.assertTrue(
            any("image_archive differs" in problem for problem in comparison["problems"]),
            comparison["problems"],
        )

    def test_reports_from_before_the_marker_still_pair(self) -> None:
        # An image that records no archive yields `None`; two of those agree, and the
        # comparison says nothing about an archive rather than inventing one.
        comparison = compare_tf_controls.compare(
            report(image_archive=None),
            report(exit_code=1, ok=False, image_archive=None, laws=broken_law_row()),
        )
        self.assertEqual(comparison["verdict"], "expected", comparison["problems"])
        self.assertIsNone(comparison["image_archive"])

    def test_a_mutant_that_passes_is_not_a_control(self) -> None:
        comparison = compare_tf_controls.compare(report(), report())
        self.assertEqual(comparison["verdict"], "unexpected")
        self.assertTrue(
            any("did not fail" in problem for problem in comparison["problems"]),
            comparison["problems"],
        )

    def test_a_defect_no_law_reaches_is_reported(self) -> None:
        # The mutant failed the run for some other reason: every law still agrees, so
        # this stimulus never exercised the defect and the comparison says so.
        comparison = compare_tf_controls.compare(
            report(),
            report(exit_code=1, ok=False),
        )
        self.assertTrue(
            any("was not reached" in problem for problem in comparison["problems"]),
            comparison["problems"],
        )

    def test_an_unexercised_law_is_not_agreement(self) -> None:
        unexercised = [
            {"id": "L-1", "sva": "p_one", "exercised": 0, "agreed": 0, "tf": None},
            {"id": "L-2", "sva": "p_two", "exercised": 100, "agreed": 100, "tf": 1.0},
        ]
        comparison = compare_tf_controls.compare(
            report(laws=unexercised),
            report(exit_code=1, ok=False, laws=broken_law_row()),
        )
        self.assertTrue(
            any("unexercised" in problem for problem in comparison["problems"]),
            comparison["problems"],
        )

    def test_different_law_sets_are_not_comparable(self) -> None:
        comparison = compare_tf_controls.compare(
            report(),
            report(exit_code=1, ok=False, laws=broken_law_row()[:1]),
        )
        self.assertTrue(
            any("same laws" in problem for problem in comparison["problems"]),
            comparison["problems"],
        )


class TestCommand(unittest.TestCase):
    def _write(self, directory: Path, name: str, payload: dict) -> Path:
        path = directory / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_the_expected_pair_exits_zero_and_writes_the_document(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            directory = Path(scratch)
            reference = self._write(directory, "ref.json", report())
            mutant = self._write(
                directory, "mut.json", report(exit_code=1, ok=False, laws=broken_law_row())
            )
            out = directory / "nested" / "comparison.json"
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                status = compare_tf_controls.main(
                    [str(reference), str(mutant), "--out", str(out)]
                )
            self.assertEqual(status, 0)
            self.assertIn("verdict: expected", stdout.getvalue())
            written = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(written["verdict"], "expected")
            self.assertEqual(written["image_id"], IMAGE)
            self.assertEqual(written["image_archive"], ARCHIVE)
            self.assertIn(ARCHIVE["sha256"], stdout.getvalue())

    def test_an_unexpected_pair_exits_one_and_names_the_reason(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            directory = Path(scratch)
            reference = self._write(directory, "ref.json", report())
            mutant = self._write(directory, "mut.json", report())
            stderr = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(stderr):
                status = compare_tf_controls.main([str(reference), str(mutant)])
            self.assertEqual(status, 1)
            self.assertIn("compare: the mutant control did not fail", stderr.getvalue())

    def test_a_missing_report_is_a_usage_error(self) -> None:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(compare_tf_controls.main(["nope.json", "also.json"]), 2)
        self.assertIn("cannot read", stderr.getvalue())

    def test_the_wrong_number_of_paths_is_a_usage_error(self) -> None:
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(compare_tf_controls.main(["one.json"]), 2)
        self.assertIn("usage:", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
