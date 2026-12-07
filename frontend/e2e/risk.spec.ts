// P4: the dossier's risk section for an analyst (probability, reasons, re-score through the worker) and for a buyer
// (plain words and the cue to call an advocate), and the model card (FR-6, NFR-6, NFR-13). Fails on any console error.
import { expect, test, type Page } from "@playwright/test";
import { session } from "./sessions";

const FIRST_VISIT = { timeout: 30_000 }; // the development server compiles each page on its first visit

test.beforeEach(async ({ page }) => {
  test.setTimeout(90_000);
  page.on("console", (message) => {
    if (message.type() === "error") throw new Error(`Console error: ${message.text()}`);
  });
});

/** A parcel near Hinjawadi with the given risk tier, read from the map's viewport API */
async function parcelWith(page: Page, tier: string): Promise<number> {
  const response = await page.request.get("/api/v1/parcels?bbox=73.70,18.55,73.80,18.65");
  const { features } = await response.json();
  return features.find((feature: { properties: { risk_tier: string } }) => feature.properties.risk_tier === tier).id;
}

test.describe("an analyst", () => {
  test.use({ storageState: session("analyst") }); // signed in once for the run (auth.setup.ts)

  test("reads the score and its reasons, and re-scores the parcel", async ({ page }) => {
    await page.goto(`/parcels/${await parcelWith(page, "HIGH")}`);
    const risk = page.getByRole("region", { name: "Dispute risk" });
    await expect(risk.getByText(/^\d+%$/)).toBeVisible(FIRST_VISIT);
    await expect(risk.getByText("High risk")).toBeVisible();
    const reasons = risk.getByRole("list", { name: "The facts that moved the score most" }).getByRole("listitem");
    await expect(reasons).not.toHaveCount(0);
    await expect(risk.getByText(/^v1-[0-9a-f]{8}$/)).toBeVisible();

    await risk.getByRole("button", { name: "Re-score" }).click();
    await expect(risk.getByRole("button", { name: "Scoring…" })).toBeDisabled();
    await expect(risk.getByRole("button", { name: "Re-score" })).toBeEnabled({ timeout: 20_000 });
    await expect(risk.getByRole("alert")).toHaveCount(0);

    // Analysts verify titles; they do not trade (P5): no Price & lock, no Options page
    await expect(page.getByRole("region", { name: "Price & lock" })).toHaveCount(0);
    await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Options" })).toHaveCount(0);
  });
});

test.describe("a buyer", () => {
  test.use({ storageState: session("buyer") });

  test("reads a high-risk parcel in plain words and is told to call an advocate", async ({ page }) => {
    await page.goto(`/parcels/${await parcelWith(page, "HIGH")}`);
    const risk = page.getByRole("region", { name: "Dispute risk" });
    await expect(risk.getByText(/in 10 parcels with records like these/)).toBeVisible(FIRST_VISIT);
    await expect(risk.getByRole("heading", { name: "What raises the risk" })).toBeVisible();
    await expect(risk.getByRole("heading", { name: "Escalate to an advocate" })).toBeVisible();
    await expect(risk.getByRole("button", { name: "Re-score" })).toHaveCount(0);
  });

  test("sees that a parcel with thin evidence is not scored: unclear, escalate", async ({ page }) => {
    await page.goto(`/parcels/${await parcelWith(page, "UNCLEAR")}`);
    const risk = page.getByRole("region", { name: "Dispute risk" });
    await expect(risk.getByText(/too little evidence to score this parcel/)).toBeVisible(FIRST_VISIT);
    await expect(risk.getByRole("heading", { name: "Escalate to an advocate" })).toBeVisible();
  });

  test("reads the model card: gold-set results against both baselines", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Model" }).click();
    await expect(page.getByRole("heading", { name: "Model card" })).toBeVisible(FIRST_VISIT);
    await expect(page.getByRole("row", { name: /^XGBoost, calibrated/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /^Logistic regression/ })).toBeVisible();
    await expect(page.getByRole("group", { name: "Reliability diagram" })).toBeVisible();
    await expect(page.getByRole("group", { name: "Coverage curve" })).toBeVisible();
    await page.getByText("Show the numbers").first().click();
    await expect(page.getByRole("columnheader", { name: "Disputed" })).toBeVisible();
  });
});
