#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
import { main } from "./index.mjs";

main(process.argv.slice(2)).then(
  (code) => process.exit(code),
  (error) => {
    console.error(`model_vectors: ${error.message}`);
    process.exit(1);
  },
);
