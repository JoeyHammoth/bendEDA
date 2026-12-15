# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the Markdown relative-link checker."""

from __future__ import annotations

import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.check_links import check_url, main, scan


class TestCheckLinks(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, rel: str, content: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def run_check(self, *targets: str | Path) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        args = [str(t) for t in targets] if targets else [str(self.root)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["check_links.py", *args])
        return code, out.getvalue(), err.getvalue()

    def test_valid_relative_links_and_ignored_targets_pass(self) -> None:
        self.write("docs/target.md", "# Target\n")
        self.write("docs/img.png", "png")
        self.write(
            "docs/index.md",
            "\n".join(
                [
                    "[good](target.md)",
                    "[with anchor](target.md#section)",
                    "[with query](target.md?plain=1)",
                    "![image](img.png)",
                    "[same-page](#heading)",
                    "[web](https://example.com/missing)",
                    "[mail](mailto:test@example.com)",
                ]
            )
            + "\n",
        )
        # Broken links inside skipped directories must not be reported.
        self.write(".venv/broken.md", "[bad](missing.md)\n")
        self.write(".bend-cache/broken.md", "[bad](missing.md)\n")
        self.write("node_modules/broken.md", "[bad](missing.md)\n")

        code, out, err = self.run_check()
        self.assertEqual(code, 0, msg=err)
        self.assertIn("clean", out)

    def test_broken_relative_link_fails_and_reports_location(self) -> None:
        self.write("docs/target.md", "# Target\n")
        self.write(
            "docs/index.md",
            "[ok](target.md)\n[broken](missing_note.md#part)\n",
        )

        code, _out, err = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("docs/index.md:2: missing_note.md#part", err)

    def test_badge_wrapped_links_are_checked(self) -> None:
        self.write("LICENSES/CC-BY-4.0.txt", "CC BY 4.0\n")
        readme = self.write(
            "README.md",
            "[![Docs: CC BY 4.0](https://img.shields.io/badge/docs.svg)](LICENSES/CC-BY-4.0.txt)\n",
        )
        code, _out, err = self.run_check(readme)
        self.assertEqual(code, 0, msg=err)

        self.write(
            "README.md",
            "[![badge](https://img.shields.io/x.svg)](missing/license.txt)\n",
        )
        code, _out, err = self.run_check(readme)
        self.assertEqual(code, 1)
        self.assertIn("README.md:1: missing/license.txt", err)

    def test_wiki_extensionless_link_only_resolves_under_docs_wiki(self) -> None:
        self.write("docs/wiki/Phase-0-Plan.md", "# Phase 0\n")
        self.write("docs/wiki/Home.md", "[Plan](Phase-0-Plan)\n")
        self.write("other/wiki/Page.md", "# Page\n")
        other = self.write("other/wiki/Home.md", "[Page](Page)\n")

        code, _out, err = self.run_check(self.root / "docs/wiki/Home.md")
        self.assertEqual(code, 0, msg=err)

        code, _out, err = self.run_check(other)
        self.assertEqual(code, 1)
        self.assertIn("other/wiki/Home.md:1: Page", err)

    def test_root_relative_target_is_reported_as_broken(self) -> None:
        self.write("docs/target.md", "# Target\n")
        index = self.write("docs/index.md", "[root](/docs/target.md)\n")

        code, _out, err = self.run_check(index)
        self.assertEqual(code, 1)
        self.assertIn("docs/index.md:1: /docs/target.md", err)

    def test_multiple_explicit_paths_and_git_tracked_filtering(self) -> None:
        subprocess.run(["git", "init", "-b", "main"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "agent@example.com"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Test Agent"], cwd=self.root, check=True, capture_output=True)

        good_a = self.write("a.MD", "[b](b.md)\n")
        good_b = self.write("b.md", "# B\n")
        subprocess.run(["git", "add", "a.MD", "b.md"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "base"], cwd=self.root, check=True, capture_output=True)

        # Untracked local notes (e.g. .agents/ or scratch markdown) must be ignored for `.`.
        self.write(".agents/skill.md", "[broken](does_not_exist.md)\n")
        self.write("scratch.md", "[broken](does_not_exist.md)\n")

        with contextlib.chdir(self.root):
            code, out, err = self.run_check(".")
        self.assertEqual(code, 0, msg=err)
        self.assertIn("2 markdown files scanned", out)

        bad_c = self.write("c.md", "[missing](nope.md)\n")
        code, _out, err = self.run_check(good_a, good_b, bad_c)
        self.assertEqual(code, 1)
        self.assertIn("c.md:1: nope.md", err)


class TestExternalLinks(unittest.TestCase):
    """`--external` fetches what it scanned, and its exit code names the failure.

    The network is mocked throughout: a test that called github.com would be measuring
    the world's uptime and this repository's live links, not the checker's logic. The
    live sweep is `.github/workflows/links.yml`'s job, and it is not a required check.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, rel: str, content: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def run_external(
        self, *flags: str, status: int | None = 200
    ) -> tuple[int, str, str, list[str]]:
        """Run `--external` over the temporary tree with every URL answering `status`."""
        fetched: list[str] = []

        def answer(url: str, **_kwargs: object) -> int | None:
            fetched.append(url)
            return status

        out = io.StringIO()
        err = io.StringIO()
        argv = ["check_links.py", "--external", *flags, str(self.root)]
        with mock.patch("tools.check_links.check_url", side_effect=answer):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main(argv)
        return code, out.getvalue(), err.getvalue(), fetched

    def test_autolinks_and_markdown_links_are_both_fetched(self) -> None:
        page = self.write(
            "notes.md",
            "<https://github.com/JoeyHammoth/bendEDA/pull/84>\n"
            "[issues](https://github.com/JoeyHammoth/bendEDA/issues)\n",
        )
        findings, urls = scan(page)
        self.assertEqual(findings, [])
        self.assertEqual(
            urls,
            [
                (1, "https://github.com/JoeyHammoth/bendEDA/pull/84"),
                (2, "https://github.com/JoeyHammoth/bendEDA/issues"),
            ],
        )

        code, out, err, fetched = self.run_external()
        self.assertEqual(code, 0, msg=err)
        self.assertEqual(len(fetched), 2)
        self.assertIn("external links: 2 fetched, 0 dead, 0 unchecked", out)

    def test_a_dead_link_exits_1_and_names_the_file_and_line(self) -> None:
        self.write(
            "docs/notes.md",
            "# Notes\n\n<https://github.com/JoeyHammoth/bendEDA/pull/999>\n",
        )
        for status in (404, 410):
            with self.subTest(status=status):
                code, _out, err, _fetched = self.run_external(status=status)
                self.assertEqual(code, 1)
                self.assertIn(
                    f"link dead: https://github.com/JoeyHammoth/bendEDA/pull/999: "
                    f"{status} (",
                    err,
                )
                self.assertIn("docs/notes.md:3)", err)

    def test_an_unreachable_host_exits_3_rather_than_calling_it_dead(self) -> None:
        self.write("notes.md", "[repo](https://github.com/JoeyHammoth/bendEDA)\n")

        code, out, err, _fetched = self.run_external(status=None)
        self.assertEqual(code, 3)
        self.assertIn(
            "link unchecked: https://github.com/JoeyHammoth/bendEDA: no response (",
            err,
        )
        self.assertIn("notes.md:1)", err)
        # The summary still counts what happened, so a reader sees "unchecked" rather
        # than an empty success line.
        self.assertIn("external links: 1 fetched, 0 dead, 1 unchecked", out)

        # A 5xx is the host's problem, not a dead link.
        code, _out, err, _fetched = self.run_external(status=503)
        self.assertEqual(code, 3)
        self.assertIn(": 503 (", err)
        self.assertIn("notes.md:1)", err)

    def test_links_to_other_peoples_hosts_are_left_alone_unless_asked(self) -> None:
        self.write("notes.md", "[elsewhere](https://example.com/page)\n")

        code, out, _err, fetched = self.run_external()
        self.assertEqual(code, 0)
        self.assertEqual(fetched, [])
        self.assertIn("external links: 0 fetched, 0 dead, 0 unchecked", out)

        code, out, _err, fetched = self.run_external("--all-hosts")
        self.assertEqual(code, 0)
        self.assertEqual(fetched, ["https://example.com/page"])
        self.assertIn("external links: 1 fetched, 0 dead, 0 unchecked", out)

    def test_templates_and_loopback_are_not_fetched(self) -> None:
        self.write(
            "notes.md",
            "\n".join(
                [
                    "[api](https://github.com/JoeyHammoth/bendEDA?token=$TOKEN)",
                    "[health](http://localhost:8080/health)",
                    "[proxy](http://bendeda-proxy:8081/health)",
                ]
            )
            + "\n",
        )
        code, out, _err, fetched = self.run_external()
        self.assertEqual(code, 0)
        self.assertEqual(fetched, [])
        self.assertIn("external links: 0 fetched", out)

    def test_head_refusal_falls_back_to_get(self) -> None:
        with mock.patch("tools.check_links._request", side_effect=[405, 200]) as request:
            self.assertEqual(check_url("https://github.com/JoeyHammoth/bendEDA"), 200)
        self.assertEqual(
            [call.args[1] for call in request.call_args_list],
            ["HEAD", "GET"],
        )

    def test_a_server_error_is_retried_once(self) -> None:
        with mock.patch("tools.check_links._request", side_effect=[503, 200]) as request:
            with mock.patch("tools.check_links.time.sleep") as sleep:
                self.assertEqual(check_url("https://github.com/JoeyHammoth/bendEDA"), 200)
        self.assertEqual(request.call_count, 2)
        sleep.assert_called_once_with(2)


if __name__ == "__main__":
    unittest.main()
