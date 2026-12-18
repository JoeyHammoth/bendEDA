#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// Repository entry point. The implementation and the published CLI live in
// npm/model-vectors (package @bendeda/model-vectors); this shim keeps
// `node tools/model_vectors.mjs` and the Python drivers on the same code.
import "../npm/model-vectors/cli.mjs";
