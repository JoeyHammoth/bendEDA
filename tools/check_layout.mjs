#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
// Repository entry point. The implementation and the published CLI live in
// npm/check-layout (package @bendeda/check-layout); this shim keeps
// `node tools/check_layout.mjs` on the same code.
import "../npm/check-layout/cli.mjs";
