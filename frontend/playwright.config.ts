// Playwright end-to-end tests, run on this machine against the running stack: `make up`, then `make e2e` (§14). With
// BASE_URL=https://localhost the same tests run against the production stack (docker-compose.prod.yml), whose local
// certificate is Caddy's own, hence ignoreHTTPSErrors.
import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "e2e",
  // One browser at a time: four in parallel (the default on 8 cores), beside the Docker VM and the development server,
  // pushed this laptop's load to 40 and pages timed out; one runs the whole suite in about a minute
  workers: 1,
  use: { baseURL: process.env.BASE_URL ?? "http://localhost:3000", ignoreHTTPSErrors: true, trace: "retain-on-failure" },
  projects: [
    { name: "setup", testMatch: /auth\.setup\.ts/ }, // signs in once per role (e2e/auth.setup.ts)
    { name: "desktop", use: { ...devices["Desktop Chrome"] }, dependencies: ["setup"] },
    { name: "mobile", use: { ...devices["Pixel 7"] }, dependencies: ["setup"] },
  ],
});
