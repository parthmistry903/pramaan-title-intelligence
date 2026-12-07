// P6: the Overview's guided demo works for every role (NFR-11): five steps on the demo parcel, titled for the role, and
// each step's link opens the place it names. Fails on any console error.
import { expect, test } from "@playwright/test";
import { ROLES, session, type DemoRole } from "./sessions";

const FIRST_VISIT = { timeout: 30_000 }; // the development server compiles each page on its first visit
const STEPS: Record<DemoRole, string[]> = {
  analyst: ["Find a parcel", "Read its title chain and gaps", "Score it", "Try a cure", "Export the evidence report"],
  developer: ["Find a parcel", "Read its title chain and gaps", "Read its risk", "Try a cure", "Price and lock the bayana"],
  buyer: ["Find a parcel", "Read its title chain and gaps", "Read its risk", "Try a cure", "Price and lock the bayana"],
  admin: ["Find a parcel", "Read its title chain and gaps", "Score it", "Try a cure", "Price and lock the bayana"],
};
// Where steps 1–4 land, and the dossier section then on screen (the map keeps its view in the hash)
const LANDS: { url: RegExp; section?: string }[] = [
  { url: /\/map(#.*)?$/ },
  { url: /\/parcels\/\d+#chain$/, section: "#chain" },
  { url: /\/parcels\/\d+#risk$/, section: "#risk" },
  { url: /\/parcels\/\d+#whatif$/, section: "#whatif" },
];

for (const role of ROLES) {
  test.describe(`the ${role}`, () => {
    test.use({ storageState: session(role) }); // signed in once for the run (auth.setup.ts)

    test("follows the five steps of the guided demo", async ({ page }) => {
      test.setTimeout(120_000);
      page.on("console", (message) => {
        if (message.type() === "error") throw new Error(`Console error: ${message.text()}`);
      });
      await page.goto("/");
      const demo = page.getByRole("region", { name: "Guided demo" });
      await expect(demo.getByText("Survey 35, Jejuri")).toBeVisible(FIRST_VISIT);
      await expect(demo.getByRole("heading", { level: 3 })).toHaveText(STEPS[role]);

      for (const [i, land] of LANDS.entries()) {
        await demo.getByRole("link", { name: new RegExp(`^Step ${i + 1}:`) }).click();
        await expect(page).toHaveURL(land.url, FIRST_VISIT);
        if (land.section) await expect(page.locator(land.section)).toBeInViewport(FIRST_VISIT);
        else await expect(page.getByRole("searchbox", { name: /Find a parcel/ })).toBeVisible(FIRST_VISIT);
        await page.goBack();
      }
      await demo.getByRole("link", { name: /^Step 5:/ }).click();
      if (role === "analyst") {
        await expect(page.getByRole("article", { name: "Survey 35, Jejuri" })).toBeVisible(FIRST_VISIT);
      } else {
        await expect(page.locator("#price")).toBeInViewport(FIRST_VISIT);
        await expect(page.getByRole("button", { name: "Get a price" })).toBeVisible();
      }
    });
  });
}
