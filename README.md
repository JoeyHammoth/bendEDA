<!-- BANNER:START -->
<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/banner-dark.svg">
    <img alt="bendEDA: proof gates for agent-written hardware" src=".github/assets/banner-light.svg" width="100%">
  </picture>
</p>
<!-- BANNER:END -->

# bendEDA

An open, pre-registered study of whether Bend 2's laws-and-proofs workflow makes agent-written hardware designs more trustworthy — and whether it adds anything over a locked specification in standard formal tooling. The deliverable is a measured number, not a demo: how often an agent's own gates said "done" while a hidden oracle said "wrong".

<!-- BADGES:START -->
[![CI](https://img.shields.io/github/actions/workflow/status/JoeyHammoth/bendEDA/ci.yml?branch=main&style=flat-square&labelColor=0f1020&label=CI)](https://github.com/JoeyHammoth/bendEDA/actions/workflows/ci.yml)
[![Licence](https://img.shields.io/github/license/JoeyHammoth/bendEDA?style=flat-square&labelColor=0f1020&label=licence)](LICENSE)
[![Documentation](https://img.shields.io/badge/docs-online-8b7bff?style=flat-square&labelColor=0f1020)](https://joeyhammoth.github.io/bendEDA/)
[![Status](https://img.shields.io/badge/status-phase%200%20(bootstrap)-b8860b?style=flat-square&labelColor=0f1020)](https://github.com/JoeyHammoth/bendEDA/wiki/Phase-0-Plan)
[![Protocol](https://img.shields.io/badge/protocol-v0.4-46b8c8?style=flat-square&labelColor=0f1020)](bend2-agentic-eda-research-design.md)
<!-- BADGES:END -->

[Documentation](https://joeyhammoth.github.io/bendEDA/) · [Protocol (v0.4)](bend2-agentic-eda-research-design.md) · [Wiki](https://github.com/JoeyHammoth/bendEDA/wiki) · [Issues](https://github.com/JoeyHammoth/bendEDA/issues) · [Contributing](CONTRIBUTING.md)

<p align="center">
  <img alt="Terminal: bendeda --version prints 0.0.1, validate --all reports 5 schemas and 1 task package, and the test suite ends in OK with 17 skips" src=".github/assets/demo-quickstart.gif" width="720">
</p>

That is the real output of the three commands in [Quick start](#quick-start) on this commit, captured to `docs/demos/quickstart.txt` and drawn by `tools/make_demo.py` (still card) and `tools/make_demo_gif.py` (the GIF). The picture types itself out; the text it shows never changes. The 17 skips are the Docker-bound tests; they say why they skipped, and they are not counted as passes.

## What it measures

Agentic EDA is open-loop: an agent emits plausible RTL with no hard ground truth, and a proof of a weak specification is worse than no proof at all, because it *looks* like assurance. This programme treats the agent's own "done" claim as a classifier and measures how well the gates it can see predict what an independent, hidden oracle says is true.

| Arm | Visible gates | Isolates |
|---|---|---|
| **C0** | Agent-written simulation testbench | Baseline |
| **C1** | + agent-written SVA checked by SymbiYosys | Value of formal tooling |
| **C2** | + human-free *locked* SVA property pack (read-only) | Value of locking the spec |
| **C3** | + locked `LAWS.bend`, Bend reference model, conformance ladder | Value of the Bend 2 workflow |
| **C4** | C2 + C3 | Complementarity |

The confirmatory endpoints are **FAR** (false assurance rate) and **HFP** (hidden functional pass); ER, CPVS, TF, MKR, RBV and the rest are secondary and pre-specified in §10–11 of the protocol. A null result is a result: "locking helps, Bend adds nothing over SVA" is a publishable finding.

## Features

| | |
|---|---|
| **Conformance ladder** | Four measured rungs from a proved model to RTL properties, so the gap between them is a number rather than an assumption. |
| **Law lint (L001–L015)** | Witnesses, traceability, vacuity, provenance and the PEH escape-hatch list, with a rule that could not run reported as such. |
| **Mutation pressure** | `law mutate` attributes each killed mutant to the law that killed it (LA3), so a blind-spot law set cannot look strong. |
| **Sealed oracle** | Deterministic archive plus a Merkle commitment; verification names the component that changed, and no plaintext is ever written. |
| **Checker canary suite** | 32 negative and 4 positive controls. One false accept blocks the Bend arms rather than being averaged away. |
| **No human law authors** | Every artifact in the specification path is written by a separately scoped agent, with independence enforced by mounts, hashes and provenance. |

## Quick start

Python 3.12 or newer, and nothing else to get the harness running.

```bash
git clone https://github.com/JoeyHammoth/bendEDA
cd bendEDA
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

```bash
bendeda --version        # → bendeda 0.0.1
bendeda validate --all   # schemas and task packages
python -m unittest discover -s tests
```

The suite ends in `OK`. Tests that need the pinned Bend compiler or the OSS CAD Suite image are **skipped with a recorded reason** when the image is absent — never silently reported as passing. `.devcontainer/devcontainer.json` runs the same install and the same suite, so the block above is the manual equivalent rather than a second, divergent path.

> [!NOTE]
> Commands that are not implemented yet print what they will do and exit `3`. Nothing silently pretends to work — that is the subject of the study, so the harness follows its own rule.

Next: [Your first gate](docs/tutorials/first-gate.md) for a gate that passes and one that fails in ten minutes, with no Docker or Bend install; [Running the CLI](docs/wiki/Running-the-CLI.md) for install variants, exit codes and the vector path; [CONTRIBUTING.md](CONTRIBUTING.md) for the shorter contributor path.

## How it works

Bend has no hardware semantics, so a proof about a model says nothing about Verilog until the two are linked. The ladder makes that link explicit and measures its weakest rung.

```mermaid
flowchart LR
  spec[spec.md] --> laws[LAWS.bend]
  laws -->|proved by bend| model[model.bend]
  laws -->|proved again, other family| ref[PROOF_ref.bend]
  model -->|L1 trace / L2 exhaustive| sv[ref_model.sv + SVA]
  sv -->|L3 BMC, k-induction, PDR| rtl[RTL]
  oracle[(sealed oracle)] -.scores.-> run[run bundle]
  rtl -.visible gates.-> run
```

The arrow from `LAWS.bend` to RTL is not one step but four, and each is a separate gate with its own failure mode: a trace mismatch, a parameter range that is not exhaustive, a translation that changed the meaning of a law. Deeper material: [protocol §3](bend2-agentic-eda-research-design.md), [wiki: Repository map](docs/wiki/Repository-Map.md), [the ladder on the docs site](https://joeyhammoth.github.io/bendEDA/#ladder).

## The CLI

Every command below exists in the package. "Working" means it does something; "planned" means it exits `3` and names the phase that implements it.

| Command | Does | State |
|---|---|---|
| `bendeda init [path]` | Scaffold an experiment or task repository | working |
| `bendeda task new <name> --tier B` | Create a task package skeleton | working |
| `bendeda validate --all` | Validate the shipped schemas and every task package | working |
| `bendeda law lint <task-dir>` | Apply L001–L015; exit 3 if no package was linted | working |
| `bendeda law mutate <task-dir>` | Mutate the model; 20 mutants and 0.9 kill rate by default (LA3) | working |
| `bendeda law translate ... --to sva` | Translate laws to SVA and emit a TF plan | planned |
| `bendeda law provenance <task>` | Verify the authoring chain (Appendix J.4) | planned |
| `bendeda tf run <task>` | Compute translation fidelity over random and mutated traces | planned |
| `bendeda canary` | Checker negative-control suite: 32 controls, one false accept blocks the Bend arms | working |
| `bendeda gate run <name> --artifacts <dir>` | Run one gate standalone | planned |
| `bendeda gate calibrate --corpus <dir>` | Gate sensitivity and specificity over a corpus (LA4) | working |
| `bendeda conformance compile` | Compile a Bend model to an ES module at the pinned compiler commit | working |
| `bendeda conformance trace` | Compare model traces with a DUT, and name a value mismatch or a one-cycle offset | working |
| `bendeda runner plan\|up\|check\|classify\|exec\|down` | Plan, start, inspect and tear down the agent sandbox | working |
| `bendeda proxy serve\|decide` | Deny-by-default egress proxy, and one decision without a server | working |
| `bendeda run <experiment.yaml>` | Execute a run matrix within budgets | planned |
| `bendeda replay <run_id>` | Re-decide a run's tool log from the record | planned |
| `bendeda rf` | Re-run an arm against its recorded results and compare the outcome | planned |
| `bendeda score --bundle <dir>` | Compute S, V and O for a recorded run | planned |
| `bendeda oracle seal <dir> --recipient <key>` | Deterministic archive plus a Merkle commitment; never writes plaintext | working |
| `bendeda oracle verify-commitment <dir>` | Recompute the root without a key; names the changed component | working |
| `bendeda oracle record` | Record the scoring host's per-component result into a bundle | planned |
| `bendeda oracle score <run_dir>` | Hidden scoring (scoring host only) | planned |
| `bendeda report <experiment>` | Tables, plots, results bundle | planned |
| `bendeda bundle verify <dir>` | Re-check a proof-carrying design bundle | planned |
| `bendeda serve [--mcp\|--rest]` | Expose the tools to an agent over MCP or REST | planned |

The docs site carries [the same table, filterable](https://joeyhammoth.github.io/bendEDA/#cli), and `docs/README.md` records which surfaces to update when a command changes.

The three Node tools that drive compiled Bend models, evaluate TF judge modules and check the site layout are also published on npm as `@bendeda/model-vectors`, `@bendeda/law-eval` and `@bendeda/check-layout`; see [npm/README.md](npm/README.md).

## Compatibility

| Runtime | Supported | Notes |
|---|---|---|
| Python | 3.12, 3.13 (CI matrix) | `requires-python = ">=3.12"` |
| OS | Linux, macOS, Windows | The harness itself; Bend and the EDA suite run in Linux containers either way. |
| Containers | Docker, optional | Needed for the Bend compiler, formal proofs and the EDA gates; their tests skip with a reason when it is unavailable. |
| Network | Not needed after install | The pinned compiler sources are fetched and digest-verified; archive and image builds are checked offline. |
| GPU | Not used | RTL, simulation, formal and synthesis reports only. |

## Authorship model

There is **no human author for the Bend 2 laws** in this project. Every artifact in the specification path — model, laws, abstraction map, reference proofs, parity pack and oracle — is written by a separately scoped agent under Freebuff control, with separation of duties enforced by read-only mounts, hash locks and per-artifact provenance rather than by human review. Humans act only as release approvers and incident adjudicators.

The one thing this must not become is one model grading its own homework, which is why the protocol names the threat and measures it: cross-family authoring, mutation pressure, an adversarial auditor, a same-family ablation (A7) and LAW-FAR as a moderator. The full policy is [Appendix J](bend2-agentic-eda-research-design.md#appendix-j-agent-authored-laws-the-no-human-author-amendment-v04-normative); [Agent roles](docs/wiki/Agent-Roles.md) is the practical view.

## Status

| Phase | Weeks | State |
|---|---|---|
| 0 — environment, feasibility, checker validation | 1–2 | **in progress** |
| 1 — tasks, laws, oracles | 2–5 | not started |
| 2 — harness and tool layer | 3–6 | not started |
| 3 — pilot and protocol freeze | 6–7 | not started |
| 4–7 — main run, tracks B–D, analysis, release | 8–14 | not started |

Phase 0's open items are the offline image builds and digest recording ([#6](https://github.com/JoeyHammoth/bendEDA/issues/6)) and the self-hosted tools runner ([#12](https://github.com/JoeyHammoth/bendEDA/issues/12)). The first task package, `tasks/seq/B1_fifo`, is a **draft**: its laws are proved, and its oracle, independent reference proofs, C2 parity and lock are open. The protocol is frozen only at the signed `prereg-v1` tag; before then everything is a draft and changes are reviewable as diffs.

## Contributing

The most useful contribution is a defect in the protocol: a law that admits a bad design, an assumption that excludes legal behaviour, an oracle that misses a plausible bug. [`good first issue`](https://github.com/JoeyHammoth/bendEDA/labels/good%20first%20issue) and [`help wanted`](https://github.com/JoeyHammoth/bendEDA/labels/help%20wanted) name the files, the command that proves the change and what is out of scope.

[CONTRIBUTING.md](CONTRIBUTING.md) covers contribution types, development setup, DCO sign-off and the law-authoring gates a task must pass. Run `python -m unittest discover -s tests` before opening a pull request. Coding agents start from [AGENTS.md](AGENTS.md), which lists the commands, the boundaries and the definition of done.

## Support, security, governance, citation

- [SUPPORT.md](SUPPORT.md) — where to ask a question, and what to include.
- [Wiki: FAQ](docs/wiki/FAQ.md) — the objections we keep hearing, answered by the protocol.
- [SECURITY.md](SECURITY.md) — private reporting for sandbox escapes and harness defects.
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) — Contributor Covenant 2.1.
- [GOVERNANCE.md](GOVERNANCE.md) — who decides what, including the agent-role groups in `CODEOWNERS`.
- [CITATION.cff](CITATION.cff) — cite the protocol, not the repository.

## Licence

Code is [Apache-2.0](LICENSE); documents and task data are [CC BY 4.0](LICENSES/CC-BY-4.0.txt). Third-party tools are never vendored; see [THIRD_PARTY.md](THIRD_PARTY.md). Site icons are by [Icons8](https://icons8.com) and are credited in [`site/README.md`](site/README.md).
