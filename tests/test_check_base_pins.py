# SPDX-License-Identifier: Apache-2.0
"""The lock is a record, the `FROM` lines are what a build reads, and CI pulls are how
the base reaches the store. All three must agree.

Each case here is a way two of them can drift: a digest bumped in one place only, a
`FROM` that names a tag instead of a digest, a pin left in the lock after the Dockerfile
stopped using it, `ARG` indirection that resolves to something else, and a `docker pull`
that fetches an image the lock does not describe. The last case runs the guard over this
repository's own files, because a guard that only ever sees fixtures is a guard that
never reads what it protects.
"""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from tools.check_base_pins import main

DEBIAN = "sha256:" + "a" * 64
PYTHON = "sha256:" + "b" * 64
OTHER = "sha256:" + "c" * 64

LOCK = f"""
bend:
  release: "2.0.40"

offline_bases:
  # The digests below are also the FROM lines.
  debian: "debian:bookworm-slim@{DEBIAN}"
  python: "python:3.12-slim-bookworm@{PYTHON}"

python:
  required: ">=3.12"
"""

WORKFLOW = f"""
jobs:
  build:
    steps:
      - name: Pull the base images the offline build is allowed to assume
        run: |
          docker pull debian:bookworm-slim@{DEBIAN}
          docker pull python:3.12-slim-bookworm@{PYTHON}
"""


class TestBasePins(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "docker").mkdir()
        self.lock = self.root / "docker" / "versions.lock"
        self.lock.write_text(LOCK, encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def dockerfile(self, name: str, body: str) -> Path:
        path = self.root / "docker" / name
        path.write_text(body, encoding="utf-8")
        return path

    def workflow(self, body: str, name: str = "ci.yml") -> Path:
        path = self.root / name
        path.write_text(body, encoding="utf-8")
        return path

    def guard(self, *paths: Path, workflows: tuple[Path, ...] = ()) -> tuple[int, str, str]:
        argv = ["--lock", str(self.lock)]
        for workflow in workflows:
            argv += ["--workflows", str(workflow)]
        argv += [str(p) for p in paths]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def guard_all(self) -> tuple[int, str, str]:
        """The invocation CI uses: the lock and `docker/Dockerfile*` from the root."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.root), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([])
        return code, out.getvalue(), err.getvalue()

    def both_pinned(self) -> list[Path]:
        return [
            self.dockerfile("Dockerfile.a", f"FROM debian:bookworm-slim@{DEBIAN}\nCMD [\"/bin/bash\"]\n"),
            self.dockerfile("Dockerfile.b", f"FROM python:3.12-slim-bookworm@{PYTHON}\n"),
        ]

    def test_matching_pins_pass(self) -> None:
        code, out, err = self.guard(*self.both_pinned())
        self.assertEqual(code, 0, msg=err)
        self.assertIn("2 pinned base(s) match", out)

    def test_a_digest_bumped_in_the_lock_only_is_refused(self) -> None:
        paths = self.both_pinned()
        paths[0].write_text(f"FROM debian:bookworm-slim@{OTHER}\n", encoding="utf-8")
        code, _, err = self.guard(*paths)
        self.assertEqual(code, 1)
        self.assertIn("disagrees with offline_bases.debian", err)
        self.assertIn(DEBIAN, err)

    def test_a_tag_where_a_digest_belongs_is_refused(self) -> None:
        paths = self.both_pinned()
        paths[1].write_text("FROM python:3.12-slim-bookworm\n", encoding="utf-8")
        code, _, err = self.guard(*paths)
        self.assertEqual(code, 1)
        self.assertIn("names a tag, not a digest", err)

    def test_a_pin_no_dockerfile_uses_is_refused(self) -> None:
        self.dockerfile("Dockerfile.a", f"FROM debian:bookworm-slim@{DEBIAN}\n")
        code, _, err = self.guard_all()
        self.assertEqual(code, 1)
        self.assertIn("offline_bases.python", err)
        self.assertIn("is no Dockerfile's FROM", err)

    def test_digest_recorded_nowhere_is_refused(self) -> None:
        only = self.dockerfile("Dockerfile.a", f"FROM rust:1.80-slim@{OTHER}\n")
        code, _, err = self.guard(only)
        self.assertEqual(code, 1)
        self.assertIn("pins a digest", err)
        self.assertIn("does not record", err)

    def test_arg_indirection_is_resolved_and_checked(self) -> None:
        path = self.dockerfile(
            "Dockerfile.arg",
            "ARG DEBIAN_IMAGE=" + f"debian:bookworm-slim@{DEBIAN}\n"
            "FROM ${DEBIAN_IMAGE}\n"
            f"FROM python:3.12-slim-bookworm@{PYTHON} AS tools\n",
        )
        code, out, err = self.guard(path)
        self.assertEqual(code, 0, msg=err)
        self.assertIn("2 pinned base(s) match", out)

    def test_arg_indirection_to_the_wrong_digest_is_refused(self) -> None:
        path = self.dockerfile(
            "Dockerfile.arg",
            "ARG DEBIAN_IMAGE=" + f"debian:bookworm-slim@{OTHER}\n"
            "FROM ${DEBIAN_IMAGE}\n"
            f"FROM python:3.12-slim-bookworm@{PYTHON}\n",
        )
        code, _, err = self.guard(path)
        self.assertEqual(code, 1)
        self.assertIn("disagrees with offline_bases.debian", err)

    def test_an_arg_with_no_default_cannot_be_checked(self) -> None:
        path = self.dockerfile(
            "Dockerfile.arg",
            "ARG DEBIAN_IMAGE\n"
            "FROM ${DEBIAN_IMAGE}\n"
            f"FROM python:3.12-slim-bookworm@{PYTHON}\n",
        )
        code, _, err = self.guard(path)
        self.assertEqual(code, 1)
        self.assertIn("names a variable with no ARG default", err)

    def test_a_local_prerequisite_may_be_a_tag(self) -> None:
        path = self.dockerfile(
            "Dockerfile.local",
            "ARG OSS_CAD_BASE=bendeda/oss-cad-base:2026-11-20\n"
            "FROM ${OSS_CAD_BASE}\n"
            f"FROM debian:bookworm-slim@{DEBIAN}\n"
            f"FROM python:3.12-slim-bookworm@{PYTHON}\n",
        )
        code, out, err = self.guard(path)
        self.assertEqual(code, 0, msg=err)
        self.assertIn("1 local prerequisite(s)", out)

    def test_a_ci_pull_of_the_recorded_digests_passes(self) -> None:
        workflow = self.workflow(WORKFLOW)
        code, out, err = self.guard(*self.both_pinned(), workflows=(workflow,))
        self.assertEqual(code, 0, msg=err)
        self.assertIn("2 CI pull(s) match", out)

    def test_a_ci_pull_of_another_digest_is_refused(self) -> None:
        workflow = self.workflow(WORKFLOW.replace(DEBIAN, OTHER))
        code, _, err = self.guard(*self.both_pinned(), workflows=(workflow,))
        self.assertEqual(code, 1)
        self.assertIn("the pull debian:bookworm-slim", err)
        self.assertIn("disagrees with offline_bases.debian", err)

    def test_a_ci_pull_by_tag_is_refused(self) -> None:
        # A tag pull resolves to whatever the registry says today, and an offline build
        # then uses an image no file in the tree names.
        workflow = self.workflow(
            f"jobs:\n  build:\n    steps:\n      - run: docker pull debian:bookworm-slim\n"
        )
        code, _, err = self.guard(*self.both_pinned(), workflows=(workflow,))
        self.assertEqual(code, 1)
        self.assertIn("the pull debian:bookworm-slim names a tag, not a digest", err)

    def test_a_ci_pull_of_a_base_the_lock_does_not_record_is_refused(self) -> None:
        workflow = self.workflow(
            f"jobs:\n  build:\n    steps:\n      - run: docker pull rust:1.80-slim@{OTHER}\n"
        )
        code, _, err = self.guard(*self.both_pinned(), workflows=(workflow,))
        self.assertEqual(code, 1)
        self.assertIn("the pull rust:1.80-slim", err)
        self.assertIn("does not record", err)

    def test_a_commented_out_pull_is_not_checked(self) -> None:
        workflow = self.workflow(
            WORKFLOW + f"          # docker pull debian:bookworm-slim@{OTHER}\n"
        )
        code, out, err = self.guard(*self.both_pinned(), workflows=(workflow,))
        self.assertEqual(code, 0, msg=err)
        self.assertIn("2 CI pull(s) match", out)

    def test_a_named_workflow_that_is_missing_is_refused(self) -> None:
        code, _, err = self.guard(
            *self.both_pinned(), workflows=(self.root / "no-such-workflow.yml",)
        )
        self.assertEqual(code, 1)
        self.assertIn("no-such-workflow.yml: not found", err)

    def test_a_lock_entry_no_workflow_pulls_is_refused(self) -> None:
        # A pin the lock records and a `FROM` names, with no step putting it in the store
        # the offline build reads. The coverage rule needs the whole set, so this is the
        # invocation CI uses: the default workflow glob under the root it is run from.
        self.both_pinned()
        workflows = self.root / ".github" / "workflows"
        workflows.mkdir(parents=True)
        (workflows / "ci.yml").write_text(
            f"jobs:\n  build:\n    steps:\n      - run: docker pull debian:bookworm-slim@{DEBIAN}\n",
            encoding="utf-8",
        )
        code, _, err = self.guard_all()
        self.assertEqual(code, 1)
        self.assertIn("offline_bases.python", err)
        self.assertIn("is no workflow's docker pull", err)

    def test_an_empty_pin_block_is_not_a_pass(self) -> None:
        self.lock.write_text("offline_bases:\n\npython:\n  required: \">=3.12\"\n", encoding="utf-8")
        code, _, err = self.guard(*self.both_pinned())
        self.assertEqual(code, 1)
        self.assertIn("no offline_bases block", err)

    def test_this_repositorys_dockerfiles_agree_with_its_lock(self) -> None:
        root = Path(__file__).resolve().parents[1]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(root), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([])
        self.assertEqual(code, 0, msg=err.getvalue())
        self.assertIn("4 pinned base(s) match", out.getvalue())
        self.assertIn("1 local prerequisite(s)", out.getvalue())
        # Every base the offline builds need is pulled by digest in a workflow; the
        # whole-set run reads those pulls, so this count is part of the repo's pin.
        self.assertIn("3 CI pull(s) match", out.getvalue())


if __name__ == "__main__":
    unittest.main()
