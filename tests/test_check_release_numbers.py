# SPDX-License-Identifier: Apache-2.0
"""A release note's figures and file table must be the artifacts' own.

Each case is a way the note and the release can disagree: a figure the reports do not
record, an artifact the note's table leaves out (the drift this exists for - a note
describing one run while the release held three), a table row with nothing behind it, and
the two ways there is nothing to compare at all. A figure inside a fenced command block is
not read, and neither is a plain integer or a one-decimal threshold, because those are not
renderings a report produces.
"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from tools.check_release_numbers import main

REFERENCE = {
    "task": "probe",
    "traces": 100,
    "seed": 7,
    "cycles": 8,
    "exit": 0,
    "tf_mean": 1.0,
    "tf_min": 1.0,
    "laws": [
        {"id": "L1", "tf": 1.0, "agreed": 3, "disagreed": 0, "unplanned": 0, "exercised": 3},
        {"id": "L2", "tf": 1.0, "agreed": 3, "disagreed": 0, "unplanned": 0, "exercised": 3},
    ],
}
MUTANT = {
    "task": "probe",
    "traces": 100,
    "seed": 7,
    "cycles": 8,
    "exit": 1,
    "tf_mean": 0.5,
    "tf_min": 0.25,
    "laws": [
        {"id": "L1", "tf": 0.0, "agreed": 0, "disagreed": 5, "unplanned": 0, "exercised": 5},
        {"id": "L2", "tf": 1.0, "agreed": 3, "disagreed": 0, "unplanned": 0, "exercised": 3},
    ],
}
COMPARISON = {"task": "probe", "traces": 100, "verdict": "expected"}

NOTE = """# Probe release

## Files

| File | What it is |
|---|---|
| `tf-reference.json` | the reference report |
| `tf-mutant.json` | the mutant report |
| `tf-comparison.json` | the verdict on the pair |

## Result

- Reference: exit 0, mean `1.0000`, min `1.0000`, 6 comparable law-cycles.
- Mutant: exit 1, mean `0.5000`, min `0.2500`, 8 comparable law-cycles, 5 of them
  disagreed, and the other law is below 1.0.
- Comparison: verdict `expected`.

## Verifying the pair

```bash
python tools/compare_tf_controls.py tf-reference.json tf-mutant.json
# the note's own 9,999 figures are not read inside a fence
```
"""


def run(note: Path, assets: Path | None) -> tuple[int, str]:
    out = io.StringIO()
    err = io.StringIO()
    argv = [str(note)] if assets is None else [str(note), "--assets", str(assets)]
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue() + err.getvalue()


class TestReleaseNumbers(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.assets = self.root / "assets"
        self.assets.mkdir()
        self.write("tf-reference.json", REFERENCE)
        self.write("tf-mutant.json", MUTANT)
        self.write("tf-comparison.json", COMPARISON)
        self.note = self.root / "note.md"
        self.note.write_text(NOTE, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, name: str, payload: object) -> None:
        (self.assets / name).write_text(json.dumps(payload), encoding="utf-8")

    def check(self, note: str | None = None) -> tuple[int, str]:
        if note is not None:
            self.note.write_text(note, encoding="utf-8")
        return run(self.note, self.assets)

    def test_matching_note_and_artifacts_pass(self) -> None:
        code, output = self.check()
        self.assertEqual(code, 0, output)
        self.assertIn("3 artifact(s)", output)

    def test_a_figure_no_report_records_fails(self) -> None:
        code, output = self.check(NOTE.replace("`0.5000`", "`0.6000`"))
        self.assertEqual(code, 1)
        self.assertIn("0.6000", output)

    def test_a_count_no_report_records_fails(self) -> None:
        code, output = self.check(NOTE.replace("8 comparable", "1,234 comparable"))
        self.assertEqual(code, 1)
        self.assertIn("1,234", output)

    def test_an_artifact_the_note_does_not_list_fails(self) -> None:
        self.write("tf-third.json", COMPARISON)
        code, output = self.check()
        self.assertEqual(code, 1)
        self.assertIn("tf-third.json", output)

    def test_a_listed_file_with_nothing_behind_it_fails(self) -> None:
        code, output = self.check(
            NOTE.replace("| `tf-comparison.json` |", "| `tf-missing.json` |")
        )
        self.assertEqual(code, 1)
        self.assertIn("tf-missing.json", output)

    def test_without_artifacts_nothing_is_compared(self) -> None:
        code, output = run(self.note, None)
        self.assertEqual(code, 3)
        self.assertIn("nothing was compared", output)

    def test_an_empty_artifact_directory_is_not_a_pass(self) -> None:
        empty = self.root / "empty"
        empty.mkdir()
        code, output = run(self.note, empty)
        self.assertEqual(code, 3)
        self.assertIn("nothing was compared", output)

    def test_a_report_that_does_not_parse_fails(self) -> None:
        (self.assets / "tf-reference.json").write_text("{", encoding="utf-8")
        code, output = self.check()
        self.assertEqual(code, 1)
        self.assertIn("does not parse", output)

    def test_a_fenced_block_is_not_read(self) -> None:
        code, output = self.check()
        self.assertEqual(code, 0, output)
        self.assertNotIn("9,999", output)

    def test_a_plain_integer_and_a_threshold_are_not_figures(self) -> None:
        code, output = self.check(NOTE + "\nSeed 7, `--batch 512`, only the laws below 1.0.\n")
        self.assertEqual(code, 0, output)

    def test_a_missing_note_is_a_failure(self) -> None:
        code, _ = run(self.root / "absent.md", self.assets)
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
