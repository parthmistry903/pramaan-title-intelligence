// P7: every role follows the Overview's guided demo from start to finish (NFR-11): each step's link opens the place it
// names, and the step is then done there, on the demo parcel (Survey 35, Jejuri): find it on the map, read its chain and
// gaps, score it or read its risk, cure it, then price and lock its bayana or export its evidence report. Fails on any
// console error.
import { expect, test, type Page } from "@playwright/test";
import { ROLES, session, type DemoRole } from "./sessions";

const FIRST_VISIT = { timeout: 30_000 }; // the development server compiles each page on its first visit
const STEPS: Record<DemoRole, string[]> = {
  analyst: ["Find a parcel", "Read its title chain and gaps", "Score it", "Try a cure", "Export the evidence report"],
  developer: ["Find a parcel", "Read its title chain and gaps", "Read its risk", "Try a cure", "Price and lock the bayana"],
  buyer: ["Find a parcel", "Read its title chain and gaps", "Read its risk", "Try a cure", "Price and lock the bayana"],
  admin: ["Find a parcel", "Read its title chain and gaps", "Score it", "Try a cure", "Price and lock the bayana"],
};

/** Back to the Overview, then the guided demo's link for step `n`, once the demo has found its parcel (until then the
 * links lead to the map) */
async function step(page: Page, n: number) {
  await page.goto("/");
  const demo = page.getByRole("region", { name: "Guided demo" });
  await expect(demo.getByText("Survey 35, Jejuri")).toBeVisible(FIRST_VISIT);
  await demo.getByRole("link", { name: new RegExp(`^Step ${n}:`) }).click();
}

for (const role of ROLES) {
  test.describe(`the ${role}`, () => {
    test.use({ storageState: session(role) }); // signed in once for the run (auth.setup.ts)

    test("follows the guided demo from start to finish", async ({ page }) => {
      test.setTimeout(180_000);
      page.on("console", (message) => {
        if (message.type() === "error") throw new Error(`Console error: ${message.text()}`);
      });
      await page.goto("/");
      const demo = page.getByRole("region", { name: "Guided demo" });
      await expect(demo.getByText("Survey 35, Jejuri")).toBeVisible(FIRST_VISIT);
      await expect(demo.getByRole("heading", { level: 3 })).toHaveText(STEPS[role]);

      // 1. Find a parcel: search the map, Enter picks the hit, then its dossier
      await step(page, 1);
      const search = page.getByRole("searchbox", { name: /Find a parcel/ });
      await search.fill("Jejuri 35");
      const hits = page.getByRole("list", { name: "Parcels found" });
      await expect(hits.getByRole("button", { name: /^Jejuri 35\b/ })).toBeVisible(FIRST_VISIT);
      await search.press("Enter");
      const summary = page.getByRole("complementary", { name: "Parcel summary" });
      await expect(summary.getByRole("heading", { name: /^Survey 35\b/ })).toBeVisible();
      await summary.getByRole("link", { name: "Open dossier" }).click();
      await expect(page.getByRole("heading", { name: /^Survey 35\b/ })).toBeVisible(FIRST_VISIT);

      // 2. Read its title chain and gaps
      await step(page, 2);
      await expect(page.locator("#chain")).toBeInViewport(FIRST_VISIT);
      await expect(page.getByRole("group", { name: /^Title chain: \d+ deeds?/ })).toBeVisible();
      await expect(page.getByRole("heading", { name: "Record gaps" })).toBeVisible();

      // 3. Score it on the worker (analysts, admins), or read its risk: in plain words for buyers
      await step(page, 3);
      const risk = page.getByRole("region", { name: "Dispute risk" });
      await expect(risk).toBeInViewport(FIRST_VISIT);
      if (role === "analyst" || role === "admin") {
        await risk.getByRole("button", { name: "Re-score" }).click();
        await expect(risk.getByRole("button", { name: "Re-score" })).toBeEnabled({ timeout: 20_000 });
        await expect(risk.getByRole("alert")).toHaveCount(0);
      }
      await expect(risk.getByText(role === "buyer" ? /in 10 parcels with records like these/ : /^\d+%$/)).toBeVisible();

      // 4. Try a cure: the two that apply take this parcel from Medium to Low
      await step(page, 4);
      const whatif = page.getByRole("region", { name: "What if the seller cures it?" });
      await expect(whatif.getByText("Pick a cure to see what it is worth.")).toBeVisible(FIRST_VISIT);
      await whatif.getByRole("checkbox", { name: /^Obtain the release deed/ }).check();
      await whatif.getByRole("checkbox", { name: /^Complete the mutation/ }).check();
      await expect(whatif.getByText("Low risk")).toBeVisible();

      // 5. Price the bayana on the worker, issue the option and pay into escrow; analysts export the report instead
      await step(page, 5);
      if (role === "analyst") {
        await expect(page.getByRole("article", { name: "Survey 35, Jejuri" })).toBeVisible(FIRST_VISIT);
        await expect(page.getByRole("link", { name: "Download JSON" })).toBeVisible();
        return;
      }
      const price = page.getByRole("region", { name: "Price & lock" });
      await expect(price).toBeInViewport(FIRST_VISIT);
      await price.getByRole("button", { name: "Get a price" }).click();
      await expect(price.getByText(/^Monte Carlo agrees with the lattice within \d+\.\d%/)).toBeVisible({
        timeout: 20_000,
      });
      await price.getByRole("button", { name: /^Issue the option for ₹/ }).click();
      await expect(price.getByText(/^Option #\d+ issued\./)).toBeVisible();
      // At once: the Options page must show the new option even though the Overview read the wallet a moment ago
      await price.getByRole("link", { name: "Open Options" }).click();
      const deal = page.getByRole("region", { name: /^Survey 35/ });
      await deal.getByRole("button", { name: /^Pay the ₹[\d,]+ bayana into escrow$/ }).click(FIRST_VISIT);
      await expect(deal.getByText("Bayana paid into escrow")).toBeVisible();
    });
  });
}
