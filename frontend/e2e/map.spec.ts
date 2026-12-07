// P3: the map loads, search finds a parcel and opens its summary, and its dossier shows the title chain and the
// record gaps (FR-2–FR-5); P7: Enter never picks a hit the previous search left on screen. Fails on any browser console
// error.
import { expect, test } from "@playwright/test";
import { openScreen } from "./nav";
import { session } from "./sessions";

// Right after `make up` the development server compiles each page on its first visit (the map's with MapLibre),
// which can take longer than the usual 5 s
const FIRST_VISIT = { timeout: 30_000 };

test.use({ storageState: session("analyst") }); // signed in once for the run (auth.setup.ts)

test.beforeEach(async ({ page }) => {
  page.on("console", (message) => {
    if (message.type() === "error") throw new Error(`Console error: ${message.text()}`);
  });
  await page.goto("/");
});

test("find a parcel on the map and read its chain and gaps", async ({ page }) => {
  test.setTimeout(90_000);
  await openScreen(page, "Map");
  await expect(page.locator(".maplibregl-canvas")).toBeVisible(FIRST_VISIT);
  await expect(page.getByText("Expected disputes")).toBeVisible(); // the legend of the zoomed-out heatmap

  await page.getByRole("searchbox", { name: /Find a parcel/ }).fill("Hinjawadi 12");
  await page.getByRole("list", { name: "Parcels found" }).getByRole("button").first().click();
  const summary = page.getByRole("complementary", { name: "Parcel summary" });
  await expect(summary.getByRole("heading", { name: /^Survey 12/ })).toBeVisible();
  await expect(page).toHaveURL(/\/map#16\.50\//); // flew to the parcel, and the view is in the URL

  await summary.getByRole("link", { name: "Open dossier" }).click();
  await expect(page).toHaveURL(/\/parcels\/\d+$/, FIRST_VISIT);
  await expect(page.getByRole("heading", { name: /^Survey 12/ })).toBeVisible(FIRST_VISIT);
  await expect(page.getByRole("group", { name: /^Title chain: \d+ deeds?/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Record gaps" })).toBeVisible();
  await expect(page.getByText(/of 6/)).toBeVisible(); // evidence completeness
});

test("Enter picks a hit of the current search, never one the last search left on screen", async ({ page }) => {
  test.setTimeout(90_000);
  await page.goto("/map");
  const search = page.getByRole("searchbox", { name: /Find a parcel/ });
  const hit = (name: RegExp) => page.getByRole("list", { name: "Parcels found" }).getByRole("button", { name }).first();
  const summary = page.getByRole("complementary", { name: "Parcel summary" });
  await search.fill("Jejuri 3");
  await expect(hit(/^Jejuri 3\b/)).toBeVisible(FIRST_VISIT);

  // Hold the next search's answer, so Jejuri 3's hits are still listed when Enter is pressed
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(/\/api\/v1\/parcels\/search\?q=Jejuri%2035$/, async (route) => {
    await held;
    await route.continue();
  });
  await search.fill("Jejuri 35");
  await search.press("Enter");
  await page.waitForTimeout(500); // a stale pick would open the summary at once
  await expect(summary).toBeHidden();

  release();
  await expect(hit(/^Jejuri 35\b/)).toBeVisible();
  await search.press("Enter");
  await expect(summary.getByRole("heading", { name: /^Survey 35\b/ })).toBeVisible();
});
