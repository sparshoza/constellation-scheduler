import { defineConfig } from "@playwright/test";

// Local smoke only: start Django on :8000 and `npm run dev` first. The installed Chrome is used,
// so no browser download is needed.
export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  expect: { timeout: 30_000 },
  workers: 1,
  reporter: "list",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:5173",
    channel: "chrome",
    viewport: { width: 1440, height: 900 },
  },
});
