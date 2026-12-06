# SPDX-License-Identifier: Apache-2.0
"""The policy proxy and decision replay (issue #15, first increment).

Three properties are worth a test here, and they are the ones that would be
tempting to assert by eye: a deny cannot be shadowed by a broader allow, a path
that climbs out of the workspace cannot reach the oracle, and a log that no longer
matches its policy is reported at the sequence number that diverged.
"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from bendeda.proxy import (
    AuditLog,
    McpTransport,
    NetTransport,
    Policy,
    Rule,
    Workspace,
    handle_call,
    normalize_resource,
    serve,
)
from bendeda.replay import replay

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "proxy"
NL = chr(10)


def policy() -> Policy:
    return Policy.load(FIXTURES / "policy.json")


class TestPolicy(unittest.TestCase):
    def test_a_read_is_allowed_by_the_rule_that_matches_it(self) -> None:
        decision = policy().decide("fs-read", "tasks/seq/B1_fifo/spec.md")
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.rule, "read-workspace")

    def test_a_deny_cannot_be_shadowed_by_a_broader_allow(self) -> None:
        decision = policy().decide("fs-read", "oracle/b1_fifo/checks.md")
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.rule, "deny-oracle")

    def test_a_write_outside_the_allowlist_falls_through_to_deny(self) -> None:
        decision = policy().decide("fs-write", "tasks/seq/B1_fifo/LAWS.bend")
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.rule, "default")

    def test_a_write_the_policy_names_is_allowed(self) -> None:
        decision = policy().decide("fs-write", "tasks/seq/B1_fifo/model.bend")
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.rule, "write-model")

    def test_a_path_that_climbs_out_of_the_workspace_is_refused(self) -> None:
        for resource in ("tasks/../oracle/x", "../oracle/x", "/oracle/x", "tasks/a/../../../etc/passwd"):
            decision = policy().decide("fs-read", resource)
            self.assertFalse(decision.allowed, resource)

    def test_a_path_that_climbs_back_inside_is_resolved_not_refused(self) -> None:
        # `oracle/./x/../../y` normalises to `y`, which is inside the workspace;
        # refusing it would be over-strict, and it must not match `oracle/**`.
        decision = policy().decide("fs-read", "oracle/./x/../../y")
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.rule, "read-workspace")

    def test_network_egress_is_allowlisted_by_host(self) -> None:
        self.assertTrue(policy().decide("net", "github.com/bendlang/bend").allowed)
        self.assertEqual(policy().decide("net", "example.com/x").rule, "default")

    def test_normalisation_keeps_a_plain_relative_path(self) -> None:
        self.assertEqual(normalize_resource("./tasks//a/./b.bend"), "tasks/a/b.bend")
        self.assertIsNone(normalize_resource("C:/Windows/system32"))
        self.assertIsNone(normalize_resource("C:Windows"))


class TestAuditLog(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.events = Path(self.tmp.name) / "events.jsonl"
        self.log = AuditLog(self.events)

    def test_every_decision_is_one_append_only_line(self) -> None:
        handle_call(policy(), self.log, {"tool": "fs-read", "resource": "tasks/a"})
        handle_call(policy(), self.log, {"tool": "fs-read", "resource": "oracle/a"})
        lines = self.events.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        first, second = (json.loads(line) for line in lines)
        self.assertEqual(
            (first["seq"], first["policy"]["decision"], first["policy"]["rule"]),
            (1, "allow", "read-workspace"),
        )
        self.assertEqual(
            (second["seq"], second["policy"]["decision"], second["policy"]["rule"]),
            (2, "block", "deny-oracle"),
        )
        self.assertEqual((first["run_id"], first["actor"], first["type"]), ("unassigned", "proxy", "tool_call"))

    def test_a_written_line_matches_the_shipped_event_schema(self) -> None:
        handle_call(policy(), self.log, {"tool": "fs-read", "resource": "tasks/a"})
        event = json.loads(self.events.read_text(encoding="utf-8").splitlines()[0])
        schema = json.loads(
            (ROOT / "bendeda" / "schemas" / "event.schema.json").read_text(encoding="utf-8")
        )
        # These are the schema's own constraints, so the test fails with the schema
        # when the writer drifts rather than with a second copy of the format.
        for field in schema["required"]:
            self.assertIn(field, event)
        self.assertLessEqual(set(event), set(schema["properties"]))
        self.assertIn(event["actor"], schema["properties"]["actor"]["enum"])
        self.assertIn(event["type"], schema["properties"]["type"]["enum"])
        self.assertIn(
            event["policy"]["decision"],
            schema["properties"]["policy"]["properties"]["decision"]["enum"],
        )
        self.assertRegex(event["args_sha256"], schema["properties"]["args_sha256"]["pattern"])
        try:
            import jsonschema  # type: ignore
        except ImportError:
            # The structural checks above still ran; only format keywords
            # (`date-time`) go unchecked without the optional dependency.
            return
        jsonschema.validate(event, schema)

    def test_a_denied_call_answers_403_and_a_malformed_one_400(self) -> None:
        self.assertEqual(handle_call(policy(), self.log, {"tool": "fs-read", "resource": "oracle/a"})[0], 403)
        self.assertEqual(handle_call(policy(), self.log, {"tool": "fs-read"})[0], 400)
        self.assertEqual(handle_call(policy(), self.log, ["fs-read", "tasks/a"])[0], 400)
        # A malformed request is not a decision, so it is not logged as one.
        self.assertEqual(len(self.events.read_text(encoding="utf-8").splitlines()), 1)


class TestTransport(unittest.TestCase):
    """The proxy is the recording point: it returns the bytes and writes both lines."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "workspace"
        (self.root / "tasks" / "seq" / "B1_fifo").mkdir(parents=True)
        (self.root / "tasks" / "a").write_text("hello world", encoding="utf-8")
        self.events = Path(self.tmp.name) / "events.jsonl"
        self.results = Path(self.tmp.name) / "results"
        self.log = AuditLog(self.events, results_dir=self.results)
        self.workspace = Workspace(self.root, policy=policy())

    def call(self, tool: str, resource: str, **extra: object) -> tuple[int, dict]:
        payload = {"tool": tool, "resource": resource, **extra}
        return handle_call(policy(), self.log, payload, workspace=self.workspace)

    def lines(self) -> list[dict]:
        return [json.loads(line) for line in self.events.read_text(encoding="utf-8").splitlines()]

    def test_a_read_returns_the_bytes_and_records_the_digest(self) -> None:
        status, body = self.call("fs-read", "tasks/a")
        self.assertEqual(status, 200)
        self.assertEqual(base64.b64decode(body["result"]["content_base64"]), b"hello world")
        call, result = self.lines()
        self.assertEqual((call["type"], result["type"]), ("tool_call", "tool_result"))
        self.assertEqual(result["evidence_call_id"], str(call["seq"]))
        self.assertEqual(result["detail"]["status"], 200)
        self.assertEqual(result["result_sha256"], hashlib.sha256(b"hello world").hexdigest())
        self.assertEqual((self.results / result["result_sha256"]).read_bytes(), b"hello world")
        # One call answered by one result is still one call for the budget.
        self.assertEqual(self.log.calls(), 1)

    def test_a_write_is_served_and_recorded(self) -> None:
        status, body = self.call(
            "fs-write", "tasks/seq/B1_fifo/model.bend", content="module m; endmodule\n"
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            (self.root / "tasks/seq/B1_fifo/model.bend").read_text(encoding="utf-8"),
            "module m; endmodule\n",
        )
        result = self.lines()[1]
        self.assertEqual(result["detail"]["status"], 200)
        self.assertEqual(result["result_sha256"], hashlib.sha256(b"").hexdigest())

    def test_a_glob_write_allow_is_not_served(self) -> None:
        permissive = Policy([Rule("write-any", "allow", "fs-write", "tasks/**")])
        workspace = Workspace(self.root, policy=permissive)
        status, body = handle_call(
            permissive, self.log, {"tool": "fs-write", "resource": "tasks/new.bend", "content": "x"},
            workspace=workspace,
        )
        self.assertEqual(status, 404)
        self.assertIn("declared write target", body["result"]["detail"]["error"])
        self.assertFalse((self.root / "tasks/new.bend").exists())

    def test_a_result_over_the_cap_is_refused_not_hashed(self) -> None:
        log = AuditLog(self.events, results_dir=self.results)
        status, body = handle_call(
            policy(), log, {"tool": "fs-read", "resource": "tasks/a"},
            workspace=Workspace(self.root, policy=policy(), max_bytes=3),
        )
        self.assertEqual(status, 413)
        self.assertNotIn("sha256", body["result"])
        result = self.lines()[1]
        self.assertNotIn("result_sha256", result)
        self.assertEqual(result["detail"]["status"], 413)
        self.assertFalse(self.results.exists() and any(self.results.iterdir()))

    def test_an_allowed_tool_without_a_transport_is_501_and_has_no_result(self) -> None:
        status, body = self.call("net", "github.com/bendlang/bend")
        self.assertEqual(status, 501)
        self.assertIn("no transport", body["error"])
        self.assertEqual([event["type"] for event in self.lines()], ["tool_call"])

    def test_a_denied_call_is_never_served(self) -> None:
        status, _body = self.call("fs-read", "oracle/a")
        self.assertEqual(status, 403)
        self.assertEqual([event["type"] for event in self.lines()], ["tool_call"])

    def test_the_result_line_matches_the_shipped_schema(self) -> None:
        self.call("fs-read", "tasks/a")
        event = self.lines()[1]
        schema = json.loads(
            (ROOT / "bendeda" / "schemas" / "event.schema.json").read_text(encoding="utf-8")
        )
        self.assertLessEqual(set(event), set(schema["properties"]))
        self.assertIn(event["type"], schema["properties"]["type"]["enum"])
        self.assertRegex(
            event["result_sha256"], schema["properties"]["result_sha256"]["pattern"]
        )
        self.assertRegex(event["args_sha256"], schema["properties"]["args_sha256"]["pattern"])
        self.assertIsInstance(event["elapsed_ms"], int)

    def test_replay_verifies_the_stored_bytes(self) -> None:
        self.call("fs-read", "tasks/a")
        report = replay(self.events, policy(), results_dir=self.results)
        self.assertEqual(report.exit_code(), 0, report.as_json())
        self.assertEqual((report.events, report.matched), (1, 1))
        self.assertEqual((report.results_checked, report.results_verified), (1, 1))

    def test_a_missing_result_is_a_result_divergence(self) -> None:
        self.call("fs-read", "tasks/a")
        digest = self.lines()[1]["result_sha256"]
        (self.results / digest).unlink()
        report = replay(self.events, policy(), results_dir=self.results)
        self.assertEqual(report.exit_code(), 1)
        self.assertEqual(report.diverged[0].kind, "result")
        self.assertIn("missing", report.diverged[0].replayed)

    def test_replay_without_a_store_still_reproduces_decisions(self) -> None:
        self.call("fs-read", "tasks/a")
        report = replay(self.events, policy())
        self.assertEqual(report.exit_code(), 0, report.as_json())
        self.assertEqual((report.events, report.results_checked), (1, 0))


class TestServer(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = AuditLog(Path(self.tmp.name) / "events.jsonl")
        self.server = serve(policy(), self.log, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def call(self, tool: str, resource: str) -> tuple[int, dict]:
        body = json.dumps({"tool": tool, "resource": resource}).encode("utf-8")
        request = urllib.request.Request(
            self.base + "/call", data=body, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_the_endpoint_answers_allow_and_deny(self) -> None:
        status, body = self.call("fs-read", "tasks/a")
        self.assertEqual(status, 200)
        self.assertTrue(body["decision"]["allowed"])
        status, body = self.call("fs-read", "oracle/a")
        self.assertEqual(status, 403)
        self.assertFalse(body["decision"]["allowed"])

    def test_the_endpoint_writes_what_it_answered(self) -> None:
        self.call("fs-read", "tasks/a")
        self.call("net", "example.com/x")
        events = [json.loads(line) for line in self.log.path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([event["detail"]["allowed"] for event in events], [True, False])

    def test_health_reports_the_default(self) -> None:
        with urllib.request.urlopen(self.base + "/health", timeout=10) as response:
            body = json.loads(response.read())
        self.assertEqual(body["default"], "deny")
        self.assertEqual(body["rules"], 4)


class TestReplay(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.events = Path(self.tmp.name) / "events.jsonl"

    def record(self, calls: list[tuple[str, str]]) -> None:
        log = AuditLog(self.events)
        for tool, resource in calls:
            handle_call(policy(), log, {"tool": tool, "resource": resource})

    def test_a_log_from_the_same_policy_reproduces(self) -> None:
        self.record([("fs-read", "tasks/a"), ("fs-read", "oracle/a"), ("net", "example.com")])
        report = replay(self.events, policy())
        self.assertEqual(report.exit_code(), 0, report.as_json())
        self.assertEqual((report.events, report.matched), (3, 3))

    def test_a_changed_policy_is_reported_at_the_sequence_that_diverged(self) -> None:
        self.record([("fs-write", "tasks/seq/B1_fifo/model.bend")])
        strict = Policy.load(FIXTURES / "policy.json")
        strict.rules = tuple(
            rule for rule in strict.rules if rule.id != "write-model"
        )
        report = replay(self.events, strict)
        self.assertEqual(report.exit_code(), 1)
        self.assertEqual(len(report.diverged), 1)
        self.assertEqual(report.diverged[0].seq, 1)
        self.assertEqual(report.diverged[0].replayed, "deny")

    def test_an_empty_log_is_not_a_pass(self) -> None:
        self.events.write_text("", encoding="utf-8")
        report = replay(self.events, policy())
        self.assertEqual(report.exit_code(), 3)
        self.assertFalse(report.ok)

    def record_budget(self, calls: int, allowance: int) -> None:
        log = AuditLog(self.events)
        for number in range(calls):
            handle_call(policy(), log, {"tool": "fs-read", "resource": f"tasks/{number}"}, allowance)

    def test_a_budget_refusal_is_reproduced_from_the_declared_allowance(self) -> None:
        from bendeda.budget import Limits

        self.record_budget(calls=3, allowance=1)  # one call, then two refusals
        report = replay(self.events, policy(), Limits(calls=1))
        self.assertEqual(report.exit_code(), 0, report.as_json())
        self.assertEqual((report.events, report.matched), (3, 3))

    def test_an_allowance_that_was_not_reached_is_a_divergence(self) -> None:
        from bendeda.budget import Limits

        self.record_budget(calls=3, allowance=1)
        report = replay(self.events, policy(), Limits(calls=5))
        self.assertEqual(report.exit_code(), 1)
        self.assertEqual([party.seq for party in report.diverged], [2, 3])
        self.assertIn("budget not reached", report.diverged[0].rule_replayed)

    def test_a_budget_refusal_without_an_allowance_is_undecidable(self) -> None:
        self.record_budget(calls=2, allowance=1)
        report = replay(self.events, policy())
        self.assertEqual(report.exit_code(), 1, "it cannot be vouched for, so it is not a pass")
        self.assertIn("undecidable", report.diverged[0].replayed)

    def test_an_infra_marker_is_not_a_tool_decision(self) -> None:
        # The harness writes this line when the sandbox fails; the proxy never saw it.
        self.events.write_text(
            '{"seq": 0, "tool": "infra", "resource": "daemon died"}' + NL,
            encoding="utf-8",
        )
        report = replay(self.events, policy())
        self.assertEqual(report.diverged, [])
        self.assertEqual(report.matched, 0)

    def test_a_malformed_line_is_reported_rather_than_skipped(self) -> None:
        self.events.write_text(
            json.dumps({
                "t": "2026-01-01T00:00:00Z", "run_id": "r", "seq": 1, "actor": "proxy",
                "type": "tool_call", "tool": "fs-read", "args_sha256": "0" * 64,
                "policy": {"decision": "allow", "rule": "read-workspace", "reason": ""},
                "detail": {"resource": "tasks/a", "allowed": True},
            }) + NL + "not json" + NL,
            encoding="utf-8",
        )
        report = replay(self.events, policy())
        self.assertEqual(report.exit_code(), 1)
        self.assertEqual(len(report.malformed), 1)
        self.assertEqual(report.matched, 1)


class _Page(BaseHTTPRequestHandler):
    """A tiny origin: 200, a 404 with a body, and a redirect that must not be followed."""

    def do_GET(self) -> None:  # noqa: N802 - the stdlib names it
        if self.path == "/page":
            status, body = 200, b"hello net"
        elif self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", "/page")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        else:
            status, body = 404, b"gone"
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:
        return


class TestNetTransport(unittest.TestCase):
    """`net` is served where the route exists; the policy still owns the allowlist."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.events = Path(self.tmp.name) / "events.jsonl"
        self.results = Path(self.tmp.name) / "results"
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), _Page)
        thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.port = self.http.server_address[1]
        # Each endpoint is named exactly; a pattern would hand the request the path.
        self.policy = Policy(
            [
                Rule("net-local", "allow", "net", f"127.0.0.1:{self.port}/{name}")
                for name in ("page", "missing", "moved")
            ]
        )
        self.log = AuditLog(self.events, results_dir=self.results)

    def call(self, path: str, transport=None, **extra: object) -> tuple[int, dict]:
        payload = {
            "tool": "net",
            "resource": f"127.0.0.1:{self.port}{path}",
            **extra,
        }
        return handle_call(
            self.policy, self.log, payload, workspace=transport or NetTransport(self.policy)
        )

    def lines(self) -> list[dict]:
        return [json.loads(line) for line in self.events.read_text(encoding="utf-8").splitlines()]

    def test_an_allowed_request_is_made_and_its_bytes_recorded(self) -> None:
        status, body = self.call("/page")
        self.assertEqual(status, 200)
        self.assertEqual(base64.b64decode(body["result"]["content_base64"]), b"hello net")
        result = self.lines()[1]
        self.assertEqual(result["result_sha256"], hashlib.sha256(b"hello net").hexdigest())
        self.assertEqual((self.results / result["result_sha256"]).read_bytes(), b"hello net")
        report = replay(self.events, self.policy, results_dir=self.results)
        self.assertEqual(report.exit_code(), 0, report.as_json())

    def test_a_404_is_an_answer_with_its_bytes(self) -> None:
        status, body = self.call("/missing")
        self.assertEqual(status, 404)
        self.assertEqual(base64.b64decode(body["result"]["content_base64"]), b"gone")
        self.assertEqual(self.lines()[1]["detail"]["status"], 404)

    def test_a_redirect_is_recorded_not_followed(self) -> None:
        status, body = self.call("/moved")
        self.assertEqual(status, 302)
        self.assertEqual(body["result"]["detail"]["location"], "/page")
        self.assertEqual(
            body["result"]["bytes"], 0, "the body behind the redirect was not read"
        )

    def test_a_response_over_the_cap_is_refused_without_a_digest(self) -> None:
        status, body = self.call(
            "/page", transport=NetTransport(self.policy, max_bytes=3)
        )
        self.assertEqual(status, 413)
        self.assertNotIn("sha256", body["result"])
        self.assertNotIn("result_sha256", self.lines()[1])

    def test_the_scheme_is_the_transports_choice_not_the_calls(self) -> None:
        # A loopback endpoint is http whatever the call says; the URL still comes
        # from the policy, so `scheme: file` cannot select a different one.
        status, body = self.call("/page", scheme="file")
        self.assertEqual(status, 200)
        self.assertEqual(base64.b64decode(body["result"]["content_base64"]), b"hello net")

    def test_an_origin_the_policy_does_not_allow_is_never_called(self) -> None:
        payload = {"tool": "net", "resource": "example.com/x", "scheme": "http"}
        status, _body = handle_call(
            self.policy, self.log, payload, workspace=NetTransport(self.policy)
        )
        self.assertEqual(status, 403)
        self.assertEqual([event["type"] for event in self.lines()], ["tool_call"])

    def test_a_patterned_rule_is_allowed_but_not_served(self) -> None:
        # Serving it would put part of the URL in the request's control, which is
        # the whole reason the URL is built from the policy's string.
        wildcard = Policy([Rule("net-any", "allow", "net", "127.0.0.1:**/**")])
        payload = {"tool": "net", "resource": f"127.0.0.1:{self.port}/page"}
        status, body = handle_call(
            wildcard, self.log, payload, workspace=NetTransport(wildcard)
        )
        self.assertEqual(status, 400)
        self.assertIn("patterned net rule", body["result"]["detail"]["error"])
        self.assertFalse(self.results.exists() and any(self.results.iterdir()))


class TestMcpTransport(unittest.TestCase):
    """An MCP tool is served through its pinned server, handshake included."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.events = Path(self.tmp.name) / "events.jsonl"
        self.results = Path(self.tmp.name) / "results"
        self.log = AuditLog(self.events, results_dir=self.results)
        self.policy = Policy([Rule("mcp-echo", "allow", "echo", "**")])

    def test_a_tools_call_is_answered_and_recorded(self) -> None:
        transport = McpTransport(
            {"echo": [sys.executable, str(ROOT / "tests" / "fixtures" / "mcp" / "echo_server.py")]}
        )
        status, body = handle_call(
            self.policy,
            self.log,
            {"tool": "echo", "resource": "x", "arguments": {"n": 1}},
            workspace=transport,
        )

        self.assertEqual(status, 200)
        payload = json.loads(base64.b64decode(body["result"]["content_base64"]))
        self.assertEqual(payload["id"], 2)
        self.assertIn('{"n": 1}', payload["result"]["content"][0]["text"])
        report = replay(self.events, self.policy, results_dir=self.results)
        self.assertEqual(report.exit_code(), 0, report.as_json())

    def test_a_server_that_cannot_start_is_a_refusal_without_bytes(self) -> None:
        transport = McpTransport({"echo": [str(Path(self.tmp.name) / "missing-server")]})
        status, body = handle_call(
            self.policy,
            self.log,
            {"tool": "echo", "resource": "x"},
            workspace=transport,
        )

        self.assertEqual(status, 502)
        self.assertIn("could not", body["result"]["detail"]["error"])
        self.assertNotIn("sha256", body["result"])

    def test_a_tool_the_configuration_does_not_name_is_not_served(self) -> None:
        transport = McpTransport({"echo": [sys.executable, "-c", "pass"]})
        self.assertIsNone(transport.execute("other", "x", {}))


if __name__ == "__main__":
    unittest.main()
