#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// Repository entry point. The implementation and the published CLI live in
// npm/law-eval (package @bendeda/law-eval); this shim keeps
// `node tools/law_eval.mjs` and bendeda/tf.py on the same code.
import "../npm/law-eval/cli.mjs";
