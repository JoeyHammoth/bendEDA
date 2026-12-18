// SPDX-License-Identifier: Apache-2.0
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const CLI = fileURLToPath(new URL("../cli.mjs", import.meta.url));

function run(args) {
  return spawnSync(process.execPath, [CLI, ...args], { encoding: "utf8" });
}

function workspace() {
  const dir = mkdtempSync(join(tmpdir(), "bendeda-law-eval-"));
  const model = join(dir, "judge.mjs");
  const plan = join(dir, "plan.json");
  return { dir, model, plan };
}

const JUDGE = `
export function empty_fifo() { return { $: "Empty", n: 0 }; }
export function reset() { return { $: "Empty", n: 0 }; }
export function step(state, op) {
  if (op.$ === "Push") return { $: "NonEmpty", n: state.n + (op.din ?? 0) };
  return { $: "NonEmpty", n: state.n - 1 };
}
export function count(state) { return state.n; }
export function tf_head(state) { return state.n; }
export function tf_second(state) { return state.n; }
export function tf_positive(state, din) { return din > 0; }
export function tf_broken(state) { throw new Error("boom"); }
`;

const PLAN = {
  traces: [
    {
      ops: [
        { op: "Push", din: 7 },
        { op: "Pop" },
        { op: "Reset" },
        { op: "Push", din: 2 },
      ],
    },
  ],
  judges: [
    { fn: "tf_positive", params: ["state", "din"] },
    { fn: "tf_broken", params: ["state"] },
  ],
};

test("evaluates each judge per cycle, records a throw as an error, and resets state", () => {
  const { model, plan, dir } = workspace();
  writeFileSync(model, JUDGE, "utf8");
  writeFileSync(plan, JSON.stringify(PLAN), "utf8");
  const out = join(dir, "cycles.json");
  const done = run([model, plan, "--out", out]);
  assert.equal(done.status, 0, done.stderr);
  const data = JSON.parse(readFileSync(out, "utf8"));
  assert.match(data.runtime, /^node /);
  const cycles = data.traces[0];
  assert.equal(cycles.length, 4);

  assert.deepEqual(
    cycles.map((cycle) => [cycle.cycle, cycle.op, cycle.din, cycle.count]),
    [
      [0, "Push", 7, 0],
      [1, "Pop", null, 7],
      [2, "Reset", null, 6],
      [3, "Push", 2, 0],
    ],
  );
  assert.equal(cycles[0].verdicts.tf_positive, true);
  assert.equal(cycles[1].verdicts.tf_positive, false);
  assert.equal(cycles[3].verdicts.tf_positive, true);
  assert.deepEqual(cycles[0].verdicts.tf_broken, { error: "boom" });
});

test("a plan with no judge exits 2 because nothing would be evaluated", () => {
  const { model, plan } = workspace();
  writeFileSync(model, JUDGE, "utf8");
  writeFileSync(plan, JSON.stringify({ traces: [], judges: [] }), "utf8");
  const done = run([model, plan]);
  assert.equal(done.status, 2);
  assert.match(done.stderr, /names no judge/);
});

test("a missing judge export exits 4 and names it", () => {
  const { model, plan } = workspace();
  writeFileSync(model, JUDGE, "utf8");
  writeFileSync(
    plan,
    JSON.stringify({ traces: [], judges: [{ fn: "tf_absent", params: ["state"] }] }),
    "utf8",
  );
  const done = run([model, plan]);
  assert.equal(done.status, 4);
  assert.match(done.stderr, /tf_absent/);
});

test("an unimportable module exits 3", () => {
  const { model, plan } = workspace();
  writeFileSync(model, "export const broken = ;\n", "utf8");
  writeFileSync(plan, JSON.stringify(PLAN), "utf8");
  const done = run([model, plan]);
  assert.equal(done.status, 3);
  assert.match(done.stderr, /cannot import/);
});

test("no arguments exits 2 with the usage line", () => {
  const done = run([]);
  assert.equal(done.status, 2);
  assert.match(done.stderr, /usage: bendeda-law-eval/);
});
