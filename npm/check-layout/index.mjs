// SPDX-License-Identifier: Apache-2.0
// Layout checks for a static site, driven over the Chrome DevTools protocol.
//
// It uses Node built-ins and a Chrome binary only, so a site gains no
// package.json and no npm dependency for a gate that runs in CI. Every assertion
// is geometric or from computed style — never a pixel from a screenshot — because
// glyph rasterisation differs between Windows and the Linux runner and a gate
// that fails on the runner's fonts is a gate people turn off.
//
//   bendeda-check-layout                    # check ./site, exit 1 on a failure
//   bendeda-check-layout --site path/to/site
//   CHROME_PATH=/path/to/chrome bendeda-check-layout   # when Chrome is not in a usual place

import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const USAGE = "usage: bendeda-check-layout [--site <dir>]";

const VIEWS = [
  { name: "desktop dark", width: 1440, height: 900, theme: "dark" },
  { name: "desktop light", width: 1280, height: 900, theme: "light" },
  { name: "tablet dark", width: 980, height: 900, theme: "dark" },
  { name: "phone light", width: 375, height: 812, theme: "light", mobile: true },
];

// The 404 page has no hero, so the Stage assertion does not apply to it; the rest of
// the rules do, because a wrong page is still a page someone lands on.
const NOT_FOUND_VIEWS = [
  { name: "desktop dark", width: 1440, height: 900, theme: "dark" },
  { name: "phone light", width: 375, height: 812, theme: "light", mobile: true },
];

const PAGES = [
  { file: "index.html", views: VIEWS, hasHero: true },
  { file: "404.html", views: NOT_FOUND_VIEWS, hasHero: false },
];

const CHROME_CANDIDATES = [
  "/usr/bin/google-chrome",
  "/usr/bin/google-chrome-stable",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
];

export function chromePath() {
  for (const name of ["CHROME_PATH", "CHROME"]) {
    const value = process.env[name];
    if (value && existsSync(value)) return value;
  }
  for (const candidate of CHROME_CANDIDATES) {
    if (existsSync(candidate)) return candidate;
  }
  for (const dir of (process.env.PATH || "").split(process.platform === "win32" ? ";" : ":")) {
    for (const name of ["google-chrome", "chromium", "chrome"]) {
      const candidate = join(dir, name);
      if (existsSync(candidate)) return candidate;
    }
  }
  return "";
}

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

async function devtoolsUrl(port, deadline) {
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`http://127.0.0.1:${port}/json/list`);
      const targets = await response.json();
      const page = targets.find((t) => t.type === "page");
      if (page?.webSocketDebuggerUrl) return page.webSocketDebuggerUrl;
    } catch {
      /* Chrome is not listening yet. */
    }
    await sleep(150);
  }
  throw new Error(`Chrome did not expose a debugging port on ${port}`);
}

function client(url) {
  const socket = new WebSocket(url);
  const pending = new Map();
  const events = [];
  let nextId = 0;
  const ready = new Promise((done, fail) => {
    socket.addEventListener("open", () => done());
    socket.addEventListener("error", () => fail(new Error("cannot open the devtools socket")));
  });
  socket.addEventListener("message", (message) => {
    const data = JSON.parse(message.data);
    if (data.id !== undefined && pending.has(data.id)) {
      const { resolve: settle, reject } = pending.get(data.id);
      pending.delete(data.id);
      if (data.error) reject(new Error(data.error.message));
      else settle(data.result);
      return;
    }
    events.push(data);
  });
  return {
    ready,
    send(method, params = {}) {
      const id = ++nextId;
      return new Promise((settle, reject) => {
        pending.set(id, { resolve: settle, reject });
        socket.send(JSON.stringify({ id, method, params }));
      });
    },
    async waitFor(method, deadline) {
      while (Date.now() < deadline) {
        const hit = events.find((e) => e.method === method);
        if (hit) return hit;
        await sleep(40);
      }
      throw new Error(`no ${method} event`);
    },
    close() {
      socket.close();
    },
  };
}

const PROBE = `(() => {
  const vw = window.innerWidth;
  const out = { width: vw, scrollWidth: document.documentElement.scrollWidth };
  const h1 = document.querySelector('h1');
  const stage = document.querySelector('.hero-stage');
  out.heroFirst = h1 && stage
    ? h1.getBoundingClientRect().top < stage.getBoundingClientRect().top
    : null;
  out.theme = document.documentElement.dataset.theme;
  out.bodyBg = getComputedStyle(document.body).backgroundColor;
  out.missingAnchors = [...document.querySelectorAll('a[href^="#"]')]
    .map((a) => a.getAttribute('href').slice(1))
    .filter((id) => id && !document.getElementById(id));
  out.imagesWithoutSize = [...document.images]
    .filter((img) => !img.getAttribute('width') || !img.getAttribute('height'))
    .map((img) => img.getAttribute('src'));
  // The section nav scrolls sideways on a narrow screen, so its links may legally
  // sit past the viewport inside that scroller. Only the header box and the actions
  // that cannot scroll are measured.
  const header = document.querySelector('.site-header');
  const actions = document.querySelector('.header-actions');
  out.headerRight = Math.max(
    0,
    header ? header.getBoundingClientRect().right : 0,
    ...(actions ? [...actions.children].map((el) => el.getBoundingClientRect().right) : []),
  );
  const scrolls = (el) => {
    for (let node = el.parentElement; node && node !== document.body; node = node.parentElement) {
      const overflow = getComputedStyle(node).overflowX;
      if (overflow === 'auto' || overflow === 'scroll' || overflow === 'hidden') return true;
    }
    return false;
  };
  out.overflowing = [...document.querySelectorAll('body *')]
    .filter((el) => {
      if (scrolls(el) || el.closest('[aria-hidden="true"]')) return false;
      const rect = el.getBoundingClientRect();
      return rect.width > 0 && rect.right > vw + 1;
    })
    .map((el) => el.tagName.toLowerCase() + (el.className ? '.' + String(el.className).split(' ')[0] : ''))
    .slice(0, 6);
  return JSON.stringify(out);
})()`;

export function failures(view, result) {  // result.heroFirst is null on a page without a hero
  const problems = [];
  if (result.scrollWidth > result.width + 1) {
    problems.push(`page scrolls horizontally (${result.scrollWidth} px in ${result.width} px)`);
  }
  if (view.hasHero && result.heroFirst !== true) {
    problems.push("the headline is not above the hero stage");
  }
  if (result.theme !== view.theme) problems.push(`theme is ${result.theme}, expected ${view.theme}`);
  if (result.missingAnchors.length) {
    problems.push(`anchor without a target: ${result.missingAnchors.join(", ")}`);
  }
  if (result.imagesWithoutSize.length) {
    problems.push(`image without width/height: ${result.imagesWithoutSize.join(", ")}`);
  }
  if (result.headerRight > result.width + 1) {
    problems.push(`header extends to ${Math.round(result.headerRight)} px, past ${result.width} px`);
  }
  if (result.overflowing.length) {
    problems.push(`element past the viewport: ${result.overflowing.join(", ")}`);
  }
  return problems;
}

export async function main(argv = process.argv.slice(2)) {
  let siteArg = "site";
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--site") {
      siteArg = argv[i + 1] ?? "";
      i += 1;
      if (!siteArg) {
        console.log(USAGE);
        return 2;
      }
    } else if (arg === "--help" || arg === "-h") {
      console.log(USAGE);
      return 0;
    } else {
      console.log(`layout: unknown argument ${arg}`);
      console.log(USAGE);
      return 2;
    }
  }

  const siteDir = resolve(process.cwd(), siteArg);
  if (!existsSync(join(siteDir, "index.html"))) {
    console.log(`layout: no index.html under ${siteDir}; pass --site <dir>`);
    return 3;
  }
  const pageUrl = (file) => pathToFileURL(join(siteDir, file)).href;

  const binary = chromePath();
  if (!binary) {
    console.log("layout: no Chrome binary found; set CHROME_PATH to one.");
    return 3;
  }
  const profile = mkdtempSync(join(tmpdir(), "bendeda-layout-"));
  const port = 9400 + Math.floor(Math.random() * 300);
  const chrome = spawn(
    binary,
    [
      "--headless=new",
      "--disable-gpu",
      "--hide-scrollbars",
      "--no-first-run",
      "--no-default-browser-check",
      `--remote-debugging-port=${port}`,
      `--user-data-dir=${profile}`,
      "about:blank",
    ],
    { stdio: "ignore" },
  );

  let failed = 0;
  try {
    const deadline = Date.now() + 45000;
    const page = client(await devtoolsUrl(port, deadline));
    await page.ready;
    await page.send("Page.enable");
    await page.send("Runtime.enable");

    const backgrounds = [];
    for (const target of PAGES) {
      for (const view of target.views) {
        await page.send("Emulation.setDeviceMetricsOverride", {
          width: view.width,
          height: view.height,
          deviceScaleFactor: 1,
          mobile: Boolean(view.mobile),
        });
        await page.send("Page.navigate", { url: `${pageUrl(target.file)}?theme=${view.theme}` });
        await page.waitFor("Page.loadEventFired", Date.now() + 30000);
        await sleep(400); // one paint, so a late layout shift is included
        const { result } = await page.send("Runtime.evaluate", {
          expression: PROBE,
          returnByValue: true,
        });
        const data = JSON.parse(result.value);
        backgrounds.push(data.bodyBg);
        const problems = failures({ ...view, hasHero: target.hasHero }, data);
        const label = `${target.file} ${view.name}`;
        if (problems.length) {
          failed += 1;
          console.log(`FAIL ${label} (${view.width} px)`);
          for (const problem of problems) console.log(`  - ${problem}`);
        } else {
          console.log(`ok   ${label} (${view.width} px, ${data.theme})`);
        }
      }
    }
    page.close();

    if (backgrounds[0] === backgrounds[1]) {
      failed += 1;
      console.log("FAIL the two themes paint the same body background");
    } else {
      console.log("ok   light and dark paint different backgrounds");
    }
  } finally {
    chrome.kill();
    // Windows keeps the profile locked for a moment after the process exits; a temp
    // directory left behind is not a reason to fail a layout check.
    for (let attempt = 0; attempt < 5; attempt += 1) {
      try {
        rmSync(profile, { recursive: true, force: true });
        break;
      } catch {
        await sleep(400);
      }
    }
  }
  return failed ? 1 : 0;
}
