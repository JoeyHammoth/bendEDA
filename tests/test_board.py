# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the project-board helper. The network is mocked throughout.

Real mutations need the `projects_token` and the live board, neither of which a
test may touch: a broken test would move a real item. Every test here reads a
fake API instead.
"""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import board


class TestParsing(unittest.TestCase):
    def test_number_accepts_digits_hash_and_urls(self) -> None:
        for text in (
            "85",
            " #85 ",
            "https://github.com/JoeyHammoth/bendEDA/issues/85",
            "https://github.com/JoeyHammoth/bendEDA/pull/85",
            "https://github.com/JoeyHammoth/bendEDA/pull/85/",
            "https://github.com/JoeyHammoth/bendEDA/pull/85?w=1",
        ):
            with self.subTest(text=text):
                self.assertEqual(board.parse_number(text), 85)

    def test_number_rejects_everything_else(self) -> None:
        for text in ("", "abc", "0", "#0", "https://github.com/JoeyHammoth/bendEDA/issues"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                board.parse_number(text)

    def test_status_names_map_onto_the_three_options(self) -> None:
        self.assertEqual(board.normalise_status("Todo"), "Todo")
        self.assertEqual(board.normalise_status("in progress"), "In Progress")
        self.assertEqual(board.normalise_status("in-progress"), "In Progress")
        self.assertEqual(board.normalise_status("in_progress"), "In Progress")
        self.assertEqual(board.normalise_status("DONE"), "Done")
        with self.assertRaises(ValueError):
            board.normalise_status("Blocked")


class TestToken(unittest.TestCase):
    def test_environment_variable_wins_over_the_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dotenv = Path(tmp) / ".env"
            dotenv.write_text("projects_token=from-file\n", encoding="utf-8")
            token = board.load_token({"PROJECTS_TOKEN": "from-env"}, dotenv)
        self.assertEqual(token, "from-env")

    def test_env_file_is_the_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dotenv = Path(tmp) / ".env"
            dotenv.write_text(
                "# comment\nother=x\nprojects_token = from-file\n",
                encoding="utf-8",
            )
            token = board.load_token({}, dotenv)
        self.assertEqual(token, "from-file")

    def test_a_missing_file_gives_an_empty_token_not_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(board.load_token({}, Path(tmp) / ".env"), "")


def make_item(item_id: str, node_id: str, number: int, status: str, kind: str = "Issue", state: str = "OPEN") -> dict:
    return {
        "id": item_id,
        "content": {
            "__typename": kind,
            "id": node_id,
            "number": number,
            "state": state,
            "title": f"title {number}",
        },
        "fieldValues": {
            "nodes": [{"name": status, "field": {"name": "Status"}}]
        },
    }


class FakeApi:
    """Answers the four queries the tool sends, and records the mutations."""

    def __init__(self, items: list[dict] | None = None, fail: str | None = None) -> None:
        self.items = list(items or [])
        self.fail = fail
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, token: str, query: str, variables: dict | None = None) -> dict:
        variables = variables or {}
        if "addProjectV2ItemById" in query:
            self.calls.append(("add", variables))
            item_id = f"item-{len(self.calls)}"
            return {"addProjectV2ItemById": {"item": {"id": item_id}}}
        if "updateProjectV2ItemFieldValue" in query:
            self.calls.append(("set", variables))
            return {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": variables["item"]}}}
        if "issueOrPullRequest" in query:
            self.calls.append(("node", variables))
            if self.fail:
                raise RuntimeError(self.fail)
            return {"repository": {"issueOrPullRequest": {"id": f"node-{variables['number']}"}}}
        if "ProjectV2" in query:
            self.calls.append(("items", variables))
            if self.fail:
                raise RuntimeError(self.fail)
            return {
                "node": {
                    "items": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": self.items,
                    }
                }
            }
        raise AssertionError(f"unexpected query: {query[:60]}")


def run_main(argv: list[str], fake: FakeApi | None = None, token: str = "token") -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with mock.patch.object(board, "load_token", return_value=token):
        if fake is not None:
            with mock.patch.object(board, "graphql", side_effect=fake):
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = board.main(["board.py", *argv])
        else:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = board.main(["board.py", *argv])
    return code, out.getvalue(), err.getvalue()


class TestSet(unittest.TestCase):
    def test_a_new_item_is_added_then_set(self) -> None:
        fake = FakeApi()
        code, out, err = run_main(["set", "85", "done"], fake)
        self.assertEqual(code, 0, msg=err)
        self.assertIn("board: #85 added -> Done", out)
        self.assertEqual([call[0] for call in fake.calls], ["node", "items", "add", "set"])
        added = fake.calls[2][1]
        self.assertEqual(added, {"project": board.PROJECT_ID, "content": "node-85"})
        moved = fake.calls[3][1]
        self.assertEqual(moved["option"], board.STATUS_IDS["Done"])
        self.assertEqual(moved["field"], board.STATUS_FIELD_ID)

    def test_an_existing_item_is_moved_without_adding_it_again(self) -> None:
        fake = FakeApi([make_item("item-85", "node-85", 85, "Todo")])
        code, out, err = run_main(["set", "#85", "In Progress"], fake)
        self.assertEqual(code, 0, msg=err)
        self.assertIn("board: #85 moved -> In Progress (item item-85)", out)
        self.assertEqual([call[0] for call in fake.calls], ["node", "items", "set"])
        self.assertEqual(fake.calls[2][1]["option"], board.STATUS_IDS["In Progress"])

    def test_a_pull_request_url_is_accepted(self) -> None:
        fake = FakeApi()
        code, _out, err = run_main(
            ["set", "https://github.com/JoeyHammoth/bendEDA/pull/86", "Todo"], fake
        )
        self.assertEqual(code, 0, msg=err)
        self.assertIn("board: #86 added -> Todo", _out)

    def test_a_bad_status_exits_2_before_any_call(self) -> None:
        fake = FakeApi()
        code, _out, err = run_main(["set", "85", "Blocked"], fake)
        self.assertEqual(code, 2)
        self.assertIn("unknown status", err)
        self.assertEqual(fake.calls, [])

    def test_a_bad_number_exits_2_before_any_call(self) -> None:
        fake = FakeApi()
        code, _out, err = run_main(["set", "not-a-number", "Todo"], fake)
        self.assertEqual(code, 2)
        self.assertIn("not an issue or pull request number", err)
        self.assertEqual(fake.calls, [])


class TestShow(unittest.TestCase):
    def test_items_are_listed_with_their_status(self) -> None:
        fake = FakeApi(
            [
                make_item("item-85", "node-85", 85, "In Progress"),
                make_item("item-86", "node-86", 86, "Done", kind="PullRequest", state="MERGED"),
            ]
        )
        code, out, err = run_main(["show"], fake)
        self.assertEqual(code, 0, msg=err)
        self.assertIn("#85", out)
        self.assertIn("Issue", out)
        self.assertIn("In Progress", out)
        self.assertIn("#86", out)
        self.assertIn("PullRequest", out)
        self.assertIn("MERGED", out)
        self.assertIn("Done", out)

    def test_an_item_without_a_status_reads_as_a_dash(self) -> None:
        item = make_item("item-1", "node-1", 1, "Todo")
        item["fieldValues"]["nodes"] = []
        code, out, _err = run_main(["show"], FakeApi([item]))
        self.assertEqual(code, 0)
        self.assertIn(" - ", out)


class TestFailures(unittest.TestCase):
    def test_no_token_exits_2_and_says_where_it_lives(self) -> None:
        code, _out, err = run_main(["show"], token="")
        self.assertEqual(code, 2)
        self.assertIn("PROJECTS_TOKEN", err)
        self.assertIn(".env", err)

    def test_an_api_error_exits_1_and_names_the_reason(self) -> None:
        fake = FakeApi(fail="GitHub API error: boom")
        code, _out, err = run_main(["set", "85", "Done"], fake)
        self.assertEqual(code, 1)
        self.assertIn("boom", err)


class TestPagination(unittest.TestCase):
    def test_every_page_is_read(self) -> None:
        pages = [
            {"pageInfo": {"hasNextPage": True, "endCursor": "c1"}, "nodes": [{"id": "a"}]},
            {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [{"id": "b"}]},
        ]
        cursors: list[str | None] = []

        def answer(token: str, query: str, variables: dict | None = None) -> dict:
            cursors.append((variables or {}).get("cursor"))
            return {"node": {"items": pages.pop(0)}}

        with mock.patch.object(board, "graphql", side_effect=answer):
            found = board.project_items("token")
        self.assertEqual([item["id"] for item in found], ["a", "b"])
        self.assertEqual(cursors, [None, "c1"])


if __name__ == "__main__":
    unittest.main()
