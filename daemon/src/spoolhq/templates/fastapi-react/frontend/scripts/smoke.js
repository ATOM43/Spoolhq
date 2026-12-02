// `just smoke`: start the product and check that it shows real data.
//
// Starts the API with `just start` on a fresh database, seeds one item through the
// API, reads it back, builds the frontend, serves the build and loads it in headless
// Chromium. Fails on the first problem with the step, the URL and the first browser
// error in one block. Everything it writes goes to .smoke/ (gitignored); everything it
// starts it stops, on success, failure, timeout and Ctrl-C.
import { spawn, spawnSync } from "node:child_process";
import { createWriteStream, mkdirSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { dirname, join, relative } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright";
import { build, preview } from "vite";

const FRONTEND = dirname(dirname(fileURLToPath(import.meta.url)));
const ROOT = dirname(FRONTEND);
const OUT = join(ROOT, ".smoke");
const READY_TIMEOUT_MS = 60_000;
const PAGE_TIMEOUT_MS = 15_000;
const WINDOWS = process.platform === "win32";

class SmokeError extends Error {
  /**
   * @param {string} step
   * @param {string} target the URL or endpoint
   * @param {string} detail
   */
  constructor(step, target, detail) {
    super(detail);
    this.step = step;
    this.target = target;
  }
}

/** @type {import("node:child_process").ChildProcess | null} */
let backend = null;
/** @type {string[]} */
const browserErrors = [];
/** @type {string | null} */
let screenshot = null;

/** A port nothing listens on right now, so a leftover server can't answer for us. */
function freePort() {
  return new Promise((resolve, reject) => {
    const server = createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      const port = typeof address === "object" && address ? address.port : 0;
      server.close(() => {
        resolve(port);
      });
    });
  });
}

/** Stops the backend's whole process tree. Synchronous, so it also runs on exit. */
function killBackend() {
  if (backend?.pid === undefined) return;
  const pid = backend.pid;
  backend = null;
  if (WINDOWS) {
    spawnSync("taskkill", ["/T", "/F", "/PID", String(pid)], {
      stdio: "ignore",
    });
    return;
  }
  try {
    process.kill(-pid, "SIGKILL");
  } catch {
    // The group is already gone.
  }
}

/** SIGTERM first so uvicorn shuts down cleanly, then the tree is killed regardless. */
async function stopBackend() {
  const child = backend;
  if (child?.pid === undefined) return;
  if (!WINDOWS && child.exitCode === null) {
    try {
      process.kill(-child.pid, "SIGTERM");
    } catch {
      // Already gone.
    }
    const exited = new Promise((resolve) => child.once("exit", resolve));
    await Promise.race([exited, sleep(5_000)]);
  }
  killBackend();
}

/**
 * @param {string} url
 * @param {RequestInit} [init]
 */
async function call(url, init) {
  try {
    return await fetch(url, { ...init, signal: AbortSignal.timeout(10_000) });
  } catch (error) {
    throw new SmokeError(
      "call the API",
      url,
      `request failed: ${String(error)}`,
    );
  }
}

/**
 * @param {string} step
 * @param {string} url
 * @param {RequestInit} [init]
 */
async function json(step, url, init) {
  const response = await call(url, init);
  const body = await response.text();
  if (!response.ok) {
    throw new SmokeError(
      step,
      url,
      `HTTP ${String(response.status)}: ${body.slice(0, 500)}`,
    );
  }
  try {
    return JSON.parse(body);
  } catch {
    throw new SmokeError(step, url, `not JSON: ${body.slice(0, 500)}`);
  }
}

/** @param {string} api */
async function startBackend(api, port) {
  const log = createWriteStream(join(OUT, "backend.log"));
  await new Promise((resolve) => log.once("open", resolve));
  backend = spawn("just", ["start", String(port)], {
    cwd: ROOT,
    // Its own process group on POSIX, so the whole tree can be stopped at once.
    detached: !WINDOWS,
    env: { ...process.env, APP_DATABASE_URL: "sqlite:///../.smoke/smoke.db" },
    stdio: ["ignore", log, log],
    windowsHide: true,
  });
  const child = backend;
  const deadline = Date.now() + READY_TIMEOUT_MS;
  const health = `${api}/api/health`;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) {
      throw new SmokeError(
        "start the backend",
        "just start",
        `exited ${String(child.exitCode)}`,
      );
    }
    try {
      const response = await fetch(health, {
        signal: AbortSignal.timeout(2_000),
      });
      if (response.ok) return;
    } catch {
      // Not listening yet.
    }
    await sleep(250);
  }
  throw new SmokeError(
    "wait for the backend",
    health,
    `no answer within ${String(READY_TIMEOUT_MS / 1000)} s`,
  );
}

/** @param {string} api */
async function seedAndRead(api) {
  const name = `Smoke item ${String(Date.now())}`;
  const items = `${api}/api/items`;
  const created = await json("seed an item", items, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, description: "Seeded by just smoke." }),
  });
  const listed = await json("list items", items);
  if (!Array.isArray(listed) || !listed.some((item) => item.name === name)) {
    throw new SmokeError(
      "list items",
      items,
      `the seeded item ${JSON.stringify(name)} is missing`,
    );
  }
  const one = `${items}/${String(created.id)}`;
  const got = await json("get the item", one);
  if (got.name !== name) {
    throw new SmokeError(
      "get the item",
      one,
      `expected ${JSON.stringify(name)}, got ${JSON.stringify(got.name)}`,
    );
  }
  return name;
}

/**
 * @param {string} api
 * @param {string} name
 */
async function checkPage(api, name) {
  try {
    await build({ root: FRONTEND, logLevel: "warn" });
  } catch (error) {
    throw new SmokeError("build the frontend", "vite build", String(error));
  }
  const server = await preview({
    root: FRONTEND,
    logLevel: "warn",
    preview: {
      host: "127.0.0.1",
      port: await freePort(),
      strictPort: true,
      proxy: { "/api": api },
    },
  });
  const browser = await chromium.launch();
  try {
    const url = server.resolvedUrls?.local[0] ?? "";
    const page = await browser.newPage();
    // A production React build reports a caught render error as a minified one (#520)
    // whose cause holds the real message; log the cause so the report can quote it.
    await page.addInitScript(() => {
      globalThis.addEventListener("error", (event) => {
        const cause = /** @type {unknown} */ (event.error?.cause);
        if (cause instanceof Error)
          console.error(`caused by: ${cause.message}`);
      });
    });
    page.on("pageerror", (error) =>
      browserErrors.push(`uncaught: ${error.message}`),
    );
    page.on("console", (message) => {
      if (message.type() === "error")
        browserErrors.push(`console.error: ${message.text()}`);
    });
    try {
      await page.goto(url, {
        waitUntil: "networkidle",
        timeout: PAGE_TIMEOUT_MS,
      });
      await page
        .locator("main")
        .getByText(name)
        .waitFor({ timeout: PAGE_TIMEOUT_MS });
    } catch {
      await fail(
        page,
        url,
        `the main region never showed ${JSON.stringify(name)}`,
      );
    }
    if (browserErrors.length > 0)
      await fail(page, url, "the page logged an error");
  } finally {
    await browser.close();
    await server.close();
  }
}

/**
 * @param {import("playwright").Page} page
 * @param {string} url
 * @param {string} detail
 */
async function fail(page, url, detail) {
  const path = join(OUT, "failure.png");
  await page.screenshot({ path, fullPage: true }).then(
    () => (screenshot = relative(ROOT, path)),
    () => undefined,
  );
  throw new SmokeError("render the page", url, detail);
}

/** @param {unknown} error */
function report(error) {
  const lines = ["smoke: FAILED"];
  if (error instanceof SmokeError) {
    lines.push(
      `  step:   ${error.step}`,
      `  target: ${error.target}`,
      `  error:  ${error.message}`,
    );
  } else {
    lines.push(
      `  error:  ${error instanceof Error ? (error.stack ?? error.message) : String(error)}`,
    );
  }
  const [first, ...more] = browserErrors;
  if (first !== undefined) lines.push(`  first browser error: ${first}`);
  for (const error of more.slice(0, 4)) lines.push(`  then: ${error}`);
  if (screenshot !== null) lines.push(`  screenshot: ${screenshot}`);
  try {
    const log = readFileSync(join(OUT, "backend.log"), "utf8")
      .trimEnd()
      .split("\n");
    lines.push(
      "  backend log (last 20 lines):",
      ...log.slice(-20).map((line) => `    ${line}`),
    );
  } catch {
    // No backend log yet.
  }
  console.error(lines.join("\n"));
}

process.on("exit", killBackend);
for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"]) {
  process.on(signal, () => {
    killBackend();
    process.exit(130);
  });
}

rmSync(OUT, { recursive: true, force: true });
mkdirSync(OUT, { recursive: true });
let code = 0;
try {
  const port = await freePort();
  const api = `http://127.0.0.1:${String(port)}`;
  await startBackend(api, port);
  const name = await seedAndRead(api);
  await checkPage(api, name);
  console.log(
    `smoke: passed (${JSON.stringify(name)} came back from the API and rendered)`,
  );
} catch (error) {
  report(error);
  code = 1;
} finally {
  await stopBackend();
}
process.exit(code);
