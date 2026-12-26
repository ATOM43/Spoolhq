// The part of `just smoke` that reports on the app's pages to SpoolHQ.
//
// SpoolHQ names the pages that are due in the JSON file SPOOLHQ_UI_PAGES and reads what was
// found on them from SPOOLHQ_UI_REPORT. This only collects; SpoolHQ decides. Without the
// variables (a run by hand) nothing is opened and nothing is written.
import { readFileSync, writeFileSync } from "node:fs";

import { PATHS } from "./smoke-pages.js";

const PAGE_TIMEOUT_MS = 15_000;
// The page is idle by then; this is for a screen that still renders.
const MARKER_TIMEOUT_MS = 2_000;
const MAX_LINKS = 100;
const MAX_TEXT = 80;

/** @typedef {{ screen: string, route: string }} Asked */
/** @typedef {import("./smoke-pages.js").Seeded} Seeded */

/**
 * @param {Asked} asked
 * @param {Seeded} seeded
 */
function pathOf({ screen, route }, seeded) {
  if (Object.hasOwn(PATHS, screen)) return String(PATHS[screen]?.(seeded));
  if (!route.includes("/:")) return route;
  throw new Error(
    `the route ${route} has a parameter and frontend/scripts/smoke-pages.js has no entry for '${screen}'`,
  );
}

/** @param {import("playwright").Page} page */
async function look(page) {
  return {
    shells: await page.locator("[data-shell]:visible").count(),
    screens: await page
      .locator("[data-shell] [data-screen]:visible")
      .evaluateAll((found) =>
        found.map((element) => element.getAttribute("data-screen") ?? ""),
      ),
    links: (
      await page
        .locator("[data-shell] a[href]:visible")
        .evaluateAll((found) =>
          found
            .filter((link) => link.closest("[data-screen]") === null)
            .map((link) => link.textContent || link.getAttribute("aria-label")),
        )
    )
      .slice(0, MAX_LINKS)
      .map((text) =>
        (text ?? "").replace(/\s+/g, " ").trim().slice(0, MAX_TEXT),
      ),
  };
}

/**
 * Opens every page SpoolHQ asked for and writes the report. A page that can't be opened is
 * reported, and the next one is still opened.
 * @param {(where: string) => Promise<import("playwright").Page>} newPage a page whose browser
 *   errors are collected, named after `where`
 * @param {string} base the address the app is served at
 * @param {Seeded} seeded
 * @returns {Promise<number>} how many pages were asked for
 */
export async function reportPages(newPage, base, seeded) {
  const { SPOOLHQ_UI_PAGES: from, SPOOLHQ_UI_REPORT: to } = process.env;
  if (!from || !to) return 0;
  /** @type {{ pages: Asked[] }} */
  const { pages } = JSON.parse(readFileSync(from, "utf8"));
  const report = [];
  for (const asked of pages) {
    let url = asked.route;
    try {
      url = pathOf(asked, seeded);
      if (!url.startsWith("/")) throw new Error(`${url} is not a path`);
      const page = await newPage(url);
      try {
        // Appended, not resolved: a path can't lead to another host.
        const response = await page.goto(new URL(base).origin + url, {
          waitUntil: "networkidle",
          timeout: PAGE_TIMEOUT_MS,
        });
        if (response && !response.ok())
          throw new Error(`HTTP ${String(response.status())}`);
        await page
          .locator(`[data-shell] [data-screen="${asked.screen}"]:visible`)
          .first()
          .waitFor({ timeout: MARKER_TIMEOUT_MS })
          .catch(() => undefined);
        const found = await look(page);
        report.push({ screen: asked.screen, url, opened: true, ...found });
      } finally {
        await page.close();
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      report.push({
        screen: asked.screen,
        url,
        opened: false,
        reason: message.split("\n")[0]?.slice(0, 300) ?? "",
      });
    }
  }
  writeFileSync(to, JSON.stringify({ version: 1, pages: report }));
  return pages.length;
}
