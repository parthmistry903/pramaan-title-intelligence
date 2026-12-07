// P3: the map loads, search finds a parcel and opens its summary, and its dossier shows the title chain and the
// record gaps (FR-2–FR-5). Fails on any browser console error.
import { expect, test } from "@playwright/test";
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
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Map" }).click();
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
