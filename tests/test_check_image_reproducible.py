# SPDX-License-Identifier: Apache-2.0
"""The check builds twice and compares layer lists; these cases drive it with no daemon.

`BENDEDA_DOCKER` exists for this: a small script stands in for `docker`, answers `build`
with exit 0, and answers `image inspect` from a plan supplied per test. What is measured
here is the check's judgement — identical, differs at layer N, unmeasurable — not Docker.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.check_image_reproducible import key_for, main

FIRST = "sha256:" + "1" * 64
SECOND = "sha256:" + "2" * 64
OTHER = "sha256:" + "3" * 64
EMPTY = "sha256:" + "5" * 64

FAKE_DOCKER = '''#!/usr/bin/env python3
import json, os, sys

args = sys.argv[1:]
if args[:1] == ["build"]:
    if os.environ.get("FAKE_BUILD_FAILS"):
        print("failed to solve: the base image is not present", file=sys.stderr)
        sys.exit(1)
    sys.exit(0)
if args[:2] == ["image", "inspect"]:
    if "{{.Size}}" in args:
        print(os.environ.get("FAKE_SIZE", "100"))
        sys.exit(0)
    state = os.environ["FAKE_STATE"]
    seen = int(open(state).read() or 0) if os.path.exists(state) else 0
    open(state, "w").write(str(seen + 1))
    plans = json.loads(os.environ["FAKE_LAYERS"])
    print(json.dumps(plans[min(seen, len(plans) - 1)]))
    sys.exit(0)
sys.exit(2)
'''


class TestImageReproducible(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.dockerfile = self.root / "Dockerfile"
        self.dockerfile.write_text("FROM scratch\n", encoding="utf-8")
        self.fake = self.root / "fake_docker.py"
        self.fake.write_text(FAKE_DOCKER, encoding="utf-8")
        self.state = self.root / "state"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def check(
        self, layers: list[list[str]], *extra: str, fails: bool = False, docker: str | None = None
    ) -> tuple[int, str, str]:
        env = {
            "BENDEDA_DOCKER": docker or f"{sys.executable} {self.fake}",
            "FAKE_STATE": str(self.state),
            "FAKE_LAYERS": json.dumps(layers),
        }
        if fails:
            env["FAKE_BUILD_FAILS"] = "1"
        argv = [str(self.dockerfile), "--context", str(self.root), *extra]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(
            out
        ), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_two_builds_with_one_layer_list_pass(self) -> None:
        code, out, err = self.check([[FIRST, SECOND, EMPTY], [FIRST, SECOND, EMPTY]])
        self.assertEqual(code, 0, msg=err)
        self.assertIn("identical: every layer digest matches", out)
        self.assertIn("build a: 3 layer(s)", out)
        self.assertIn("build b: 3 layer(s)", out)

    def test_a_differing_layer_is_named_with_both_digests(self) -> None:
        code, _, err = self.check([[FIRST, SECOND], [FIRST, OTHER]])
        self.assertEqual(code, 1)
        self.assertIn("different layer lists", err)
        self.assertIn("layer 1: same", err)
        self.assertIn("layer 2: DIFFERS", err)
        self.assertIn(SECOND, err)
        self.assertIn(OTHER, err)

    def test_a_layer_one_build_lacks_is_a_difference(self) -> None:
        code, _, err = self.check([[FIRST], [FIRST, SECOND]])
        self.assertEqual(code, 1)
        self.assertIn("layer 2: DIFFERS", err)
        self.assertIn("a: (absent)", err)

    def test_a_failed_build_is_not_a_pass(self) -> None:
        code, _, err = self.check([[FIRST], [FIRST]], fails=True)
        self.assertEqual(code, 3)
        self.assertIn("failed", err)
        self.assertIn("base image is not present", err)

    def test_no_docker_is_not_a_pass(self) -> None:
        code, _, err = self.check([[FIRST]], docker="no-such-docker-command-xyz")
        self.assertEqual(code, 3)
        self.assertIn("build of", err)
        self.assertIn("127", err)

    def test_a_missing_dockerfile_is_not_a_pass(self) -> None:
        missing = self.root / "Dockerfile.none"
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(missing)])
        self.assertEqual(code, 3)
        self.assertIn("no such Dockerfile", err.getvalue())

    def baseline_file(self, layers: list[str], size: int = 100) -> Path:
        path = self.root / "layers.lock"
        record = {"layers": layers, "size": size, "measured": "2026-12-07"}
        path.write_text(
            json.dumps({"images": {key_for(self.dockerfile): record}}), encoding="utf-8"
        )
        return path

    def test_a_matching_baseline_passes(self) -> None:
        path = self.baseline_file([FIRST, EMPTY])
        code, out, err = self.check([[FIRST, EMPTY], [FIRST, EMPTY]], "--baseline", str(path))
        self.assertEqual(code, 0, msg=err)
        self.assertIn("baseline: 2 layer(s) match", out)

    def test_a_baseline_the_build_no_longer_matches_names_the_layer(self) -> None:
        path = self.baseline_file([FIRST, SECOND])
        code, _, err = self.check([[FIRST, OTHER], [FIRST, OTHER]], "--baseline", str(path))
        self.assertEqual(code, 1)
        self.assertIn("no longer matches its record", err)
        self.assertIn("layer 2: DIFFERS", err)
        self.assertIn(f"recorded: {SECOND}", err)
        self.assertIn(f"measured: {OTHER}", err)

    def test_a_size_that_moved_is_not_a_failure(self) -> None:
        path = self.baseline_file([FIRST], size=99)
        code, out, err = self.check([[FIRST], [FIRST]], "--baseline", str(path))
        self.assertEqual(code, 0, msg=err)
        self.assertIn("size is not compared", out)

    def test_a_baseline_without_a_record_for_this_dockerfile_is_not_a_pass(self) -> None:
        path = self.root / "empty.lock"
        path.write_text("{}", encoding="utf-8")
        code, _, err = self.check([[FIRST], [FIRST]], "--baseline", str(path))
        self.assertEqual(code, 3)
        self.assertIn("no layer record for", err)

    def test_a_baseline_that_is_not_json_is_not_a_pass(self) -> None:
        path = self.root / "broken.lock"
        path.write_text("{not json", encoding="utf-8")
        code, _, err = self.check([[FIRST], [FIRST]], "--baseline", str(path))
        self.assertEqual(code, 3)
        self.assertIn("not a readable baseline", err)

    def test_writing_a_baseline_records_a_list_the_next_run_accepts(self) -> None:
        path = self.root / "layers.lock"
        code, out, err = self.check(
            [[FIRST, EMPTY], [FIRST, EMPTY]], "--write-baseline", str(path)
        )
        self.assertEqual(code, 0, msg=err)
        self.assertIn("recorded", out)
        saved = json.loads(path.read_text(encoding="utf-8"))["images"][key_for(self.dockerfile)]
        self.assertEqual(saved["layers"], [FIRST, EMPTY])
        self.assertEqual(saved["size"], 100)
        code, out, err = self.check(
            [[FIRST, EMPTY], [FIRST, EMPTY]], "--baseline", str(path)
        )
        self.assertEqual(code, 0, msg=err)
        self.assertIn("baseline: 2 layer(s) match", out)

    def test_a_run_that_differs_does_not_write_a_baseline(self) -> None:
        path = self.root / "layers.lock"
        code, _, err = self.check([[FIRST], [FIRST, SECOND]], "--write-baseline", str(path))
        self.assertEqual(code, 1)
        self.assertIn("different layer lists", err)
        self.assertFalse(path.exists())

    def test_a_baseline_keeps_the_records_it_was_not_asked_about(self) -> None:
        path = self.root / "layers.lock"
        path.write_text(
            json.dumps(
                {"images": {"docker/other": {"layers": [OTHER]}}, "superseded": {"x": [SECOND]}}
            ),
            encoding="utf-8",
        )
        code, _, err = self.check([[FIRST], [FIRST]], "--write-baseline", str(path))
        self.assertEqual(code, 0, msg=err)
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["images"]["docker/other"]["layers"], [OTHER])
        self.assertEqual(saved["superseded"]["x"], [SECOND])
        self.assertIn("note", saved)


if __name__ == "__main__":
    unittest.main()
