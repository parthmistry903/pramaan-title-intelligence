// P6: on the demo parcel's dossier a buyer's cures lower the risk and raise the bayana (FR-10), and an analyst's evidence
// report shows its SHA-256 and downloads as the exact JSON that hash names, with the footer's disclaimers (FR-11).
// Fails on any console error.
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";
import { demoParcel } from "./demo-parcel";
import { session } from "./sessions";

const FIRST_VISIT = { timeout: 30_000 }; // the development server compiles each page on its first visit

test.beforeEach(({ page }) => {
  test.setTimeout(90_000);
  page.on("console", (message) => {
    if (message.type() === "error") throw new Error(`Console error: ${message.text()}`);
  });
});

test.describe("a buyer", () => {
  test.use({ storageState: session("buyer") });

  test("ticks the cures the seller could deliver and sees the risk fall and the bayana rise", async ({ page }) => {
    await page.goto(`/parcels/${await demoParcel(page)}#whatif`);
    const whatif = page.getByRole("region", { name: "What if the seller cures it?" });
    await expect(whatif.getByText("Pick a cure to see what it is worth.")).toBeVisible(FIRST_VISIT);
    await expect(whatif).toBeInViewport(); // the link's #whatif scrolled to it once the dossier loaded
    await whatif.getByRole("checkbox", { name: /^Obtain the release deed/ }).check();
    await whatif.getByRole("checkbox", { name: /^Complete the mutation/ }).check();
    await expect(whatif.getByText(/^about \d+ in 10 → (about \d+|fewer than 1) in 10$/)).toBeVisible();
    await expect(whatif.getByText(/^₹[\d,]+ → ₹[\d,]+$/)).toBeVisible();
    await expect(whatif.getByText("Low risk")).toBeVisible(); // Medium → Low for this parcel
    await whatif.getByRole("checkbox", { name: /^Complete the mutation/ }).uncheck();
    await expect(whatif.getByRole("checkbox", { checked: true })).toHaveCount(1);
  });
});

test.describe("an analyst", () => {
  test.use({ storageState: session("analyst") });

  test("opens the evidence report, and its JSON download hashes to the SHA-256 it shows", async ({ page }) => {
    await page.goto(`/parcels/${await demoParcel(page)}`);
    await page.getByRole("link", { name: "Evidence report" }).click();
    const sheet = page.getByRole("article", { name: "Survey 35, Jejuri" });
    await expect(sheet).toBeVisible(FIRST_VISIT);
    await expect(sheet.getByRole("heading", { name: "Findings" })).toBeVisible();
    const hash = await sheet.getByText(/^[0-9a-f]{64}$/).first().textContent(); // the report's, shown first

    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("link", { name: "Download JSON" }).click(),
    ]);
    expect(download.suggestedFilename()).toMatch(/^pramaan-report-\d{14}\.json$/);
    const bytes = await readFile(await download.path());
    expect(createHash("sha256").update(bytes).digest("hex")).toBe(hash);
    // The JSON carries the disclaimers word for word as the footer printed under the report
    await expect(page.locator("footer.disclaimer li")).toHaveText(JSON.parse(bytes.toString()).disclaimers);
    await expect(page.getByRole("button", { name: "Print or save as PDF" })).toBeVisible();
  });
});
