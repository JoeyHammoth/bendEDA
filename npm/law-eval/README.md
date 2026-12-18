# @bendeda/law-eval

Evaluate a generated translation-fidelity (TF) judge module over a stimulus plan
and emit one record per model cycle.

The judge module is compiled once from a Bend model plus one function per
translated law, so a trace costs one `step` and one call per law in JavaScript
instead of a checker invocation per law. This is the model-side evaluator used by
[bendEDA](https://github.com/JoeyHammoth/bendEDA).

## Install

```bash
npm install -g @bendeda/law-eval
```

Needs Node 22 or newer. The package has no dependencies.

## Use

```bash
bendeda-law-eval <judge.mjs> <plan.json> [--out cycles.json]
```

Plan shape:

```json
{
  "traces": [{ "ops": [{ "op": "Push", "din": 7 }, { "op": "Pop" }] }],
  "judges": [{ "fn": "tf_fifo_f07_pop_full_next_head", "params": ["state", "din"] }]
}
```

A judge parameter is `state` (the pre-state) or `din`. A judge that throws is
recorded as `{ "error": "<message>" }` for that cycle, not as `false`: an
evaluator failure and a law that does not hold are different findings.

Exit codes: `0` ok, `2` usage or no judge in the plan, `3` the module refused
the call convention, `4` an entry point the plan needs is missing.

## Test

```bash
npm test
```

## Source

The implementation is `npm/law-eval/` in the
[bendEDA repository](https://github.com/JoeyHammoth/bendEDA/tree/main/npm/law-eval).
Licence: Apache-2.0.
