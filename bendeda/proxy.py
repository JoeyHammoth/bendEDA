# SPDX-License-Identifier: Apache-2.0
"""The policy proxy: the only egress an agent container may use (issue #15).

Why a process and not a library: a rule the agent calls is a rule the agent can
decline to call. The thing that is checked is the socket, so the decision has to
live in whatever holds the socket. Nothing here claims the container is sandboxed
yet — that is the part of #15 that needs a runtime, and saying so is cheaper than
implying it.

What is implemented: a deny-by-default policy over (tool, resource), an
append-only audit log of every decision, an HTTP endpoint that answers allow or
deny, a per-arm call budget that is refused here rather than noticed by a
supervisor afterwards, and a replay that re-decides a log so a recorded run can be
checked without being trusted.

What is not implemented: the container plumbing that makes this the only route
out, and the scoring of what a refusal means (that is `score.py`, not a decision).
The filesystem, network and MCP tools are served here because a result the proxy did
not return is not a result.
"""

from __future__ import annotations

import base64
import fnmatch
import hashlib
import json
import posixpath
import re
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterable, Protocol

from bendeda.budget import EXCLUDED_EVENT

ALLOW = "allow"
DENY = "deny"
ACTIONS = (ALLOW, DENY)
_DRIVE = re.compile(r"^[A-Za-z]:")


@dataclass(frozen=True)
class Rule:
    id: str
    action: str
    tool: str
    resource: str
    reason: str = ""


@dataclass(frozen=True)
class Decision:
    action: str
    rule: str
    reason: str

    @property
    def allowed(self) -> bool:
        return self.action == ALLOW

    def as_json(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "allowed": self.allowed,
            "rule": self.rule,
            "reason": self.reason,
        }


def normalize_resource(resource: str) -> str | None:
    """A workspace-relative POSIX path, or None when it leaves the workspace.

    The globs are textual, so `tasks/../oracle/x` would otherwise match
    `tasks/**` and reach the oracle. Normalising before matching is what makes the
    path rules mean what they say.
    """
    text = resource.replace("\\", "/").strip()
    if not text:
        return None
    while text.startswith("./"):
        text = text[2:]
    # `/x`, `C:/x` and `C:x` are all outside the workspace; only a relative path
    # is addressed by these globs.
    if text.startswith("/") or _DRIVE.match(text):
        return None
    normal = posixpath.normpath(text)
    if normal in (".", "..") or normal.startswith("../"):
        return None
    return normal


class Policy:
    def __init__(self, rules: Iterable[Rule], default: str = DENY) -> None:
        if default not in ACTIONS:
            raise ValueError(f"default must be one of {ACTIONS}, not {default!r}")
        self.rules = tuple(rules)
        self.default = default

    @classmethod
    def load(cls, path: str | Path) -> Policy:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        rules: list[Rule] = []
        for raw in data.get("rules", []):
            action = raw.get("action")
            if action not in ACTIONS:
                raise ValueError(f"rule {raw.get('id', '?')}: action must be one of {ACTIONS}")
            rules.append(
                Rule(
                    id=str(raw["id"]),
                    action=action,
                    tool=str(raw.get("tool", "*")),
                    resource=str(raw.get("resource", "*")),
                    reason=str(raw.get("reason", "")),
                )
            )
        return cls(rules, str(data.get("default", DENY)))

    def decide(self, tool: str, resource: str) -> Decision:
        """Deny wins: every deny rule is tried before any allow rule.

        A more specific allow cannot override a deny. That makes a policy
        authorable without a precedence puzzle, and the cost is that exceptions to
        a deny need the deny narrowed rather than shadowed.
        """
        target = normalize_resource(resource)
        if target is None:
            return Decision(DENY, "escape", "resource is outside the workspace root")
        ordered = [rule for rule in self.rules if rule.action == DENY] + [
            rule for rule in self.rules if rule.action == ALLOW
        ]
        for rule in ordered:
            if fnmatch.fnmatchcase(tool, rule.tool) and fnmatch.fnmatchcase(target, rule.resource):
                return Decision(rule.action, rule.id, rule.reason or f"matched rule {rule.id}")
        return Decision(self.default, "default", f"no rule matched {tool}:{target}")


#: A result larger than this is refused at record time rather than stored or hashed.
MAX_RESULT_BYTES = 1 << 20


@dataclass(frozen=True)
class ToolOutcome:
    """What the transport returned; `payload` is None when no bytes are the answer."""

    status: int
    payload: bytes | None = None
    detail: dict[str, Any] = field(default_factory=dict)


class Transport(Protocol):
    """What `handle_call` needs from whatever serves a tool.

    `Workspace`, `NetTransport`, `McpTransport`, `Toolbox` and a replay transport all
    satisfy this; `None` back means "this proxy has no transport for that tool".
    """

    def execute(self, tool: str, resource: str, args: Any) -> ToolOutcome | None:
        """Serve one call, or return `None` when this transport has no tool for it."""


class Workspace:
    """The filesystem tools the proxy actually serves.

    A tool this class does not serve returns `None`, which `handle_call` reports as a
    501: no result line is written for a call nothing answered.
    """

    SERVED = ("fs-read", "fs-write")

    def __init__(
        self,
        root: str | Path,
        policy: Policy | None = None,
        max_bytes: int = MAX_RESULT_BYTES,
    ) -> None:
        self.root = Path(root).resolve()
        self.max_bytes = int(max_bytes)
        if self.max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        # The index is the sanitizer: a served path comes from this map, not from
        # the request, so a resource string can only name an entry that exists in
        # the workspace and nothing outside it.
        self._entries: dict[str, Path] = {}
        self._reindex()
        if policy is not None:
            self._declare_writes(policy)

    def _reindex(self) -> None:
        entries: dict[str, Path] = {}
        for path in self.root.rglob("*"):
            try:
                resolved = path.resolve()
            except OSError:
                continue
            # A symlink inside the workspace that points out is not an entry.
            if resolved != self.root and self.root not in resolved.parents:
                continue
            entries[path.relative_to(self.root).as_posix()] = path
        self._entries = entries

    def _declare_writes(self, policy: Policy) -> None:
        """Add the policy's write targets to the index, including files not yet made.

        `write-model` names the submission before the agent writes it, so the target
        has to come from the policy, not the request. A literal pattern is one path;
        a pattern whose last component is literal (`tasks/*/model.bend`) is expanded
        over the indexed directories, with the file name taken from the policy. A
        pattern that would need a request-chosen name or directory is not expanded —
        an unserved write is a 404, not an arbitrary path.
        """
        for rule in policy.rules:
            if rule.action != ALLOW or rule.tool not in ("fs-write", "*"):
                continue
            pattern = rule.resource
            if not any(char in pattern for char in "*?["):
                normalized = normalize_resource(pattern)
                if normalized is not None:
                    self._entries.setdefault(normalized, self.root / normalized)
                continue
            head, separator, name = pattern.rpartition("/")
            if not separator or not name or any(char in name for char in "*?["):
                continue
            for relative, path in list(self._entries.items()):
                if not path.is_dir() or not fnmatch.fnmatchcase(relative, head):
                    continue
                self._entries[f"{relative}/{name}"] = path / name

    def execute(self, tool: str, resource: str, args: Any) -> ToolOutcome | None:
        if tool not in self.SERVED:
            return None
        normalized = normalize_resource(resource)
        if normalized is None:
            return ToolOutcome(400, None, {"error": "resource is outside the workspace"})
        existing = self._entries.get(normalized)
        if tool == "fs-read":
            if existing is None or not existing.is_file():
                return ToolOutcome(404, None, {"error": "no such file"})
            try:
                data = existing.read_bytes()
            except OSError as exc:
                return ToolOutcome(500, None, {"error": str(exc)})
            if len(data) > self.max_bytes:
                return ToolOutcome(
                    413,
                    None,
                    {"error": f"result exceeds {self.max_bytes} bytes", "bytes": len(data)},
                )
            return ToolOutcome(200, data)
        content = args.get("content") if isinstance(args, dict) else None
        if not isinstance(content, str):
            return ToolOutcome(400, None, {"error": "fs-write needs a string content argument"})
        data = content.encode("utf-8")
        if len(data) > self.max_bytes:
            return ToolOutcome(
                413,
                None,
                {"error": f"write exceeds {self.max_bytes} bytes", "bytes": len(data)},
            )
        target = self._entries.get(normalized)
        if target is None:
            return ToolOutcome(
                404,
                None,
                {"error": "not a declared write target; only literal fs-write resources are served"},
            )
        if target.exists() and not target.is_file():
            return ToolOutcome(400, None, {"error": "resource is not a file"})
        try:
            target.write_bytes(data)
        except OSError as exc:
            return ToolOutcome(500, None, {"error": str(exc)})
        return ToolOutcome(200, b"")


class Toolbox:
    """Several transports behind the one `execute` the proxy calls.

    Order matters only where two transports claim a tool, which the shipped ones do
    not: the filesystem, the network and the MCP servers answer disjoint tools.
    """

    def __init__(self, *transports: Any) -> None:
        self.transports = tuple(transport for transport in transports if transport is not None)

    def execute(self, tool: str, resource: str, args: Any) -> ToolOutcome | None:
        for transport in self.transports:
            outcome = transport.execute(tool, resource, args)
            if outcome is not None:
                return outcome
        return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse to follow a redirect. `urlopen` raises HTTPError for a 3xx instead.

    A redirect to a host the policy did not allow would turn the allowlist into a
    suggestion, and the answer that came back would not be the answer to the call
    that was decided. The 3xx is returned as a result, `Location` included.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


class NetTransport:
    """Serve `net` where the route exists: here, the one process that has one.

    The policy owns the allowlist, and this transport serves only an endpoint the
    policy names exactly (`host/path`, no wildcard) — the same rule `Workspace`
    applies to writes. The URL is built from the policy's string, not from the
    request: a call selects an endpoint by naming it back and never contributes a
    character of the destination. A patterned rule (`github.com/**`) is decided but
    answered 400, because honouring it would put the path in the request's control.
    Loopback endpoints are served over `http` so a local tool needs no certificate;
    everything else is `https`. The scheme is the transport's choice, not the call's.

    The agent's container has no route off the machine, so this is not a
    convenience: without it the agent's network calls could only fail. The proxy
    itself must have a route: run from the host it does, and the runner attaches it to
    an ordinary bridge network as a second leg, so a `net` call inside the sandbox is
    served here while the agent's only network stays internal.

    What this does not do: refuse a literal private host that a policy pins. The
    policy is the allowlist, and a rule that names `127.0.0.1` or a metadata service
    is served.
    """

    SERVED = ("net",)

    def __init__(
        self,
        policy: Policy,
        max_bytes: int = MAX_RESULT_BYTES,
        timeout: float = 30.0,
        opener: Any | None = None,
    ) -> None:
        # Exactly-named endpoints only. A pattern is not an endpoint, and deriving a
        # URL from it would let the request decide part of the destination.
        self.endpoints: dict[str, str] = {}
        for rule in policy.rules:
            if rule.action != ALLOW or not fnmatch.fnmatchcase("net", rule.tool):
                continue
            if any(char in rule.resource for char in "*?["):
                continue
            self.endpoints[rule.resource] = rule.resource
        self.max_bytes = int(max_bytes)
        self.timeout = float(timeout)
        self.opener = opener or urllib.request.build_opener(_NoRedirect())

    def execute(self, tool: str, resource: str, args: Any) -> ToolOutcome | None:
        if tool not in self.SERVED:
            return None
        args = args if isinstance(args, dict) else {}
        method = str(args.get("method") or "GET").upper()
        normalized = normalize_resource(resource)
        target = self.endpoints.get(normalized or "")
        if target is None:
            return ToolOutcome(
                400,
                None,
                {
                    "error": "the policy names no endpoint literally for this resource; "
                    "a patterned net rule is decided but not served"
                },
            )
        host = target.split("/", 1)[0].split(":", 1)[0]
        scheme = "http" if host == "localhost" or host.startswith("127.") else "https"
        url = f"{scheme}://{target}"
        headers = args.get("headers")
        headers = {
            str(key): str(value)
            for key, value in (headers.items() if isinstance(headers, dict) else ())
        }
        body: bytes | None = None
        if isinstance(args.get("body_base64"), str):
            try:
                body = base64.b64decode(args["body_base64"], validate=True)
            except (ValueError, TypeError):
                return ToolOutcome(400, None, {"error": "body_base64 is not valid base64"})
        elif isinstance(args.get("body"), str):
            body = args["body"].encode("utf-8")
        request = urllib.request.Request(url, data=body, method=method, headers=headers)
        detail: dict[str, Any] = {}
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                status = int(response.status)
                detail["content_type"] = response.headers.get("Content-Type", "")
                data = response.read(self.max_bytes + 1)
        except urllib.error.HTTPError as exc:
            # A 4xx/5xx (and a redirect this transport refuses to follow) is an
            # answer: its bytes are recorded so a replay can serve them again.
            status = int(exc.code)
            detail["content_type"] = exc.headers.get("Content-Type", "") if exc.headers else ""
            if exc.headers and exc.headers.get("Location"):
                detail["location"] = exc.headers["Location"]
            try:
                data = exc.read(self.max_bytes + 1)
            except OSError:
                data = b""
        except (urllib.error.URLError, OSError, ValueError) as exc:
            return ToolOutcome(502, None, {"error": f"the request failed: {exc}"})
        if len(data) > self.max_bytes:
            return ToolOutcome(
                413,
                None,
                {"error": f"result exceeds {self.max_bytes} bytes", "bytes": len(data)},
            )
        return ToolOutcome(status, data, detail)


class McpTransport:
    """Serve MCP tools through a pinned stdio server, one process per call.

    A real MCP session is `initialize` -> `notifications/initialized` -> `tools/call`,
    so this performs that handshake rather than writing a bare JSON-RPC line and
    calling it MCP. The program comes from the transport configuration, never from the
    request: the agent chooses the tool and its arguments, not what runs.

    One process per call is deliberate. A long-lived server would have to be
    supervised, restarted and replayed, and its state would be a thing the agent can
    change without a logged call; a fresh process has no state to leak between calls.
    The cost is a cold start on every one, which a tool server that needs a model
    would notice.
    """

    def __init__(
        self,
        commands: dict[str, Any],
        max_bytes: int = MAX_RESULT_BYTES,
        timeout: float = 60.0,
    ) -> None:
        self.commands = {
            str(tool): tuple(str(part) for part in argv) for tool, argv in commands.items()
        }
        for tool, argv in self.commands.items():
            if not argv:
                raise ValueError(f"MCP tool {tool!r} has an empty command")
        self.max_bytes = int(max_bytes)
        self.timeout = float(timeout)

    @property
    def tools(self) -> tuple[str, ...]:
        return tuple(sorted(self.commands))

    def _session(self, argv: tuple[str, ...], tool: str, arguments: dict[str, Any]) -> bytes:
        messages = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "bendeda-proxy", "version": "0.0.1"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
        ]
        payload = "".join(json.dumps(message) + "\n" for message in messages)
        completed = subprocess.run(
            list(argv),
            input=payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=self.timeout,
        )
        for line in (completed.stdout or "").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(message, dict) and message.get("id") == 2:
                return line.encode("utf-8")
        raise RuntimeError(
            "the MCP server returned no tools/call response: "
            + ((completed.stderr or "").strip().splitlines() or ["no stderr"])[-1]
        )

    def execute(self, tool: str, resource: str, args: Any) -> ToolOutcome | None:
        argv = self.commands.get(tool)
        if argv is None:
            return None
        args = args if isinstance(args, dict) else {}
        arguments = args.get("arguments")
        arguments = arguments if isinstance(arguments, dict) else {}
        try:
            payload = self._session(argv, tool, arguments)
        except subprocess.TimeoutExpired:
            return ToolOutcome(
                504, None, {"error": f"the MCP server did not answer within {self.timeout} seconds"}
            )
        except OSError as exc:
            return ToolOutcome(502, None, {"error": f"the MCP server could not start: {exc}"})
        except RuntimeError as exc:
            return ToolOutcome(502, None, {"error": str(exc)})
        if len(payload) > self.max_bytes:
            return ToolOutcome(
                413,
                None,
                {"error": f"result exceeds {self.max_bytes} bytes", "bytes": len(payload)},
            )
        try:
            message = json.loads(payload)
        except json.JSONDecodeError:
            message = {}
        status = 500 if isinstance(message, dict) and "error" in message else 200
        return ToolOutcome(status, payload, {"tool": tool})


class ResultStore:
    """Bytes under `results/<sha256>`, beside the log that names the digest."""

    def __init__(self, directory: str | Path, max_bytes: int = MAX_RESULT_BYTES) -> None:
        self.directory = Path(directory)
        self.max_bytes = int(max_bytes)

    def put(self, data: bytes) -> str:
        if len(data) > self.max_bytes:
            raise ValueError(f"result is {len(data)} bytes, above the {self.max_bytes} cap")
        digest = hashlib.sha256(data).hexdigest()
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / digest
        if not path.exists():
            path.write_bytes(data)
        return digest

    def get(self, digest: str) -> bytes:
        return (self.directory / digest).read_bytes()


#: The schema's word for a refusal. `deny` is the policy's vocabulary; the event
#: log has one spelling of "the call did not happen", so replay does not have to
#: know which writer produced a line.
BLOCK = "block"


def args_digest(request: Any) -> str:
    """A stable digest of a request: sorted keys, no insignificant whitespace.

    The log and a replay both call this one function. Two copies of the same
    canonicalisation is how a recorded call stops being findable by the call that
    asks for it again.
    """
    canonical = json.dumps(request, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class AuditLog:
    """Append-only JSONL in the shape `bendeda/schemas/event.schema.json` describes.

    One line per decision, whether or not it was allowed. The schema and the writer
    have to be the same format: a log that does not validate against the schema it
    ships with is a promise, not a record, and replay would be reading a different
    file from the one the schema documents.
    """

    def __init__(
        self,
        path: str | Path,
        run_id: str = "unassigned",
        results_dir: str | Path | None = None,
        max_result_bytes: int = MAX_RESULT_BYTES,
    ) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not run_id:
            raise ValueError("run_id must be a non-empty string; the event schema requires it")
        self.run_id = str(run_id)
        self.results = (
            ResultStore(results_dir, max_result_bytes) if results_dir is not None else None
        )
        self._seq = 0
        self._calls = 0

    def calls(self) -> int:
        """Calls recorded so far, in the units a budget is measured in.

        Infrastructure events are not calls, which is the same rule `budget.classify`
        applies; the two must agree or the proxy would refuse work the log then calls
        within budget.
        """
        return self._calls

    def _append(self, event: dict[str, Any]) -> dict[str, Any]:
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(event, sort_keys=True) + "\n")
        return event

    def record(
        self,
        tool: str,
        resource: str,
        decision: Decision,
        args: Any | None = None,
    ) -> dict[str, Any]:
        self._seq += 1
        if tool != EXCLUDED_EVENT:
            self._calls += 1
        request = args if args is not None else {"tool": tool, "resource": resource}
        event: dict[str, Any] = {
            "t": _timestamp(),
            "run_id": self.run_id,
            "seq": self._seq,
            "actor": "proxy",
            "type": "tool_call",
            "tool": tool,
            "args_sha256": args_digest(request),
            "policy": {
                "decision": ALLOW if decision.allowed else BLOCK,
                "rule": decision.rule,
                "reason": decision.reason,
            },
            # The schema's top level is closed, and `resource` is what replay
            # re-decides, so it lives in the free-form detail object beside the
            # boolean a person reads more easily than `block`.
            "detail": {"resource": resource, "allowed": decision.allowed},
        }
        return self._append(event)

    def record_result(
        self,
        tool: str,
        resource: str,
        call: dict[str, Any],
        outcome: ToolOutcome,
        elapsed_ms: int,
    ) -> dict[str, Any]:
        """The proxy's own answer, appended after the call it answers.

        `evidence_call_id` is the call's `seq`, so a reader can pair the two without
        assuming adjacency. A refusal (404, 413, ...) is recorded with its status and
        no digest: it is an answer, but there are no bytes to store.
        """
        self._seq += 1
        event: dict[str, Any] = {
            "t": _timestamp(),
            "run_id": self.run_id,
            "seq": self._seq,
            "actor": "proxy",
            "type": "tool_result",
            "tool": tool,
            "args_sha256": call["args_sha256"],
            "elapsed_ms": max(0, int(elapsed_ms)),
            "evidence_call_id": str(call.get("seq", "")),
            "detail": {
                "resource": resource,
                "status": outcome.status,
                **outcome.detail,
            },
        }
        if outcome.payload is not None:
            if self.results is None:
                raise ValueError(
                    "the proxy returned a result but no results directory is configured"
                )
            event["result_sha256"] = self.results.put(outcome.payload)
            event["detail"]["bytes"] = len(outcome.payload)
        return self._append(event)


def handle_call(
    policy: Policy,
    log: AuditLog,
    payload: Any,
    max_calls: int | None = None,
    workspace: Transport | None = None,
) -> tuple[int, dict[str, Any]]:
    """The decision path, separated from HTTP so a test needs no socket.

    `max_calls` is enforced here and not in the caller: a budget checked between calls
    is a report, and a command can make several calls in the time a poll takes. This is
    the only place every call passes synchronously.
    """
    if not isinstance(payload, dict):
        return 400, {"error": "body must be a JSON object with tool and resource"}
    tool = payload.get("tool")
    resource = payload.get("resource")
    if not isinstance(tool, str) or not isinstance(resource, str) or not tool or not resource:
        return 400, {"error": "tool and resource are required strings"}
    if max_calls is not None and log.calls() >= max_calls:
        decision = Decision(DENY, "budget", f"budget exhausted after {max_calls} call(s)")
        event = log.record(tool, resource, decision, args=payload)
        return 429, {"decision": decision.as_json(), "event": event}
    decision = policy.decide(tool, resource)
    event = log.record(tool, resource, decision, args=payload)
    body: dict[str, Any] = {"decision": decision.as_json(), "event": event}
    if not decision.allowed:
        return 403, body
    if workspace is None:
        return 200, body
    started = time.monotonic()
    outcome = workspace.execute(tool, resource, payload)
    if outcome is None:
        # Allowed, but this proxy has no transport for the tool; the call is logged,
        # and no result line is written because no result was returned.
        body["error"] = f"the proxy has no transport for {tool}"
        return 501, body
    result = log.record_result(
        tool, resource, event, outcome, (time.monotonic() - started) * 1000
    )
    answer: dict[str, Any] = {
        "status": outcome.status,
        "bytes": len(outcome.payload) if outcome.payload is not None else 0,
    }
    if outcome.payload is not None:
        answer["sha256"] = result["result_sha256"]
        answer["content_base64"] = base64.b64encode(outcome.payload).decode("ascii")
    if outcome.detail:
        answer["detail"] = outcome.detail
    body["result"] = answer
    return outcome.status, body


def serve(
    policy: Policy,
    log: AuditLog,
    host: str = "127.0.0.1",
    port: int = 8765,
    max_calls: int | None = None,
    workspace: Transport | None = None,
) -> ThreadingHTTPServer:
    """Bind the proxy. `port=0` chooses a free port, which is how tests use it."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:  # noqa: N802 - the stdlib names it
            if self.path != "/health":
                self._send(404, {"error": f"no route {self.path}"})
                return
            self._send(200, {"default": policy.default, "rules": len(policy.rules)})

        def do_POST(self) -> None:  # noqa: N802 - the stdlib names it
            if self.path != "/call":
                self._send(404, {"error": f"no route {self.path}"})
                return
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                payload = json.loads(raw or b"{}")
            except json.JSONDecodeError as exc:
                self._send(400, {"error": f"invalid JSON: {exc}"})
                return
            status, body = handle_call(policy, log, payload, max_calls, workspace)
            self._send(status, body)

        def _send(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body, sort_keys=True).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt: str, *args: Any) -> None:
            # The audit log is the record; the default stderr chatter is noise a
            # replay cannot read.
            return

    return ThreadingHTTPServer((host, port), Handler)
