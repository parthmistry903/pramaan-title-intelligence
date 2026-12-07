// Records the demo video of the live stack with Playwright (P9): `make video`, after `make up`. One desktop browser; the
// test films its own context once the pages are warm, and ffmpeg encodes the result (Makefile).
import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "video",
  testMatch: "*.video.ts",
  outputDir: "test-results/video",
  timeout: 300_000,
  use: {
    baseURL: process.env.BASE_URL ?? "http://localhost:3000",
  },
});
