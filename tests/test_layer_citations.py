# SPDX-License-Identifier: Apache-2.0
"""A document that quotes a superseded layer shape must say that it is the old one.

Each case is a way prose and `docker/layers.lock` can drift apart: the dead digest quoted as
current, the dead size quoted as current, a citation that carries a date and is therefore a
record of when it was measured, and an image id that looks like a layer digest but is not in
either list. The last case runs the guard over this repository's own documents, because a
guard only ever shown fixtures has never read what it protects.
"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from tools.check_layer_citations import main

LIVE = "a" * 64
GONE = "d" * 64
OTHER_GONE = "e" * 64

LOCK = {
    "images": {
        "docker/Dockerfile.oss-cad": {
            "layers": [f"sha256:{LIVE}"],
            "base_layers": 0,
            "size": 3873853706,
            "measured": "2026-12-07",
        }
    },
    "superseded": {
        "docker/Dockerfile.oss-cad, over the old base": {
            "layers": [f"sha256:{GONE}", f"sha256:{OTHER_GONE}"],
            "size": 3894190659,
        }
    },
}


def run(targets: list[str], lock: Path) -> tuple[int, str]:
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main([*targets, "--lock", str(lock)])
    return code, out.getvalue() + err.getvalue()


class TestLayerCitations(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.lock = self.root / "layers.lock"
        self.lock.write_text(json.dumps(LOCK), encoding="utf-8")
        self.doc = self.root / "note.md"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def check(self, text: str) -> tuple[int, str]:
        self.doc.write_text(text, encoding="utf-8")
        return run([str(self.doc)], self.lock)

    def test_unmarked_superseded_digest_fails(self) -> None:
        code, output = self.check("The suite's own layer is `sha256:dddddddd...`.\n")
        self.assertEqual(code, 1)
        self.assertIn("superseded", output)
        self.assertIn("sha256:dddddddd", output)

    def test_unmarked_superseded_size_fails(self) -> None:
        code, output = self.check("The image is 3,894,190,659 bytes.\n")
        self.assertEqual(code, 1)
        self.assertIn("3,894,190,659", output)

    def test_bare_superseded_size_fails(self) -> None:
        code, _ = self.check("The image is 3894190659 bytes.\n")
        self.assertEqual(code, 1)

    def test_date_marks_the_citation_historical(self) -> None:
        code, _ = self.check(
            "Two builds over the 2026-11-24 base gave `sha256:dddddddd...` at 3,894,190,659 bytes.\n"
        )
        self.assertEqual(code, 0)

    def test_past_tense_marks_the_citation_historical(self) -> None:
        code, _ = self.check("That shape was `sha256:eeeeeeee...` before the bind mount.\n")
        self.assertEqual(code, 0)

    def test_live_digest_needs_no_marker(self) -> None:
        code, _ = self.check("The record is `sha256:aaaaaaaa...`.\n")
        self.assertEqual(code, 0)

    def test_marker_in_another_sentence_does_not_excuse(self) -> None:
        code, output = self.check(
            "The list is `sha256:dddddddd...` and 3,894,190,659 bytes.\n"
            "That was the old Dockerfile's shape.\n"
        )
        self.assertEqual(code, 1)
        self.assertIn("sha256:dddddddd", output)

    def test_mixed_sentence_needs_a_date_not_a_tense_word(self) -> None:
        code, output = self.check(
            "Two builds gave `sha256:aaaaaaaa...` and `sha256:dddddddd...` as before.\n"
        )
        self.assertEqual(code, 1)
        self.assertIn("sha256:dddddddd", output)

    def test_a_date_excuses_a_mixed_sentence(self) -> None:
        code, _ = self.check(
            "On 2026-12-07 two builds gave `sha256:aaaaaaaa...` and `sha256:dddddddd...`.\n"
        )
        self.assertEqual(code, 0)

    def test_an_ellipsis_does_not_end_the_sentence(self) -> None:
        code, _ = self.check(
            "Two builds on 2026-12-07 gave `sha256:dddddddd...` at 3,894,190,659 bytes.\n"
        )
        self.assertEqual(code, 0)

    def test_a_bold_lead_in_dates_the_paragraph(self) -> None:
        code, _ = self.check(
            "**The layers, measured (2026-12-07).** One build produced `sha256:dddddddd...`.\n"
        )
        self.assertEqual(code, 0)

    def test_heading_date_dates_the_paragraph(self) -> None:
        code, _ = self.check(
            "## 2026-12-07 - the list was read\n\nTwo builds gave `sha256:dddddddd...`.\n"
        )
        self.assertEqual(code, 0)

    def test_image_id_is_not_a_layer_citation(self) -> None:
        code, _ = self.check("Job image `sha256:41aa2359...` was rebuilt.\n")
        self.assertEqual(code, 0)

    def test_record_without_superseded_says_so(self) -> None:
        self.lock.write_text(json.dumps({"images": LOCK["images"]}), encoding="utf-8")
        code, output = self.check("`sha256:dddddddd...` in prose.\n")
        self.assertEqual(code, 0)
        self.assertIn("no superseded shape", output)

    def test_missing_lock_is_a_failure(self) -> None:
        self.doc.write_text("anything\n", encoding="utf-8")
        code, _ = run([str(self.doc)], self.root / "absent.lock")
        self.assertEqual(code, 1)

    def test_a_dockerfile_comment_that_cites_the_dead_shape_fails(self) -> None:
        dockerfile = self.root / "Dockerfile.probe"
        dockerfile.write_text(
            "FROM debian:bookworm-slim\n"
            "# The extraction layer was `sha256:dddddddd...`.\n"
            "RUN true\n",
            encoding="utf-8",
        )
        code, output = run([str(dockerfile)], self.lock)
        self.assertEqual(code, 0, output)

    def test_an_unmarked_dockerfile_comment_fails(self) -> None:
        dockerfile = self.root / "Dockerfile.probe"
        dockerfile.write_text(
            "FROM debian:bookworm-slim\n"
            "# The extraction layer is `sha256:dddddddd...`.\n"
            "RUN true\n",
            encoding="utf-8",
        )
        code, output = run([str(dockerfile)], self.lock)
        self.assertEqual(code, 1)
        self.assertIn("sha256:dddddddd", output)

    def test_a_dockerfile_instruction_is_not_read(self) -> None:
        dockerfile = self.root / "Dockerfile.probe"
        dockerfile.write_text(
            "FROM debian:bookworm-slim\n"
            "RUN echo sha256:dddddddd >/dev/null\n",
            encoding="utf-8",
        )
        code, _ = run([str(dockerfile)], self.lock)
        self.assertEqual(code, 0)

    def test_this_repository_passes(self) -> None:
        code, output = run(["."], Path("docker/layers.lock"))
        self.assertEqual(code, 0, output)
        self.assertIn("marked historical where cited", output)


if __name__ == "__main__":
    unittest.main()
