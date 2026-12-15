# bendEDA wiki

Living project notes. The **design document is the source of truth** for the protocol; this wiki is where the plan, the decisions and the running log live between releases. The [documentation site](https://joeyhammoth.github.io/bendEDA/) is the place to send someone who wants to *use* the harness; this wiki is for the reasoning behind it.

> **State as of 2026-12-14.** Phase 0 (bootstrap) is done except the offline image builds and digest recording ([#6](https://github.com/JoeyHammoth/bendEDA/issues/6)) and the self-hosted tools runner ([#12](https://github.com/JoeyHammoth/bendEDA/issues/12)). The first task package, `tasks/seq/B1_fifo`, is a **draft**: its 24 laws are proved, and its oracle, independent reference proofs, C2 parity and lock are open. Nothing is frozen: the protocol freezes only at the signed `prereg-v1` tag, so every page here describes a draft.

## Start here

| Page | What it answers | Read it when |
|---|---|---|
| [Phase-0-Plan](Phase-0-Plan) | What has to be true before any experiment can run, and what is already true | you want the current gate list |
| [Decision-Log](Decision-Log) | Every dated decision, including the ones that were wrong | something looks arbitrary |
| [Agent-Roles](Agent-Roles) | Who authors what when no human writes the laws | you are reviewing the authoring model |
| [Metrics-Cheat-Sheet](Metrics-Cheat-Sheet) | The endpoints in one screen, with the trap in each | you are about to quote a number |
| [Running-the-CLI](Running-the-CLI) | Install, verify, and what "exit 3" means | you have cloned the repository |
| [Contamination-Controls](Contamination-Controls) | How a public repository keeps a hidden oracle hidden | you are auditing the seal |
| [Repository-Map](Repository-Map) | Where a thing lives, and why the layout is shaped that way | you are looking for the file that owns a fact |
| [FAQ](FAQ) | The objections we keep hearing, answered with the actual protocol | you have a sharp objection |

## The one-paragraph version

Agent-written hardware designs look plausible without being correct, and formal verification only helps if the *specification* is faithful — a valid proof of a weak law is worse than no proof, because it looks like assurance. This programme compares five arms that separate formal tooling (C1), spec locking (C2) and the Bend 2 workflow (C3/C4), scores every run against a hidden oracle, and reports false assurance rather than success stories. The unusual part: **no human authors the Bend 2 laws**. Law, model, reference-proof, parity and oracle artifacts are written by separately scoped agents under Freebuff control, with independence enforced by sandboxes, hash locks and provenance records rather than by human review.

## How to use this wiki

- **Looking for a fact?** Use the design document. The wiki never claims to describe how things *are*; it records what was decided and when.
- **Looking for the current plan?** [Phase-0-Plan](Phase-0-Plan).
- **Wondering why something is weird?** [Decision-Log](Decision-Log) usually has the entry.
- **Want to run something?** Start with [Running-the-CLI](Running-the-CLI), then the [docs site](https://joeyhammoth.github.io/bendEDA/).
- **Want to help?** Issues labelled `ready-for-agent` are self-contained; the [Contributing guide](https://github.com/JoeyHammoth/bendEDA/blob/main/CONTRIBUTING.md) explains the gates.

> [!NOTE]
> This wiki is authored in [`docs/wiki/`](https://github.com/JoeyHammoth/bendEDA/tree/main/docs/wiki) and reviewed like code. A page here is a dated note, not a specification: where it disagrees with the design document, the document wins and the page is the bug.

## Links

- [Repository](https://github.com/JoeyHammoth/bendEDA)
- [Documentation site](https://joeyhammoth.github.io/bendEDA/)
- [Issues](https://github.com/JoeyHammoth/bendEDA/issues)
- [Design document (v0.4)](https://github.com/JoeyHammoth/bendEDA/blob/main/bend2-agentic-eda-research-design.md)
