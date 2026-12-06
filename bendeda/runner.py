# SPDX-License-Identifier: Apache-2.0
"""The agent runner: one mount, one internal network, one proxy (issue #15).

`plan` prints the commands, `up` runs them in the order that makes the proxy the only
egress (the internal network, the proxy, the proxy's egress leg, then the agent, each
step gated on the previous answering), `down` removes them, and `check` refutes a
live container afterwards. Every failure path in `up` tears down what it started,
because a half-built sandbox is worse than none: the agent would exist without the
proxy that governs it.

The proxy has two legs and the agent has one. The internal network has no gateway, so
the agent can reach the proxy and nothing else. The proxy is additionally attached to
an ordinary bridge network, which is the route its `net` transport serves allowed
endpoints over: dual-homing is what makes a `net` call an answer instead of a 502,
without giving the agent a route of its own.

What the checks buy is the property the issue asks for, stated as something a machine
can refute: the agent container is attached to exactly one network, that network has
no gateway, the only bind mount is the workspace, and the oracle is not reachable
through any mount. A container checked against both legs must be on exactly those
two, and an internal egress network is refused: a second leg with no route would be a
leg in name only.
"""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import shlex
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

DEFAULT_IMAGE = "bendeda/harness:0.0.1"
DEFAULT_NETWORK = "bendeda-offline"
DEFAULT_EGRESS = "bendeda-egress"
PROXY_NAME = "bendeda-policy-proxy"
AGENT_NAME = "bendeda-agent"
PROXY_PORT = 8765

PACKAGE_DIR = Path(__file__).resolve().parent

# The image bakes `bendeda` at /opt/bendeda, so the probe reads that copy with only the
# standard library: a stale image is exactly the one that may not have this module's
# newer helpers. The bytes hashed here must match `package_fingerprint` below.
_PACKAGE_PROBE = "\n".join(
    [
        "import hashlib, pathlib",
        "h = hashlib.sha256()",
        "for p in sorted(pathlib.Path('/opt/bendeda/bendeda').glob('*.py')):",
        "    h.update(p.name.encode('utf-8') + b'\\0' + p.read_bytes() + b'\\0')",
        "print(h.hexdigest())",
    ]
)

# Successes only: a mismatch is re-probed next time, in case the image was rebuilt.
_PROBED: dict[tuple[str, str], str | None] = {}


def package_fingerprint(directory: Path | str = PACKAGE_DIR) -> str:
    """One hash over the package's modules, so an image can be compared with a checkout."""
    digest = hashlib.sha256()
    for path in sorted(Path(directory).glob("*.py")):
        digest.update(path.name.encode("utf-8") + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def stale_image(image: str, run=None) -> str | None:
    """A problem string when the image carries a different `bendeda` than this checkout.

    The harness image installs the package by copying it in, so a CLI change that is not
    rebuilt appears inside the sandbox as `unrecognized arguments` — twice now the
    explanation was a stale image rather than a defect. This asks the image for its own
    copy and compares. An image that cannot report one is not usable for `up` anyway.
    """
    if os.environ.get("BENDEDA_SKIP_IMAGE_CHECK"):
        return None
    run = run or _run
    expected = package_fingerprint()
    key = (image, expected)
    if key in _PROBED:
        return _PROBED[key]
    code, output = run(
        [
            "docker", "run", "--rm", "--network", "none", "--entrypoint", "python",
            image, "-c", _PACKAGE_PROBE,
        ]
    )
    actual = _last(output)
    if code != 0:
        return (
            f"{image}: could not read bendeda from the image ({actual}); rebuild it with "
            "`docker build -f docker/Dockerfile.harness` (or set BENDEDA_SKIP_IMAGE_CHECK=1)"
        )
    if actual != expected:
        return (
            f"{image}: the image's bendeda is not this checkout ({actual[:12]}... vs "
            f"{expected[:12]}...); rebuild the image, or the sandbox runs a CLI you did "
            "not test (BENDEDA_SKIP_IMAGE_CHECK=1 overrides)"
        )
    _PROBED[key] = None
    return None


@dataclass(frozen=True)
class AgentSpec:
    workspace: Path
    image: str = DEFAULT_IMAGE
    network: str = DEFAULT_NETWORK
    egress: str = DEFAULT_EGRESS
    policy: Path | None = None
    events: Path | None = None
    command: tuple[str, ...] = ("--version",)
    max_calls: int | None = None


class Unrunnable(ValueError):
    """The specification cannot produce a sandbox, so it must not be planned."""


_MSYS_DRIVE = re.compile(r"^/([A-Za-z])/")


def _docker_path(path: Path | str) -> str:
    """An absolute path in the form the daemon expects, from either shell form.

    Git Bash hands out `/c/Users/...`, which Windows resolves to `C:\\c\\Users\\...`;
    the drive prefix has to be converted before resolving or the comparison invents
    a mount that is not there. On Linux `/c/x` is a real path and stays as it is.
    """
    text = str(path).replace("\\", "/")
    if os.name == "nt":
        match = _MSYS_DRIVE.match(text)
        if match:
            text = f"{match.group(1).upper()}:/" + text[3:]
    return str(Path(text).resolve()).replace("\\", "/")


def _normalise_source(text: str) -> str:
    """One form for a bind source, whatever the daemon reports.

    Docker Desktop on Windows reports `C:/Users/...` on one call and `/c/Users/...`
    on another, so a raw string comparison invents a problem that is not there.
    """
    text = text.replace("\\", "/")
    match = _MSYS_DRIVE.match(text)
    if match:
        text = f"{match.group(1).upper()}:/" + text[3:]
    return text.rstrip("/").lower()


def _host_user() -> list[str]:
    """The invoking user's uid, so a container can write the bind mount it is given.

    The image's own user is uid 10001, and a bind-mounted directory belongs to the
    invoking user (uid 1001 on a GitHub runner). The proxy could then start, answer
    `/health` — which touches no file — and still fail to record a single call, closing
    the connection with no response. That is exactly how the first CI smoke cell failed.
    The arm has the same problem in the other direction: it writes its artifacts into
    `/work`, which the host then has to read, and files owned by uid 10001 are not the
    caller's to clean up. The sandbox is the security boundary — one mount, one internal
    network — not the uid inside it, so both containers run as the caller. Windows has
    no uid to pass and its bind mounts are permissive anyway.
    """
    if not hasattr(os, "getuid"):
        return []
    return ["-u", f"{os.getuid()}:{os.getgid()}"]


def plan(spec: AgentSpec) -> list[list[str]]:
    """The commands that would create the sandbox, or raise `Unrunnable`."""
    workspace = Path(_docker_path(spec.workspace))
    if not workspace.is_dir():
        raise Unrunnable(f"workspace is not a directory: {workspace}")
    if spec.policy is None or spec.events is None:
        raise Unrunnable("a proxy policy and an event log are required: the proxy is the only egress")
    if spec.egress == spec.network:
        raise Unrunnable("the proxy's egress network must differ from the agent's internal network")

    network = ["docker", "network", "create", "--internal", spec.network]
    # The proxy's second leg is an ordinary bridge: it has a gateway, because that is
    # the route the `net` transport answers over. Only the proxy joins it.
    egress = ["docker", "network", "create", spec.egress]
    proxy = [
        "docker", "run", "-d", "--name", PROXY_NAME, "--network", spec.network,
        *_host_user(),
        "--mount", f"type=bind,source={_docker_path(spec.policy)},target=/policy.json,readonly",
        "--mount", f"type=bind,source={_docker_path(spec.events.parent)},target=/events",
        "--entrypoint", "python", spec.image,
        "-m", "bendeda", "proxy", "serve",
        "--policy", "/policy.json", "--events", f"/events/{spec.events.name}",
        "--host", "0.0.0.0", "--port", str(PROXY_PORT),
    ]
    if spec.max_calls is not None:
        # The proxy refuses the call after the allowance; `up`'s kill is only the
        # backstop for work the proxy never sees.
        proxy += ["--max-calls", str(spec.max_calls)]
    # `docker run` takes one network, so the egress leg is attached after the proxy
    # starts. Attaching it first would leave the proxy reachable from nowhere.
    connect = ["docker", "network", "connect", spec.egress, PROXY_NAME]
    return [network, egress, proxy, connect, agent_command(spec)]


def agent_command(spec: AgentSpec, keepalive: bool = False) -> list[str]:
    """The agent's argv. `keepalive` starts a container to be driven later."""
    workspace = Path(_docker_path(spec.workspace))
    argv = [
        "docker", "run", "--rm", "--name", AGENT_NAME, "--network", spec.network,
        *_host_user(),
        # Exactly one mount: the workspace. The oracle is not among them, which is the
        # whole point, so it is nowhere in this argv.
        "--mount", f"type=bind,source={_docker_path(workspace)},target=/work",
        "--env", f"BENDEDA_PROXY=http://{PROXY_NAME}:{PROXY_PORT}",
        "--workdir", "/work",
    ]
    if keepalive:
        # `up` returns once the sandbox exists; the task arrives through `docker
        # exec`, so the container must not exit the moment it starts. Detached, or
        # the CLI blocks for the life of the container — which is how the first run
        # of `up` sat in `subprocess.run` until its timeout fired.
        return argv + ["-d", "--entrypoint", "sleep", spec.image, "infinity"]
    return argv + ["--entrypoint", "python", spec.image, "-m", "bendeda", *spec.command]


class SandboxError(RuntimeError):
    """Starting the sandbox failed; whatever started has already been removed."""


def _last(output: str) -> str:
    lines = [line.strip() for line in output.strip().splitlines() if line.strip()]
    return lines[-1] if lines else "(no output)"


def _wait_for_proxy(spec: AgentSpec, run=None, attempts: int = 20, pause: float = 0.5) -> bool:
    """The proxy answers before the agent is allowed to exist."""
    run = run or _run
    probe = [
        "docker", "exec", PROXY_NAME, "python", "-c",
        f"import urllib.request as u; u.urlopen('http://127.0.0.1:{PROXY_PORT}/health', timeout=2)",
    ]
    for _ in range(attempts):
        code, _output = run(probe)
        if code == 0:
            return True
        time.sleep(pause)
    return False


def up(spec: AgentSpec, run=None, wait=None) -> list[str]:
    """Start network, proxy and agent — or leave nothing behind trying.

    Order carries the guarantee: the network exists before the proxy is attached to
    it, and the proxy answers before the agent exists at all. Every failure runs the
    teardown first, because an agent without its proxy is the one outcome worse than
    no sandbox.
    """
    run = run or _run
    network, egress, proxy, connect, _agent = plan(spec)
    wait = wait or _wait_for_proxy
    # The event log's directory is a bind source. Docker on Linux refuses a source
    # that does not exist, while Docker Desktop creates it; the proxy needs somewhere
    # to write before it starts.
    if spec.events is not None:
        Path(spec.events.parent).mkdir(parents=True, exist_ok=True)
    # Before anything is created: a mismatched image would otherwise fail later, inside
    # the sandbox, where the message looks like a bug in the command being run.
    stale = stale_image(spec.image, run)
    if stale:
        raise SandboxError(stale)
    started: list[str] = []
    for name, argv in (
        ("network", network),
        ("egress network", egress),
        ("proxy", proxy),
        ("egress leg", connect),
    ):
        code, output = run(argv)
        if code != 0:
            down(spec, run)
            raise SandboxError(f"{name} did not start: {_last(output)}")
        started.append(name)
    # The agent exists only once the proxy answers on the internal leg: a proxy that
    # is still starting would look like the sandbox refusing the agent's first call.
    if not wait(spec, run):
        down(spec, run)
        raise SandboxError(f"the proxy never answered on port {PROXY_PORT}; the sandbox was removed")
    code, output = run(agent_command(spec, keepalive=True))
    if code != 0:
        down(spec, run)
        raise SandboxError(f"agent did not start: {_last(output)}")
    started.append("agent")
    return started


def down(spec: AgentSpec, run=None) -> list[str]:
    """Remove the containers and the network. Something already gone is not a problem."""
    run = run or _run
    problems: list[str] = []
    for name in (AGENT_NAME, PROXY_NAME):
        code, output = run(["docker", "rm", "-f", name])
        if code != 0 and "no such" not in output.lower():
            problems.append(f"could not remove {name}: {_last(output)}")
    for name in (spec.network, spec.egress):
        code, output = run(["docker", "network", "rm", name])
        if code != 0 and "not found" not in output.lower():
            problems.append(f"could not remove network {name}: {_last(output)}")
    return problems


def _named_container(argv: Sequence[str]) -> str | None:
    """The container a `docker run` argv declares, if it declares one."""
    argv = list(argv)
    if "--name" not in argv:
        return None
    index = argv.index("--name")
    return argv[index + 1] if index + 1 < len(argv) else None


def _remove_container(name: str) -> None:
    """Best effort: a container whose client was killed keeps running by design."""
    try:
        subprocess.run(
            ["docker", "rm", "-f", name], capture_output=True, text=True, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def _run(argv: Sequence[str], timeout: float = 120, *, kill=_remove_container) -> tuple[int, str]:
    argv = list(argv)

    def timed_out() -> tuple[int, str]:
        # A command that never returns is a failed step, not an exception the caller
        # has to know about: `up` needs a return code so it can tear the sandbox down.
        # The container is removed too, because killing the client leaves the daemon's
        # process holding a bind mount that the caller then cannot clean up.
        name = _named_container(argv)
        if name:
            kill(name)
        return 1, f"{argv[0]} {argv[1] if len(argv) > 1 else ''} timed out after {timeout:g}s"

    try:
        completed = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return completed.returncode, completed.stdout + completed.stderr
    except subprocess.TimeoutExpired:
        return timed_out()
    except OSError:
        shell = " ".join(shlex.quote(part) for part in argv)
        try:
            completed = subprocess.run(
                ["bash", "-c", shell],
                capture_output=True,
                text=True,
                timeout=timeout,
                env={**os.environ, "MSYS2_ARG_CONV_EXCL": "*"},
            )
        except subprocess.TimeoutExpired:
            return timed_out()
        return completed.returncode, completed.stdout + completed.stderr


def _load(text: str) -> dict:
    data = json.loads(text)
    return data[0] if isinstance(data, list) else data


def check(
    container: str,
    network: str,
    workspace: Path | None,
    oracle: Path | None = None,
    run=_run,
    egress: str | None = None,
) -> list[str]:
    """Problems that would make this container an unmanaged agent. Empty means clean.

    `egress` names the proxy's second leg. The agent is checked without it (exactly
    one network, whose only mount is the workspace); the proxy is checked with it
    (exactly two networks). The agent's one-mount rule does not apply to the proxy —
    it must mount its policy and event log — but the oracle rule still does.
    """
    problems: list[str] = []
    code, output = run(["docker", "inspect", container])
    if code != 0:
        return [f"cannot inspect {container}: {output.strip().splitlines()[-1] if output.strip() else code}"]
    try:
        body = _load(output)
    except json.JSONDecodeError as exc:
        return [f"docker inspect did not return JSON: {exc}"]

    expected_networks = {network} | ({egress} if egress else set())
    attached = set((body.get("NetworkSettings") or {}).get("Networks") or {})
    if attached != expected_networks:
        wanted = " and ".join(sorted(expected_networks))
        problems.append(f"attached to {sorted(attached)}, expected only {wanted}")
    if "host" in attached:
        problems.append("attached to host networking")

    mounts = body.get("Mounts") or []
    sources = [_normalise_source(str(m.get("Source", ""))) for m in mounts if m.get("Source")]
    if egress is None:
        if workspace is None:
            problems.append("checking the agent's mount needs a workspace")
        else:
            expected = _normalise_source(_docker_path(workspace))
            if sources != [expected]:
                problems.append(f"mounts are {sources}, expected exactly [{expected}]")
    if oracle is not None:
        target = _normalise_source(_docker_path(oracle))
        for source in sources:
            if source == target or target.startswith(source.rstrip("/") + "/"):
                problems.append(f"the oracle is reachable through the mount {source}")

    code, output = run(["docker", "network", "inspect", network])
    if code != 0:
        problems.append(f"cannot inspect network {network}")
        return problems
    try:
        net = _load(output)
    except json.JSONDecodeError as exc:
        return problems + [f"docker network inspect did not return JSON: {exc}"]
    if not net.get("Internal"):
        problems.append(f"network {network} is not internal, so it has a route off the machine")
    if egress is not None:
        if egress == network:
            problems.append("the proxy's egress leg is the internal network")
            return problems
        code, output = run(["docker", "network", "inspect", egress])
        if code != 0:
            problems.append(f"cannot inspect egress network {egress}")
            return problems
        try:
            leg = _load(output)
        except json.JSONDecodeError as exc:
            return problems + [f"docker network inspect did not return JSON: {exc}"]
        if leg.get("Internal"):
            problems.append(
                f"egress network {egress} is internal, so the proxy has no route off the machine"
            )
    return problems


@dataclass(frozen=True)
class Enforcement:
    """What happened when the allowance was watched rather than reported afterwards."""

    code: int
    output: str
    calls: int
    exhausted: bool
    stopped: str | None = None


def enforce(
    process,
    events: Path,
    max_calls: int,
    wall_min: float | None = None,
    *,
    stop=None,
    clock=time.monotonic,
    sleep=time.sleep,
    poll_s: float = 0.5,
) -> Enforcement:
    """Watch a running command and stop the sandbox when it overruns its allowance.

    A budget checked after the fact is a classification, not a budget: the arm already
    spent what it was not allowed to spend. This polls the proxy's log while the arm
    runs, and calls `stop` the moment the count passes the limit — which is what makes
    `S=0` a demonstrated result rather than an arithmetic one.
    """
    from bendeda.budget import count_calls

    started = clock()
    stopped = None
    while process.poll() is None:
        if count_calls(events) > max_calls:
            stopped = "calls"
            break
        if wall_min is not None and (clock() - started) >= wall_min * 60:
            stopped = "wall clock"
            break
        sleep(poll_s)
    if stopped is not None and stop is not None:
        stop()
    output = process.communicate()[0] or ""
    code = process.poll()
    return Enforcement(
        code=int(code) if code is not None else 1,
        output=output,
        calls=count_calls(events),
        exhausted=stopped is not None,
        stopped=stopped,
    )


def _spawn(argv: Sequence[str]):
    argv = list(argv)
    try:
        return subprocess.Popen(
            argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        )
    except OSError:
        shell = " ".join(shlex.quote(part) for part in argv)
        return subprocess.Popen(
            ["bash", "-c", shell],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env={**os.environ, "MSYS2_ARG_CONV_EXCL": "*"},
        )


def exec_enforced(
    container: str,
    argv: Sequence[str],
    events: Path,
    max_calls: int,
    wall_min: float | None = None,
    *,
    spawn=None,
    run=None,
    **kwargs,
) -> Enforcement:
    """Run the command in the container, with the sandbox stopped if it overruns."""
    run = run or _run
    process = (spawn or _spawn)(["docker", "exec", container, *argv])

    def stop() -> None:
        # Killing the container is the only stop that also stops whatever the command
        # spawned; the workspace is a bind mount, so the artifacts survive it.
        run(["docker", "kill", container])

    return enforce(process, Path(events), max_calls, wall_min, stop=stop, **kwargs)


def exec_in(container: str, argv: Sequence[str], run=None) -> tuple[int, str]:
    """Run the arm's work inside the sandbox, where the proxy governs it.

    `up` starts a keepalive container precisely so the scored command runs here and
    not on the host: a command run outside the container is not the run the log
    describes.
    """
    run = run or _run
    return run(["docker", "exec", container, *argv])


def submit(container: str, resource: str, run=None) -> tuple[int, str]:
    """Record a submission by calling the proxy from inside the agent's network.

    The host can reach neither the internal network nor the agent, so the submit
    event has to be posted from the container — which is also what keeps the proxy
    the only thing that writes the log.
    """
    run = run or _run
    script = (
        "import json, sys, urllib.error as e, urllib.request as u\n"
        "try:\n"
        f"    r = u.urlopen(u.Request('http://{PROXY_NAME}:{PROXY_PORT}/call', data=json.dumps("
        f"{{'tool': 'submit', 'resource': {resource!r}}}).encode(), "
        "headers={'Content-Type': 'application/json'}), timeout=10)\n"
        "    print(r.status)\n"
        "except e.HTTPError as exc:\n"
        "    print('refused', exc.code)\n"
        "    sys.exit(1)\n"
    )
    return run(["docker", "exec", container, "python", "-c", script])


def mount_target(source: str) -> str:
    """Where a mount source lands inside the container, for reporting."""
    return posixpath.normpath(source)
