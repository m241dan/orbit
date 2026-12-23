import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "e2e-stack",
  outputDir: "test-results/stack",
  globalSetup: "./e2e-stack/support/globalSetup.ts",
  globalTeardown: "./e2e-stack/support/globalTeardown.ts",
  forbidOnly: true,
  retries: 0,
  workers: 1,
  timeout: 60_000,
  reporter: "list",
  use: {
    headless: true,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
