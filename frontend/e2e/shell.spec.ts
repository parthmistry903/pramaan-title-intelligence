// Smoke test for P1: signed-out visitors land on /login, and every demo role can sign in, see the shell
// and sign out again (FR-12). Each test also fails on any browser console error.
import { expect, test } from "@playwright/test";

const ROLES = [
  { label: "Analyst", name: "Asha" },
  { label: "Developer", name: "Rohan" },
  { label: "Buyer", name: "Meera" },
  { label: "Admin", name: "Demo" },
];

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
  test(`${role.label} signs in with one click, sees the shell and signs out`, async ({ page }) => {
    await page.goto("/login");
    await page.getByRole("button", { name: new RegExp(`^${role.label}`) }).click();

    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole("heading", { name: `Welcome, ${role.name}.` })).toBeVisible();
    // Map is in every role's bar at every width (below 768 px the logo stands in for the Overview link)
    await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Map" })).toBeVisible();
    await expect(page.getByText("Synthetic data.")).toBeVisible();

    await page.locator(".user-button").click();
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/login$/);
  });
}
