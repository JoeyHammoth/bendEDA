# Demos

The terminal card at the top of the [README](../../README.md) is generated from a
transcript that was actually run on this commit, not hand-written:

```text
quickstart.txt     the captured transcript (commands and their real output)
quickstart.sh      re-runs the quick start and prints the same transcript
quickstart.tape    a VHS script for the same recording, if a machine has VHS
```

## Regenerate the card

```bash
bash docs/demos/quickstart.sh > docs/demos/quickstart.txt
python tools/make_demo.py            # writes .github/assets/demo-quickstart.svg
python tools/make_demo.py --check    # CI: fail if the card is stale
```

The card is SVG so it stays sharp and small, and it uses the same palette as the
banner (asserted for contrast by `tools/make_banner.py`, which the generator
imports). The commands themselves are copyable from the README's quick start; the
card is a picture of them, never the only place a command appears.

## The animated card

The README shows `.github/assets/demo-quickstart.gif`: the same transcript, one row at
a time, rendered from the same `quickstart.txt`.

```bash
python tools/make_demo_gif.py      # writes .github/assets/demo-quickstart.gif
```

It needs two things that the rest of the repository does not: a Chrome binary (set
`CHROME_PATH` if it is not in a standard place) and Pillow (`pip install pillow`).
Without either it exits 3 and says so, rather than writing a broken frame. The GIF
is **not** checked in CI — its bytes depend on the encoder — so a change to the
transcript means running both generators: `tools/make_demo.py` (checked) and
`tools/make_demo_gif.py` (reviewed by eye).

The card does not animate itself as an SVG. That was tried on 2026-12-14 and dropped:
served through `<img>`, the animation froze after the first rows, so a reader could
be left with a half-empty card.

`docs/demos/quickstart.tape` is kept for a machine that has
[VHS](https://github.com/charmbracelet/vhs); `vhs docs/demos/quickstart.tape` records
the same three commands against the real CLI, which the GIF cannot do.

## Why the transcript is committed

A demo that drifts from the tool is worse than no demo. Capturing the output in a
text file makes the drift reviewable in a diff, and `--check` in CI turns a stale
card into a build failure rather than a screenshot nobody notices is wrong.
