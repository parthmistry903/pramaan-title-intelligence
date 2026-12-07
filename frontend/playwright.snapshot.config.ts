// Playwright for the snapshot site (P9): the static build in out/ (`npm run build:snapshot`), served by Python's own web
// server, with no backend at all. Run: npx playwright test --config playwright.snapshot.config.ts
import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "e2e-snapshot",
  workers: 1, // as the live suite: one browser at a time keeps a laptop responsive
  // The map's WebGL start-up runs in software in headless Chromium: on a loaded laptop or a CI runner it can pass the
  // default 5 s; nothing here waits on a server
  expect: { timeout: 10_000 },
  use: { baseURL: "http://localhost:4173", trace: "retain-on-failure" },
  webServer: {
    command: "python3 -m http.server 4173 --directory out",
    url: "http://localhost:4173/login/",
    reuseExistingServer: !process.env.CI,
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "mobile", use: { ...devices["Pixel 7"] } },
  ],
});
