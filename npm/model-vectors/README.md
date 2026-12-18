# @bendeda/model-vectors

Drive a compiled Bend model (`bend model.bend -o model.mjs`) with a deterministic
stimulus plan and emit `vectors.json`.

This is the executable half of the L1 trace-conformance rung in the
[bendEDA](https://github.com/JoeyHammoth/bendEDA) harness.

## Install

```bash
npm install -g @bendeda/model-vectors
```

Needs Node 22 or newer. The package has no dependencies.

## Use

```bash
bendeda-model-vectors <model.mjs> <plan.json> [--out vectors.json]
```

Counter plan:

```json
{ "count0": 0, "incs": [1, 2, 3], "entries": ["step", "run"] }
```

Operation plan (an input ADT, observed through a model function):

```json
{ "ops": [{ "op": "Push", "din": 7 }, { "op": "Pop" }], "init": "empty_fifo", "observe": "dout" }
```

The driver accepts a module that exports named functions or one `default` object,
and tries the spread, array and curried call conventions the Bend compiler has
emitted. Each record is a cycle, so a one-cycle offset in the DUT is visible
rather than smoothed out.

Exit codes: `0` ok, `2` usage, `3` the module refused the call convention,
`4` an entry point named in the plan is missing from the module.

## Test

```bash
npm test
```

## Source

The implementation is `npm/model-vectors/` in the
[bendEDA repository](https://github.com/JoeyHammoth/bendEDA/tree/main/npm/model-vectors).
Licence: Apache-2.0.
