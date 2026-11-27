// Run after the web build with Playwright available, as for the other browser checks.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const server = await createServer({
  root: fileURLToPath(new URL("../", import.meta.url)), configLoader: "runner",
  cacheDir: "../.codex-tmp/vite-driver-layout-tests",
  server: { middlewareMode: true, hmr: false, ws: false }, appType: "custom",
});
const { chromium } = createRequire(import.meta.url)("playwright");
try {
  const { DriverFocusView } = await server.ssrLoadModule("/views/DriverFocusView.tsx");
  const { EMPTY_RACE_STATE } = await server.ssrLoadModule("/domain/protocol.ts");
  const state = {
    ...EMPTY_RACE_STATE, session: { ...EMPTY_RACE_STATE.session, session_kind: "race" },
    drivers: { "12": { number: "12", name: "Kimi ANTONELLI", team: "Mercedes", position: 5,
      compound: "SOFT", tyre_age: 14, pit_count: 1, availability: {} } },
  };
  const markup = renderToStaticMarkup(createElement(DriverFocusView, {
    state, driverNumber: "12", sessionLayout: "race", viewingMode: "live", positionMode: "unavailable",
    history: { observations: [], pitEvents: [{ ordinal: 1, lap: 12, previousCompound: "MEDIUM",
      newCompound: "SOFT", stopDuration: 2.4, pitLaneDuration: 22.8 }] },
  }));
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    await page.setContent(`<main class="app-shell view-driver" style="--ui-scale:.8"><div class="workspace"><div class="secondary-view-content">${markup}</div></div></main>`);
    const assets = new URL("../dist/assets/", import.meta.url);
    for (const name of (await readdir(assets)).filter((file) => file.endsWith(".css"))) {
      await page.addStyleTag({ path: fileURLToPath(new URL(name, assets)) });
    }
    const grid = page.locator(".driver-focus-grid");
    for (const width of [320, 390, 430, 900]) {
      await page.setViewportSize({ width, height: 844 });
      const bounds = await grid.boundingBox();
      let bottom = bounds.y;
      for (const card of await grid.locator(":scope > *").all()) {
        const box = await card.boundingBox();
        assert.ok(box.y >= bottom && Math.abs(box.width - bounds.width) < 1, `Stack full-width driver cards at ${width}px`);
        assert.ok(await card.evaluate((el) => el.scrollWidth <= el.clientWidth + 1), `Fit card contents at ${width}px`);
        bottom = box.y + box.height;
      }
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    const current = await grid.locator(".driver-current").boundingBox();
    const strategy = await grid.locator(".driver-pirelli-context").boundingBox();
    assert.ok(strategy.y === current.y && strategy.x > current.x, "Desktop keeps the multi-column layout");
  } finally { await browser.close(); }
} finally { await server.close(); }
