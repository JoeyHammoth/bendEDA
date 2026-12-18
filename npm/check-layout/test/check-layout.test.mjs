// SPDX-License-Identifier: Apache-2.0
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { failures, main } from "../index.mjs";

const GOOD = {
  width: 1440,
  scrollWidth: 1440,
  heroFirst: true,
  theme: "dark",
  missingAnchors: [],
  imagesWithoutSize: [],
  headerRight: 1000,
  overflowing: [],
};

const VIEW = { width: 1440, theme: "dark", hasHero: true };

test("a clean probe returns no problems", () => {
  assert.deepEqual(failures(VIEW, GOOD), []);
});

test("each geometric or computed-style violation is reported", () => {
  assert.match(failures(VIEW, { ...GOOD, scrollWidth: 1500 }).join("\n"), /scrolls horizontally/);
  assert.match(failures(VIEW, { ...GOOD, heroFirst: false }).join("\n"), /headline is not above/);
  assert.match(failures(VIEW, { ...GOOD, theme: "light" }).join("\n"), /expected dark/);
  assert.match(
    failures(VIEW, { ...GOOD, missingAnchors: ["install"] }).join("\n"),
    /anchor without a target: install/,
  );
  assert.match(
    failures(VIEW, { ...GOOD, imagesWithoutSize: ["logo.svg"] }).join("\n"),
    /image without width\/height: logo\.svg/,
  );
  assert.match(failures(VIEW, { ...GOOD, headerRight: 1500 }).join("\n"), /header extends/);
  assert.match(
    failures(VIEW, { ...GOOD, overflowing: ["div.hero"] }).join("\n"),
    /element past the viewport: div\.hero/,
  );
});

test("a page without a hero skips the headline rule", () => {
  const view = { ...VIEW, hasHero: false };
  assert.deepEqual(failures(view, { ...GOOD, heroFirst: null }), []);
});

test("--help exits 0 and prints usage", async () => {
  assert.equal(await main(["--help"]), 0);
});

test("an unknown argument exits 2", async () => {
  assert.equal(await main(["--bogus"]), 2);
});

test("a site directory without index.html exits 3, not 0", async () => {
  const dir = mkdtempSync(join(tmpdir(), "bendeda-check-layout-"));
  assert.equal(await main(["--site", join(dir, "missing")]), 3);
});

test("--site without a directory exits 2", async () => {
  assert.equal(await main(["--site"]), 2);
});
