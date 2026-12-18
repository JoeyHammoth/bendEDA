# Decision log

> **Canonical source:** the [protocol](https://github.com/JoeyHammoth/bendEDA/blob/main/bend2-agentic-eda-research-design.md) for what is normative, and [Phase-0-Plan](Phase-0-Plan) for what is currently gated. This log records decisions and reversals; it does not describe the present.

Newest first. Every entry says what was decided, what it costs, and where the authoritative text lives. Decisions that were later reversed stay in the log with a superseded marker — the log is history, not a description of the present.

---

## 2026-12-18 - the Node tools are published as @bendeda npm packages

**Decided:** `tools/model_vectors.mjs`, `tools/law_eval.mjs` and
`tools/check_layout.mjs` now import CLI implementations that ship as
`@bendeda/model-vectors`, `@bendeda/law-eval` and `@bendeda/check-layout`
under the `bendeda` npm org. `.github/workflows/npm-publish.yml` runs the tests
and publishes any version not yet on the registry, on a published release or a
manual dispatch, using the repository secret `NPM_TOKEN`. `check_layout` gains
`--site <dir>` so it works outside this checkout.

**Why:** the drivers for compiled Bend models and TF judge modules worked only
inside a clone; a versioned CLI on the registry is usable without the
repository, and the publish step is now tested and repeatable rather than manual.

**Cost:** each tool has a repository shim in `tools/` beside its package under
`npm/`; `tests/test_npm_packages.py` keeps the metadata and versions aligned
with `pyproject.toml`. A published version cannot be overwritten, so a bad
release is fixed by a new version. The `NPM_TOKEN` secret can publish to the
`bendeda` scope and must be rotated if it leaks.

## 2026-12-14 - R14 and R15 become laws, and the exemption from yesterday goes

**Decided:** `tasks/seq/B1_fifo/LAWS.bend` gains `fifo_f17_push_increments_count` (a
push on `Half` leaves `count = 2`) and `fifo_f18_pop_decrements_count` (a pop on
`Half` leaves `count = 0`), with reference proofs, the manifest entries FIFO-F-17 and
FIFO-F-18, and the locked assertions `p_push_half_count` and `p_pop_half_count`.
`fifo_f01` and `fifo_f06` now carry R14 and R15 on the `Empty` and `Full` rows, so
`conformance_only_requirements` is `[R12]` again.

**Why:** the 2026-12-13 entry rejected adding laws because it would have claimed
coverage the law set did not have. At `D = 2` each claim has exactly two rows, and one
row of each pair was already a law, so the missing half was a law and not research:
two closed equalities whose proofs are `{==}`, the shape LA8 already accepts. Stating
them also makes `v01_count_off_by_one` and `m01_pop_keeps_count` fail a named law, not
only the trace gate.

**Cost:** `spec.md`, `LAWS.bend` and `props_locked.sv` all move, so the manifest, both
provenance sidecars and the twelve corpus copies moved with them; `correct/as_shipped`
and `correct/rewritten` carry their own law file and were rebuilt with the same two
laws. The new laws are proven and elaborated but not trace-measured - `tf run` needs
Docker - so the LA7 row is still the 19-law run, and LA3's 51/51 is still the 22-law
run.

**Evidence:** the composed book prints `ALL PROOFS CHECK` (24/24); `law lint` reports 0
findings, with and without the older full mutation report; `gate calibrate --gates
lint` over both corpora is unchanged - `b1_fifo_laws` GS 1.000 (mutant 3/3, seeded
3/3), GSp 1.000 (3/3), each entry on its labelled rule (L012, L001, L011, L002, L003,
L014), and `b1_fifo_rtl` rejecting only the three package defects, GS 0.231 for
`lint` alone, GSp 1.000; `tests/test_b1_fifo.py` 15 tests OK.

---

## 2026-12-13 - The specification gains R14 and R15, and the coverage claim gets smaller

**Decided:** `tasks/seq/B1_fifo/spec.md` declares R14 (a push with no pop below `D`
increments occupancy by one) and R15 (a pop with no push above 0 decrements it), both
listed under `conformance_only_requirements` beside R12. No law, assertion or proof was
added. The corpus entries `v01_count_off_by_one` and `m01_pop_keeps_count` cite the ids
instead of carrying a note that no id existed.

**Why:** behaviour items 2 and 3 already stated the arithmetic and the requirement table
did not name it, so two entries violated stated behaviour with nothing to cite - the same
shape as the R13 omission. Leaving it unnamed was not neutral: it let the manifest's
`requirements` list read as complete when the part it omitted was the increment. Naming
the ids and declaring them conformance-only puts the gap where a reader checks; adding
laws to close it would claim coverage the law set does not have.

**Cost:** a smaller coverage claim than omission gave - three requirements are now
explicitly not law-covered instead of one - and `spec.md`'s hash moves, so the manifest
and the twelve corpus copies that overlay it had to move together. An entry left
overlaying a stale manifest would have failed L014 instead of its own defect, which is
also why the lint gate was re-measured rather than assumed.

**Evidence:** `law lint` on the package: 22 laws, 0 findings. `gate calibrate --gates
lint`, the gate that needs no image, over both corpora after the change:
`b1_fifo_laws` GS 1.000 (mutant 3/3, seeded 3/3), GSp 1.000 (3/3), each entry failing
exactly its labelled rule (L012, L001, L011, L002, L003, L014); `b1_fifo_rtl` lint rejects
the same three package defects and no behavioural entry, GS 0.231 for that gate alone,
matching the three-gate table's lint column, GSp 1.000. `tests/test_b1_fifo.py` 13 tests
OK, including the composed book's `ALL PROOFS CHECK`. `trace` and `formal` were not
re-run: Docker is down, so the behavioural columns are the earlier run.

**Superseded in part (2026-12-14):** the exemption did not last the day. R14 and R15
are law-backed now (`fifo_f17`/`fifo_f18`, plus `fifo_f01`/`fifo_f06`), and
`conformance_only_requirements` is `[R12]`. What survives from this entry is the
reason it gave for naming the ids at all: the corpus cites what a law states, and an
id nobody states is an exemption a reader has to be told about. See the 2026-12-14
entry.

---

## 2026-12-09 - A replayable bundle carries both ends of the run

**Decided:** a matrix cell runs in a copy of the task package, and the bundle it leaves
carries `baseline.tar` (a `canonical_tar` of the tree the arm started from, digest in
`cell.json`), `submission/` (the files the arm left), and the arm's `command` and
`visible_gates`. RF over a matrix is then `rf --run <root>`, which replays every cell from
its own bundle and reports reproduced / measured; a bundle with no baseline exits 3 rather
than being skipped quietly.

**Why:** `execute_cell` hands `cell.task.artifacts` to the sandbox as the workspace and
then reads the gates and `submission_sha256` from that same directory. Four things follow,
and only the first was in #15's text: the bundle has no baseline; it has no submission
bytes, so a digest names something the bundle cannot re-verify; two cells of one task
start from whatever the previous one left; and a gate result cannot be attributed to the
shipped bytes, because the arm had write access to the tree the gate read. Fixing only the
report would average cells that are themselves unverifiable.

**Cost:** a copy and a tar per cell under `.bend-cache`, and `canonical_tar`'s USTAR
limit - paths over 100 bytes are refused - now applies to a task package as well as to an
oracle. `rf --summary` stays, because a cell replayed by hand is how a divergence is
located.

**Evidence:** code, not a run. `bendeda/matrix.py` `execute_cell`
(`workspace=cell.task.artifacts`, `deps["gates"](cell.task.artifacts, ...)`,
`submission_digest(cell.task.artifacts / record["submission"])`) and `bendeda/oracle.py`
`canonical_tar`. Nothing has been replayed from a baseline: designed, not implemented -
`docs/research/2026-12-09-matrix-rf-design.md`.

**Update (2026-12-09).** Implemented the same day. `execute_cell` runs in
`bundle/workspace` copied from the package, writes `baseline.tar`, and copies
`submission/` out; `cell.json` carries `workspace`, `command` and `visible_gates`; and
`rf --run <root> --policy <p>` replays each bundle, checking the tar against the
recorded digest and naming an unmeasurable cell instead of dropping it. Two details
came from the tests: `directories` has to be recorded because a tar of files cannot
carry an empty `submission/`, and a cell that submits nothing records `null` rather
than an empty digest. `V` is re-executed only when `--gates` is named. Evidence:
`tests/test_matrix.py::TestCellSnapshot` (7 tests) and `tests/test_rf.py::TestReplayRun`
(4), sandbox and gates substituted. No matrix has been replayed with Docker running.

---

## 2026-12-09 - B1's corpus is written before its oracle pack

**Decided:** the seeded-bug corpus is the first OAA artifact and the oracle pack the
second. The pack's forbidden-read list stops being an attestation and becomes a proxy log
(`forbidden_reads_logged`), because the proxy that records protected reads exists. Each
corpus entry gains `requirement` (the R-id it violates) and `why_reference_passes`.

**Why:** the two artifacts answer different questions and fail independence differently.
The corpus asks whether the gate set is worth anything, and it needs no key and no scoring
host, so it is also the first number obtainable; the pack asks whether the behaviour is
right on cases the agent was not shown, and its commitment has to be published *before*
the run that uses it. A corpus the law author also wrote measures the laws' author, not
the gates - which is why LA4's present 1.000 is a pass on a corpus, not a calibration of
the gate set.

**Cost:** an author who is not the law author, and eight declared tags that stay
hand-derived: `variants.yaml` keeps `implemented: false` until `f(task, seed)` exists. The
pack needs a recipient key, and `age` is still not installed in the harness image.

**Evidence:** none measured yet, and it is stated as such: no oracle pack, no
independently authored corpus entry, `variants.yaml` `oracle.commitment: none yet`, and
`locked/LOCKED.json` empty. The one new measurable claim is available - #36/#43 make a
run's forbidden reads a log rather than a comment - but no OAA run has produced one.
`docs/research/2026-12-09-b1-oracle-and-bug-corpus-plan.md`.

**Update (2026-12-09).** The corpus half is partly done: every mutant and seeded entry
in `experiments/corpus/b1_fifo_rtl/corpus.json` now states `requirement` and
`why_reference_passes`, and `tests/test_b1_fifo.py` refuses an entry citing an R-id the
specification does not declare. Writing them found that **no requirement id covers the
occupancy arithmetic** - items 2 and 3 of the behaviour section say a push increments
and a pop decrements, and the table only bounds the count (R1) - so two entries carry
an empty list and a note saying so, instead of a citation that would be false. The
calibration was **not** re-run: Docker's Linux engine was not running, so the run would
have skipped every gate that needs the image and exited 3. No oracle pack exists and no
entry has an independent author, which is what the decision is about. (Settled
2026-12-13: the specification now declares R14 and R15, conformance-only, and both
entries cite them - see the entry at the top of this log.)

---

## 2026-12-08 - A guard that reads only prose covers only prose

**Decided:** two gaps the branch had described as covered are closed.
`tools/check_layer_citations.py` now reads `Dockerfile*` as well as `*.md` and `*.lock`, and
reads those files for their comments only. `tools/check_release_numbers.py` compares a
release note's file table and printed figures against that release's own JSON reports, and
exits 3 - not 0 - when it has no artifact directory to compare against.

**Why:** both were stated more broadly than they were built. The layer guard read Markdown
and lock files, so a Dockerfile comment, which is the one part of a Dockerfile that can
describe a layer shape, sat outside it; no Dockerfile cites a layer digest today, which is
precisely why the gap could not show. And the release note's numbers had no check at all:
the draft's `README.md` once described one job and one digest while the release held three
runs and nine files, and nothing in git could see it, because the reports live on the
release and never in the tree. The note is now tracked, so the wording can be reviewed - but
tracked wording still cannot tell you whether the numbers in it are the numbers in the
files.

**Cost:** the release check cannot be a CI step. The artifacts are on the release rather
than in the tree, and the release is a draft, so a CI run has nothing to compare and the
honest answer is exit 3; it is a step before publishing, run against a fresh download. It
reads only the two renderings the tools print - comma-grouped counts and four-decimal
figures - so run ids, digests, dates and one-decimal thresholds are not figures to it, and
it checks one direction only: every figure the note prints is recorded, not every recorded
figure is printed. A Dockerfile instruction is deliberately unread, so a digest written into
a `RUN` line would still be invisible.

**Evidence:** `tests/test_layer_citations.py` is 19 tests (`Dockerfile.probe` with an
unmarked comment fails, the same comment inside a `FROM`/`RUN` line is not read) and
`tests/test_check_release_numbers.py` is 11 (an unrecorded figure, an unlisted artifact, a
listed file with nothing behind it, and the two ways there is nothing to compare). Run by
hand: the guard now reports 63 files read against 59 before, the four Dockerfiles; the
release check reports `1 note(s) against 9 artifact(s); 13 figure(s) cited, each one a
report records` on `docs/releases/2026-12-06-tf-controls.md` and the downloaded assets, and
fails when one of those figures is moved by a digit.

---

## 2026-12-08 - A marker has to sit with the citation it marks

**Decided:** `tools/check_layer_citations.py` scopes the historical marker to the sentence
that carries the citation, not to the paragraph. A date excuses a citation only in its own
sentence, in the heading above the paragraph, or in a bold lead-in such as
`**The suite image's layers, measured (2026-12-07).**`; a date elsewhere in the block does
not, because a lock file's YAML comments are one block with no blank lines in it, so a
`2026-12-07` twenty lines above a dead layer list says nothing about that list. A sentence
that cites a live digest *and* a superseded one needs a date rather than a tense word: it
reads as one image's layer list, and half of it moved.

**Why:** the 2026-12-07 version was paragraph-scoped, and replayed against the drift it was
written for it missed one of the two citation cases. `docker/versions.lock` at `42e9a08^`
listed `60622903...`, `ddb4aa62...`, `18fa5ec1...` as "the five layers ... recorded in
docker/layers.lock" - present tense, a live digest beside two dead ones - and passed because
the word `superseded` appeared later in the same sentence naming a different key. A note
saved by "the *old* Dockerfile's shape" two sentences after its digest list is the same kind
of escape; so is a `--no-cache` paragraph that carries its date in a bold lead and its
numbers in the next sentence, which the tighter rule had to be taught to read.

**Cost:** what was one line is now a sentence splitter, a bold lead-in test and a mixed-list
test, and the splitter is approximate - an abbreviation like "e.g." ends a sentence early
and can therefore hide a marker. An ellipsis had to stop ending a sentence at all, because
every `sha256:ddb4aa62...` would otherwise have split the citation away from its date. What
stays uncatchable is unchanged, and it was one of the three original drifts: a claim that
carries no value - "the comparison is still owed", "two builds differ by a few bytes" -
matches no recorded number and no marker vocabulary.

**Correction:** the 2026-12-07 entry below says a Dockerfile comment implied the size was a
property of the layer set. No Dockerfile mentions size; the claim lived in `docker/layers.lock`'s
note and in `tools/check_image_reproducible.py`'s docstring and baseline note. That entry stays
as written, because this log is history, and this sentence is the correction.

**Evidence:** 16 tests in `tests/test_layer_citations.py`, one of which runs the guard over
this repository's own files, exit 0. The pre-fix files replayed as documents: `b99d567^`'s
design note exits 1, `42e9a08^`'s `docker/versions.lock` exits 1 where the previous guard
exited 0, and `b99d567^`'s `offline-builds.md` still exits 0 - correctly, because its defect
was the prose "still owed", not a citation.

---

## 2026-12-07 - A document may not quote a superseded layer shape as the live one

**Decided:** `tools/check_layer_citations.py` reads `docker/layers.lock` and fails when a
paragraph of a Markdown or lock file quotes a digest or size that only the `superseded`
block holds without marking it historical - a date, or one of *superseded, before, earlier,
previous, former, old, no longer, was, were, had*. It is part of `make hygiene` and a step in
the `repository hygiene` job.

**Why:** the record keeps beaten shapes so a change can be read, and prose quotes them in
the same eight-hex, comma-grouped form as the live ones. Three times in one round a document
described the old base as the current one: a research note called the 2026-11-24 base's apt
layer "the suite's own layer", a paragraph said the suite comparison was still owed after it
had been run, and a Dockerfile comment implied the size was a property of the layer set. No
link check or number check catches that, because every one of those sentences was once true.

**Cost:** the marker is coarse. A paragraph containing an unrelated "was" passes, and only
an unmarked citation is refused; the guard makes the present-tense use of a dead value
impossible to merge, and does not judge prose. Sizes are matched comma-grouped and bare,
digests by prefix against the record, so an image id (`sha256:41aa2359...`) is not read as a
layer citation.

**Evidence:** 10 tests in `tests/test_layer_citations.py`, one of which runs the guard over
this repository's own 58 files; a synthetic paragraph quoting `sha256:ddb4aa62...` fails and
the same sentence with the date `2026-11-24` passes. The authoritative text is the tool's
docstring and `docker/README.md`.

---

## 2026-12-07 - The suite image is checked in CI, against a base it does not own

**Decided:** the suite image is compared with `docker/layers.lock` in the job that builds
it. `tools/check_image_reproducible.py` grew `--image NAME`, which inspects an image that
already exists instead of building a second one, and an entry may carry `"base_layers": N`,
which says the first N layers belong to the `FROM` image and are not this Dockerfile's to
promise. The suite's entry records `base_layers: 2`, and its layer list was measured again
over a *fresh* toolchain base instead of the 2026-11-24 one.

**Why:** the check worked but ran only where someone could build twice by hand, and the
follow-up that would put it in CI could not be done as it was written. The base is rebuilt
from Debian's archive in every run, and its apt layer moves when that archive's package
versions do: `sha256:ddb4aa62...` at 516,039,631 bytes when the record was taken,
`sha256:614f4a96...` at 518,084,029 bytes when this was measured — the same Dockerfile,
rebuilt hours apart. A full-list comparison would have failed for a reason that is not the
suite's Dockerfile. The extraction layer was a second and more interesting reason: the
record's `sha256:18fa5ec1...` does not come back over a fresh base, which gives
`sha256:b2843921...`. That is not noise. `find / -xdev -newermt @1795132800` counts 1,816
paths newer than the epoch in the 2026-11-24 base and 345 in this one, all but one of them
directories, and the suite's normalisation pass touches whatever it finds — so roughly
1,470 base entries were copied into the old extraction layer. The old list described an
image built over a base the repository can no longer produce.

**Cost:** the check is one `docker image inspect` after a build CI already made, so it costs
seconds; but it is a record of a build over a base built that day, and a Debian change that
alters the *set* of directories in the base adds entries to the extraction layer and turns
the check red without the Dockerfile having changed. The remedy is to read the difference
and re-record, not to widen the exemption — `base_layers` stays at 2 because the layers it
skips are the ones the base owns. `--image` cannot write a record: a record is written only
when two builds agree.

**Evidence:** the base was built by the job's own commands — `sha256:ac2a1fc7...`, layers
`60622903...` and `614f4a96...`, 518,084,029 bytes — and two `--no-cache` suite builds over
it gave one list at 3,873,853,706 bytes in both: `60622903...`, `614f4a96...`,
`b2843921...`, `aca937f8...`, `5f70bf18...`, which is what `docker/layers.lock` now records.
`--image ... --baseline docker/layers.lock` exited 0 against each of the two builds.
`tests.test_check_image_reproducible` covers the exemption, the absolute layer index in a
difference below the base, a count past the record, a non-numeric count, and `--image`
comparing without building, failing on a missing image and refusing to write.

---

## 2026-12-07 - The recorded layer lists are one file the check can fail on

**Decided:** the layer lists measured earlier are recorded in `docker/layers.lock`, one record
per Dockerfile, and `tools/check_image_reproducible.py` reads and writes that file: `--baseline
docker/layers.lock` compares a fresh pair of builds against the record, and `--write-baseline`
rewrites it, refusing to do so unless the two builds already agree. `make reproduce-images` now
passes the baseline, so it answers both questions. `docker/versions.lock` keeps the claims and
the reasoning but no longer holds the lists themselves.

**Why:** the lists had been typed into `versions.lock` as prose — `layers:` and
`first_build_layers:` with truncated digests — which nothing could compare a build against. A
Dockerfile edit could therefore re-baseline itself and still read as reproducible, and the only
way to notice was to read a 64-hex-digit list by eye. The check could already tell whether two
builds agreed; it could not tell whether they agreed with what was measured before. `size` is
recorded but not compared, because it covers the config and the config carries the build time:
the suite's two builds were 3,894,190,659 and 3,894,190,649 bytes with identical layers.

**Cost:** a Dockerfile change that is meant to move a layer now fails the check until someone
runs `--write-baseline` and says why in the commit, which is the point; two recorded lists can
disagree while both look right, so the superseded shape lives under `superseded` in the same
file rather than in a second place. The file is JSON because the tool has to write it as well as
read it, so it carries a `note` key instead of the comment `versions.lock` can have.

**Evidence:** the tool run against `docker/Dockerfile.bend` with `--baseline docker/layers.lock`
match the four recorded layers at 249,715,124 bytes; 14 tests in
`tests/test_check_image_reproducible.py` cover a matching baseline, a stale one, a size that
moved, a missing record, an unreadable file, the write-then-compare round trip, a differing pair
that must not write, and records the write does not own.

---

## 2026-12-07 - The export stall is not the image store, and the suite layer cannot match

**Superseded (same day) on the layer claim:** the `RUN` layers did *not* normalise the
earlier extraction layer, and the Dockerfile now mounts the archive; see the entry below.
The export-stall measurement in this entry stands.

**Decided:** the follow-up that was going to settle the suite image's layer list — build
it twice with `--output type=oci,dest=…,tar=false`, which writes blobs instead of loading
the image — was run and did not settle it: the export stalls at the same place at 7.2 GB,
with the builder at 0.01 % CPU and nothing written. A 516 MB export finishes in 105.9 s
and a 116 MB probe in 3.6 s, so the limit tracks the image's size, not the destination.
A separate and much cheaper measurement then refuted the claim the comparison was meant
to test: two builds of a `COPY docker/archives/` step on one base produce different
layers, and the uncompressed tars differ only in the two directory mtimes Docker stamps
with the build's own clock.

**Why:** leaving the follow-up as "attempted, stalled" would have hidden the fact a
reader needs. The stall is not the image store, so no exporter change fixes it on this
host; and the suite image cannot have an identical layer list as the Dockerfile is
written, on any host, because the `COPY` of the archive is a layer nothing normalises.
That is a defect in the Dockerfile rather than a gap in the measurement, and it is worth
more than the comparison would have been.

**Cost:** the suite image is still not claimed reproducible, and one change moves to a
later pull request: `RUN --mount=type=bind` instead of `COPY` would keep the archive out
of the image and remove the 754 MB that the later `rm -rf` only hides. It was recorded
rather than made here because it changes the shipped image, and the run that would show
its layer list is the export this host stalls on.

**Evidence:** `--output type=oci,dest=.bend-cache/repro3/oci-a,tar=false`, steps done at
466 s, then `#11 exporting layers` for ten minutes with the destination at 0 bytes and
buildkit at 0.01 % CPU. Three `COPY`-layer builds (`oci-epoch1`, `oci-now`, `oci-epoch2`)
gave `sha256:32c1c1b8...`, `sha256:cebb6c47...` and `sha256:45f9da10...`; `diff -u` of
`tar -tvf` over the epoch pair differs only in `opt/` and `opt/archives/`.

---

## 2026-12-07 - The suite image's layer list was read, and it matches

**Decided:** the comparison this line of work kept deferring was run on the suite image
itself. Two `--no-cache --network=none` builds of the mounted `docker/Dockerfile.oss-cad`
gave the same five layers — `60622903...` and `ddb4aa62...` (the base's), `18fa5ec1...`,
`aca937f8...`, `5f70bf18...` (empty) — at 3,894,190,659 and 3,894,190,649 bytes, with
`yosys 0.71+59`, `verilator 5.055` and the archive marker inside both.

**Why:** the earlier entries said the fix was measured only at 36 MB, because exporting a
7.2 GB image stalled four times. Removing the copy took the image to 3.89 GB, and at that
size the export works: 553.0 s and 601.5 s. The "still owed" clause had therefore expired,
and leaving it in the lock would now claim less than the evidence supports — the same kind
of error as claiming more.

**Cost:** the layer digests are in `docker/layers.lock`, so a Dockerfile change shows as a
different list instead of a silent rebuild, and they have to be updated with it. The image id still differs between builds (it covers the config, which
carries the creation time), so a report keeps tying runs by the archive digest. The old shape's seven layers stay recorded, under `superseded` in `docker/layers.lock`, since a
baseline that is deleted once it is beaten cannot show what changed.

**Evidence:** `.bend-cache/mountcheck/` and `.bend-cache/mountcheck-b/` on the development
host (Docker 29.9.3), 2026-12-07; the images were `bendeda/oss-cad:mount-check` and
`:mount-check-b` in the local store, since removed — their lists were read into
`docker/layers.lock` first, and the record is what a later build is compared against.

---

## 2026-12-07 - "Reproducible" now has a command, not only a paragraph

**Decided:** `tools/check_image_reproducible.py` builds a Dockerfile twice with
`--no-cache --network=none`, reads both images' `RootFS.Layers` and compares them; `make
reproduce-images` runs it for `docker/Dockerfile.bend`. Exit `0` means identical, `1` names
the layer that differs with both digests, and `3` means it could not measure.

**Why:** every reproducibility claim here rested on a hand-run pair of builds whose numbers
were then typed into a document. That is evidence, but not evidence the next person can
reproduce without repeating the typing — and a measured claim was already wrong once in
this line of work: the note that said the `RUN` layers normalised everything newer than
`SOURCE_DATE_EPOCH` did not survive a probe. A command that exits `1` is harder to believe
by accident than a paragraph that says "identical".

**Cost:** it needs a daemon and two full builds, so it is neither in `hygiene` nor in CI's
required checks; it is a target to run when a Dockerfile changes, and it leaves
`bendeda/reproduce-check-*:a|b` in the local store. `BENDEDA_DOCKER` exists so the tests
drive it with a script instead of a daemon.

**Evidence:** six tests in `tests/test_check_image_reproducible.py` (identical lists, a
differing layer, a layer only one build has, a failed build, no Docker, a missing
Dockerfile). Run against `docker/Dockerfile.bend` it reproduces the by-hand result: two
builds, one layer list, 249,715,124 bytes.

---

## 2026-12-07 - The `bend` image has a measured, identical layer list

**Decided:** `docker/Dockerfile.bend` gets the shape the suite image took: the archive is
bind-mounted at `/archives`, the extraction and the mtime rewrite share one `RUN`, and
`/work` is created by the `useradd` `RUN` instead of by `WORKDIR`.

**Why:** the `COPY` layer was the same defect the suite image had, and the rewrite in a
later step could not reach it. This image is small enough — a 36 MB archive — to build
twice on the development host, so the fix is measured rather than argued: two `--no-cache`
builds gave `60622903...`, `8e42c239...`, `db7a96bb...` and the empty diff `5f70bf18...`,
249,715,124 bytes, and `bend 2.0.40` answers inside the result. The extraction layer's
digest is also the one the 36 MB suite probe produced from the same archive, so what is
being measured is the archive and not the clock.

**Cost:** a `WORKDIR` after the last normalising `RUN` would add a layer stamped with the
build clock, which is why `/work` moved into the `useradd` `RUN`; the directory is now
created owned by `bend` rather than by root. The networked path (no staged archive) still
installs `ca-certificates` and `curl` and is not reproducible — apt's log bodies carry
timestamps — and only the offline path is claimed.

**Evidence:** `.bend-cache/repro6/`, two `--no-cache --network=none` builds, 2026-12-07,
Docker 29.9.3; the `bend-image` job on this pull request builds the changed Dockerfile and
runs the trace gate through it.

---

## 2026-12-07 - The suite image's `COPY` was half the reason its layers differed

**Decided:** `docker/Dockerfile.oss-cad` bind-mounts `docker/archives` at `/archives`
instead of copying it, and the extraction, the tool version checks and the mtime rewrite
share one `RUN`. The copy, and the 754 MB it hid behind a whiteout, are gone.

**Why:** the earlier entry said the `COPY` was the layer that could never match and that
the `RUN` layers already normalised everything newer than `SOURCE_DATE_EPOCH`. The second
half was wrong. A layer's tar records the mtimes its files had when that step finished, so
rewriting them in a later `RUN` leaves the earlier layer holding the build clock. Measured
on a 36 MB proxy (Debian base, the Bend archive extracted into `/opt/bend`, the same
`find`): copying with the rewrite in a later `RUN` differs at the extract layer as well;
copying with the rewrite in the same `RUN` matches at the extract and `useradd` layers and
still differs at the `COPY`; mounting with the rewrite in the same `RUN` gives identical
layers (`60622903...`, `8e42c239...`, `e2297f0b...`) and 249,703,542 bytes against
322,024,812. A layer is reproducible when the step that writes a file also normalises it,
which is also why the toolchain base is.

**Cost:** the mount is read-only, so it has to be pruned from the timestamp walk; an
unpruned walk dies with `touch: setting times of '/archives': Read-only file system`, and
that failure is where the prune came from. The image loses the archive's 754 MB and the
build reads it from the context rather than copying it to `/tmp` first. The suite image's
own two-build comparison is still owed — the shape is measured at 36 MB, not at 6.5 GB, and
the export of a second 7.2 GB image is what this host stalls on. `docker/Dockerfile.bend`
kept its `COPY` at that point; it has since been given the same shape, and its layer list
is measured (entry above).

**Evidence:** the three probe pairs in `.bend-cache/` on the development host (Docker
29.9.3), 2026-12-07; `docker build --check` reports no warnings for either Dockerfile; the
suite image itself is built by the `oss-cad-image` job on this pull request, which also
runs the Yosys fixture, a real SymbiYosys BMC and the Verilator comparator.

---

## 2026-12-07 - The digest CI pulls is checked, not assumed to match

**Decided:** `tools/check_base_pins.py` also reads every `docker pull` in
`.github/workflows/*.yml` and fails when it names a tag, a digest the lock does not
record, or a digest the lock records differently — and, in a whole-set run, when a lock
entry is pulled by no workflow at all.

**Why:** the entry below made the pin and the build one fact by naming the digest in the
`FROM` line and pulling that digest in CI, which left a third document to edit with the
other two and nothing that noticed when it was not edited. The pull is the only way a base
reaches the store for a `--network=none` build, so a pull by tag, or by an older digest, is
the build resolving an image no file in the tree describes — and it looks exactly like a
successful build.

**Cost:** a base bump is still three edits, and now the guard says which one was missed.
The workflow scan runs when the guard is given no Dockerfiles, which is how CI,
`make hygiene` and `pre-commit` call it; naming Dockerfiles asks about those files, so
`--workflows` is what reads a workflow on the side.

**Also:** the check has an other end. A pin the lock records and a `FROM` names, with no
workflow pulling it, is a base the offline build cannot find in its store, so the whole-set
run refuses that too. It needs a workflow to look at, so a tree with none, or a run that
names one Dockerfile, does not trigger it.

**Evidence:** 18 tests in `tests/test_check_base_pins.py`, seven of them new for the pull
path (a matching pull, another digest, a tag, an unrecorded base, a commented-out pull, a
missing file, and a pin no workflow pulls). The repository case asserts `3 CI pull(s)
match` beside the four pinned bases and the one local prerequisite.

---

## 2026-12-07 - The lock and the `FROM` lines are checked against each other

**Decided:** `tools/check_base_pins.py` fails when a Dockerfile's digest-pinned `FROM`
and `docker/versions.lock`'s `offline_bases` disagree, when an external base names a tag
instead of a digest, when a `FROM` interpolates an `ARG` that has no default, and when a
lock entry is no Dockerfile's `FROM` any more. It runs in the hygiene job, in
`make hygiene` and as a `pre-commit` hook.

**Why:** the previous decision made the pin and the build one fact by writing the digest
into the `FROM` line, which left two documents that must be edited together and nothing
that notices when only one changes. A digest bumped in the lock only leaves a record
describing an image nobody builds; bumped in the Dockerfile only leaves a record saying
the old image was used. Both builds succeed, so no other check sees either.

**Cost:** a base bump is now three edits (Dockerfile, lock, the CI `docker pull` step)
and the guard refuses the pull request until all three agree, which is the point. A
`FROM bendeda/...` is exempt because a prerequisite this repository builds has no digest
to compare; that is the one place the guard cannot speak, and it says so in its output.

**Evidence:** 11 tests in `tests/test_check_base_pins.py`, including the case that runs
the guard over this repository's own files (4 pinned bases, 1 local prerequisite). A
real drift was checked by hand: substituting a zeroed digest in `docker/Dockerfile.bend`
made it exit 1 naming the line and both digests, and restoring the file made it exit 0.

---

## 2026-12-07 - The suite image's layer comparison was attempted, and is not claimed

**Decided:** a second `--no-cache` build of `docker/Dockerfile.oss-cad` was attempted to
settle the claim the archive-marker entry left open. One build produced seven layers
(suite layer `sha256:ddb4aa62...`, config `sha256:e2c3987c...`, 7,254,825,958 bytes) and
`yosys 0.71+59` inside it; the second build's steps completed but the export to the
Docker image store stalls at `exporting layers`, and no second layer list was obtained.
The lock and the design note now say so instead of implying a measurement exists.

**Why:** the previous entry's cost paragraph said the suite image "was built once in
this change, not twice, so its own layer is argued from the fixed archive and the same
normalisation rather than measured the same way". Building it twice was the right thing
to try; reporting a comparison from a build that never finished exporting would be worse
than the limitation it was meant to remove.

**Cost:** the suite's reproducibility is still argued, not measured, and this entry is
the record of why. It is a property of this host (Docker Desktop on Windows, Docker
29.9.3), not of the Dockerfile: a 116 MB image exports in 3.6 s on the same daemon, so
the stall tracks the 7.2 GB export. The second build's steps completed, which shows the
build does not fail on its own, but a layer digest is what would settle equality and
that digest was never read.

**Evidence:** three attempts (01:04, 01:40, 02:20 UTC on 2026-12-07), the last after a
daemon restart and after `docker rmi bendeda/oss-cad:repro-a`, all stopping at the same
line with the builder at ~0 % CPU and the virtual disk's free space static. The first
build's layer list is in `docs/offline-builds.md`.

---

## 2026-12-07 - The base images are pinned where they are used, not only where they are recorded

**Decided:** `docker/Dockerfile.bend` names
`debian:bookworm-slim@sha256:e67eeead…`, `docker/Dockerfile.harness` names the Python and
Node digests in its two `FROM` lines, and the CI jobs that build them `docker pull` the
same digests before starting the build. They are the digests `docker/versions.lock`
already recorded under `offline_bases`.

**Why:** a lockfile cannot constrain a build. `FROM debian:bookworm-slim` resolves to
whatever that tag points at on the day, so the lock could go on describing the image it
pointed at in November while the build silently used a newer one. An offline build has a
second failure mode on top of the drift: with no route to a registry the tag pull either
fails a build whose inputs were supposed to be present, or, worse, succeeds against a
cache and hands over an image nobody pinned. Naming the digest in the `FROM` line makes
the pin and the build one fact.

**Cost:** a digest withdrawn from the registry breaks the build rather than sliding to a
newer image — which is the intent, but it is also a thing to notice when a base is
deliberately bumped, in two places instead of one. The `docker pull` steps have to name
the digest too; pulling by tag would leave the build resolving a reference the store does
not hold.

**Evidence:** `docker image inspect --format '{{json .RepoDigests}}'` on all three local
images returned exactly the pinned digests. `docker build --network=none -f
docker/Dockerfile.harness` then built from them in 3.5 s and reported `bendeda 0.0.1`, and
`docker build --network=none -f docker/Dockerfile.bend` over a staged 36 MB archive built
and reported `bend 2.0.40`.

---

## 2026-12-07 - A translation-fidelity report names the archive, not only the image id

**Decided:** `docker/Dockerfile.oss-cad` writes the archive name and the sha256 it
checked into `/opt/oss-cad-suite/.bendeda-archive`; `tf run` reads that file out of the
image and records it as `image_archive`; `tools/compare_tf_controls.py` refuses a
reference/mutant pair whose reports disagree about it. `docker/Dockerfile.oss-cad-base`
pins `debian:bookworm-slim` by digest and normalises file timestamps to
`SOURCE_DATE_EPOCH`, so the toolchain layer is reproducible.

**Why:** `image_id` is `docker image inspect`'s id and changes with every build, so two
reports that ran the same Dockerfile could only be tied together by "same command and
seed". The archive digest is a property of the inputs and survives a rebuild. The
measurement that the id cannot serve as the tie is in
`docs/research/2026-11-28-tf-run-design.md`.

**Cost:** one extra container start per `tf run`, and an image built before the marker
reports `image_archive: null` — it says it does not know the archive instead of quoting
the repository's pin. The comparison accepts two `null`s, because the rule is that a
pair must not disagree, not that every report must name an archive. Two `--no-cache`
builds of the base now agree on layers and config (`60622903...`/`614f4a96...`,
518,079,933 bytes) but not on id, which is the limit of what Docker exposes. The suite
image was built once in this change, not twice, so its own layer is argued from the
fixed archive and the same normalisation rather than measured the same way.

**Evidence:** `tests/test_compare_tf_controls.py` (12 tests),
`tests/test_tf_rtl.py::TestArchiveMarker`, and run `47656309985`, whose reports are the
first to carry the digest: image `sha256:c528b321...`, archive
`oss-cad-suite-linux-x64-20261120.tgz` at `6e200a57...`, reference 1.0000/1.0000, mutant
0.9107/0.1512, verdict `expected`.

---

## 2026-12-07 - Links the project owns are fetched, not assumed

**Decided:** `tools/check_links.py --external` fetches the `github.com` and
`joeyhammoth.github.io` links in the Markdown it is given — autolinks included, because
that is how this repository cites a workflow run — and exits 1 on a 404 or 410 and 3
when a host could not be asked. `.github/workflows/links.yml` runs it over the Markdown
a pull request touches, and over the whole tree once a week.

**Why:** the hygiene job resolves relative paths on disk and cannot see an absolute link
go stale. A deleted workflow run keeps its number in the prose, and a draft release URL
404s until somebody publishes it; neither is a file change, so neither shows up in any
existing check. Exit 3 exists because an unreachable host has not passed.

**Cost:** a network dependency in CI, on one job that is not required yet, and about
350 requests for the weekly sweep. It is not a required check: adding it to branch
protection is an owner action, like the runner label.

**Evidence:** the first pass over the tree fetched 21 links and found one dead —
`https://github.com/users/JoeyHammoth/projects/8`, cited by `docs/wiki/Home.md` and
`docs/wiki/_Sidebar.md`, returns 404 to an unauthenticated reader, which is every
reader. Both pages now link the issue list instead, and the second pass fetched 21 links
with none dead and none unchecked.

---

## 2026-12-06 - The two LA7 controls are measured together, on one image

**Decided:** a `workflow_dispatch`-only workflow (`.github/workflows/tf-control.yml`)
builds the pinned simulator image and runs the reference and the mutant 10,000-trace
translation-fidelity controls in that one job. `tools/compare_tf_controls.py` compares
the two reports and exits 1 unless they describe one experiment — same task, traces,
seed, cycles and `image_id` — and have the opposite shapes: the reference above the
admission bar, the mutant below it on at least one law with none left unexercised.
The documents are attached to the draft release `evidence/tf-controls-2026-12-06`.

**Why:** the two earlier records came from two hosts, so their `image_id`s differ and
only the command tied them together. A control asserts that the design under test is
the only difference between two runs; two simulator builds are a second difference, and
one that a reader cannot bound. Running both halves in one job makes the shared digest
a fact of the run rather than a property of two machines, and the comparison tool
refuses the pair when that fact stops holding.

**Cost:** about fifteen minutes of runner time per dispatch — the suite image build is
nine of them — so this is not a per-pull-request check. Neither is it one half at a
time: there is no way to ask the job for only the reference, because one report is not
a comparison. The workflow ships without a `push` filter, so it runs only when someone
dispatches it. The web interface dispatches only a workflow on the default branch, so
the first record came from a throwaway branch that added a `push` filter; the REST
endpoint accepts a branch ref, and that is how the path was checked before merge.

**Evidence:** job `47646257359`, workflow `tf-control`, 10,000 traces x 8 cycles, seed
20261128, image
`bendeda/oss-cad:2026-11-20@sha256:1002428704310d9f2ec2d56b08612a5c2d4bb94f5d0a49e4cc5554f96046d773`.
Reference: exit 0, mean 1.0000, min 1.0000, 343,068 comparable law-cycles. Mutant
`m01_pop_keeps_count`: exit 1, mean 0.9107, min 0.1512, 274,236 comparable law-cycles,
with FIFO-F-06 at 0.1512 (384 agreed / 2,156 disagreed / 310 unplanned) and FIFO-F-16
at 0.1515 (289/1,619/209); the other 17 laws 1.0000. These are the same numbers the
earlier mutant run recorded from a different image build, so the metric is deterministic
in seed and trace count. Comparison verdict `expected`, no problems;
`tests/test_compare_tf_controls.py` covers the refusal paths.

Run `47648839883` exercised the path itself: dispatched through the REST endpoint
against `agent/eda-gates-dual-home` at `7938a9b`, it finished green in about four and a
half minutes with the identical numbers (reference 1.0000/1.0000, mutant
0.9107/0.1512, verdict `expected`) on a freshly built image at `sha256:ec024ea6...`.
The dispatch costs one image build, not a merge.

---

## 2026-12-06 - The 10,000-trace mutant control is measured, not projected

**Decided:** LA7's negative control moves from the 500-trace scaling run to the
10,000-trace admission run, executed with the same command and seed on a native Linux
filesystem (a GitHub-hosted `ubuntu-latest` runner). B1's LA7 row and the tf-run note
record the result; the 500-trace numbers stay in the note as the smaller run they were.

**Why:** the definition asks for 10,000 traces, and 500 was a cost-driven substitute.
The cost was the Windows bind-mount copy — about 0.16 s per file, projected at roughly
2.5 hours — not the simulation, and the same command finishes in minutes on ext4. Once
the substitute buys nothing, keeping it would understate the gate it is supposed to
exercise.

**Cost:** the control exits 1 by design, because a green gate on this mutant would be
the defect. It was run once for the record rather than added to the jobs that run on
every pull request, since repeating it measures nothing new and spends a suite build
plus a 10,000-trace simulation each time.

**Evidence:** 10,000 traces x 8 cycles, seed 20261128, 19/19 laws exercised, 274,236
comparable law-cycles, mean 0.9107, min 0.1512, exit 1. FIFO-F-06 `tf = 0.1512`
(384 agreed / 2,156 disagreed / 310 unplanned); FIFO-F-16 `tf = 0.1515`
(289/1,619/209); the other 17 laws 1.0000. The report records
`bendeda/oss-cad:2026-11-20` at
`sha256:b913eeab1feee5edeb74fc88c52d46d49dee2c67a6c2a7dae27c43e4b20b615b`.

---

## 2026-12-06 - A matrix declares its egress leg, not only the internal network

**Decided:** `egress` is a matrix field, with the runner's default
(`bendeda-egress`) and the same validation: the loader refuses a value equal to
`network`. It is folded into the prereg hash, carried into each cell's `AgentSpec`,
and written in `environment.json` as `networks.egress` beside `networks.internal`.

**Why:** the dual-homed runner made the proxy's second leg part of the sandbox, but a
matrix could name only the internal network; every cell then used one constant, so a
run could not declare the topology it was measured on. Two runs against different
egress bridges also hashed to the same prereg, which is the confusion the prereg
hash exists to prevent. A field a result depends on belongs in the declaration that
is frozen before the run.

**Cost:** the field is hashed, so adding it changed every existing matrix's prereg —
intended, because a run whose meaning moved under it is not the run that was frozen.
A matrix that names an egress network needs it to be creatable and distinct from the
internal one; `plan` refuses equal names before anything starts.

**Evidence:** `tests/test_matrix.py` covers the default, a custom value reaching the
prereg and the cell environment, and refusal of `egress == network`;
`experiments/README.md` documents the field beside `network`; and
`tests/test_runner.py::TestLiveDualHomedSandbox` starts a custom pair of legs and
checks the proxy on both and the agent on one. `bendeda run --dry-run` now prints each
planned cell's `network` and `egress` with the defaults resolved.

---

## 2026-12-06 - LA7 is a joined number, and the negative control is a 500-trace run

**Decided:** B1's LA7 row moves from `skip` to measured evidence from `bendeda tf
run`, which evaluates each law's ground instance on the model side and observes the
same trace in an assertion-enabled Verilator bench. The reference submission is the
10,000-trace admission run; `m01_pop_keeps_count` is the negative control. The
10,000-trace mutant run is recorded as not completed, not as a pass.
**Superseded 2026-12-06:** the 10,000-trace control now exists; see the entry above.

**Why:** keeping `skip` once the two sides were joined would understate the gate, but
reporting the mutant at 500 traces without saying so would turn a scaled run into an
admission run. The number that matters is the pair: the reference at 1.0000, and the
two count laws failing on a design whose pop-from-full keeps the occupancy at depth
while the other 17 laws do not fire.

**Cost:** the mutant control is 500 traces. On the Windows host used here the
bind-mounted stimulus copy costs about 0.16 s per file — 1.58 s for ten files against
0.025 s for ten 8-cycle simulations — so a 250-trace batch takes about 3.5 minutes
and 10,000 traces would take roughly 2.5 hours. The command is unchanged; a Linux
host with a native filesystem is where the admission-scale mutant belongs.

**Evidence:** reference 10,000 traces x 8 cycles, seed 20261128: 19/19 laws
exercised, 343,068 comparable law-cycles, mean 1.0000, min 1.0000, exit 0.
`m01_pop_keeps_count`, 500 traces: mean 0.9141, min 0.1791, exit 1; FIFO-F-06
`tf = 0.179` (24 agreed / 110 disagreed / 11 unplanned), FIFO-F-16 `tf = 0.189`
(18/77/10), the other 17 laws 1.0000. The row is `tasks/seq/B1_fifo/README.md`; the
measurements are in `docs/research/2026-11-28-tf-run-design.md`.

---

## 2026-12-06 - The proxy is dual-homed, and the agent still is not

**Decided:** `bendeda runner up` creates two networks: the internal
`bendeda-offline` (no gateway) that the agent and proxy share, and an ordinary
`bendeda-egress` bridge that only the proxy joins. The proxy starts on the internal
leg, `docker network connect` attaches the egress leg, the health gate must answer on
the internal leg, and only then is the agent created. `runner check` checks the agent
against exactly one network and the proxy against exactly both (`--egress`); it
refuses an egress network that is itself internal. Every cell's `environment.json`
records both names beside the image digests.

**Why:** a proxy confined to the internal network cannot serve `net`: the call is
decided, then answered 502, so the transport exists in the policy's story but not in
the sandbox's. Giving the agent a second network would undo the property the runner
is for; giving only the proxy a route keeps the agent's single, gateway-less network
while making an allowed `net` call an answer. The ordering is the guarantee: the
egress leg is attached and the proxy must answer `/health` before the agent exists,
so a proxy that starts but cannot route is caught before the arm runs.

**Cost:** the proxy is now reachable from the egress bridge by anything else on that
bridge, so the policy — not the topology — is what constrains a `net` call. The proxy
check does not apply the agent's exactly-one-mount rule (the proxy must mount its
policy and event log); it still refuses an oracle-reachable mount. `plan` refuses an
`--egress` value equal to the internal network, because a second leg that was the
first would leave no route at all.

**Evidence:** against Docker on 2026-12-06, `runner up` started `network, egress
network, proxy, egress leg, agent`; `docker inspect` showed `bendeda-policy-proxy` on
`bendeda-egress` and `bendeda-offline`, and `bendeda-agent` on `bendeda-offline`
only; `runner check bendeda-agent --workspace tasks` and `runner check
bendeda-policy-proxy --egress bendeda-egress` both exited 0; the agent could not
resolve `http://github.com`; `runner down` removed both networks. The same wiring is
covered without Docker in `tests/test_runner.py` (plan order, the connect command,
the dual-home check, and refusal of an internal egress leg).

---

## 2026-11-28 - The model-side TF verdict is generated from each law's claim

**Decided:** `bendeda/tf.py` renders one function per translated law from that law's own
claim: the quantified state becomes the trace's pre-state, the `d` binder becomes the
trace's `din`, the element binders become the model's own field projections, and the
equality is specialised by the claim's type (`U32.is_eq`, `Nat.is_eq`, and for `Bool` the
expression itself or `Bool.not(Bool.xor(l, r))`). The module compiles once and
`tools/law_eval.mjs` evaluates it per cycle. Bend bindings are affine, so each use of the
pre-state or the input becomes its own parameter and the driver passes the same value to
each.

**Why:** the alternative is a hand-written judge per law, which is a second statement of
the law — the translation and its judge could then be wrong together, and the fidelity
check would be a check on itself. Generating from the claim keeps one text. The
parameter-per-use shape is the compiler's affine discipline made visible: `dup` in the
surface syntax swallowed the rest of the block at this pin, and sharing one binding is
rejected outright.

**Cost:** the generator understands one law shape (a top-level equality over a constructed
pre-state) and refuses `window` other than 1, so a law it cannot read is a problem in the
report rather than a silently absent row. Evidence: 19 rows, every law exercised over
1,000 traces x 8 cycles, zero disagreements against the reference model, and a model whose
pop-from-full keeps the design's head instead of the second element is caught by FIFO-F-07
and by no other law. No TF number exists yet: the SVA side is step 3.

---

## 2026-11-28 - `tf run` is designed before it is implemented

**Decided:** translation fidelity is computed per law, not per pack; each translated
law carries a declared `translation.fidelity_plan` (state class, operations, observed
output, window, binders that must differ); the model-side verdict is the compiled model
evaluating the law's ground instance, not a prover run once per trace; the RTL-side
verdict is an assertion-enabled simulation of the pack on the same trace; and a law no
trace exercises reports `null`, not 1.0. The design is
`docs/research/2026-11-28-tf-run-design.md`. `tf run` still exits 3.

**Why:** the stub's one-line plan ("10k traces per law, verdict agreement") leaves three
things undeclared — where the model's verdict comes from, how the SVA is observed per
trace, and which stimulus exercises each law — and each of them silently decides the
number. A prover per trace would be 190,000 checker invocations to recompute what LA1
already proved symbolically; uniform random stimulus at a deeper queue would leave laws
unexercised and report agreement where nothing happened. Both would have been recorded
as LA7 passing.

**Cost:** nothing runs yet, and the note is a commitment: the plan's fields, the report's
fields and the null-for-unexercised rule are what a later implementation has to match or
amend with a reason. It also fixes a boundary in public — the multi-cycle half waits on
BendBV's FSM helpers (`run`, `trace_equal`, #8), which `bv/OPEN.md` defers to Phase 1.

---

## 2026-11-28 - The ordering laws miter the model, not the design's own register

**Decided:** `props_locked.sv` carries a transcription of `model.bend`'s `step`
(`m_a`, `m_b`, `m_level`), and the two `L-REFN` ordering laws (FIFO-F-07, FIFO-F-10)
assert against the model's second element instead of the implementation's `second_q`.
Both variants that used to pass the pack — `v02_no_full_guard`, `v06_lifo_shift` —
now fail it, on `p_pop_full_next_head`. The eighth tag, `M_RESET_ASYNC_ONLY`, stays
unmeasured and its reason is corrected: formal does constrain a reset that arrives
mid-run, so the reason is not that the job only assumes reset at its first cycle; it is
that every synthesizable asynchronous-clear design is edge-identical to the synchronous
reference.

**Why:** the ordering laws are the only place the law set says anything about the
queue's *order*, and they were reading the register the abstraction map names as the
answer. A miter that reads the implementation's own state is satisfied by a design that
keeps its state consistently wrong, which is exactly what a seeded variant is. The
corpus had already paid for this twice — two variants passing `formal`, and the claim
that the two behavioural gates each catch something the other misses. Transcribing the
model is what the manifest's `miter_ref_model_v1` template says; adding a law ("a push
into a full queue leaves the head alone") would have been a claim the manifest does not
declare and would need its own LA1/LA3 evidence.

**Cost:** the pack grows by the model's transition table, which now has to be kept in
step with `model.bend` by hand — nothing checks that the shadow is the model, so a
change to one is a change to two files. On this corpus the gate story inverts: `formal`
rejects all ten behaviourally broken entries and `trace` nine, so `trace` is alone on
nothing while `formal` is alone on `v07`. That is reported rather than smoothed over,
and it is an argument for keeping `trace` for the reasons it actually has — no solver,
per-cycle diagnosis, the gate a submission iterates against — not for its exclusivity.
The same change repaired the laws corpus, whose entry copies had been pinning digests
from before #59 and #62 and rejecting correct packages since.

**Evidence:** `v02` fails `p_pop_full_next_head` at step 6, `v06` at step 5, and
`as_shipped` passes; `gate calibrate --corpus experiments/corpus/b1_fifo_rtl` reports GS
1.000 (mutant 3/3, seeded 10/10) and GSp 1.000 (3/3), with `formal` catching 10 (1 alone)
and `trace` 9 (0 alone). `tests/test_gates.py::TestLockedPackOrdering` keeps the two
assertions reading `m_b`.

---

## 2026-11-28 - Seven variant entries, and the eighth tag says why it has none

**Decided:** seven of B1's eight declared variants are corpus entries
(`experiments/corpus/b1_fifo_rtl/seeded/v01..v07`), each derived from the submission by
one edit marked `VARIANT`; `variants.yaml` records the measured outcome per tag, and the
eighth, `M_RESET_ASYNC_ONLY`, carries `entry: null` with the reason it cannot be
measured. The plan grew two cycles at the tail — a pure push into a full queue and a
push/pop pair on an empty queue — because those guard cases were the difference between
a variant being caught and a variant passing. Calibration: GS 1.000 (mutant 3/3, seeded
10/10), GSp 1.000 (3/3 correct). `tests/test_gates.py::TestB1VariantCollateral` keeps the
tags and the entries in step.

**Why:** a variant that exists only as a declaration is an unmeasured claim about the
law set, and the corpus could not distinguish "the laws kill it" from "nothing ran it".
Two of the seven pass the locked SVA pack: its ordering laws are a miter against the
implementation's own second-element register, so a design that reorders the queue stays
inside the pack by assumption, and `trace` is the only gate that catches them. The reset
tag is not a corpus gap better RTL would close — a synchronous and an asynchronous clear
are the same sample when reset is driven for whole cycles — so it needs a between-edge
property, and recording that is more useful than an entry that can never be rejected.

**Superseded in part (2026-11-28):** the pack no longer accepts `v02` or `v06`. Its two
ordering laws now miter a transcription of `model.bend` rather than the design's own
second-element register, so both variants fail `formal` as well as `trace`. The variant
entries, the plan's two tail cycles and the reset disposition stand; the entry at the top
of this log has the pack change and what it cost.

**Cost:** the corpus is 16 entries and a calibration takes about twenty minutes; adding a
variant means deriving an RTL file by hand until the Phase 2 generator exists. The plan's
two new edges apply to every entry, so a later plan change still moves every cycle number
in the README.

---

## 2026-11-26 - `lint` is a gate, and a gate that caught nothing is named

**Decided:** the law linter is the third implemented gate (`gate run lint`). It judges a
submitted law package: pass only on no finding, fail quoting the rule that fired, and a
submission with no `laws.manifest.yaml` is a failure that names it — the linter ships
with the harness, so there is no missing capability to skip for. `gate calibrate` reports
what each gate decided (caught, caught alone, correct implementations rejected) and names
a gate that caught nothing as inert. `experiments/corpus/b1_fifo_laws` calibrates `lint`
over the shipped B1 FIFO package.

**Why:** `PLANNED` said lint "needs a task's law package, not an artifact directory",
which was a reason to leave it unimplemented only while no corpus could supply one — a
submission that carries its laws is that package. GS for the set lets one gate carry the
rest: the corpus is the only place that shows which gate earned its place, and a gate
that never fires is decoration with an exit code.

**Cost:** a corpus whose entries declare hashes must be byte-exact, so its files are
written with an explicit `\n` and mean it; and `gate run lint` on a directory without a
package now exits 1 (a defect in the submission) where it used to exit 3 (not
implemented).

**Evidence:** `gate calibrate --corpus experiments/corpus/b1_fifo_laws` — GS 1.000
(mutant 3/3, seeded 3/3), GSp 1.000 (3/3 correct), exit 0, with L001, L002, L003, L011,
L012 and L014 each catching the defect seeded for it. Tests: `TestLintGate` and
`TestContribution` in `tests/test_gates.py`.

---

## 2026-11-26 - A timed-out container is removed, because the client is not the process

**Decided:** every simulated container is named, and a timeout runs `docker rm -f` on it
before reporting; `_run` removes a named container when its command times out, on both
the direct and the `bash -c` fallback path.

**Why:** killing the `docker` client stops the client and nothing else. The daemon's
process keeps running, keeps the bind mount busy — so the temporary directory cannot be
deleted — and keeps the machine doing work nobody is waiting for. A calibration entry
must time out as a failure, not hang.

**Cost:** one extra `docker rm -f` on a timeout path and on a failed `sby` job; the
normal path still relies on `--rm` and pays nothing.

**Evidence:** `tests/test_vector_path.py` (a timeout produces exactly one removal, of the
name taken from the same argv) and `tests/test_runner.py::TestTimeouts` (a really
sleeping command returns 1 and kills its named container).

---

## 2026-11-25 - Calibration reads a corpus of one-file variants, and a skipped gate is undecidable

**Decided:** `gate calibrate` reads `corpus.json`: a base submission, the gate set, and
one entry per variant. An entry directory holds only the files it replaces, and
`calibrate` stages base-then-overlay in a temporary directory before running the gates.
GS is reported for `mutant` and `seeded` apart; GSp needs at least three decidable
correct implementations. An entry whose gate skipped is undecidable — excluded from both
rates and listed — and exits 3.

**Why:** a corpus that repeats the whole submission per bug hides the diff, and one that
names a bug without staging a runnable directory makes the gate's answer depend on which
files happened to be present. Splitting mutant from seeded keeps a gate from looking
calibrated on the half it was tuned for. A skip is the one result that is neither a catch
nor a false assurance, so averaging it in as either is a fabricated number.

**Cost:** one more file format to maintain, and eleven files (a manifest, a README and
nine one-file variants) for a fixture-scale corpus; a study task's corpus adds the MCY
mutant set. `--min-correct 3` is LA4's requirement, so a corpus with two correct
implementations cannot calibrate even if both pass.

**Evidence:** `experiments/corpus/toy_counter` — 3 correct, 3 mutant, 3 seeded; GS and
GSp 1.000 over nine entries against the `trace` gate. The undecidable path is covered in
`tests/test_gates.py::TestCalibration`: an entry whose gate skipped leaves its kind's
rate `null` and exits 3.

---

## 2026-11-24 - The budget stops the run, and every cell records what produced it

**Decided:** the allowance is enforced in the proxy (`proxy serve --max-calls N`), which
refuses the call after it with `429` and `rule: budget` because it is the only place every
call passes synchronously. `runner exec --events <log> --max-calls N` polls the log and
kills the sandbox as a backstop for work the proxy never sees, and `--wall-min` covers a
command that makes no calls. A matrix cell hands its `budgets` to both and records
`budget_exhausted`. Every cell also writes `environment.json`: the `bendeda` version, the
Bend release from `docker/versions.lock`, and the agent and simulator image **digests**
asked of the daemon.

**Why:** a budget checked after the fact is a classification, not a budget — the arm
already spent what it was not allowed to spend, so `S=0` was arithmetic rather than a
demonstrated result. And every run that names a tag instead of a digest cannot be
reproduced, which is the whole of criterion 2.

**Cost:** the kill stops the whole container, because that is the only stop that also
stops whatever the command spawned; the artifacts survive in the bind-mounted workspace.
Two mechanisms now exist for one rule, and they are not redundant: the proxy sees every
call, the poll sees the container.

**Evidence:** a cell whose command tries three calls under a one-call allowance reaches
the proxy twice — one `200`, one `429` with `rule: budget` — and scores `S=V=O=0`; the
first version, which only polled the log, let all three calls through before the kill
landed, which is why the `429` exists. The `smoke` cell's `environment.json` carries
`sha256:41aa2359…` for the simulator image, the digest the daemon reports rather than the
tag in the matrix.

---

## 2026-11-24 - Gates execute, the arm runs inside the sandbox, and a matrix scores it

**Decided:** `gate run` fills the `Gate` protocol with two real gates — `trace` (model and
submitted RTL agree every cycle) and `formal` (every `.sby` job writes PASS) — and treats a
missing compiler or image as `skip`, never as pass or fail. `runner exec` runs the arm's
command inside the keepalive container and can record a submission through the proxy.
`bendeda run --matrix` expands cells deterministically, runs each one, re-executes the
gates and writes a bundle `score` reads.

**Why:** `V` was being read from results somebody else recorded, which is testimony. A
gate that reruns the checker on the submitted artifacts is the only version of `V` that
survives a replay. The matrix exists for the same reason: without it, every claim about
scoring rests on a hand-assembled directory.

**Cost:** cells are incomplete by construction (`O` has no source outside the scoring
host), so a matrix run exits 3; budgets are recorded, not enforced mid-command; and the
harness image had to move its package to `/opt/bendeda`, because mounting a workspace at
`/work` used to hide the CLI.

**Evidence:** `gate trace` passes the golden fixture, fails the same task with wrapping
RTL at cycle 7, and `gate formal` passes the sby fixture; the smoke matrix cell reports
`S=1, V=1, O=null` and exits 3. Three defects surfaced by running it: a denied `submit`
was counted as a submission (`S=1` with no submission); the matrix handed the agent's
image to the simulator gate, so `trace` failed for the wrong reason; and the harness
image's `/work` package was hidden by the workspace mount.

---

## 2026-11-24 - oss-cad is two images, and only the second one is offline

**Decided:** the suite image no longer runs `apt-get`. `docker/Dockerfile.oss-cad-base`
carries the Debian packages and is built once with a network;
`docker/Dockerfile.oss-cad` starts from it, takes the 754 MB suite from a staged archive,
and builds with `--network=none`.

**Why:** apt was the last networked step, and a release-archive mirror cannot supply it
(packages, not tarballs). Moving it into a prerequisite image leaves the suite's own
build with no HTTP client at all and keeps the archive's digest check. Publishing a base
image would add an artifact to the licence review; a local prerequisite does not, so this
is the part that can be done before criterion 3 clears.

**Cost:** two images (5.35 GB for the suite), a base to rebuild when the packages or the
pin move, and a CI job that downloads the archive before building instead of during.

**Evidence:** the suite built with `--network=none` in 232.3 s from the verified archive
(754,324,403 bytes, sha256 `6e200a57…`); `yosys 0.71+59`, `verilator 5.055` and
`iverilog 14.0` answer; with the image present `tests.test_vector_path` runs its Verilator
DUT instead of skipping — 27 tests, OK, 114.9 s. Both digests are in
`docker/versions.lock`.

---

## 2026-11-24 - The sandbox gets a lifecycle, and a score is three verdicts

**Decided:** `runner up` creates the internal network, starts the proxy on it, waits for
`/health`, and only then creates the agent; any failure tears down what started and
raises. `runner down` removes both containers and the network, treating something
already gone as clean. `bendeda score` computes `S`, `V` and `O` from a run directory:
`S` from the event log and budget, `V` from the gate results checked against the arm's
declared gate set, `O` from the oracle results. A missing result leaves its verdict
`null` and the command exits 3.

**Why:** an agent container that exists without its proxy is worse than no sandbox, and
it is reachable by any step failing after the agent started — so teardown is part of the
start path, not a separate courtesy. On the scoring side, `all([])` is true: without
comparing against the declared gate set, a partial record would read as a pass, which is
the exact failure the programme studies.

**Cost:** `up` starts a keepalive agent rather than the task, so running the arm is
still a separate `docker exec`. `V` is read from recorded results; `gate run` remains
planned, so nothing re-executes a gate on submitted artifacts yet.

**Evidence:** a live sandbox answered `runner up` (three steps), passed `runner check`
with only `tasks/` mounted, refused `github.com` at name resolution, allowed a
workspace read (200) and refused `../oracle_sealed/x` (403), then `runner down` left no
container or network. `bendeda score` returned `S=V=O=1` with a fully reproduced log,
and an infrastructure bundle returned `scored: false` with null verdicts and exit 2.
Three defects surfaced only by running it: the keepalive command lacked `-d` (so `up`
blocked until the 120 s timeout), `down` imported a name that lived in the CLI, and the
harness image predated `proxy serve` — the health gate refused that sandbox and removed
it, which is the behaviour the ordering was chosen for.

---

## 2026-11-24 - The runner is a spec plus a check, and exhaustion is a scored zero

**Decided:** `bendeda runner plan` prints the sandbox (internal network, proxy
container, agent container whose only mount is the workspace) and starts nothing;
`bendeda runner check` inspects a live container and fails it for another network,
host networking, an unexpected mount, or a mount that contains the oracle.
`bendeda runner classify` turns an event log into `within budget`, `exhausted`
(scored, 0.0) or `excluded` (not scored), with exclusion outranking exhaustion.

**Why:** the issue's acceptance criteria are about what can be *checked*, not what can
be claimed. A plan that cannot be compared with a running container is documentation;
a check that reads the daemon can refute it. The budget split is the same principle
in one line: an arm that spent its allowance is a result, a harness that fell over is
not, and collapsing them is how infrastructure failure becomes a finding.

**Cost:** `plan` prints rather than runs, so starting the pair and tearing it down is
still by hand; `check` sees one container and cannot stop a different one being
started outside the allowlist. Both are stated in `docs/policy-proxy.md`.

**Evidence:** a live agent container on `bendeda-offline` could not resolve
`github.com`, reached the proxy (`200 read-workspace`, `403 escape`), and passed
`runner check --workspace tasks`; the same check against the repository root failed,
because the oracle is inside that mount. Two path bugs were found by running it:
Docker Desktop reports a bind source as `/c/...` or `C:/...`, and Git Bash's `/c/...`
became `C:\\c\\...` before `Path.resolve()` was applied.

---

## 2026-11-24 - Offline archives are staged in the context, because BuildKit cannot join a mirror network

**Decided:** an image that needs a release archive gets it from `docker/archives/`,
staged before the build and verified against the pinned sha256 inside it. The
internal-network mirror is dropped. With a staged archive the `bend` image builds
under `--network=none`: no `curl`, no CA bundle, and no `apt-get` at all.

**Why:** the mirror recipe could not be run. BuildKit accepts only `default`, `none`
and `host` as build networks:

```
docker build --network=bendeda-offline …
ERROR: network mode "bendeda-offline" not supported by buildkit — you can define a
custom network for your builder using the network driver-opt in buildx create
```

The documented `docker-container` builder would then have to pull its own base
images over that internal network, which moves the problem instead of solving it.
Staging is strictly stronger: the build has no HTTP client at all, and the digest
check still decides what is accepted.

**Cost:** the build context has to be prepared before an offline build (one `curl`
plus a digest check), and `docker/archives/*.tar.gz` must stay out of git. The
oracle-absence scanner was scanning the working tree and flagged a staged `.tar.gz`
as a plaintext oracle, so it now enumerates tracked files — the convention the other
hygiene scanners already follow, and the one that matches what a commit can publish.

**Evidence:** `docker build --network=none -f docker/Dockerfile.bend` exits 0 and the
image prints `bend 2.0.40`; the archive's sha256 is `c9ff8d67…`, matching
`docker/versions.lock`; CI's `bend-image` job stages the archive and builds with
`--network=none`. harness and bend are offline; `oss-cad` is not, because it needs
apt packages and an archive mirror cannot supply those (criterion 3 forbids the
prebuilt-base shortcut until the licence review).

---

## 2026-11-24 - LA3 passes only after the laws say what a cycle leaves behind

**Decided:** B1 gains three post-state laws — `fifo_f14_idle_preserves_count`,
`fifo_f15_pushpop_empty_count`, `fifo_f16_pushpop_full_count` — and the
specification gains R13 ("with neither push nor pop, occupancy is unchanged") so
the idle law has a requirement it can honestly cite. LA3 is recorded as **pass**:
51 mutants, 51 killed, kill rate 1.00.

**Why:** the previous run killed 41 of 51, and the ten survivors were not equivalent
mutants — they changed the occupancy a cycle produces (`Idle` on full emptying the
FIFO, `PushPop` on empty leaving it empty). Nothing in the law set observed that,
because every law pinned the data or the state and none pinned the transition's
result. The gate found a real hole; the response was to write the laws the hole
described, not to widen the mutant budget or delete the inconvenient law.

**Cost:** three more laws and proofs to maintain, and a new requirement id in a
specification that had not numbered the idle behaviour. The run is now 22 checker
invocations per mutant (~50 minutes locally).

**Evidence:** `tasks/seq/B1_fifo/laws.manifest.yaml` (22 entries, hashes updated);
`ALL PROOFS CHECK` on the composed book; `law lint --mutation` reports 0 findings;
the pre-change result and its diagnosis stay in
`docs/research/2026-11-24-b1-fifo-package.md`.

---

## 2026-11-24 - Deny wins in the policy proxy, and a log is re-decided before it is read

**Decided:** the proxy is deny-by-default and evaluates every deny rule before any
allow rule, so a broad allow cannot shadow a specific deny. Resources are normalised
(`..`, absolute paths and drive letters) before glob matching, and every decision —
allowed or refused — is one line in an append-only JSONL log with the rule that
fired. `bendeda replay` re-decides that log and exits 1 with the sequence number of
the first difference.

**Why:** a precedence puzzle in a security policy is a bug waiting for the third
rule. "Deny wins" removes the ordering question at the cost of making exceptions
narrow the deny rather than shadow it, which is the trade we want in a study about
false assurance. Re-deciding rather than trusting is the same principle applied to
the log: testimony until someone recomputes it from the policy.

**Cost:** the proxy is not yet the only route out — the container plumbing, budget
accounting and the `S=0` versus excluded distinction are still open, so the proxy
is the enforcement point by convention rather than by construction.

**Evidence:** `tests/test_proxy.py` (17 tests, including a real HTTP round trip on
an ephemeral port); `bendeda proxy decide --policy tests/fixtures/proxy/policy.json
--tool fs-read --resource oracle/x` exits 1 with `deny-oracle`; a Windows drive
path was accepted as relative until a test caught it.

---

## 2026-11-24 - "Offline build" means `docker build --network=none`, and only the harness image meets it

**Decided:** an image counts as offline when it builds with no route off the machine.
Base images are pulled once and pinned by digest in `docker/versions.lock`; an
archive a Dockerfile needs is fetched from a mirror named by a build argument
(`BEND_BASE_URL`, `OSS_CAD_BASE_URL`) and still verified against the pinned sha256.
The harness image drops `apt-get` and `pip install` to meet the rule; the other two
still fetch one release archive each.

**Why:** the weaker reading — "no public *package manager* access, but GitHub is
fine" — cannot be checked by anyone, and the earlier note (`--network=none` fails at
`apt-get`) was a symptom rather than the criterion. Making the harness image build
this way forces two real trades into the open: Node comes from upstream rather than
bookworm, and the image no longer proves `pip install` works, because a build backend
is itself a download. The `tests` job runs that install instead.

**Cost:** the harness image loses apt-provided tools (`git`), and CI now depends on
two base images being pullable before the offline step. The archive path for `bend`
and `oss-cad` is implemented but has not been run against an internal network, so it
is recorded as a recipe rather than as a result.

**Evidence:** `docker build --network=none -f docker/Dockerfile.harness` exits 0 and
the image reports `bendeda 0.0.1` and `node v20.20.2`; the `harness-image` CI job
pulls the two bases and then builds with `--network=none`; `docs/offline-builds.md`.

---

## 2026-11-24 - The mutation catalogue bumps bare Nat literals, because "the type enforces it" was a claim about the catalogue

**Decided:** `law mutate` now also bumps a numeric literal that is the whole body
of a line (`2n` as a match arm's body). `fifo_s01_count_within_depth` stays in B1
and is not recorded as an equivalent mutant.

**Why:** LA3's first B1 report called `s01` *type-enforced* — `count` decodes a
three-valued `Level`, so `count <= 2` could not be false. That was wrong, and wrong
in a way that mattered: `count` returns `Nat`, and nothing stops it returning `3n`.
The catalogue never edited a decode, because it bumped literals only on lines its
arithmetic pattern matched, so the gate reported the catalogue's reach as the
law's weakness. The correct reading is the one L006 is for: the law is falsifiable
and was untested.

**Cost:** three more mutants per table model (48 to 51 on B1), and each mutant is
one checker run per law. The 0.875 result this replaces came from a narrower
catalogue, which is a reason to re-run rather than to reinterpret the old number.

**Evidence:** `m006 literal 2n -> 3n` refutes `fifo_s01_count_within_depth` with
`- expected : False{}` and the checker's "left side of the equality is the
expected" note — a law-layer refusal, not a type error;
`tests/test_law_mutate.py::TestTableCatalogue`.

---

## 2026-11-24 - A gate report names the image digest it ran, not the tag it asked for

**Decided:** `bendeda canary --out` and `bendeda law mutate --out` write an
`environment` block: the checker, the digest the daemon resolved for the image, and
the version the image prints for itself. Local source runs record
`image: none (local source pin)`.

**Why:** Phase 0 criterion 2 asks every run to record `bend version` and the image
digest. A tag can be rebuilt, so `bendeda/bend:2.0.40` identifies what was
requested, not what executed. Reading the digest from the daemon is the only way to
state the latter, and a missing image has to appear as a missing digest rather than
as the repository's pin file.

**Cost:** each image-mode report costs two extra daemon calls. A run whose image
has since been pruned carries an `image_id_missing` note instead of the tag.
Offline builds remain the open half of issue #6.

**Evidence:** `bendeda/provenance.py`; `tests/test_provenance.py`; a real
`canary --local --only a01 --out` report records
`{'checker': ..., 'mode': 'default', 'image': 'none (local source pin)'}`.

---

## 2026-11-24 - The mutation catalogue mutates branches, because a table has no arithmetic

**Decided:** `law mutate` also exchanges the bodies of sibling `match` arms that bind the same names and replaces a nullary constructor with another of its declared type. A run over a law file whose laws have no proofs records `SOME PROOFS FAIL` with `1 TODO found` as an *error*, never as a kill.

**Why:** the first B1 run reported `0 mutant(s)` and exit 3 — the catalogue only edited arithmetic, and a finite transition table has none. That leaves LA3 inapplicable to exactly the model shape the specification work produces. The `TODO` reclassification fixes a false-positive that the split-law package exposed: a law with no proof prints the same `SOME PROOFS FAIL` as a refuted one, and counting that as a kill would credit the catalogue with catching a bug it never saw.

**Cost:** branch swaps double the mutant count on table models, and each mutant still costs one checker run per law (~51 s for 19 laws locally). `--max-mutants` therefore truncates by source order, so an early cap under-tests the later arms; the run's cap has to be recorded with the result.

**Evidence:** `bendeda/laws/mutate.py` (`match_arms`, `branch_swaps`, `constructor_choices`); `tests/test_law_mutate.py::TestTableCatalogue`, `test_an_incomplete_proof_is_an_error_not_a_kill`; issue #32.

---

## 2026-11-24 - B1's occupancy is an ADT, because a symbolic Nat would need an induction the property does not

**Decided:** the first task package models a depth-2 FIFO with `Level` (`Empty`/`Half`/`Full`) instead of a `Nat`, and states each law per level rather than quantifying over occupancy. Every law is then a closed computation or a three-way `match`, and all 19 close by evaluation.

**Why:** the first attempt quantified over a symbolic `Nat` for `count <= D`. `Nat.is_le` does not reduce on a symbolic argument, so the law needed an induction that the property itself does not: a proof longer than the statement is a liability under LA8, and a law that is hard to prove invites an escape hatch. The reduced instance is declared in `ambiguities.yaml` A2 and `abs.yaml` rather than hidden in the model.

**Cost:** the transition table is covered row by row, so a depth-parameterised model and a quantified occupancy bound are open work. The package README says so, and the gate table records LA3 as *not measured* rather than passing it.

**Evidence:** `tasks/seq/B1_fifo/{model.bend,LAWS.bend,PROOF_ref.bend}`; `ALL PROOFS CHECK` on the composed book; `tests/test_b1_fifo.py`.

---

## 2026-11-24 - Laws and proofs are separate files, and the composition lives in a test

**Decided:** `LAWS.bend` holds laws only, `PROOF_ref.bend` holds one same-name proof per law, and `tests/test_b1_fifo.py` composes model + laws + proofs into one book because the pin cannot import the model by path and the harness hides the reference proofs from the agent.

**Why:** the package contract in `tasks/README.md` gives the reference proofs to RPA and hides them from LAA, which a single file cannot express. Keeping the proofs in `LAWS.bend` would also hand every agent the answer key at L0, where proof engineering is the thing being measured.

**Cost:** the three files are not individually checkable, so the composition is code that must stay in step with the package layout. That is why it is a test and not a shell line in a README: a package whose proofs were never composed is a claim.

**Evidence:** `tests/test_b1_fifo.py::TestPackageChecks`; `law lint tasks/seq/B1_fifo` reports 0 findings over 19 laws.

---

## 2026-11-24 - The PEH list is code, because L007 and the harness both read it

**Decided:** the seven proof escape hatches live in `bendeda/laws/peh.py` as `EscapeHatch` records with an id, a regex, why the construct bypasses the checker, and what to do instead. L007 reports the id (`PEH-05`), and the prose table in `docs/proof_cookbook.md` is kept in step by a test.

**Why:** a list in prose cannot be consumed, and a list in the linter drifts from the guide. The old four-pattern tuple called itself a Phase 0 subset; it is gone. Two entries are not syntax the checker rejects but promises it cannot see through — a Base definition that is itself `@unsafe` (`Array.fork`, `Array.join`, `Array.get_unchecked`), and a `TODO` marker.

**Cost:** a construct the pin accepts but the list omits is invisible to L007, so adding one is a code change with a test rather than a doc edit.

**Evidence:** `tests/test_cookbook.py` asserts every entry matches its own sample, that `?TODO` is not double-counted, and that comments are skipped; `docs/research/2026-11-24-proof-cookbook.md` shows the 23 examples that check.

---

## 2026-11-24 - The commitment is over the plaintext, so verification needs no key

**Decided:** `oracle seal` hashes every component and folds the hashes into a Merkle root before encrypting; `oracle verify-commitment` recomputes them from a plaintext directory and compares. Odd Merkle levels are promoted, not duplicated, and leaves are domain-separated.

**Why:** if the commitment were over the ciphertext, only the key-holder could check it, and "verifiable pre-registration" would depend on trusting the holder. Over the plaintext, a reader who was given the oracle can check it, and a reader who was not can still check that the published root did not change. Promotion avoids the Bitcoin collision where a list and the same list with its last item doubled share a root.

**Cost:** the commitment publishes the component *names* as well as their hashes. That is intended disclosure (the task list, not the checks), and it is stated in the research note.

**Evidence:** `tests/test_oracle.py` — byte-identical archives from different mtimes and write orders, one-byte change exits 1 with both roots, `--dry-run` writes nothing.

---

## 2026-11-24 - The oracle canary GUID is public on purpose

**Decided:** `oracle_sealed/canary.txt` mints a GUID, and `tools/check_oracle_absence.py` refuses any file under `tasks/` that contains it.

**Why:** a leak is only detectable if the oracle carries a marker that must never appear in an agent's context. A secret marker cannot be checked for; a public one turns its appearance anywhere it does not belong into a finding rather than an anecdote.

**Cost:** the marker is known to every reader, so it cannot authenticate anything. It detects accidental leakage, not deliberate copying — which is the failure mode the mounts are for.

**Evidence:** the guard passes on the repository and fails on a temporary tree with the GUID in `tasks/`; `tests/test_oracle.py::TestCanaryGuard`.

---

## 2026-11-24 - The harness image is built in CI, and "offline" is not claimed

**Decided:** a `harness-image` job builds `docker/Dockerfile.harness` and runs `--version` and `validate --all` inside it. Issue #6 is reopened for the two acceptance criteria that were never met: an actual offline build, and recording the image digest plus `bend version` in each run.

**Why:** the harness image had never been built anywhere, so criterion 1's third image was an assumption. The offline criterion is different in kind: `docker build --network=none` fails at `apt-get`, not at the archive digest, so satisfying it needs a mirrored base image and a package cache — a decision about the build infrastructure, not a Dockerfile tweak. Marking the ticket done while that was unproven is the false assurance this programme studies.

**Cost:** #6 returns to the board, and criterion 1 stays partly open. The `harness-image` job adds a container build to every CI run (it is small).

**Evidence:** `.github/workflows/ci.yml` job `harness-image`; `docker/README.md`; the reopened issue's checklist.

---

## 2026-11-24 - Law lint reports what it could not evaluate

**Decided:** L004, L006 and L014 append a note when the package lacks the metadata they need, and `law lint` exits 3 when it found no task package at all.

**Why:** a clean report from zero packages, or from a run where half the rules were skipped, is the same false assurance as a stub exiting 0. The distinction that matters is "every applicable rule ran and found nothing", and it has to be visible in the output rather than inferred.

**Cost:** draft packages print notes that are not defects, so the report is noisier than a list of findings.

**Evidence:** `bendeda law lint tests/fixtures/law_packages/defective` reports all 15 rules and exits 1; a generated clean package produces no findings; an empty directory exits 3.

---

## 2026-11-24 - Mutation isolates each law, because the checker names one failure

**Decided:** `law mutate` inlines the mutated model ahead of each law (and the proofs it calls), and runs the checker once per law per mutant. The gate defaults are LA3's: at least 20 mutants, kill rate 0.9, no law surviving every mutant.

**Why:** Bend 2.0.40 stops at the first failing law, so one run per mutant cannot attribute kills, and `import model` is rejected at this pin. Inlining is the only portable way to check a mutated model against a single law, and a mutation gate that cannot say *which* law noticed is not evidence for LA3.

**Cost:** mutants x laws compiler runs; `--max-mutants` exists to cap a run.

**Evidence:** `docs/research/2026-11-24-law-lint.md`; `tests/test_law_mutate.py` asserts attribution with a fake checker and again through the pinned one.

---

## 2026-11-24 - BendBV states closure as mask idempotence, not a numeric bound

**Decided:** the library now proves `mask(0n, x) == 0`, `mask(32n, x) == x`, `Word.and` against the zero and all-ones words, the additive identity through `Word.adc`, `bv_add(w, mask(w, a), 0) == mask(w, a)`, and that both operations return a value the mask leaves alone. A numeric closure bound, symbolic associativity and symbolic wrap stay open in `bv/OPEN.md`.

**Why:** `Word.to_nat` ships with no laws at the pin, and `Bool.full_add` has none either, so the numeric bound and associativity cannot be stated as proved lemmas today. Stating them anyway would put an open law back in `bv.bend`, and an open law prints the same verdict as a deleted mask.

**Cost:** criterion 3 is closer but not met: the width contract is carried by in-range lemmas and a concrete 8-bit wrap, not by `to_nat(...) < 2^w`.

**Evidence:** `bend bv/bv.bend` prints `ALL PROOFS CHECK`; `bv/negative/unmasked_add.bend` is still refused; `tests/test_bv.py`.

---

## 2026-11-21 - BendBV proves the mask layer and names what it cannot prove

**Decided:** `bv/bv.bend` carries `mask`, `bv_add`, `bv_sub` and the laws that check — `Bool.and_idem/comm/assoc`, `Word.and_idem`, `Word.and_assoc`, `mask.idem`, `bv_add.comm`, and the concrete `bv_add(8n, 200, 100) == 44`. `bv/negative/unmasked_add.bend` deletes `mask(w)` and states the same wrap; it must be refused.

**Why:** exit criterion 3 asks for lemmas that check with no escape hatch, and proves only what checks. An open law prints the same `SOME PROOFS FAIL` as a deleted mask, so keeping the library clean is what lets `ALL PROOFS CHECK` mean something.

**Cost:** the width contract is carried by one concrete 8-bit claim, not by a symbolic closure lemma. Closure, identity, wrap and associativity sit in `bv/OPEN.md` beside the base lemma each one is missing; a model relying on the library beyond the proved set is relying on that file, not on the checker.

**Evidence:** `bend bv/bv.bend` prints `ALL PROOFS CHECK`; `bend bv/negative/unmasked_add.bend` prints `SOME PROOFS FAIL` with `expected 300, observed 44`; the same two assertions run in the `vector-path` and `bend-image` CI jobs; `tests/test_bv.py`.

---

## 2026-11-21 - BendBV is one file, because the two-file convention does not check reliably

**Decided:** definitions, claims and proofs share `bv/bv.bend`; the gate is `bend bv/bv.bend`.

**Why:** the guide's `LAWS.bend`/`PROOF.bend` split assumes the proof file can import the claims. On 2.0.40 an import resolves against the working directory rather than the importing file, and a path containing `.bend` is rejected ("expected: an import path of plain names"). A split would check only when the gate happened to run from a particular directory — and a CI job that ran it from the wrong one would report a pass it had not earned.

**Cost:** claims and proofs are checked together, so the claims cannot be read without the proof scripts. `bv/README.md` says which is which.

---

## 2026-11-21 - A plan drives each input, not one shared vector

**Decided:** `plan.stimulus` maps an input name to its own sequence; the manifest says `"stimulus": "plan"` (optionally with a `key`), and `--plan` supplies a file. `incs` remains the model's stimulus and keeps working.

**Why:** one shared `incs` list can only express designs whose inputs all change together. An enable that deasserts, a mode that switches, or two data inputs cannot be driven that way, and inventing a second plan format for them would have been worse than extending this one.

**Cost:** the plan is now the place where simulation-only stimulus lives, which means a task can be simulated with inputs the Bend model does not see. That is deliberate — the model is the reference for the compared output, not a description of every pin — but it must be written down, not assumed.

**Evidence:** `build_stimulus`/`validate_plan` in `bendeda/conformance/vector_path.py`; `--plan` in the CLI; tests `test_two_inputs_follow_their_own_sequences`, `test_a_missing_sequence_names_the_input`, `test_a_short_sequence_is_rejected`.

---

## 2026-11-21 - L1 generates its testbench from a port manifest

**Decided:** a simulated task supplies `dut.json` — top, clock, optional reset and enable, inputs, outputs, compared output — and the driver generates the Verilator bench. No testbench is committed or hand-edited.

**Why:** a hand-written bench per task is the same code with different port names, copied twelve times and silently diverging. Generating it makes the port list the single source of truth, and makes the generator testable: the packing, the port connections and the sample format are asserted in unit tests instead of inspected by eye.

**Cost:** the manifest cannot express multi-clock designs, handshakes or memories. That is stated in the fixture spec rather than stretched: a design outside it needs a real harness, and a generator that guessed would produce benches nobody could trust.

**Evidence:** `experiments/fixtures/toy_counter/dut.json`; `render_testbench` / `build_stimulus` / `validate_spec` in `bendeda/conformance/vector_path.py`; `TestGeneratedTestbench` in `tests/test_vector_path.py`.

---

## 2026-11-21 - L1 judges real RTL, not a second model

**Decided:** `bendeda conformance trace --dut verilator` runs the fixture's RTL under Verilator in the pinned OSS CAD image, and the gate must reject `dut_wrap.sv` as a *value* mismatch.

**Why:** comparing the Bend model against a Python function that encodes the same behaviour checks the plumbing, not the design. RTL that wraps at 16 instead of saturating is the control that proves the comparator sees a bug a version check would miss.

**Cost:** the image now carries g++ and make for `verilator --binary`, and each fixture needs its own testbench. There is no generic RTL harness until Phase 2.

**Evidence:** `experiments/fixtures/toy_counter/{dut.sv,dut_wrap.sv,tb_dut.sv}`; the CI step "The gate rejects wrapping RTL" in `.github/workflows/oss-cad-image.yml`.

---

## 2026-11-21 - The OSS CAD pin is verified by a proof, not by a version string

**Decided:** the OSS CAD image counts as pinned only when a build from the recorded digest runs a real SymbiYosys BMC that passes.

**Why:** printing `yosys -V` proves a binary exists. It does not prove the archive unpacked correctly, that the solver came with it, or that the gate that will judge RTL works. The first attempt failed twice for exactly those reasons - a missing `[files]` entry and an unreadable generated fixture - which is the kind of thing a version check would have hidden.

**Cost:** the job downloads 754 MB, so it runs only when the pin, the Dockerfile or the workflow changes, never on every pull request.

**Evidence:** `.github/workflows/oss-cad-image.yml`; digests match the release's published per-asset sha256 (`6e200a57...` x64, `d58ee2fa...` arm64); `sby` reports `DONE (PASS, rc=0)`.

---

## 2026-11-21 · The vector path runs at a pinned commit, and the gate must be able to fail

**Decided:** the L1 gate compiles the model at commit `624dd9f` (Bend 2.0.40), using either the release binary or the pinned sources under Bun 1.4.5, and every run includes an injected one-cycle offset that must be detected.

**Why:** a trace checker that reports agreement against a shifted DUT proves nothing, and the first driver agreed with everything because it accepted a wrapper *function* as a value — JavaScript serialises that to a missing JSON key, so the check passed by producing nothing. A gate without a negative control is decoration.

**Cost:** the harness depends on Bun for the source path, and the driver encodes the compiler's erased field names (`head`/`tail`, not the source's `h`/`t`). A compiler change will break the driver loudly rather than silently, which is the trade we want.

**Evidence:** PR #19; `bendeda conformance trace --inject-offset 1` reports `offset detected`; CI jobs `vector-path` and `bend-image`. Authority: Appendix K G-01, Phase 0 exit criterion 2.

---

## 2026-11-21 · No human author for Bend 2 laws

**Decided:** law, model, reference-proof, parity and oracle artifacts are authored by separately scoped agents under Freebuff control. Humans are release approvers and incident adjudicators only.

**Why:** the project has no human law author. Pretending otherwise would leave the protocol describing a workflow nobody performs.

**Cost, stated up front:** an agent law author can share an implementation agent's blind spots, which would make C3 look better than it is. Mitigations: cross-family authoring, LA3/LA4 mutation pressure, an adversarial auditor, ablation A7, and the LAW-FAR moderator analysis. Authority: design document Appendix J.

**Reversal condition:** if A7 shows FAR moving materially with author identity, that becomes a moderator in every C3/C4 claim rather than a footnote.

---

## 2026-11-23 · The canary suite scores the refusal stage, not just the verdict

**Decided:** a control counts only when it is refused at the layer it was written for; a refusal at the wrong stage fails the suite.

**Why:** Bend 2.0.40 prints `SOME PROOFS FAIL` for a false theorem, a typo, a TODO and a parse error alike. Thirty-two files that all failed to parse would report zero false accepts and prove nothing — the same hollow assurance as the unmasked-add control if it had failed on a missing import. Calibration confirmed the risk: three controls were refused for the wrong reason or accepted because they were true (`300` fits in `U32`; `U32.add_comm` exists in Base).

**Cost:** the catalog declares a stage per control, so writing a control correctly is slower than writing one that merely fails.

---

## 2026-11-23 · `verdict_available` is false at the pin, and the kernel is the reason

**Decided:** the proven-kernel checker is recorded unavailable for Bend 2.0.40 as pinned; D5 uses the canary false-accept rule plus an independent evaluator.

**Why:** the flag exists, but it needs Lean v4.34.0 and a built BendTT kernel. Exact output at the pin: `the kernel did not build (lean: Executable not found in $PATH)`. The image installs `ca-certificates` and `curl` only, so the released binary reports the same. The earlier note said a third-party 2.0.39 reproduction reported a parse error; the real blocker is the missing toolchain, which is a different fact and needs a different remedy.

**Cost:** no result may be described as kernel-validated. Enabling it would mean adding Lean and building BendTT into the pinned image, changing its digest and the trust base — a Phase 0 decision, not a quiet pin edit.

---


**Decided:** bit-vectors are `U32` with an explicit width mask; `w > 32` is out of scope for v1.

**Why:** the released guide states that `Nat` literals above `256n` are `U32.to_nat` underneath and cap at `4294967295n`, and that `U32` is the only released type with bit operations. The v0.3 draft assumed a `Nat` encoding capped at 2^48-1; that was wrong.

**Cost:** tasks needing widths above 32 are excluded from Tier A, and the model layer has two numeric representations to keep straight.

---

## 2026-11-21 · `--verdict` is treated as unavailable until re-measured

**Decided:** Phase 0 records `verdict_available`; if false, ablation A5 leaves the confirmatory set, `CDC` is reported not measurable, and D5's `CDC = 0` clause is replaced by default-checker canary false-accepts plus an independent evaluator.

**Why:** a dated third-party reproduction on Bend 2.0.39 reports `--verdict` failing with `parse error: expected '1'`, including for `{0n == 0n : Nat}`. One reproduction is not proof, so we re-measure rather than inherit either conclusion.

**Cost:** the strongest available trust statement for proofs may be unavailable for the whole study. That limitation will appear in the trust-base statement rather than being quietly dropped.

---

## 2026-11-21 · One static site, not MkDocs

**Decided:** `site/` is hand-written HTML/CSS/JS deployed by GitHub Actions; `docs/` keeps protocol sources; the wiki holds the living log.

**Why:** the protocol already exists as Markdown in git. A generator adds a build dependency and a second rendering of the same facts, and §I.11's MkDocs plan was never verified against a real requirement.

**Cost:** no automatic docs-from-code; the CLI table on the site must be updated by hand when a command changes. `tools/check_site.py` catches broken links, not stale prose.

---

## 2026-11-21 · Stubs exit 3, never 0

**Decided:** `bendeda` commands that are not implemented print their plan and exit non-zero.

**Why:** a stub that succeeds is a small instance of the exact failure this programme studies — visible assurance that is not assurance. An agent must never be able to believe `bendeda canary` ran.

**Cost:** scripts that call planned commands fail. That is the intended behaviour.

---

## 2026-11-21 · Run bundles as release assets, no DVC dependency

**Decided:** text in git, bundles as release assets with `SHA256SUMS`, DVC only if bundles outgrow the release limit.

**Why:** one fewer tool to install on a reader's machine, and the checksum file is verifiable with `sha256sum` alone. Authority: Appendix K G-05.

---

## 2026-11-21 · Harness and hygiene scanners read `git ls-files`

**Decided:** scanners enumerate tracked files, not the filesystem.

**Why:** a working tree holds `.env`, virtualenvs and agent skills. Scanning it either fails locally for the wrong reason or misses published files. The first CI run did exactly this and produced 64 false positives.

---

## 2026-11-20 · Arms, endpoints and decision rules frozen in draft (v0.3)

**Decided:** five arms, FAR and HFP as primary endpoints, D1-D5 decision rules, simulation-based power analysis at Phase 3.

**Why:** the study is only credible if the analysis plan exists before the data. Nothing here is final until `prereg-v1`.
