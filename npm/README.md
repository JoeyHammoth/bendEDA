# npm packages

The three Node CLI tools in `tools/` are published under the `bendeda` npm scope:

| Package | Command | Does |
|---|---|---|
| [`@bendeda/model-vectors`](model-vectors/README.md) | `bendeda-model-vectors` | Drive a compiled Bend model with a deterministic stimulus plan and emit `vectors.json` |
| [`@bendeda/law-eval`](law-eval/README.md) | `bendeda-law-eval` | Evaluate a generated TF judge module over a stimulus plan and emit one record per cycle |
| [`@bendeda/check-layout`](check-layout/README.md) | `bendeda-check-layout` | Check a static site's layout at four widths and in both themes over the Chrome DevTools protocol |

Each package lives at `npm/<name>/`. `tools/model_vectors.mjs`,
`tools/law_eval.mjs` and `tools/check_layout.mjs` are shims that import the
package CLI, so the repository commands and the published packages run the same
code. The packages have no dependencies and need Node 22 or newer.

## Tests

```bash
node --test npm/model-vectors/test/model-vectors.test.mjs \
  npm/law-eval/test/law-eval.test.mjs \
  npm/check-layout/test/check-layout.test.mjs
python -m unittest tests.test_npm_packages
```

The Node tests use the built-in `node:test` runner. The `node-tools` job in
`.github/workflows/ci.yml` runs them on Node 22 and 24 and checks that each
package packs with `npm pack --dry-run`. `tests/test_npm_packages.py` checks the
metadata, the Apache-2.0 licence, the bin entry points and that every package
version matches `pyproject.toml`.

## Publishing

`.github/workflows/npm-publish.yml` runs the tests, then publishes each package
whose version is not yet on the registry with `--access public --provenance`. It
runs when a GitHub release is published, or manually from Actions → "npm
publish" → Run workflow.

The workflow reads the repository secret `NPM_TOKEN`, which must have publish
rights for the `bendeda` organisation on npm. Published versions are immutable:
bump `version` in the package's `package.json` before publishing a change.
