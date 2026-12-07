// P7: every screen passes axe's automated WCAG 2.2 AA checks (contrast, names, labels, landmarks) in both themes, on a
// desktop and on a phone (NFR-13). Motion is reduced, as a visitor who asks for it sees the app, so no fade-in is caught
// half-way. Fails on any console error.
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { demoParcel } from "./demo-parcel";
import { session } from "./sessions";

const FIRST_VISIT = { timeout: 30_000 }; // the development server compiles each page on its first visit
const WCAG_AA = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

/** Jejuri 34–36: three parcels in a row, the assembly page's site */
async function site(page: Page): Promise<string> {
  const ids = [];
  for (const survey of ["34", "35", "36"]) {
    const hits: { id: number; survey_no: string }[] = await (
      await page.request.get(`/api/v1/parcels/search?q=Jejuri%20${survey}`)
    ).json();
    ids.push(hits.find((hit) => hit.survey_no.split("/")[0] === survey)!.id); // "34" or a sub-division, "34/1"
  }
  return ids.join(",");
}

// Each screen, and what shows once its data has loaded: axe must read the finished page, not its loading skeleton
const SCREENS: { name: string; path: (page: Page) => Promise<string>; ready: (page: Page) => Promise<void> }[] = [
  {
    name: "Overview",
    path: async () => "/",
    ready: (page) => expect(page.getByText("Survey 35, Jejuri")).toBeVisible(FIRST_VISIT),
  },
  {
    name: "Map",
    path: async () => "/map",
    ready: (page) => expect(page.getByText("Expected disputes")).toBeVisible(FIRST_VISIT),
  },
  {
    name: "Dossier",
    path: async (page) => `/parcels/${await demoParcel(page)}`,
    ready: async (page) => {
      await expect(page.getByRole("region", { name: "Dispute risk" }).getByText(/^\d+%$/)).toBeVisible(FIRST_VISIT);
      await expect(page.getByText("Pick a cure to see what it is worth.")).toBeVisible();
    },
  },
  {
    name: "Evidence report",
    path: async (page) => `/parcels/${await demoParcel(page)}/report`,
    ready: (page) => expect(page.getByRole("article", { name: "Survey 35, Jejuri" })).toBeVisible(FIRST_VISIT),
  },
  {
    name: "Options",
    path: async () => "/options",
    ready: (page) => expect(page.getByRole("region", { name: "Wallet balance" })).toBeVisible(FIRST_VISIT),
  },
  {
    name: "Assembly",
    path: async (page) => `/assembly?ids=${await site(page)}`,
    ready: (page) => expect(page.getByRole("heading", { name: "One site" })).toBeVisible(FIRST_VISIT),
  },
  {
    name: "Model card",
    path: async () => "/model",
    ready: (page) => expect(page.getByRole("group", { name: "Reliability diagram" })).toBeVisible(FIRST_VISIT),
  },
  {
    name: "Admin",
    path: async () => "/admin",
    ready: (page) => expect(page.getByRole("heading", { name: "Score drift" })).toBeVisible(FIRST_VISIT),
  },
];

/** The page in `theme`, checked by axe against WCAG 2.2 AA; each violation listed with the elements it found */
async function check(page: Page, url: string, theme: string, ready: (page: Page) => Promise<void>) {
  await page.context().addCookies([{ name: "theme", value: theme, url }]); // read by the layout, as the switch sets it
  await page.goto(url);
  await ready(page);
  const { violations } = await new AxeBuilder({ page }).withTags(WCAG_AA).analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((node) => node.target.join(" ")).join(" | ")}`)).toEqual([]);
}

test.use({ reducedMotion: "reduce" });

test.beforeEach(({ page }) => {
  test.setTimeout(90_000);
  page.on("console", (message) => {
    if (message.type() === "error") throw new Error(`Console error: ${message.text()}`);
  });
});

for (const theme of ["dark", "light"]) {
  test.describe(`signed out, ${theme} theme`, () => {
    test.use({ storageState: { cookies: [], origins: [] } });

    test("Login", async ({ page, baseURL }) => {
      const signIn = (p: Page) => expect(p.getByRole("heading", { name: "Sign in" })).toBeVisible(FIRST_VISIT);
      await check(page, `${baseURL}/login`, theme, signIn);
    });
  });

  test.describe(`the admin, ${theme} theme`, () => {
    test.use({ storageState: session("admin") }); // the admin may open every screen

    for (const screen of SCREENS) {
      test(screen.name, async ({ page, baseURL }) => {
        await check(page, `${baseURL}${await screen.path(page)}`, theme, screen.ready);
      });
    }
  });
}
