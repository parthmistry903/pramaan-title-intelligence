// P5: a buyer prices a parcel's bayana on its dossier, issues the option and runs the deal through escrow on the Options
// page, to an exercise; and a tab showing an older version is refused, then the deal ends in a refund (FR-7, FR-8,
// NFR-5). Fails on any console error. Each run spends about two parcels' worth of the demo buyer's virtual ₹25 crore
// (`make reset` refills it), so it buys in Killari, where land is cheapest.
import { expect, test, type Page } from "@playwright/test";
import { session } from "./sessions";

const FIRST_VISIT = { timeout: 30_000 }; // the development server compiles each page on its first visit
const KILLARI = "76.593,18.060,76.614,18.081";

test.use({ storageState: session("buyer") }); // signed in once for the run (auth.setup.ts)

test.beforeEach(async ({ page }) => {
  test.setTimeout(90_000);
  page.on("console", (message) => {
    if (message.type() === "error") throw new Error(`Console error: ${message.text()}`);
  });
});

/** A low-risk parcel in Killari, from the map's viewport API */
async function lowRiskParcel(page: Page): Promise<number> {
  const { features } = await (await page.request.get(`/api/v1/parcels?bbox=${KILLARI}`)).json();
  return features.find((feature: { properties: { risk_tier: string } }) => feature.properties.risk_tier === "LOW").id;
}

test("a buyer prices a bayana, issues the option and exercises it through escrow", async ({ page }) => {
  await page.goto(`/parcels/${await lowRiskParcel(page)}`);
  const price = page.getByRole("region", { name: "Price & lock" });
  await expect(price.getByLabel("Strike: the agreed price (₹)")).toBeVisible(FIRST_VISIT);
  await price.getByRole("button", { name: "Get a price" }).click();
  await expect(price.getByText(/^Monte Carlo agrees with the lattice within \d+\.\d%/)).toBeVisible({
    timeout: 20_000,
  });
  await expect(price.getByText("Static DCF · the baseline")).toBeVisible();
  await price.getByRole("button", { name: /^Issue the option for ₹/ }).click();
  await expect(price.getByText(/^Option #\d+ issued\./)).toBeVisible();

  await price.getByRole("link", { name: "Open Options" }).click();
  const deal = page.getByRole("region", { name: /^Survey / });
  const lifecycle = deal.getByRole("list", { name: "Lifecycle" });
  await expect(lifecycle.getByRole("listitem")).toHaveCount(3, FIRST_VISIT); // issued, then two steps ahead
  await deal.getByRole("button", { name: /^Pay the ₹[\d,]+ bayana into escrow$/ }).click();
  await expect(deal.getByText("Bayana paid into escrow")).toBeVisible();
  await deal.getByRole("button", { name: /^Exercise: pay the remaining ₹/ }).click();
  await expect(deal.getByText(/^Done: the seller was paid ₹[\d,]+ and escrow is empty\.$/)).toBeVisible();
  await expect(lifecycle.getByRole("listitem")).toHaveText([/^Issued/, /^Bayana in escrow/, /^Exercised/]);
  await expect(deal.getByRole("table").getByRole("row", { name: /^(Your wallet|Escrow|Seller)/ })).toHaveCount(6);
  await expect(deal.getByRole("button", { name: /Walk away|Exercise/ })).toHaveCount(0); // nothing left to do
});

test("a tab showing an older version is refused, and a failed cure refunds the bayana", async ({ page }) => {
  // Issue an option through the API, as the dossier does
  const parcel = await lowRiskParcel(page);
  const { job_id } = await (await page.request.post("/api/v1/options/quote", { data: { parcel_id: parcel } })).json();
  const job = async () => (await page.request.get(`/api/v1/jobs/${job_id}`)).json();
  await expect.poll(async () => (await job()).status, { timeout: 20_000 }).toBe("SUCCESS");
  const issued = await page.request.post("/api/v1/options", {
    data: { quote_id: job_id },
    headers: { "Idempotency-Key": `e2e-${job_id}` },
  });
  const { id } = await issued.json();

  const older = await page.context().newPage(); // a second tab, opened while the option is still at version 1
  for (const tab of [page, older]) {
    await tab.goto(`/options?id=${id}`);
    await expect(tab.getByRole("button", { name: "Let it lapse" })).toBeVisible(FIRST_VISIT);
  }
  await page.getByRole("button", { name: /bayana into escrow$/ }).click();
  await expect(page.getByRole("button", { name: "Seller starts curing the title" })).toBeVisible();

  const stale = older.getByRole("region", { name: /^Survey / });
  await stale.getByRole("button", { name: "Let it lapse" }).click(); // made from version 1: refused (409)
  await expect(stale.getByRole("alert")).toContainText("This option changed since you read it");
  await stale.getByRole("button", { name: "Seller starts curing the title" }).click(); // it reloaded the option
  await stale.getByRole("button", { name: "Cure failed: refund the bayana" }).click();
  await expect(stale.getByText("Done: the bayana came back to your wallet and escrow is empty.")).toBeVisible();
});
