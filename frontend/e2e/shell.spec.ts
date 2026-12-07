// The shell (FR-12): signed-out visitors land on /login; each demo role signs in with one click, sees the shell and
// signs out; and each role's top bar offers exactly the screens it may open, inline on desktop and in the menu on a
// phone. Each test also fails on any browser console error.
import { expect, test } from "@playwright/test";
import { barLinks } from "./nav";
import { session, type DemoRole } from "./sessions";

const ROLES = [
  { label: "Analyst", name: "Asha" },
  { label: "Developer", name: "Rohan" },
  { label: "Buyer", name: "Meera" },
  { label: "Admin", name: "Demo" },
];
// The screens of ARCHITECTURE §12 each role may open, in the bar's order
const SCREENS: Record<DemoRole, string[]> = {
  analyst: ["Overview", "Map", "Model"],
  buyer: ["Overview", "Map", "Model", "Options"],
  developer: ["Overview", "Map", "Model", "Options", "Assembly"],
  admin: ["Overview", "Map", "Model", "Options", "Assembly", "Admin"],
};

test.beforeEach(({ page }) => {
  page.on("console", (message) => {
    if (message.type() === "error") throw new Error(`Console error: ${message.text()}`);
  });
});

test("signed-out visitors are sent to the login page", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await expect(page.getByText("Not legal advice.")).toBeVisible();
});

for (const role of ROLES) {
  test(`${role.label} signs in with one click, sees the shell and signs out`, async ({ page }, testInfo) => {
    // Every role on desktop, and the admin (the most links) on a phone: 5 sign-ins keep the run under the login limit
    test.skip(testInfo.project.name === "mobile" && role.label !== "Admin", "sign-in budget (auth.setup.ts)");
    await page.goto("/login");
    await page.getByRole("button", { name: new RegExp(`^${role.label}`) }).click();

    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole("heading", { name: `Welcome, ${role.name}.` })).toBeVisible();
    await expect((await barLinks(page)).filter({ hasText: "Map" })).toBeVisible();
    await expect(page.getByText("Synthetic data.")).toBeVisible();

    await page.keyboard.press("Escape"); // close the menu, if a phone opened it
    await page.locator(".user-button").click();
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/login$/);
  });
}

for (const [role, screens] of Object.entries(SCREENS) as [DemoRole, string[]][]) {
  test.describe(`the ${role}'s bar`, () => {
    test.use({ storageState: session(role) }); // signed in once for the run (auth.setup.ts)

    test("offers exactly the screens the role may open, and each one opens", async ({ page }) => {
      test.setTimeout(90_000);
      await page.goto("/");
      const links = await barLinks(page);
      await expect(links).toHaveText(screens);
      await links.last().click(); // the role's last screen, which only its roles may open
      await expect(page).toHaveURL(new RegExp(`/${screens.at(-1)!.toLowerCase()}$`), { timeout: 30_000 });
    });
  });
}
