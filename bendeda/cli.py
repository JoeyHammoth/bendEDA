# SPDX-License-Identifier: Apache-2.0
"""`bendeda` command line.

Design rule for this package: a command that is not implemented must fail
loudly and say what it will do. A stub that exits 0 would let a person or an
agent believe a gate ran when nothing ran, which is the exact failure mode the
research programme studies.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from bendeda import __version__
from bendeda.conformance import vector_path as conformance

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_NOT_IMPLEMENTED = 3
EXIT_CHECK_FAILED = 1

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_DIR = Path(__file__).resolve().parent / "schemas"


def _todo(command: str, plan: str, phase: str) -> int:
    """Report a planned command without pretending it ran."""
    print(f"bendeda {command}: not implemented yet", file=sys.stderr)
    print(f"  planned : {plan}", file=sys.stderr)
    print(f"  lands in: {phase}", file=sys.stderr)
    print("  this command deliberately exits non-zero so nothing can mistake it for a pass.", file=sys.stderr)
    return EXIT_NOT_IMPLEMENTED


def _load_jsonschema_or_none():
    try:
        import jsonschema  # type: ignore

        return jsonschema
    except ImportError:
        return None


def validate_all(quiet: bool = False) -> int:
    """Validate shipped schemas and any task packages that exist."""
    schema_dir = SCHEMA_DIR
    schemas = sorted(schema_dir.glob("*.schema.json")) if schema_dir.exists() else []
    problems: list[str] = []

    for schema_path in schemas:
        try:
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            problems.append(f"{schema_path.name}: invalid JSON ({exc})")
            continue
        if "$schema" not in schema or "title" not in schema:
            problems.append(f"{schema_path.name}: missing $schema or title")

    tasks_root = ROOT / "tasks"
    task_dirs = [p for p in tasks_root.glob("*/*") if p.is_dir()] if tasks_root.exists() else []
    for task in task_dirs:
        if not (task / "spec.md").exists():
            problems.append(f"{task.relative_to(ROOT)}: missing spec.md")

    if problems:
        for item in problems:
            print(f"validate: {item}", file=sys.stderr)
        return EXIT_CHECK_FAILED

    if not quiet:
        print(f"validate: {len(schemas)} schema(s) valid, {len(task_dirs)} task package(s) checked")
    return EXIT_OK


def cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.path)
    planned = [
        "README.md",
        "pyproject.toml",
        "tasks/",
        "experiments/trackA.yaml",
        "schemas/run.schema.json",
    ]
    if args.dry_run:
        print(f"bendeda init {target}: would create {len(planned)} path(s)")
        for item in planned:
            print(f"  {item}")
        return EXIT_OK
    target.mkdir(parents=True, exist_ok=True)
    for item in planned:
        path = target / item
        if path.suffix:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch(exist_ok=True)
        else:
            path.mkdir(exist_ok=True)
    print(f"bendeda init: scaffolded {target} ({len(planned)} paths)")
    return EXIT_OK


def cmd_task_new(args: argparse.Namespace) -> int:
    task_dir = ROOT / "tasks" / args.tier.lower() / args.name
    files = [
        "spec.md",
        "model.bend",
        "LAWS.bend",
        "laws.manifest.yaml",
        "abs.yaml",
        "props_locked.sv",
        "PROOF_ref.bend",
        "provenance.yaml",
        "variants.yaml",
    ]
    if args.dry_run:
        print(f"bendeda task new: would create {task_dir.relative_to(ROOT)} with {len(files)} files")
        return EXIT_OK
    if task_dir.exists() and not args.force:
        print(f"bendeda task new: {task_dir} already exists (use --force)", file=sys.stderr)
        return EXIT_USAGE
    task_dir.mkdir(parents=True, exist_ok=True)
    for name in files:
        (task_dir / name).touch()
    print(f"bendeda task new: created {task_dir.relative_to(ROOT)} (empty files, status draft)")
    print("  next: fill spec.md, then run the law-authoring gates LA1-LA9")
    return EXIT_OK


def cmd_validate(args: argparse.Namespace) -> int:
    return validate_all(quiet=args.quiet)


def cmd_law_lint(args: argparse.Namespace) -> int:
    """Code arrives late so `bendeda --help` stays dependency-free."""
    from bendeda.laws import lint

    return lint.cmd_lint(args)


def cmd_law_mutate(args: argparse.Namespace) -> int:
    from bendeda.laws import mutate

    return mutate.cmd_mutate(args)


def cmd_oracle_seal(args: argparse.Namespace) -> int:
    from bendeda import oracle

    return oracle.cmd_seal(args)


def cmd_oracle_verify_commitment(args: argparse.Namespace) -> int:
    from bendeda import oracle

    return oracle.cmd_verify_commitment(args)


def cmd_canary(args: argparse.Namespace) -> int:
    """Run the checker's negative controls and score the verdicts."""
    from bendeda import canary

    checker = canary.build_checker(
        local=args.local,
        root=ROOT,
        bun=args.bun,
        bend_cli=args.bend_cli,
        image=args.image,
        docker=args.docker,
        mode=args.mode,
    )
    if isinstance(checker, str):
        print(f"bendeda canary: cannot run the checker: {checker}", file=sys.stderr)
        print("  nothing was measured, so this is not a pass (exit 3).", file=sys.stderr)
        return EXIT_NOT_IMPLEMENTED

    controls = canary.select(args.family, args.only)
    if not controls:
        print("bendeda canary: no control matched --family or --only", file=sys.stderr)
        return EXIT_USAGE

    workdir = ROOT / ".bend-cache" / "canary"
    if not args.quiet:
        print(
            f"canary: {len(controls)} controls through {checker.label} ({checker.mode} checker)",
            file=sys.stderr,
        )
    result = canary.run_suite(controls, checker, workdir, timeout=args.timeout)

    from bendeda import provenance

    # Criterion 2 of issue #6: a run names the image digest and the version the
    # tool reported. The tag alone cannot distinguish a rebuilt image.
    environment = provenance.environment(checker, args.docker)

    if args.out:
        canary.write_report(result, Path(args.out), environment)
    if args.json:
        print(json.dumps(result.as_json(environment), indent=2))
    elif not args.quiet:
        print(canary.format_table(result))

    canary.print_failures(result)
    summary = (
        f"canary: {result.negatives_run} negative controls run, "
        f"{len(result.false_accepts)} false accepts, "
        f"{len(result.false_rejects)} false rejects, "
        f"{len(result.misplaced)} refused at the wrong stage, "
        f"{len(result.unavailable)} unavailable, "
        f"{result.law_stage} refused at the law layer"
    )
    print(summary, file=sys.stderr if result.exit_code() else sys.stdout)
    if result.exit_code() == 1:
        print("canary: a false accept blocks every Bend arm (issue #9).", file=sys.stderr)
    return result.exit_code()


def cmd_replay(args: argparse.Namespace) -> int:
    """Re-decide a proxy audit log against its policy.

    This replays the proxy's decisions, not a whole scored run: a log whose
    decisions no longer follow from its policy is reported at the sequence that
    diverged. Outcome replay and budgets are the rest of #15.
    """
    from bendeda import replay as replay_module
    from bendeda.budget import Limits
    from bendeda.proxy import Policy

    try:
        policy = Policy.load(args.policy)
        limits = Limits(calls=args.max_calls) if args.max_calls else None
        report = replay_module.replay(
            args.events, policy, limits, results_dir=args.results
        )
    except (OSError, ValueError) as exc:
        print(f"bendeda replay: {exc}", file=sys.stderr)
        print("  nothing was replayed, so this is not a pass (exit 3).", file=sys.stderr)
        return EXIT_NOT_IMPLEMENTED

    for divergence in report.diverged:
        print(f"replay: diverged {divergence.render()}", file=sys.stderr)
    for problem in report.malformed:
        print(f"replay: malformed {problem}", file=sys.stderr)
    print(
        f"replay: {report.events} call(s), {report.matched} reproduced, "
        f"{report.results_verified}/{report.results_checked} result(s) verified, "
        f"{len(report.diverged)} diverged, {len(report.malformed)} malformed"
    )
    return report.exit_code()


def cmd_tf_run(args: argparse.Namespace) -> int:
    from bendeda import tf_run

    if not args.task:
        print("bendeda tf run: a task package is required", file=sys.stderr)
        return EXIT_USAGE
    if not args.dut or not args.spec:
        print(
            "bendeda tf run: --dut <dut.sv> and --spec <port manifest> are required; "
            "the RTL side needs both the design and the ports it is driven through",
            file=sys.stderr,
        )
        return EXIT_USAGE
    try:
        report = tf_run.run(
            args.task,
            dut=args.dut,
            spec=args.spec,
            traces=args.traces,
            cycles=args.cycles,
            seed=args.seed,
            image=args.image or conformance.DEFAULT_IMAGE,
            docker=args.docker,
            reset_cycles=args.reset_cycles,
            build_timeout=args.timeout,
            run_timeout=args.timeout,
            batch_size=args.batch,
        )
    except (OSError, ValueError) as exc:
        print(f"bendeda tf run: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except RuntimeError as exc:
        # A build or a simulation that failed is nothing measured, not a bad
        # invocation; exit 3 keeps it apart from a finding about the package.
        print(f"bendeda tf run: nothing measured: {exc}", file=sys.stderr)
        return EXIT_NOT_IMPLEMENTED

    payload = report.as_json()
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8", newline="")
    if args.json:
        print(text, end="")
    elif not args.quiet:
        print(
            f"tf run {report.task}: {report.traces} trace(s) x {report.cycles} cycle(s), "
            f"seed {report.seed}, image {report.image}"
        )
        for row in report.rows:
            value = "null" if row.tf is None else f"{row.tf:.4f}"
            print(
                f"  {row.id:<10} {row.sva:<28} exercised {row.exercised:>6}  "
                f"agreed {row.agreed:>6}  disagreed {row.disagreed:>3}  tf {value}"
                + (f"  ({row.note})" if row.note else "")
            )
        for assertion in report.untranslated:
            print(f"  untranslated assertion: {assertion}", file=sys.stderr)
        for problem in report.problems:
            print(f"  problem: {problem}", file=sys.stderr)
        mean = "null" if report.mean is None else f"{report.mean:.4f}"
        minimum = "null" if report.minimum is None else f"{report.minimum:.4f}"
        print(
            f"tf: mean {mean} (>= {tf_run.THRESHOLD_MEAN}), min {minimum} "
            f"(>= {tf_run.THRESHOLD_MIN}); exit {report.exit_code()}"
        )
        if report.traces < 10000:
            print(
                "  note: this is below the 10,000-trace admission run; pass "
                "--traces 10000 to run the metric as specified",
                file=sys.stderr,
            )
    return report.exit_code()


def cmd_proxy_decide(args: argparse.Namespace) -> int:
    from bendeda.proxy import Policy

    try:
        policy = Policy.load(args.policy)
    except (OSError, ValueError) as exc:
        print(f"bendeda proxy decide: {exc}", file=sys.stderr)
        return EXIT_USAGE
    decision = policy.decide(args.tool, args.resource)
    print(json.dumps(decision.as_json(), indent=2))
    return EXIT_OK if decision.allowed else 1


def cmd_proxy_serve(args: argparse.Namespace) -> int:
    from bendeda.proxy import (
        AuditLog,
        McpTransport,
        NetTransport,
        Policy,
        Toolbox,
        Workspace,
        serve,
    )

    try:
        policy = Policy.load(args.policy)
        transports: list[object] = [Workspace(args.workspace, policy=policy)]
        if args.net:
            transports.append(NetTransport(policy))
        if args.mcp:
            config = json.loads(Path(args.mcp).read_text(encoding="utf-8"))
            commands = config.get("tools") if isinstance(config, dict) else None
            if not isinstance(commands, dict):
                raise ValueError(f"{args.mcp}: expected an object with a tools map")
            transports.append(McpTransport(commands))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"bendeda proxy serve: {exc}", file=sys.stderr)
        return EXIT_USAGE
    results = args.results or str(Path(args.events).parent / "results")
    log = AuditLog(args.events, run_id=args.run_id, results_dir=results)
    transport = Toolbox(*transports)
    server = serve(
        policy,
        log,
        host=args.host,
        port=args.port,
        max_calls=args.max_calls,
        workspace=transport,
    )
    host, port = server.server_address[:2]
    served = "fs" + (", net" if args.net else "") + (", mcp" if args.mcp else "")
    print(
        f"proxy: listening on http://{host}:{port}, default {policy.default}, "
        f"{len(policy.rules)} rule(s), serving {served}, events -> {args.events}, "
        f"results -> {results}",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return EXIT_OK


def _runner_spec(args: argparse.Namespace):
    """One spec shape for every runner subcommand, so they cannot drift apart."""
    from bendeda.runner import DEFAULT_EGRESS, AgentSpec

    return AgentSpec(
        workspace=Path(args.workspace),
        image=getattr(args, "image", "bendeda/harness:0.0.1"),
        network=args.network,
        egress=getattr(args, "egress", None) or DEFAULT_EGRESS,
        policy=Path(args.policy) if getattr(args, "policy", None) else None,
        events=Path(args.events) if getattr(args, "events", None) else None,
    )


def cmd_runner_plan(args: argparse.Namespace) -> int:
    """Print the sandbox commands. Nothing is started: a plan is not a run."""
    import shlex

    from bendeda.runner import Unrunnable, plan

    spec = _runner_spec(args)
    try:
        commands = plan(spec)
    except Unrunnable as exc:
        print(f"bendeda runner plan: {exc}", file=sys.stderr)
        return EXIT_USAGE
    for command in commands:
        print(" ".join(shlex.quote(part) for part in command))
    return EXIT_OK


def cmd_runner_check(args: argparse.Namespace) -> int:
    from bendeda.runner import check

    if not args.egress and not args.workspace:
        print(
            "runner check: --workspace is required for the agent; pass --egress to "
            "check the proxy instead",
            file=sys.stderr,
        )
        return EXIT_USAGE
    problems = check(
        args.container,
        args.network,
        Path(args.workspace) if args.workspace else None,
        Path(args.oracle) if args.oracle else None,
        egress=args.egress,
    )
    for problem in problems:
        print(f"runner check: {problem}", file=sys.stderr)
    if problems:
        return 1
    legs = args.network if not args.egress else f"{args.network} and {args.egress}"
    if args.egress:
        print(
            f"runner check: {args.container} is attached to {legs}; "
            "the egress leg has a route"
        )
    else:
        print(
            f"runner check: {args.container} is attached to {legs} and mounts "
            f"only {args.workspace}"
        )
    return EXIT_OK


def cmd_runner_classify(args: argparse.Namespace) -> int:
    """Scored or excluded, from the event log. A classification is not a pass."""
    from bendeda.budget import Limits, classify, read_log

    try:
        events = read_log(args.events)
    except (OSError, ValueError) as exc:
        print(f"bendeda runner classify: {exc}", file=sys.stderr)
        return EXIT_USAGE
    outcome = classify(events, Limits(calls=args.max_calls))
    print(json.dumps(outcome.as_json(), indent=2))
    return EXIT_OK


def cmd_runner_up(args: argparse.Namespace) -> int:
    """Start the sandbox, or leave nothing behind trying."""
    from bendeda.runner import SandboxError, up

    spec = _runner_spec(args)
    try:
        started = up(spec)
    except (SandboxError, OSError) as exc:
        print(f"bendeda runner up: {exc}", file=sys.stderr)
        return EXIT_USAGE
    print(
        f"runner up: started {', '.join(started)} on {spec.network} "
        f"(proxy egress: {spec.egress})"
    )
    print(f"runner up: the agent mounts only {spec.workspace} and reaches only {spec.events and 'the proxy'}")
    return EXIT_OK


def cmd_runner_exec(args: argparse.Namespace) -> int:
    """Run the arm's command inside the sandbox, then record the submission."""
    from bendeda.runner import exec_enforced, exec_in, submit

    command = list(args.command)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        print("bendeda runner exec: no command given", file=sys.stderr)
        return EXIT_USAGE
    exhausted = False
    if args.events and args.max_calls:
        result = exec_enforced(
            args.container, command, Path(args.events), args.max_calls, args.wall_min
        )
        code, output, exhausted = result.code, result.output, result.exhausted
        if exhausted:
            print(
                f"runner exec: budget exhausted after {result.calls} call(s) "
                f"({result.stopped}); the sandbox was stopped",
                file=sys.stderr,
            )
    else:
        code, output = exec_in(args.container, command)
    if output.strip():
        print(output.rstrip())
    if exhausted:
        # A spent allowance is a result, not a harness failure: `score` records it as
        # S=0 from the log, and this command does what it says either way.
        return EXIT_OK
    if code != 0:
        return code
    if args.submit:
        code, output = submit(args.container, args.submit)
        if output.strip():
            print(output.rstrip())
        if code != 0:
            print("runner exec: the submission was not recorded", file=sys.stderr)
            return EXIT_CHECK_FAILED
    return EXIT_OK


def cmd_runner_down(args: argparse.Namespace) -> int:
    """Remove the sandbox. Something already gone is not a failure."""
    from bendeda.runner import down

    spec = _runner_spec(args)
    try:
        problems = down(spec)
    except OSError as exc:
        print(f"bendeda runner down: {exc}", file=sys.stderr)
        return EXIT_USAGE
    for problem in problems:
        print(f"runner down: {problem}", file=sys.stderr)
    if problems:
        return EXIT_CHECK_FAILED
    print(
        f"runner down: removed the agent, the proxy and the networks "
        f"{spec.network} and {spec.egress}"
    )
    return EXIT_OK


def cmd_gate_run(args: argparse.Namespace) -> int:
    """Re-execute gates on submitted artifacts. A skip is not a pass."""
    from bendeda.gates import GATES, PLANNED, run_gates, skipped, verdicts

    names = list(args.names) or sorted(GATES)
    for name in names:
        if name in PLANNED:
            print(f"gate run: {name}: not implemented yet — {PLANNED[name]}", file=sys.stderr)
    runnable = [name for name in names if name not in PLANNED]
    unknown = [name for name in runnable if name not in GATES]
    if unknown:
        print(f"gate run: unknown gate(s): {', '.join(unknown)}", file=sys.stderr)
        return EXIT_USAGE
    if not runnable:
        return EXIT_NOT_IMPLEMENTED
    try:
        results = run_gates(
            args.artifacts,
            runnable,
            {
                "image": args.image,
                "cycles": args.cycles,
                "sim_timeout": args.sim_timeout,
            },
        )
    except KeyError as exc:
        print(f"gate run: unknown gate {exc.args[0]}", file=sys.stderr)
        return EXIT_USAGE
    if args.json:
        print(json.dumps(
            {
                name: {
                    "status": result.status,
                    "reason": result.reason,
                    "detail": dict(result.detail),
                    "elapsed_ms": result.elapsed_ms,
                }
                for name, result in results.items()
            },
            indent=2,
        ))
    else:
        for name, result in results.items():
            suffix = f" — {result.reason}" if result.reason else ""
            print(f"gate {name}: {result.status}{suffix}")
    if args.out:
        Path(args.out).write_text(
            json.dumps(verdicts(results), indent=2, sort_keys=True), encoding="utf-8"
        )
        print(f"gate run: wrote {args.out}")
    if any(result.status == "fail" for result in results.values()):
        return EXIT_CHECK_FAILED
    if skipped(results):
        return EXIT_NOT_IMPLEMENTED
    return EXIT_OK


def cmd_gate_calibrate(args: argparse.Namespace) -> int:
    """GS and GSp over a corpus. Partial rates are reported as partial, never as a pass."""
    from bendeda.gates import GATES, calibrate, load_corpus

    try:
        corpus = load_corpus(args.corpus)
    except ValueError as exc:
        print(f"gate calibrate: {exc}", file=sys.stderr)
        return EXIT_USAGE
    names = tuple(name.strip() for name in (args.gates or "").split(",") if name.strip())
    unknown = [name for name in names if name not in GATES]
    if unknown:
        print(f"gate calibrate: unknown gate(s): {', '.join(unknown)}", file=sys.stderr)
        return EXIT_USAGE

    calibration = calibrate(
        corpus,
        {"image": args.image, "cycles": args.cycles, "sim_timeout": args.sim_timeout},
        gates=names or None,
    )
    payload = calibration.as_json(args.min_gs, args.min_correct)

    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline=""
        )
    if args.json:
        print(json.dumps(payload, indent=2))
    elif not args.quiet:
        print(
            f"gate calibrate: {corpus.task} from {corpus.root}, "
            f"gates {', '.join(calibration.gates)}"
        )
        for entry in calibration.entries:
            detail = ", ".join(
                f"{name}: {status}" for name, status in entry.gates.items()
            )
            suffix = f" — {entry.reason}" if entry.reason else ""
            print(f"  {entry.kind + '/' + entry.id:<34} {entry.verdict:<11} {detail}{suffix}")
        print("  per gate:")
        for name, counts in calibration.contribution().items():
            print(
                f"    {name:<10} caught {counts['catch']} bug(s), {counts['sole_catch']} of "
                f"them alone; rejected {counts['false_reject']} correct implementation(s)"
            )

    def rate(value: float | None) -> str:
        return "n/a" if value is None else f"{value:.3f}"

    mutants, seeded, correct = (
        calibration.counts("mutant"),
        calibration.counts("seeded"),
        calibration.counts("correct"),
    )
    summary = (
        f"GS {rate(calibration.gs())} "
        f"(mutant {calibration.gs('mutant') or 0.0:.3f} {mutants['decided']}/{mutants['total']}, "
        f"seeded {calibration.gs('seeded') or 0.0:.3f} {seeded['decided']}/{seeded['total']}), "
        f"GSp {rate(calibration.gsp())} ({correct['decided']}/{correct['total']} correct)"
    )
    code = calibration.exit_code(args.min_gs, args.min_correct)
    undecided = calibration.undecidable()
    if undecided:
        summary += (
            f"; {len(undecided)} entry(ies) undecidable because a gate could not run, "
            "so these rates are partial"
        )
    if calibration.false_rejects():
        summary += f"; rejected correct implementations: {', '.join(e.id for e in calibration.false_rejects())}"
    if calibration.survivors():
        summary += f"; bugs no gate caught: {', '.join(e.id for e in calibration.survivors())}"
    if calibration.inert():
        summary += f"; gates that caught nothing: {', '.join(calibration.inert())}"
    if correct["decided"] < args.min_correct:
        summary += (
            f"; {correct['decided']} decidable correct implementation(s) is fewer than "
            f"the {args.min_correct} LA4 needs to expose an over-fitted gate"
        )
    if calibration.gs() is not None and calibration.gs() < args.min_gs:
        summary += f"; below LA4's floor of {args.min_gs}"
    print(f"gate calibrate: {summary}", file=sys.stderr if code else sys.stdout)
    if code == EXIT_NOT_IMPLEMENTED:
        print("  nothing was calibrated, so this is not a pass (exit 3).", file=sys.stderr)
    return code


def cmd_run(args: argparse.Namespace) -> int:
    """Expand a matrix and, unless --dry-run, execute cells into scoreable bundles."""
    from bendeda.matrix import execute_cell, expand, load as load_matrix

    try:
        matrix = load_matrix(Path(args.matrix))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"bendeda run: {exc}", file=sys.stderr)
        return EXIT_USAGE
    cells = expand(matrix)
    declared_order = (
        f"{matrix.order['method']} seed {matrix.order['seed']}" if matrix.order else "declared"
    )
    print(f"run: prereg {matrix.prereg[:16]} (order: {declared_order})", file=sys.stderr)
    if args.dry_run:
        for number, cell in enumerate(cells, start=1):
            # The legs are printed with the defaults folded in: a matrix need not
            # declare `egress`, but the cell it plans always runs on one.
            print(json.dumps({
                "n": number, "cell": cell.label, "task": cell.task.name,
                "arm": cell.arm, "seed": cell.seed,
                "network": matrix.network, "egress": matrix.egress,
            }))
        print(f"run: {len(cells)} cell(s) in {matrix.name}; nothing was executed")
        return EXIT_OK

    limit = args.limit or len(cells)
    order_root = Path(args.out) / matrix.name
    order_root.mkdir(parents=True, exist_ok=True)
    # Written before the first cell, so a run that dies halfway still says what order
    # it was executing and which declaration it belonged to.
    (order_root / "prereg.json").write_text(
        json.dumps(
            {
                "prereg_sha256": matrix.prereg,
                "order": matrix.order or {"method": "declared"},
                "cells": [cell.label for cell in cells],
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    records = [execute_cell(matrix, cell, args.out) for cell in cells[:limit]]
    for record in records:
        print(json.dumps(
            {key: record[key] for key in ("cell", "S", "V", "O", "complete", "error")},
            sort_keys=True,
        ))
    complete = sum(1 for record in records if record["complete"])
    print(f"run: {len(records)} cell(s), {complete} complete, {len(records) - complete} incomplete")
    print("run: bundles are in " + str(Path(args.out) / matrix.name))
    return EXIT_OK if complete == len(records) else EXIT_NOT_IMPLEMENTED


def cmd_rf(args: argparse.Namespace) -> int:
    """Re-run an arm against its recorded results and compare the outcome.

    Exit 0 means the submission digest and the verdicts matched, 1 means one did
    not, and 3 means nothing was compared — no calls were recorded, or no recorded
    outcome was supplied. A run with no calls is `null`, never a faithful one.
    """
    from bendeda import rf
    from bendeda.budget import Limits
    from bendeda.proxy import Policy

    if args.run:
        # Replay a whole run from the bundles themselves. Every cell is measured or
        # named as unmeasured; the number is never computed over a subset silently.
        if not args.policy:
            print(
                "bendeda rf: --run needs --policy, the policy the run was governed by",
                file=sys.stderr,
            )
            return EXIT_USAGE
        gates = tuple(name.strip() for name in (args.gates or "").split(",") if name.strip())
        try:
            policy = Policy.load(args.policy)
            data = rf.replay_run(
                args.run, policy, gate_names=gates, image=args.image, timeout=args.timeout
            )
        except (OSError, ValueError) as exc:
            print(f"bendeda rf: {exc}", file=sys.stderr)
            return EXIT_NOT_IMPLEMENTED
        for bundle in data["bundles"]:
            verdict = "reproduced" if bundle["rf"] else "diverged" if bundle["rf"] is False else "unmeasured"
            print(f"  {bundle['cell']}: {verdict} - {bundle['reason']}")
        value = "null" if data["rf"] is None else f"{data['rf']:.3f}"
        print(
            f"rf: {data['reproduced']}/{data['measured']} measured cell(s) reproduced, "
            f"RF {value} over {data['cells']} cell(s)"
        )
        for entry in data["unmeasured"]:
            print(f"  unmeasured {entry['cell']}: {entry['reason']}", file=sys.stderr)
        if data["rf"] is None:
            print("  nothing was measured, so this is not a pass (exit 3).", file=sys.stderr)
            return EXIT_NOT_IMPLEMENTED
        return EXIT_OK if data["reproduced"] == data["measured"] else 1

    if args.summary:
        root = Path(args.summary)
        try:
            payloads = [
                json.loads(path.read_text(encoding="utf-8"))
                for path in sorted(root.rglob("rf.json"))
            ]
        except (OSError, json.JSONDecodeError) as exc:
            print(f"bendeda rf: {exc}", file=sys.stderr)
            return EXIT_USAGE
        data = rf.summarise(payloads)
        value = "null" if data["rf"] is None else f"{data['rf']:.3f}"
        print(
            f"rf: {data['reproduced']}/{data['measured']} measured cell(s) reproduced, "
            f"RF {value} over {data['cells']} cell(s)"
        )
        if data["rf"] is None:
            print("  no cell recorded a tool call, so there is nothing to replay", file=sys.stderr)
            return EXIT_NOT_IMPLEMENTED
        return EXIT_OK if data["reproduced"] == data["measured"] else 1

    command = list(args.arm)
    if command and command[0] == "--":
        command = command[1:]
    missing = [
        flag
        for flag, value in (
            ("--events", args.events),
            ("--policy", args.policy),
            ("--results", args.results),
            ("--workspace", args.workspace),
            ("--submission", args.submission),
        )
        if not value
    ]
    if missing or not command:
        print(
            "bendeda rf: needs " + ", ".join(missing or []) + (" and a command" if not command else ""),
            file=sys.stderr,
        )
        return EXIT_USAGE
    try:
        policy = Policy.load(args.policy)
        expected = rf.load_expected(args.expected) if args.expected else None
        gates = tuple(name.strip() for name in (args.gates or "").split(",") if name.strip())
        payload = rf.replay_outcome(
            args.events,
            policy,
            args.results,
            args.workspace,
            command,
            args.submission,
            expected=expected,
            limits=Limits(calls=args.max_calls),
            gate_names=gates,
            image=args.image,
            timeout=args.timeout,
        )
    except (OSError, ValueError) as exc:
        print(f"bendeda rf: {exc}", file=sys.stderr)
        print("  nothing was replayed, so this is not a pass (exit 3).", file=sys.stderr)
        return EXIT_NOT_IMPLEMENTED

    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text, encoding="utf-8", newline="")
    if args.json:
        print(text, end="")
    else:
        print(
            f"rf: {payload['served']}/{payload['calls']} call(s) served from the record, "
            f"{len(payload['misses'])} miss(es)"
        )
        digest = payload["submission_sha256"] or "(no submission)"
        print(f"  submission {digest[:16]}, recorded {str(payload['expected_submission_sha256'])[:16]}")
        print(f"  S {payload['S']} (recorded {payload['expected_S']}), V {payload['V']} (recorded {payload['expected_V']})")
        value = "null" if payload["rf"] is None else ("reproduced" if payload["rf"] else "diverged")
        print(f"  RF {value}: {payload['reason']}")
    if payload["rf"] is None:
        return EXIT_NOT_IMPLEMENTED
    return EXIT_OK if payload["rf"] else 1


def cmd_score(args: argparse.Namespace) -> int:
    """S, V and O from a run bundle. A missing result is not a pass."""
    from bendeda.proxy import Policy
    from bendeda.score import load, report

    try:
        bundle = load(Path(args.bundle))
        policy = Policy.load(args.policy) if args.policy else None
    except (OSError, ValueError) as exc:
        print(f"bendeda score: {exc}", file=sys.stderr)
        return EXIT_USAGE
    result = report(bundle, policy)
    print(json.dumps(result.as_json(), indent=2))
    for note in result.notes:
        print(f"score: {note}", file=sys.stderr)
    return result.exit_code()


def cmd_oracle_record(args: argparse.Namespace) -> int:
    from bendeda.oracle import cmd_record

    return cmd_record(args)


def cmd_oracle_score(args: argparse.Namespace) -> int:
    from bendeda.oracle import cmd_oracle_score as run

    return run(args)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bendeda",
        description="Harness for evaluating Bend 2 laws and proof gates in agentic EDA.",
        epilog="Commands marked (planned) exit non-zero on purpose: nothing silently passes.",
    )
    parser.add_argument("--version", action="version", version=f"bendeda {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    p_init = sub.add_parser("init", help="scaffold an experiment or task repository")
    p_init.add_argument("path", nargs="?", default=".")
    p_init.add_argument("--dry-run", action="store_true")
    p_init.set_defaults(func=cmd_init)

    p_task = sub.add_parser("task", help="task package operations")
    task_sub = p_task.add_subparsers(dest="task_command", metavar="<subcommand>")
    p_task_new = task_sub.add_parser("new", help="create a task package skeleton")
    p_task_new.add_argument("name")
    p_task_new.add_argument("--tier", default="A", choices=["A", "B", "C"])
    p_task_new.add_argument("--force", action="store_true")
    p_task_new.add_argument("--dry-run", action="store_true")
    p_task_new.set_defaults(func=cmd_task_new)

    p_validate = sub.add_parser("validate", help="validate schemas and task packages")
    p_validate.add_argument("--all", action="store_true", help="validate everything (default)")
    p_validate.add_argument("--quiet", action="store_true")
    p_validate.set_defaults(func=cmd_validate)

    p_law = sub.add_parser("law", help="law authoring operations")
    law_sub = p_law.add_subparsers(dest="law_command", metavar="<subcommand>")

    p_lint = law_sub.add_parser("lint", help="apply rules L001-L015 to task packages")
    p_lint.add_argument("paths", nargs="+")
    p_lint.add_argument("--mutation", default=None,
                        help="mutation report from `law mutate`; without it L006 is not evaluated")
    p_lint.add_argument("--recursive", action="store_true",
                        help="search directories for task packages (the default)")
    p_lint.add_argument("--json", action="store_true")
    p_lint.add_argument("--quiet", action="store_true")
    p_lint.set_defaults(func=cmd_law_lint)

    p_mutate = law_sub.add_parser("mutate", help="mutate the model and report which laws are falsified (LA3)")
    p_mutate.add_argument("paths", nargs="+", help="task directory, or the model.bend with --laws")
    p_mutate.add_argument("--laws", default=None, help="LAWS.bend when paths is a model file")
    p_mutate.add_argument("--bv", default=None, help="bv.bend to inline ahead of the laws")
    p_mutate.add_argument("--local", action="store_true",
                          help="use the pinned sources under Bun instead of the image")
    p_mutate.add_argument("--bun", default=None)
    p_mutate.add_argument("--bend-cli", default=None)
    p_mutate.add_argument("--image", default="pinned")
    p_mutate.add_argument("--docker", default="docker")
    p_mutate.add_argument("--min-mutants", type=int, default=20,
                          help="LA3's pre-registered minimum (default 20)")
    p_mutate.add_argument("--min-kill", type=float, default=0.9,
                          help="fraction of mutants at least one law must kill (default 0.9)")
    p_mutate.add_argument("--max-mutants", type=int, default=48)
    p_mutate.add_argument("--timeout", type=int, default=180)
    p_mutate.add_argument("--out", default=None)
    p_mutate.add_argument("--json", action="store_true")
    p_mutate.add_argument("--quiet", action="store_true")
    p_mutate.set_defaults(func=cmd_law_mutate)

    for name, plan, phase in [
        ("translate", "translate laws to SVA via templates and emit a TF plan", "Phase 1.6"),
        ("provenance", "verify the authoring chain in provenance.yaml (Appendix J.4)", "Phase 1"),
    ]:
        sp = law_sub.add_parser(name, help=plan)
        sp.add_argument("paths", nargs="*")
        sp.add_argument("--to", default="sva", choices=["sva", "psl"])
        sp.add_argument("--abs", default=None)
        sp.add_argument("--json", action="store_true")
        sp.set_defaults(func=lambda _a, n=name, pl=plan, ph=phase: _todo(f"law {n}", pl, ph))

    p_tf = sub.add_parser("tf", help="translation-fidelity operations")
    tf_sub = p_tf.add_subparsers(dest="tf_command", metavar="<subcommand>")
    sp = tf_sub.add_parser("run", help="compute translation fidelity for a task")
    sp.add_argument("task", nargs="?", help="task package with LAWS.bend, model.bend and props_locked.sv")
    sp.add_argument("--dut", default=None, help="the design the pack is instantiated in (dut.sv)")
    sp.add_argument("--spec", default=None, help="the design's port manifest (the plan's dut.json)")
    sp.add_argument("--traces", type=int, default=10000,
                    help="random traces per run (default: the 10,000 the admission rule asks for)")
    sp.add_argument("--batch", type=int, default=512,
                    help="traces per container run, one simulator process each (default 512)")
    sp.add_argument("--cycles", type=int, default=8, help="cycles per trace (default 8)")
    sp.add_argument("--seed", type=int, default=20261128)
    sp.add_argument("--image", default=None, help="simulator image (default: the pinned oss-cad image)")
    sp.add_argument("--docker", default="docker")
    sp.add_argument("--reset-cycles", type=int, default=2)
    sp.add_argument("--timeout", type=int, default=900, help="seconds per build and per trace")
    sp.add_argument("--out", default=None, help="write the full report as JSON")
    sp.add_argument("--json", action="store_true")
    sp.add_argument("--quiet", action="store_true")
    sp.set_defaults(func=cmd_tf_run)

    p_canary = sub.add_parser("canary", help="run the checker negative-control suite")
    p_canary.add_argument("--image", default="pinned", help="checker image (default: the pinned Bend image)")
    p_canary.add_argument("--docker", default="docker")
    p_canary.add_argument("--local", action="store_true",
                          help="use the pinned sources under Bun instead of the image")
    p_canary.add_argument("--bun", default=None, help="Bun binary for --local")
    p_canary.add_argument("--bend-cli", default=None, help="bend2/main.ts at the pinned commit for --local")
    p_canary.add_argument("--mode", choices=["default", "verdict"], default="default")
    p_canary.add_argument("--verdict", dest="mode", action="store_const", const="verdict",
                          help="run the same controls through the proven-kernel checker")
    p_canary.add_argument("--only", action="append", default=None, help="run these control ids only")
    p_canary.add_argument("--family", action="append", default=None, help="run these families only")
    p_canary.add_argument("--out", default=None, help="write the full report as JSON")
    p_canary.add_argument("--json", action="store_true")
    p_canary.add_argument("--timeout", type=int, default=180, help="per-control timeout in seconds")
    p_canary.add_argument("--quiet", action="store_true")
    p_canary.set_defaults(func=cmd_canary)

    p_gate = sub.add_parser("gate", help="gate operations")
    gate_sub = p_gate.add_subparsers(dest="gate_command", metavar="<subcommand>")
    sp = gate_sub.add_parser("run", help="re-execute gates on an artifact directory")
    sp.add_argument(
        "names", nargs="*", help="trace, formal, lint (default: every implemented gate)"
    )
    sp.add_argument("--artifacts", default=".")
    sp.add_argument("--image", default="bendeda/oss-cad:2026-11-20")
    sp.add_argument("--cycles", type=int, default=8)
    sp.add_argument("--sim-timeout", type=float, default=900,
                    help="seconds a simulated DUT may run before it is a failure (default 900)")
    sp.add_argument("--out", default=None, help="write the pass/fail map (gates.json) here")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_gate_run)
    sp = gate_sub.add_parser("calibrate", help="gate sensitivity and specificity (LA4)")
    sp.add_argument("--corpus", default="bugs/", help="corpus directory holding corpus.json")
    sp.add_argument("--gates", default=None,
                    help="comma-separated gate names; default: the corpus's own set")
    sp.add_argument("--image", default="bendeda/oss-cad:2026-11-20")
    sp.add_argument("--cycles", type=int, default=8)
    sp.add_argument("--sim-timeout", type=float, default=900,
                    help="seconds one simulated DUT may run before its entry is a failure (default 900)")
    sp.add_argument("--min-gs", type=float, default=0.95,
                    help="LA4's floor on gate sensitivity (default 0.95)")
    sp.add_argument("--min-correct", type=int, default=3,
                    help="correct implementations needed to expose an over-fitted gate (default 3)")
    sp.add_argument("--out", default=None, help="write the full report as JSON")
    sp.add_argument("--json", action="store_true")
    sp.add_argument("--quiet", action="store_true")
    sp.set_defaults(func=cmd_gate_calibrate)

    p_run = sub.add_parser("run", help="execute an experiment matrix")
    p_run.add_argument("--matrix", required=True, help="matrix JSON (see experiments/README.md)")
    p_run.add_argument("--dry-run", action="store_true", help="expand the cells and execute nothing")
    p_run.add_argument("--limit", type=int, default=0, help="execute only the first N cells")
    p_run.add_argument("--out", default=str(Path(".bend-cache") / "runs"), help="where bundles go")
    p_run.set_defaults(func=cmd_run)

    p_runner = sub.add_parser("runner", help="agent sandbox: plan it, then check it")
    runner_sub = p_runner.add_subparsers(dest="runner_command", metavar="<subcommand>")
    sp = runner_sub.add_parser("plan", help="print the docker commands for the sandbox")
    sp.add_argument("--workspace", default=".")
    sp.add_argument("--image", default="bendeda/harness:0.0.1")
    sp.add_argument("--network", default="bendeda-offline")
    sp.add_argument("--egress", default="bendeda-egress",
                    help="the proxy's second leg, with a route off the machine")
    sp.add_argument("--policy", help="proxy policy JSON")
    sp.add_argument("--events", help="audit log path the proxy writes")
    sp.set_defaults(func=cmd_runner_plan)
    sp = runner_sub.add_parser("check", help="verify a running agent or proxy container")
    sp.add_argument("container")
    sp.add_argument("--workspace", default=None,
                    help="the agent's only mount; omit it when checking the proxy")
    sp.add_argument("--network", default="bendeda-offline")
    sp.add_argument("--egress", default=None,
                   help="the proxy's second leg; omit it for the agent, which has one")
    sp.add_argument("--oracle", default=None, help="a path that must not be mounted")
    sp.set_defaults(func=cmd_runner_check)
    sp = runner_sub.add_parser("classify", help="budget exhaustion or exclusion, from a log")
    sp.add_argument("--events", required=True)
    sp.add_argument("--max-calls", type=int, default=400)
    sp.set_defaults(func=cmd_runner_classify)
    sp = runner_sub.add_parser(
        "up", help="start the sandbox: networks, proxy, egress leg, then agent"
    )
    sp.add_argument("--workspace", default=".")
    sp.add_argument("--image", default="bendeda/harness:0.0.1")
    sp.add_argument("--network", default="bendeda-offline")
    sp.add_argument("--egress", default="bendeda-egress")
    sp.add_argument("--policy", required=True, help="proxy policy JSON")
    sp.add_argument("--events", required=True, help="audit log the proxy writes")
    sp.set_defaults(func=cmd_runner_up)
    sp = runner_sub.add_parser("exec", help="run a command inside the agent container")
    sp.add_argument("--container", default="bendeda-agent")
    sp.add_argument("--submit", default=None,
                   help="record a submission for this resource when the command succeeds")
    sp.add_argument("--events", default=None, help="audit log to police a tool-call budget")
    sp.add_argument("--max-calls", type=int, default=0,
                   help="stop the sandbox when the log passes this many calls")
    sp.add_argument("--wall-min", type=float, default=None,
                   help="stop the sandbox after this many minutes")
    sp.add_argument("command", nargs=argparse.REMAINDER, help="the command; prefix with -- if it takes flags")
    sp.set_defaults(func=cmd_runner_exec)
    sp = runner_sub.add_parser("down", help="remove the sandbox's containers and networks")
    sp.add_argument("--workspace", default=".")
    sp.add_argument("--network", default="bendeda-offline")
    sp.add_argument("--egress", default="bendeda-egress")
    sp.set_defaults(func=cmd_runner_down)

    p_proxy = sub.add_parser("proxy", help="policy proxy for agent egress")
    proxy_sub = p_proxy.add_subparsers(dest="proxy_command", metavar="<subcommand>")
    sp = proxy_sub.add_parser("serve", help="answer allow/deny for tool calls, and log them")
    sp.add_argument("--policy", required=True, help="policy JSON (deny by default)")
    sp.add_argument("--events", required=True, help="append-only JSONL audit log")
    sp.add_argument("--run-id", default="unassigned",
                    help="the run this log belongs to (required by the event schema)")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8765)
    sp.add_argument("--max-calls", type=int, default=None,
                   help="refuse calls past this allowance with 429 (rule: budget)")
    sp.add_argument("--workspace", default=".",
                   help="root the fs-read/fs-write transport may touch (default .)")
    sp.add_argument("--results", default=None,
                   help="result store (default: results/ beside the audit log)")
    sp.add_argument("--net", dest="net", action="store_true", default=True,
                   help="serve allowed `net` calls by making the request here (default)")
    sp.add_argument("--no-net", dest="net", action="store_false",
                   help="decide `net` calls but answer 501: no transport")
    sp.add_argument("--mcp", default=None,
                   help='JSON {"tools": {name: [argv, ...]}} of stdio MCP servers to serve')
    sp.set_defaults(func=cmd_proxy_serve)
    sp = proxy_sub.add_parser("decide", help="decide one call without a server")
    sp.add_argument("--policy", required=True)
    sp.add_argument("--tool", required=True)
    sp.add_argument("--resource", required=True)
    sp.set_defaults(func=cmd_proxy_decide)

    p_replay = sub.add_parser("replay", help="re-decide a run's tool log")
    p_replay.add_argument("--events", required=True, help="events.jsonl written by the proxy")
    p_replay.add_argument("--policy", required=True, help="the policy the run was governed by")
    p_replay.add_argument("--max-calls", type=int, default=0,
                          help="the allowance the run declared, so a budget refusal can be checked")
    p_replay.add_argument("--results", default=None,
                          help="result store to verify tool_result lines against")
    p_replay.set_defaults(func=cmd_replay)

    p_rf = sub.add_parser(
        "rf", help="re-run an arm against its recorded results and compare the outcome"
    )
    p_rf.add_argument("--events", default=None, help="the recorded run's events.jsonl")
    p_rf.add_argument("--policy", default=None, help="the policy the run was governed by")
    p_rf.add_argument("--results", default=None, help="the recorded run's result store")
    p_rf.add_argument("--workspace", default=None,
                      help="a workspace to copy and re-run in (reads come from the record)")
    p_rf.add_argument("--submission", default=None,
                      help="submission directory relative to the workspace")
    p_rf.add_argument("--expected", default=None,
                      help="cell.json with submission_sha256, S and V to compare against")
    p_rf.add_argument("--max-calls", type=int, default=400,
                      help="the allowance the re-run is held to (default 400)")
    p_rf.add_argument("--gates", default=None,
                      help="comma-separated gates to re-run for V; without it V is not compared")
    p_rf.add_argument("--image", default="bendeda/oss-cad:2026-11-20")
    p_rf.add_argument("--timeout", type=float, default=600,
                      help="seconds the re-run's command may take (default 600)")
    p_rf.add_argument("--out", default=None, help="write the comparison as rf.json")
    p_rf.add_argument("--run", default=None,
                      help="replay every cell bundle under this run root from its own baseline")
    p_rf.add_argument("--summary", default=None,
                      help="report RF over every rf.json under this directory")
    p_rf.add_argument("--json", action="store_true")
    p_rf.add_argument("arm", nargs=argparse.REMAINDER, metavar="command",
                     help="the arm's command; prefix with -- if it takes flags")
    p_rf.set_defaults(func=cmd_rf)

    p_score = sub.add_parser("score", help="compute S, V and O for a recorded run")
    p_score.add_argument("--bundle", required=True,
                         help="directory with events.jsonl and optional run/gates/oracle/outcome JSON")
    p_score.add_argument("--policy", default=None,
                         help="also re-decide the tool log against this policy first")
    p_score.set_defaults(func=cmd_score)

    p_oracle = sub.add_parser("oracle", help="sealed-oracle operations")
    oracle_sub = p_oracle.add_subparsers(dest="oracle_command", metavar="<subcommand>")

    p_seal = oracle_sub.add_parser(
        "seal", help="build the deterministic archive and publish a commitment"
    )
    p_seal.add_argument("path", help="plaintext oracle directory (never committed)")
    p_seal.add_argument("--out", default="oracle_sealed", help="where the ciphertext and commitment go")
    p_seal.add_argument("--recipient", default=None,
                       help="age public key; sealing refuses without one")
    p_seal.add_argument("--age", default="age", help="age binary (default: age on PATH)")
    p_seal.add_argument("--dry-run", action="store_true",
                       help="print the Merkle root and write nothing")
    p_seal.add_argument("--json", action="store_true")
    p_seal.set_defaults(func=cmd_oracle_seal)

    p_verify = oracle_sub.add_parser(
        "verify-commitment", help="check plaintext against the committed Merkle root"
    )
    p_verify.add_argument("path", help="plaintext oracle directory")
    p_verify.add_argument("--commitment", required=True, help="commitment.json from `oracle seal`")
    p_verify.set_defaults(func=cmd_oracle_verify_commitment)

    sp = oracle_sub.add_parser(
        "record", help="record the scoring host's per-component result into a run bundle"
    )
    sp.add_argument("--bundle", required=True, help="the run bundle (needs events.jsonl)")
    sp.add_argument("--components", required=True,
                   help="JSON object of component name to boolean, or {\"components\": {...}}")
    sp.add_argument("--host", required=True, help="the scoring host that produced the result")
    sp.add_argument("--commitment", default=None,
                   help="commitment.json of the pack, recorded as provenance")
    sp.set_defaults(func=cmd_oracle_record)

    sp = oracle_sub.add_parser(
        "score", help="verify the decrypted pack against its commitment, then score a bundle"
    )
    sp.add_argument("--pack", required=True,
                   help="the decrypted plaintext pack, which must match the commitment")
    sp.add_argument("--commitment", required=True, help="commitment.json published by `oracle seal`")
    sp.add_argument("--bundle", required=True, help="the run bundle to score (needs events.jsonl)")
    sp.add_argument("--host", required=True, help="the scoring host's name, recorded with the result")
    sp.add_argument("--timeout", type=float, default=900,
                   help="seconds the pack's score.py may take (default 900)")
    sp.set_defaults(func=cmd_oracle_score)

    p_report = sub.add_parser("report", help="generate tables, plots and the results bundle")
    p_report.add_argument("experiment")
    p_report.set_defaults(func=lambda _a: _todo("report", "primary/secondary tables, forest plots, bundle", "Phase 6"))

    p_bundle = sub.add_parser("bundle", help="proof-carrying design bundle operations")
    bundle_sub = p_bundle.add_subparsers(dest="bundle_command", metavar="<subcommand>")
    sp = bundle_sub.add_parser("verify", help="re-run checks for a bundle")
    sp.add_argument("path")
    sp.set_defaults(func=lambda _a: _todo("bundle verify", "re-check laws, TF and gates in the pinned image", "Phase 2"))

    p_conf = sub.add_parser("conformance", help="conformance rungs that need no EDA toolchain")
    conf_sub = p_conf.add_subparsers(dest="conformance_command", metavar="<subcommand>")
    sp = conf_sub.add_parser("compile", help="compile a Bend model to an ES module")
    sp.add_argument("--model", required=True)
    sp.add_argument("--out", required=True)
    sp.add_argument("--bend-cli", default=None, help="path to bend2/main.ts at the pinned commit")
    sp.add_argument("--bun", default=None)
    sp.set_defaults(func=conformance.cmd_compile)

    sp = conf_sub.add_parser("trace", help="compare compiled model output against a DUT cycle by cycle")
    sp.add_argument("--module", required=True)
    sp.add_argument("--cycles", type=int, default=24)
    sp.add_argument("--driver", default="tools/model_vectors.mjs")
    sp.add_argument("--node", default="node")
    sp.add_argument("--dut", choices=["stub", "verilator"], default="stub",
                    help="stub: Python reference; verilator: real RTL in the pinned image")
    sp.add_argument("--rtl", default=None, help="RTL for --dut verilator")
    sp.add_argument("--spec", default=str(conformance.DEFAULT_SPEC),
                    help="port manifest for the generated testbench (--dut verilator)")
    sp.add_argument("--plan", default=None,
                    help="stimulus plan JSON; per-input sequences live under \"stimulus\"")
    sp.add_argument("--image", default=conformance.DEFAULT_IMAGE, help="simulator image for --dut verilator")
    sp.add_argument("--docker", default="docker")
    sp.add_argument("--sim-timeout", type=int, default=900)
    sp.add_argument("--inject-offset", type=int, default=0, help="self-test: shift the DUT and expect detection")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=conformance.cmd_trace)

    p_serve = sub.add_parser("serve", help="expose tools as MCP or REST")
    p_serve.add_argument("--mcp", action="store_true")
    p_serve.add_argument("--rest", action="store_true")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.set_defaults(func=lambda _a: _todo("serve", "bend-mcp, hdl-mcp, policy-proxy transports", "Phase 2"))

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return EXIT_OK
    if not hasattr(args, "func"):
        parser.print_help()
        return EXIT_USAGE
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
