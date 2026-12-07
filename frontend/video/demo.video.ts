// The demo video (P9): Playwright drives the live stack through one parcel as the admin, who may open every screen, at
// a pace a viewer can follow: a visible cursor that moves before each click, and a caption per step. `make video`.
import { expect, test, type Locator, type Page } from "@playwright/test";

const READ = 2200; // ms a caption and its screen stay put

// Headless video shows no cursor or captions: draw both in the page (an init script, so no CSP applies)
function overlay() {
  addEventListener("DOMContentLoaded", () => {
    const cursor = document.createElement("div");
    cursor.style.cssText =
      "position:fixed;z-index:99999;left:-40px;top:-40px;width:20px;height:20px;margin:-10px 0 0 -10px;" +
      "border-radius:50%;background:rgb(239 236 228 / .9);border:3px solid #d33822;pointer-events:none;" +
      "transition:transform 120ms";
    const caption = document.createElement("div");
    caption.id = "demo-caption";
    caption.style.cssText =
      "position:fixed;z-index:99998;left:50%;bottom:22px;transform:translateX(-50%);max-width:760px;" +
      "padding:12px 22px;border-radius:999px;background:#171410;color:#efece4;border:1px solid rgb(239 236 228 / .2);" +
      "font:500 17px/1.35 system-ui,sans-serif;text-align:center;box-shadow:0 18px 40px -12px #000;" +
      "pointer-events:none;opacity:0;transition:opacity 250ms";
    document.body.append(cursor, caption);
    // The development server's own badge has no place in the film
    document.head.append(Object.assign(document.createElement("style"), { textContent: "nextjs-portal{display:none}" }));
    addEventListener("mousemove", (event) => {
      cursor.style.left = `${event.clientX}px`;
      cursor.style.top = `${event.clientY}px`;
    });
    addEventListener("mousedown", () => (cursor.style.transform = "scale(.7)"));
    addEventListener("mouseup", () => (cursor.style.transform = ""));
  });
}

async function say(page: Page, text: string) {
  await page.evaluate((words) => {
    const caption = document.getElementById("demo-caption")!;
    caption.textContent = words;
    caption.style.opacity = "1";
  }, text);
}

/** Glide the cursor to the element, then click it */
async function tap(page: Page, target: Locator) {
  await target.scrollIntoViewIfNeeded();
  const box = (await target.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 24 });
  await page.waitForTimeout(250);
  await target.click();
}

/** Scroll smoothly until the element sits at the top, under the sticky bar */
async function show(page: Page, target: Locator) {
  await target.evaluate((element) => element.scrollIntoView({ behavior: "smooth", block: "start" }));
  await page.waitForTimeout(900);
}

test("the guided demo, recorded", async ({ browser, baseURL }, testInfo) => {
  // The development server compiles each page on its first visit: open them all once, unrecorded, before filming
  const warm = await browser.newContext({ baseURL });
  const login = { email: "admin@pramaan.demo", password: "pramaan-demo" };
  await warm.request.post("/api/v1/auth/login", { data: login });
  const hits = await (await warm.request.get("/api/v1/parcels/search?q=Jejuri%2035")).json();
  const demo = hits.find((hit: { survey_no: string }) => hit.survey_no === "35").id;
  const warming = await warm.newPage();
  for (const path of ["/login", "/", "/map", `/parcels/${demo}`, "/options", "/model", "/admin"]) {
    await warming.goto(path); // waits for the load event: the page has compiled
    await warming.waitForTimeout(1500); // and its data has arrived (polling pages never go network-idle)
  }
  await warm.close();

  // Filmed from here on: the context records from the moment it opens
  const size = { width: 1280, height: 800 };
  const film = await browser.newContext({ baseURL, viewport: size, recordVideo: { dir: testInfo.outputDir, size } });
  const page = await film.newPage();
  await page.addInitScript(overlay);
  const rail = page.getByRole("navigation", { name: "Main" });

  await page.goto("/login");
  await say(page, "Pramaan reads every record of a land parcel and prices the risk in its title");
  await page.waitForTimeout(READ);
  await tap(page, page.getByRole("button", { name: /^Admin/ }));
  await expect(page.getByRole("heading", { name: "Guided demo" })).toBeVisible();
  await say(page, "Four roles, one click each. The admin can open every screen");
  await page.waitForTimeout(READ);

  await tap(page, rail.getByRole("link", { name: "Map" }));
  await expect(page.getByText("Expected disputes")).toBeVisible();
  await say(page, "10,000 synthetic parcels in 20 Maharashtra villages: the heat is expected disputes");
  await page.waitForTimeout(READ + 800);
  const search = page.getByRole("searchbox", { name: /Find a parcel/ });
  await tap(page, search);
  await say(page, "Find a parcel by village, survey number or ULPIN");
  await search.pressSequentially("Jejuri 35", { delay: 90 });
  await expect(page.getByRole("list", { name: "Parcels found" })).toBeVisible();
  await page.keyboard.press("Enter");
  const summary = page.getByRole("complementary", { name: "Parcel summary" });
  await expect(summary.getByRole("heading", { name: /^Survey 35/ })).toBeVisible();
  await page.waitForTimeout(READ + 1200); // the map flies there
  await tap(page, summary.getByRole("link", { name: "Open dossier" }));

  const risk = page.getByRole("region", { name: "Dispute risk" });
  await expect(risk.getByText(/^\d+%$/)).toBeVisible();
  await say(page, "A calibrated dispute probability, and the five facts that moved it most (TreeSHAP)");
  await page.waitForTimeout(READ + 600);
  await tap(page, risk.getByRole("button", { name: "Re-score" }));
  await say(page, "Re-score queues a job on the Celery worker; the page polls it");
  await expect(risk.getByRole("button", { name: "Re-score" })).toBeEnabled();
  await page.waitForTimeout(READ - 600);

  await show(page, page.getByRole("heading", { name: "Title chain" }));
  await say(page, "Rules rebuild the title chain from every deed, oldest first, and flag each gap");
  await page.waitForTimeout(READ + 600);

  const whatif = page.getByRole("region", { name: "What if the seller cures it?" });
  await show(page, whatif);
  await say(page, "What if the seller cures it? Tick the documents and the model scores it again");
  for (const cure of await whatif.getByRole("checkbox").all()) await tap(page, cure);
  await expect(whatif.getByText(/→/).first()).toBeVisible();
  await page.waitForTimeout(READ + 600);

  const price = page.getByRole("region", { name: "Price & lock" });
  await show(page, price);
  await say(page, "The bayana is priced as a call option: a binomial lattice, checked by Monte Carlo");
  await tap(page, price.getByRole("button", { name: "Get a price" }));
  await expect(price.getByText(/^Monte Carlo agrees with the lattice/)).toBeVisible({ timeout: 20_000 });
  await page.waitForTimeout(READ + 800);
  await tap(page, price.getByRole("button", { name: /^Issue the option for ₹/ }));
  await tap(page, price.getByRole("link", { name: "Open Options" }));

  const deal = page.getByRole("region", { name: /^Survey / });
  await say(page, "Each move runs in one database transaction and books balanced double-entry legs");
  await tap(page, deal.getByRole("button", { name: /^Pay the ₹[\d,]+ bayana into escrow$/ }));
  await expect(deal.getByText("Bayana paid into escrow")).toBeVisible();
  await page.waitForTimeout(READ - 400);
  await tap(page, deal.getByRole("button", { name: /^Exercise: pay the remaining ₹/ }));
  await expect(deal.getByText(/^Done: the seller was paid/)).toBeVisible();
  await show(page, deal.getByRole("table"));
  await page.waitForTimeout(READ);

  await tap(page, rail.getByRole("link", { name: "Model" }));
  await expect(page.getByRole("group", { name: "Reliability diagram" })).toBeVisible();
  await say(page, "Measured on 400 gold parcels the model never trained on, against two baselines");
  await page.waitForTimeout(READ + 800);

  await tap(page, rail.getByRole("link", { name: "Admin" }));
  await expect(page.getByRole("heading", { name: "Score drift" })).toBeVisible();
  await say(page, "Admin: p95 latency, the job queue, failed jobs, score drift and retraining");
  await page.waitForTimeout(READ + 1000);
  await film.close(); // writes the video
});
