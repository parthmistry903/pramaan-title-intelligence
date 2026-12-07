// P9: the static snapshot site with no backend. Every role signs in and opens each of its screens under the banner; the
// buyer runs a deal through the in-tab escrow ledger; the analyst's report downloads as the bytes its SHA-256 names;
// the developer's recorded site is priced and split; the admin's retrain says it needs the live stack; and axe finds no
// WCAG 2.2 AA violation on any screen in either theme. Every number checked here is one the backend recorded (SEED 42).
// Fails on any console error.
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { barLinks, openScreen } from "../e2e/nav";

const WCAG_AA = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
const DEMO = 2535; // Survey 35, Jejuri: the guided demo's parcel on SEED 42
const COMMON = ["Overview", "Map", "Model"];
const SCREENS: Record<string, string[]> = {
  Analyst: [...COMMON, "Under the hood"],
  Buyer: [...COMMON, "Options", "Under the hood"],
  Developer: [...COMMON, "Options", "Assembly", "Under the hood"],
  Admin: [...COMMON, "Options", "Assembly", "Admin", "Under the hood"],
};
// What each screen shows once its recorded data has arrived
const READY: Record<string, (page: Page) => Promise<void>> = {
  Overview: (page) => expect(page.getByText("Survey 35, Jejuri")).toBeVisible(),
  Map: (page) => expect(page.getByText("Expected disputes")).toBeVisible(),
  Model: (page) => expect(page.getByRole("group", { name: "Reliability diagram" })).toBeVisible(),
  Options: (page) => expect(page.getByRole("region", { name: "Wallet balance" })).toBeVisible(),
  Assembly: (page) => expect(page.getByRole("heading", { name: "Pick two or more adjoining parcels" })).toBeVisible(),
  Admin: (page) => expect(page.getByRole("heading", { name: "Score drift" })).toBeVisible(),
  "Under the hood": (page) => expect(page.getByRole("heading", { name: "Measured, not claimed" })).toBeVisible(),
};

test.beforeEach(({ page }) => {
  page.on("console", (message) => {
    if (message.type() === "error") throw new Error(`Console error: ${message.text()}`);
  });
});

async function signIn(page: Page, role: string) {
  await page.goto("/login/");
  await page.getByRole("button", { name: new RegExp(`^${role}`) }).click();
  await expect(page.getByRole("heading", { name: "Guided demo" })).toBeVisible();
}

for (const [role, screens] of Object.entries(SCREENS)) {
  test(`${role}: the banner on every screen, and every screen of the role works`, async ({ page }) => {
    await signIn(page, role);
    await expect((await barLinks(page)).locator(".nav-label")).toHaveText(screens);
    await page.keyboard.press("Escape"); // close the phone menu barLinks opened
    for (const screen of screens) {
      await openScreen(page, screen);
      await READY[screen](page);
      await expect(page.getByRole("complementary", { name: "About this snapshot" })).toContainText("v1-8e40ce03");
    }
  });
}

test("a buyer cures, prices and buys the demo parcel through the in-tab escrow ledger", async ({ page }) => {
  await signIn(page, "Buyer");
  await page.goto(`/parcels/${DEMO}/`);
  const whatif = page.getByRole("region", { name: "What if the seller cures it?" });
  await whatif.getByRole("checkbox", { name: /Complete the mutation/ }).check();
  await expect(whatif.getByText(/→/).first()).toBeVisible();

  const price = page.getByRole("region", { name: "Price & lock" });
  await expect(price.getByLabel("Strike: the agreed price (₹)")).toHaveValue("11951000"); // the parcel's value
  await price.getByRole("button", { name: "Get a price" }).click();
  await expect(price.getByText(/^Monte Carlo agrees with the lattice within \d+\.\d%/)).toBeVisible();
  await price.getByRole("button", { name: /^Issue the option for ₹/ }).click();
  await price.getByRole("link", { name: "Open Options" }).click();

  const deal = page.getByRole("region", { name: /^Survey / });
  await deal.getByRole("button", { name: /^Pay the ₹[\d,]+ bayana into escrow$/ }).click();
  await expect(deal.getByText("Bayana paid into escrow")).toBeVisible();
  await deal.getByRole("button", { name: /^Exercise: pay the remaining ₹/ }).click();
  await expect(deal.getByText(/^Done: the seller was paid ₹1,19,51,000 and escrow is empty\.$/)).toBeVisible();
  await expect(deal.getByRole("table").getByRole("row", { name: /^(Your wallet|Escrow|Seller)/ })).toHaveCount(6);
  // ₹25 crore less the ₹1,19,51,000 price: the bayana counted toward it
  await expect(page.getByRole("region", { name: "Wallet balance" })).toContainText("₹23,80,49,000");
});

test("an analyst re-scores the demo parcel and downloads its report as the bytes its SHA-256 names", async ({ page }) => {
  await signIn(page, "Analyst");
  await page.goto(`/parcels/${DEMO}/`);
  const risk = page.getByRole("region", { name: "Dispute risk" });
  await expect(risk.getByText("29%")).toBeVisible();
  await risk.getByRole("button", { name: "Re-score" }).click();
  await expect(risk.getByRole("button", { name: "Re-score" })).toBeEnabled();
  await expect(risk.getByText("29%")).toBeVisible(); // the model is deterministic: the same score

  await page.getByRole("link", { name: "Evidence report" }).click();
  const sheet = page.getByRole("article", { name: "Survey 35, Jejuri" });
  const hash = await sheet.getByText(/^[0-9a-f]{64}$/).first().textContent();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: "Download JSON" }).click(),
  ]);
  expect(createHash("sha256").update(await readFile(await download.path())).digest("hex")).toBe(hash);
});

test("a developer opens the recorded site, takes out its unscored parcel, prices it and splits it", async ({ page }) => {
  await signIn(page, "Developer");
  await openScreen(page, "Assembly");
  await page.getByRole("link", { name: /^Open the recorded site/ }).click();
  await expect(page.getByRole("heading", { name: "One site" })).toBeVisible();
  await expect(page.getByText(/^Not priced: take out survey 33/)).toBeVisible();
  await page.getByRole("button", { name: "Take out survey 33" }).click();
  await expect(page.getByRole("heading", { name: "One site" })).toBeVisible();
  await page.getByRole("button", { name: "Price the site" }).click();
  await expect(page.getByText("Chance the assembly closes")).toBeVisible();
  await page.getByRole("button", { name: "Take out survey 35" }).click();
  await expect(page.getByRole("heading", { name: "2 separate pieces" })).toBeVisible();
});

test("the map finds the demo parcel, and the admin's retrain points to the live stack", async ({ page }) => {
  await signIn(page, "Admin");
  await openScreen(page, "Map");
  await page.getByRole("searchbox", { name: /Find a parcel/ }).fill("Jejuri 35");
  await page.getByRole("list", { name: "Parcels found" }).getByRole("button", { name: /^Jejuri 35\b/ }).click();
  const summary = page.getByRole("complementary", { name: "Parcel summary" });
  await summary.getByRole("link", { name: "Open dossier" }).click();
  await expect(page.getByRole("heading", { name: "Title chain" })).toBeVisible();

  await openScreen(page, "Admin");
  await page.getByRole("button", { name: "Retrain" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Retraining trains on the worker" })).toContainText(
    "Run Pramaan live",
  );
});

test.describe("accessibility", () => {
  test.use({ reducedMotion: "reduce" });
  const PAGES: [path: string, ready: (page: Page) => Promise<void>][] = [
    ["/", READY.Overview],
    ["/map/", READY.Map],
    [`/parcels/${DEMO}/`, (page) => expect(page.getByText("Pick a cure to see what it is worth.")).toBeVisible()],
    [`/parcels/${DEMO}/report/`, (page) => expect(page.getByRole("article")).toBeVisible()],
    ["/options/", READY.Options],
    ["/assembly/?ids=2534,2535,2536", (page) => expect(page.getByRole("heading", { name: "One site" })).toBeVisible()],
    ["/model/", READY.Model],
    ["/admin/", READY.Admin],
    ["/under-the-hood/", READY["Under the hood"]],
  ];
  for (const theme of ["dark", "light"]) {
    test(`every screen passes axe's WCAG 2.2 AA checks, ${theme} theme`, async ({ page, baseURL }) => {
      test.setTimeout(120_000);
      await page.context().addCookies([{ name: "theme", value: theme, url: baseURL! }]); // as the theme switch sets it
      const axe = async (path: string) => {
        const { violations } = await new AxeBuilder({ page }).withTags(WCAG_AA).analyze();
        expect(violations.map((v) => `${path} ${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(" | ")}`)).toEqual(
          [],
        );
      };
      await page.goto("/login/");
      await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
      await axe("/login/");
      await page.getByRole("button", { name: /^Admin/ }).click(); // the admin may open every screen
      await READY.Overview(page);
      for (const [path, ready] of PAGES) {
        await page.goto(path);
        await ready(page);
        await axe(path);
      }
    });
  }
});
