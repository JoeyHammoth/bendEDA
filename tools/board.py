#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Put an issue or pull request on the bendEDA project board, or read the board.

    python tools/board.py show
    python tools/board.py set 85 "In Progress"

The board is a user project (number 8), so the Actions job token cannot reach
it; this runs on a maintainer's machine. The token comes from `PROJECTS_TOKEN`
in the environment, or from the `projects_token` line of `.env` when the
environment has no such variable. Never print, echo or commit either value.

Exit codes: 0 done, 1 the API refused the call, 2 usage or no token.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

OWNER = "JoeyHammoth"
REPO = "bendEDA"
PROJECT_ID = "PVT_kwHOCC7tp84Bsfhx"
STATUS_FIELD_ID = "PVTSSF_lAHOCC7tp84BsfhxzhqtctM"
STATUS_IDS = {"Todo": "f75ad846", "In Progress": "47fc9ee4", "Done": "98236657"}

GRAPHQL_URL = "https://api.github.com/graphql"
DOTENV = Path(__file__).resolve().parent.parent / ".env"

NODE_ID = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    issueOrPullRequest(number: $number) { ... on Issue { id } ... on PullRequest { id } }
  }
}"""

ITEMS = """query($project: ID!, $cursor: String) {
  node(id: $project) { ... on ProjectV2 {
    items(first: 100, after: $cursor) {
      pageInfo { hasNextPage endCursor }
      nodes {
        id
        content {
          __typename
          ... on Issue { id number state title }
          ... on PullRequest { id number state title }
        }
        fieldValues(first: 12) { nodes {
          ... on ProjectV2ItemFieldSingleSelectValue { name field { ... on ProjectV2FieldCommon { name } } }
        } }
      }
    }
  } }
}"""

ADD = """mutation($project: ID!, $content: ID!) {
  addProjectV2ItemById(input: {projectId: $project, contentId: $content}) { item { id } }
}"""

SET = """mutation($project: ID!, $item: ID!, $field: ID!, $option: String!) {
  updateProjectV2ItemFieldValue(input: {
    projectId: $project, itemId: $item, fieldId: $field,
    value: {singleSelectOptionId: $option}
  }) { projectV2Item { id } }
}"""


def parse_number(text: str) -> int:
    """Accept `85`, `#85`, or an issue or pull request URL that ends in 85."""
    cleaned = text.strip()
    if cleaned.lstrip("#").isdigit():
        number = int(cleaned.lstrip("#"))
    else:
        tail = cleaned.split("?", 1)[0].split("#", 1)[0].rstrip("/")
        parts = tail.split("/")
        if not (len(parts) >= 2 and parts[-2] in {"issues", "pull", "pulls"} and parts[-1].isdigit()):
            raise ValueError(f"not an issue or pull request number: {text!r}")
        number = int(parts[-1])
    if number <= 0:
        raise ValueError(f"not an issue or pull request number: {text!r}")
    return number


def normalise_status(text: str) -> str:
    """Map `todo`, `in-progress` and `Done` onto the three Status option names."""
    key = " ".join(text.replace("-", " ").replace("_", " ").split()).lower()
    for name in STATUS_IDS:
        if name.lower() == key:
            return name
    options = ", ".join(repr(name) for name in STATUS_IDS)
    raise ValueError(f"unknown status {text!r}; expected one of {options}")


def load_token(env: dict[str, str] | None = None, dotenv: Path | None = None) -> str:
    """`PROJECTS_TOKEN` from the environment, else `projects_token` from `.env`."""
    env = os.environ if env is None else env
    token = env.get("PROJECTS_TOKEN", "").strip()
    if token:
        return token
    path = DOTENV if dotenv is None else dotenv
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for line in lines:
        stripped = line.strip()
        if "=" not in stripped or stripped.startswith("#"):
            continue
        key, value = stripped.split("=", 1)
        if key.strip() == "projects_token":
            return value.strip().strip("'\"")
    return ""


def graphql(token: str, query: str, variables: dict[str, object] | None = None) -> dict:
    body = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
    request = urllib.request.Request(
        GRAPHQL_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "bendEDA-board",
        },
    )
    try:
        with urllib.request.urlopen(request) as response:
            payload = json.load(response)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise RuntimeError(f"GitHub API request failed: {exc}") from exc
    if payload.get("errors"):
        messages = "; ".join(str(e.get("message", e)) for e in payload["errors"])
        raise RuntimeError(f"GitHub API error: {messages}")
    return payload["data"]


def project_items(token: str) -> list[dict]:
    found: list[dict] = []
    cursor: str | None = None
    while True:
        data = graphql(token, ITEMS, {"project": PROJECT_ID, "cursor": cursor})
        block = data["node"]["items"]
        found.extend(block["nodes"])
        page = block["pageInfo"]
        if not page["hasNextPage"]:
            return found
        cursor = page["endCursor"]


def item_status(item: dict) -> str:
    for value in (item.get("fieldValues") or {}).get("nodes", []):
        if (value.get("field") or {}).get("name") == "Status" and value.get("name"):
            return value["name"]
    return "-"


def content_id(token: str, number: int) -> str:
    data = graphql(token, NODE_ID, {"owner": OWNER, "name": REPO, "number": number})
    node = data["repository"]["issueOrPullRequest"]
    if not node or not node.get("id"):
        raise RuntimeError(f"{OWNER}/{REPO}#{number} does not exist")
    return node["id"]


def set_status(token: str, number: int, status: str) -> str:
    node = content_id(token, number)
    item = next(
        (it for it in project_items(token) if (it.get("content") or {}).get("id") == node),
        None,
    )
    added = item is None
    if added:
        data = graphql(token, ADD, {"project": PROJECT_ID, "content": node})
        item_id = data["addProjectV2ItemById"]["item"]["id"]
    else:
        item_id = item["id"]
    graphql(
        token,
        SET,
        {
            "project": PROJECT_ID,
            "item": item_id,
            "field": STATUS_FIELD_ID,
            "option": STATUS_IDS[status],
        },
    )
    action = "added" if added else "moved"
    return f"board: #{number} {action} -> {status} (item {item_id})"


def show(token: str) -> str:
    lines = ["number  kind           state   status        title"]
    for item in project_items(token):
        content = item.get("content") or {}
        if not content:
            continue
        kind = content.get("__typename", "?")
        number = f"#{content.get('number', '?')}"
        state = content.get("state", "?")
        title = content.get("title", "")
        lines.append(f"{number:<7} {kind:<14} {state:<7} {item_status(item):<13} {title}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="board.py",
        description="Add an issue or pull request to the bendEDA board, or show the board.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("show", help="list every item on the board with its Status")
    setter = sub.add_parser("set", help="add an issue or PR to the board and set its Status")
    setter.add_argument("number", help="issue or PR number, #number, or its URL")
    setter.add_argument("status", help="Todo, In Progress or Done")
    args = parser.parse_args(argv[1:])

    token = load_token()
    if not token:
        print(
            "board: no token; set PROJECTS_TOKEN or put projects_token in .env",
            file=sys.stderr,
        )
        return 2
    try:
        if args.command == "show":
            print(show(token))
        else:
            number = parse_number(args.number)
            status = normalise_status(args.status)
            print(set_status(token, number, status))
    except ValueError as exc:
        print(f"board: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"board: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
