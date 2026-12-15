# SPDX-License-Identifier: Apache-2.0
"""CLI behaviour, including the property that matters most: a planned command
must not report success."""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from bendeda import __version__
from bendeda.cli import (
    EXIT_CHECK_FAILED,
    EXIT_NOT_IMPLEMENTED,
    EXIT_OK,
    EXIT_USAGE,
    build_parser,
    main,
)


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class TestCliBasics(unittest.TestCase):
    def test_version_flag(self) -> None:
        with self.assertRaises(SystemExit) as ctx:
            with contextlib.redirect_stdout(io.StringIO()):
                main(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn(__version__, __version__)

    def test_no_command_prints_help(self) -> None:
        code, out, _ = run()
        self.assertEqual(code, EXIT_OK)
        self.assertIn("bendeda", out)

    def test_unknown_subcommand_is_usage_error(self) -> None:
        with self.assertRaises(SystemExit) as ctx:
            with contextlib.redirect_stderr(io.StringIO()):
                main(["nonsense"])
        self.assertEqual(ctx.exception.code, 2)


class TestHonestStubs(unittest.TestCase):
    def test_planned_commands_exit_three(self) -> None:
        for argv in (
            ["law", "translate", "LAWS.bend"],
            ["gate", "run", "conformance"],
            ["bundle", "verify", "x"],
        ):
            code, out, err = run(*argv)
            self.assertEqual(code, EXIT_NOT_IMPLEMENTED, msg=f"{argv} should not report success")
            self.assertIn("not implemented yet", err)
            self.assertEqual(out, "")

    def test_tf_run_needs_the_design_it_would_simulate(self) -> None:
        code, out, err = run("tf", "run", "tasks/seq/B1_fifo")
        self.assertEqual(code, EXIT_USAGE)
        self.assertIn("--dut", err)
        self.assertEqual(out, "")

    def test_law_subcommand_without_action_is_usage_error(self) -> None:
        code, _, _ = run("law")
        self.assertEqual(code, EXIT_USAGE)


class TestRunMatrix(unittest.TestCase):
    def test_a_missing_matrix_is_a_usage_error(self) -> None:
        code, _, err = run("run", "--matrix", "experiments/nope.json")
        self.assertEqual(code, EXIT_USAGE, msg=err)

    def test_dry_run_expands_and_executes_nothing(self) -> None:
        code, out, err = run("run", "--matrix", "experiments/matrices/smoke.json", "--dry-run")
        self.assertEqual(code, EXIT_OK, msg=err)
        self.assertIn("C0-toy_counter-s1", out)
        self.assertIn("nothing was executed", out)
        # The smoke matrix declares `network` but not `egress`; the dry run shows
        # both legs the cell would actually be created on.
        self.assertIn('"network": "bendeda-offline"', out)
        self.assertIn('"egress": "bendeda-egress"', out)


class TestWorkingCommands(unittest.TestCase):
    def test_validate(self) -> None:
        code, out, err = run("validate", "--all")
        self.assertEqual(code, EXIT_OK, msg=err)
        self.assertIn("schema", out)

    def test_law_lint_reports_the_seeded_defects(self) -> None:
        fixture = "tests/fixtures/law_packages/defective"
        code, _, err = run(
            "law", "lint", fixture, "--mutation", f"{fixture}/mutation.json", "--quiet"
        )
        self.assertEqual(code, EXIT_CHECK_FAILED)
        self.assertIn("L004x1", err)

    def test_law_lint_with_nothing_to_lint_exits_three(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code, _, err = run("law", "lint", tmp)
        self.assertEqual(code, EXIT_NOT_IMPLEMENTED)
        self.assertIn("no task package", err)

    def test_law_mutate_without_a_checker_exits_three(self) -> None:
        code, _, err = run(
            "law", "mutate", "tests/fixtures/law_packages/defective",
            "--local", "--bun", "/nonexistent/bun",
        )
        self.assertEqual(code, EXIT_NOT_IMPLEMENTED)
        self.assertIn("nothing was measured", err)

    def test_task_new_dry_run_writes_nothing(self) -> None:
        code, out, _ = run("task", "new", "A9_toy", "--tier", "A", "--dry-run")
        self.assertEqual(code, EXIT_OK)
        self.assertIn("A9_toy", out)

    def test_init_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = run("init", tmp, "--dry-run")
            self.assertEqual(code, EXIT_OK)
            self.assertEqual(list(Path(tmp).iterdir()), [])
            self.assertIn("would create", out)


README = Path(__file__).resolve().parent.parent / "README.md"


def cells(line: str) -> list[str]:
    """Split a Markdown table row, keeping an escaped `\\|` inside one cell."""
    placeholder = line.replace("\\|", "\x00").strip()
    return [c.strip().replace("\x00", "|") for c in placeholder.strip("|").split("|")]


def readme_cli_commands(readme: str) -> set[str]:
    """The subcommands named in the first cell of the README's `## The CLI` table.

    A cell may hold an escaped alternation (`plan\\|up\\|down`) or a bracketed
    flag (`[--mcp\\|--rest]`); the command is the first word after `bendeda`,
    cut at the alternation.
    """
    commands: set[str] = set()
    in_section = False
    rows = 0
    for line in readme.splitlines():
        if line.startswith("## "):
            in_section = line.strip() == "## The CLI"
            rows = 0
            continue
        if not in_section or not line.startswith("|"):
            continue
        found = cells(line)
        if all(cell and set(cell) <= {"-", ":"} for cell in found):
            continue  # the |---|---| separator
        rows += 1
        if rows == 1:
            continue  # the header row
        head = found[0].strip("`").split()
        if len(head) > 1 and head[0] == "bendeda":
            commands.add(head[1].split("|")[0])
    return commands


def parser_commands() -> set[str]:
    """The top-level commands `build_parser()` accepts."""
    for action in build_parser()._actions:
        choices = getattr(action, "choices", None)
        if getattr(action, "dest", "") == "command" and choices:
            return set(choices)
    raise AssertionError("build_parser() has no subcommand action")


def disagreement(documented: set[str], parsed: set[str]) -> str:
    """Empty when the two agree; otherwise names what has to be added or dropped."""
    to_add = sorted(parsed - documented)
    to_drop = sorted(documented - parsed)
    parts = []
    if to_add:
        parts.append(f"in the parser but not in README.md: {', '.join(to_add)}")
    if to_drop:
        parts.append(f"in README.md but not in the parser: {', '.join(to_drop)}")
    return "; ".join(parts)


class TestReadmeCliTable(unittest.TestCase):
    """The README CLI table and `build_parser()` must name the same commands.

    The table fell six commands behind the parser once (#65 caught it by hand).
    `bendeda --help` is generated from the parser and cannot rot; this table can.
    """

    def test_the_readme_table_and_the_parser_name_the_same_commands(self) -> None:
        documented = readme_cli_commands(README.read_text(encoding="utf-8"))
        parsed = parser_commands()
        self.assertTrue(documented, "no commands were read from README.md")
        self.assertEqual(disagreement(documented, parsed), "")

    def test_a_deleted_readme_row_is_named(self) -> None:
        readme = README.read_text(encoding="utf-8")
        trimmed = "\n".join(
            line for line in readme.splitlines() if not line.startswith("| `bendeda serve ")
        )
        documented = readme_cli_commands(trimmed)
        parsed = parser_commands()
        self.assertIn("serve", parsed - documented)
        self.assertEqual(
            disagreement(documented, parsed),
            "in the parser but not in README.md: serve",
        )

    def test_a_command_the_table_does_not_know_is_named(self) -> None:
        documented = readme_cli_commands(README.read_text(encoding="utf-8"))
        parsed = parser_commands() | {"throwaway"}
        message = disagreement(documented, parsed)
        self.assertIn("in the parser but not in README.md: throwaway", message)

    def test_a_documented_command_the_parser_dropped_is_named(self) -> None:
        documented = readme_cli_commands(README.read_text(encoding="utf-8")) | {"ghost"}
        message = disagreement(documented, parser_commands())
        self.assertEqual(message, "in README.md but not in the parser: ghost")


if __name__ == "__main__":
    unittest.main()
