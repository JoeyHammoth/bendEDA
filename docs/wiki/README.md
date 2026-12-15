# Wiki source

The GitHub wiki is the project's living log: the phase plan, the decision history,
and the answers to objections we keep hearing. Its source lives here so that a
decision can be reviewed like code, and so a wiki outage does not lose the history.

**Read it rendered:** <https://github.com/JoeyHammoth/bendEDA/wiki>

## Files

Each page opens with a one-sentence purpose and a link to the source that decides
the question. Page names are `Title-Case-With-Hyphens`; `_Sidebar.md` and
`_Footer.md` are the wiki chrome and are grouped by reader need, not by history.

| File | Page |
|---|---|
| `Home.md` | landing page: one-screen map and the current state |
| `Phase-0-Plan.md` | what has to be true before the first task is authored |
| `Decision-Log.md` | dated decisions, including reversals |
| `Agent-Roles.md` | who authors what when no human writes the laws |
| `Metrics-Cheat-Sheet.md` | endpoints, formulas, and the trap in each |
| `Running-the-CLI.md` | install, verify, exit codes |
| `Contamination-Controls.md` | sealed oracle and public-repository hygiene |
| `Repository-Map.md` | where a thing lives and why |
| `FAQ.md` | recurring objections, answered by the protocol |
| `_Sidebar.md`, `_Footer.md` | wiki chrome |

## Editing rules

1. **Write history, not the present.** Date claims and cite the commit or tag they
   were true at. "Currently" ages badly; "as of `abc1234`" does not.
2. **Do not duplicate the protocol.** Link to the design document. If a wiki page
   and the document disagree, the document wins and the page is a bug.
3. **Record reversals.** A decision that changed keeps its old entry with a
   superseded marker. A log that only shows the final answer is not a log.
4. **No oracle content, no credentials, no unreviewed result numbers.**

## Syncing to GitHub

The wiki is a separate repository, so a change here is not published until it is
pushed there. `.github/workflows/wiki-sync.yml` does that from a `workflow_dispatch`
run, so the wiki is only updated deliberately:

1. Merge the pull request that changes `docs/wiki/`.
2. Run **Actions → wiki sync → Run workflow** on `main`.

It needs no secret. The wiki is a git remote under this repository, so the job's own
token can push to it once the job is granted `contents: write`, which the workflow
does. If a run is ever refused by the built-in token, set a repository secret
`WIKI_TOKEN` — a classic personal access token with `repo` scope — and the workflow
prefers it. It stays manual because publishing should be a decision: an automatic
run would publish every edit to `docs/wiki/` the moment it landed.

It fails with a message rather than skipping when no token is available, because a
job that did not run has not succeeded.

The first page must exist before the wiki repository can be cloned; if the clone
fails with "repository not found", create any page once in the GitHub UI and the
repository appears. Everything after that is a normal push, and the workflow uses
`rsync --delete`, so delete a page here *and* it disappears there.

Manual equivalent:

```bash
git clone https://github.com/JoeyHammoth/bendEDA.wiki.git /tmp/bendeda-wiki
rsync -a --delete --exclude '.git' docs/wiki/ /tmp/bendeda-wiki/
cd /tmp/bendeda-wiki && git add -A && git commit -s -m "docs: sync wiki from docs/wiki" && git push
```
