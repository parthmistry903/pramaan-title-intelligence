// P6: a developer selects three parcels in a row on the map, checks them as one site whose middle parcel is a holdout,
// prices the site, then takes the middle parcel out and the site breaks in two (FR-9). Fails on any console error.
import { expect, test } from "@playwright/test";
import { session } from "./sessions";

const FIRST_VISIT = { timeout: 30_000 }; // the development server compiles each page on its first visit

test.use({ storageState: session("developer") }); // signed in once for the run (auth.setup.ts)

test.beforeEach(({ page }) => {
  page.on("console", (message) => {
    if (message.type() === "error") throw new Error(`Console error: ${message.text()}`);
  });
});

test("a site of three parcels in a row: one piece, priced, and two pieces without its middle", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto("/map");
  await expect(page.locator(".maplibregl-canvas")).toBeVisible(FIRST_VISIT);
  for (const survey of ["34", "35", "36"]) {
    await page.getByRole("searchbox", { name: /Find a parcel/ }).fill(`Jejuri ${survey}`);
    // By name: the list keeps the last query's hits until the new ones arrive
    const hit = new RegExp(`^Jejuri ${survey}\\b`);
    await page.getByRole("list", { name: "Parcels found" }).getByRole("button", { name: hit }).click();
    const summary = page.getByRole("complementary", { name: "Parcel summary" });
    await expect(summary.getByRole("heading", { name: new RegExp(`^Survey ${survey}\\b`) })).toBeVisible();
    await summary.getByRole("button", { name: "Add to selection" }).click();
  }
  await page.getByRole("link", { name: "Check assembly" }).click();

  await expect(page.getByRole("heading", { name: "One site" })).toBeVisible(FIRST_VISIT);
  await expect(page.getByRole("img", { name: "Map of the 3 parcels: one site" })).toBeVisible();
  const middle = page.getByRole("listitem").filter({ hasText: "Survey 35, Jejuri" });
  await expect(middle.getByText("Splits the site")).toBeVisible();

  await page.getByRole("button", { name: "Price the site" }).click();
  await expect(page.getByText("Chance the assembly closes")).toBeVisible({ timeout: 20_000 });

  await page.getByRole("button", { name: "Take out survey 35" }).click(); // FR-9's acceptance test, in the browser
  await expect(page.getByRole("heading", { name: "2 separate pieces" })).toBeVisible();
  await expect(page.getByText("Not priced: price the site once it is one piece.")).toBeVisible();
});
