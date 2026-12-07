// P6: an admin opens the console from the top bar and reads latency, the queue, failed jobs, score drift and the users
// (NFR-12). Retraining is covered by the API tests: here it would add a score row for every parcel. Fails on any
// console error.
import { expect, test } from "@playwright/test";
import { openScreen } from "./nav";
import { session } from "./sessions";

test.use({ storageState: session("admin") }); // signed in once for the run (auth.setup.ts)

test("an admin reads how the system is doing and who can sign in", async ({ page }) => {
  test.setTimeout(90_000);
  page.on("console", (message) => {
    if (message.type() === "error") throw new Error(`Console error: ${message.text()}`);
  });
  await page.goto("/");
  await openScreen(page, "Admin");
  await expect(page.getByRole("heading", { name: "Admin console" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/^\d[\d,]* ms$/)).toBeVisible(); // p95 latency of the requests this run made
  await expect(page.getByText("Jobs waiting")).toBeVisible();
  await expect(page.getByText(/^PSI \d\.\d{3}$/)).toBeVisible(); // drift against a model trained since P6
  await expect(page.getByRole("img", { name: /^Score drift: PSI/ })).toBeVisible();
  await expect(page.getByRole("list", { name: "Parcels by risk tier" }).getByRole("listitem")).toHaveCount(4);
  await expect(page.getByRole("row", { name: /buyer@pramaan\.demo/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Retrain" })).toBeEnabled();
});
