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
  const dir = mkdtempSync(join(tmpdir(), "bendeda-model-vectors-"));
  const model = join(dir, "model.mjs");
  const plan = join(dir, "plan.json");
  return { dir, model, plan };
}

const COUNTER = `
export function step(state, inc) { return Math.min(state + inc, 15); }
export function run(list, count0) {
  let total = count0;
  while (list && list.$ === "Con") { total = Math.min(total + list.head, 15); list = list.tail; }
  return total;
}
export function limb() { return 4; }
`;

const FIFO = `
export function empty_fifo() { return { $: "Empty", n: 0 }; }
export function step(state, op) {
  if (op.$ === "Push") return { $: "NonEmpty", n: state.n + (op.din ?? 0) };
  return { $: "Empty", n: Math.max(0, state.n - 1) };
}
export function dout(state) { return state.n; }
`;

test("counter plan walks step and folds run into vectors.json", () => {
  const { model, plan, dir } = workspace();
  writeFileSync(model, COUNTER, "utf8");
  writeFileSync(plan, JSON.stringify({ count0: 0, incs: [1, 2, 3] }), "utf8");
  const out = join(dir, "vectors.json");
  const done = run([model, plan, "--out", out]);
  assert.equal(done.status, 0, done.stderr);
  const data = JSON.parse(readFileSync(out, "utf8"));
  assert.deepEqual(
    data.steps.map((step) => [step.inc, step.out]),
    [[1, 1], [2, 3], [3, 6]],
  );
  assert.equal(data.run, 6);
  assert.equal(data.limb, 4);
  assert.equal(data.count0, 0);
  assert.equal(data.convention, "spread");
  assert.deepEqual(data.exports, ["limb", "run", "step"]);
  assert.match(data.runtime, /^node /);
});

test("operation plan threads an opaque state through init and observe", () => {
  const { model, plan } = workspace();
  writeFileSync(model, FIFO, "utf8");
  writeFileSync(
    plan,
    JSON.stringify({
      ops: [{ op: "Push", din: 7 }, { op: "Pop" }],
      init: "empty_fifo",
      observe: "dout",
    }),
    "utf8",
  );
  const done = run([model, plan]);
  assert.equal(done.status, 0, done.stderr);
  const data = JSON.parse(done.stdout);
  assert.equal(data.ops, 2);
  assert.deepEqual(data.steps, [
    { op: "Push", out: 7 },
    { op: "Pop", out: 6 },
  ]);
});

test("a missing entry point exits 4 and names it", () => {
  const { model, plan } = workspace();
  writeFileSync(model, "export function step(state, inc) { return state + inc; }\n", "utf8");
  writeFileSync(plan, JSON.stringify({ count0: 0, incs: [], entries: ["step", "absent"] }), "utf8");
  const done = run([model, plan]);
  assert.equal(done.status, 4);
  assert.match(done.stderr, /absent/);
});

test("no arguments exits 2 with the usage line", () => {
  const done = run([]);
  assert.equal(done.status, 2);
  assert.match(done.stderr, /usage: bendeda-model-vectors/);
});

test("a module that refuses both call conventions exits 3", () => {
  const { model, plan } = workspace();
  writeFileSync(model, "export function step() { return step; }\n", "utf8");
  writeFileSync(plan, JSON.stringify({ count0: 0, incs: [1], entries: ["step"] }), "utf8");
  const done = run([model, plan]);
  assert.equal(done.status, 3);
  assert.match(done.stderr, /refused both conventions/);
});
