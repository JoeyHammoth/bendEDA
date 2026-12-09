#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check that Markdown links resolve.

Relative links and images are checked against the working tree. That needs no network,
so it is what the hygiene job runs on every pull request.

`--external` adds the absolute links to the hosts this project owns (`OWN_HOSTS`).
Those can go stale without any file changing: a workflow run was deleted, a run number
was mistyped, a draft release was never published. No on-disk check can see that.
`--all-hosts` widens the sweep to every absolute link; it is slower and it fails on
other people's outages, which is why CI does not use it.

Exit codes follow the repository's convention: 0 clean, 1 a dead link, 3 a link that
could not be checked at all. A host that timed out is not a pass, and it is not the
same finding as a 404 — saying which one happened is the whole point.
"""

from __future__ import annotations

import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools._files import resolve  # noqa: E402

SKIP_DIRS = {".git", ".venv", "venv", ".bend-cache", "node_modules", "__pycache__", ".mypy_cache", ".ruff_cache"}
LINK_TARGET = re.compile(r"\]\(([^)\r\n]+)\)")
#: `<https://...>` — the form prose uses for a link whose text is the URL itself, which
#: is how this repository cites a workflow run.
AUTOLINK = re.compile(r"<((?:https?)://[^>\s]+)>")
SKIP_PREFIXES = ("http://", "https://", "mailto:")

#: The hosts this project controls. A link here is one the project can keep alive.
OWN_HOSTS = ("github.com", "joeyhammoth.github.io")

#: A URL containing any of these is a template in prose (`$TOKEN`, `{PROXY_PORT}`), not
#: something to fetch.
PLACEHOLDERS = ("$", "{", "}", "%", "<", ">")

LOCAL_HOSTS = ("localhost", "127.0.0.1", "0.0.0.0", "[::1]")

USER_AGENT = "bendeda-link-check (+https://github.com/JoeyHammoth/bendEDA)"

#: Hosts that answer HEAD with "no" even though the page exists.
HEAD_REFUSED = (403, 405, 501)

DEAD = (404, 410)


def extract_target(raw: str) -> str:
    target = raw.strip()
    if target.startswith("<") and ">" in target:
        return target[1 : target.index(">")].strip()
    # Strip optional Markdown link title after whitespace, e.g. path.md "title".
    parts = target.split(None, 1)
    return parts[0] if parts else ""


def is_docs_wiki_page(path: Path) -> bool:
    resolved = path.resolve()
    return resolved.parent.name == "wiki" and resolved.parent.parent.name == "docs"


def scan(path: Path) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """Unresolved relative targets and absolute URLs, both with their line numbers."""
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return [], []

    findings: list[tuple[int, str]] = []
    external: list[tuple[int, str]] = []
    in_fence = False
    wiki_page = is_docs_wiki_page(path)
    for line_no, line in enumerate(text.splitlines(), start=1):
        stripped = line.lstrip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue

        # Ignore inline code spans so example syntax like `[text](target)` is not checked.
        cleaned = re.sub(r"`[^`]*`", "", line)
        targets = [extract_target(m.group(1)) for m in LINK_TARGET.finditer(cleaned)]
        targets += [m.group(1) for m in AUTOLINK.finditer(cleaned)]
        for target in dict.fromkeys(targets):
            if not target or target.startswith("#"):
                continue
            if target.startswith(SKIP_PREFIXES):
                external.append((line_no, target))
                continue
            rel = target.split("#", 1)[0].split("?", 1)[0]
            if not rel:
                continue
            if rel.startswith("/"):
                findings.append((line_no, target))
                continue
            resolved = (path.parent / rel).resolve()
            if resolved.exists():
                continue
            # GitHub Wiki pages under docs/wiki/ link to sibling pages without ".md".
            if wiki_page and not resolved.suffix and resolved.with_suffix(".md").exists():
                continue
            findings.append((line_no, target))
    return findings, external


def _host(url: str) -> str:
    parts = url.split("/", 3)
    return parts[2].lower() if len(parts) > 2 else ""


def _worth_fetching(url: str, all_hosts: bool) -> bool:
    if any(mark in url for mark in PLACEHOLDERS):
        return False
    host = _host(url)
    if not host:
        return False
    local = host in LOCAL_HOSTS or "." not in host
    if local:
        return False
    return all_hosts or host in OWN_HOSTS


def _request(url: str, method: str, timeout: float) -> int | None:
    request = urllib.request.Request(
        url, method=method, headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(response.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)
    except (urllib.error.URLError, OSError, ValueError):
        return None


def check_url(url: str, *, timeout: float = 20.0, attempts: int = 2) -> int | None:
    """The HTTP status a reader would get, or `None` if the question could not be asked.

    A 5xx or a 429 is retried once: GitHub answers those under load for pages that
    exist, and a check that failed on them would be reporting its own luck.
    """
    code: int | None = None
    for attempt in range(max(1, attempts)):
        code = _request(url, "HEAD", timeout)
        if code in HEAD_REFUSED:
            code = _request(url, "GET", timeout)
        if code is not None and code < 500 and code != 429:
            return code
        if attempt + 1 < max(1, attempts):
            time.sleep(2)
    return code


def main(argv: list[str]) -> int:
    external = "--external" in argv
    all_hosts = "--all-hosts" in argv
    targets = [arg for arg in argv[1:] if not arg.startswith("--")]

    files = sorted(
        {
            p
            for p in resolve(targets)
            if p.suffix.lower() == ".md" and not any(part in SKIP_DIRS for part in p.parts)
        }
    )

    problems: list[str] = []
    links: dict[str, list[str]] = {}
    for md_file in files:
        findings, urls = scan(md_file)
        for line_no, target in findings:
            problems.append(f"{md_file.as_posix()}:{line_no}: {target}")
        for line_no, url in urls:
            if _worth_fetching(url, all_hosts):
                links.setdefault(url, []).append(f"{md_file.as_posix()}:{line_no}")

    if problems:
        for item in problems:
            print(item, file=sys.stderr)
        return 1

    if not external:
        print(f"links: clean ({len(files)} markdown files scanned)")
        return 0

    statuses: dict[str, int | None] = {}
    if links:
        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = dict(zip(links, pool.map(check_url, links)))

    dead: list[str] = []
    unchecked: list[str] = []
    for url, status in statuses.items():
        where = ", ".join(links[url][:3])
        if status is None or status == 429 or status >= 500:
            unchecked.append(f"{url}: {status if status is not None else 'no response'} ({where})")
        elif status in DEAD:
            dead.append(f"{url}: {status} ({where})")

    for item in dead:
        print(f"link dead: {item}", file=sys.stderr)
    for item in unchecked:
        print(f"link unchecked: {item}", file=sys.stderr)
    print(
        f"external links: {len(links)} fetched, {len(dead)} dead, {len(unchecked)} unchecked"
    )
    if dead:
        return 1
    if unchecked:
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
