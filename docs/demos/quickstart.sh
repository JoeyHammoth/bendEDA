#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Re-run the quick start and print the transcript the demo card is generated from.
# The suite takes about two minutes; nothing here needs Docker or a Bend install.
set -euo pipefail

PY="${PY:-python}"

run() {
  printf '$ %s\n' "$*"
  "$@" 2>&1 | grep -E '^(Ran |OK|FAILED|bendeda |validate:)' || true
}

run "${PY}" -m bendeda --version
run "${PY}" -m bendeda validate --all
run "${PY}" -m unittest discover -s tests
