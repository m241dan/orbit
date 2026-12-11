import { defineConfig, devices } from "@playwright/test";

// The screen capture: the redesigned screens rendered against the scripted control plane and
// saved beside the mockups, for comparing by eye. No task check runs it.

// The loopback port `vite preview` serves the built app on while the captures run.
const PORT = 4874;

// Where the app is built for the captures, apart from the build `orbit web` serves.
const OUT = ".e2e-dist";

export default defineConfig({
  testDir: "e2e-screens",
  outputDir: "test-results/screens",
  forbidOnly: true,
  retries: 0,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    headless: true,
    // The scenes' times are UTC, so Trace's axis reads 10:20 to 10:53 on every machine.
    timezoneId: "UTC",
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1440, height: 900 },
        // A repaint of part of a tile, as after a tab's label changes width, can smooth a rounded
        // corner a shade apart from a whole one; repainting whole tiles saves the same image.
        launchOptions: { args: ["--disable-partial-raster"] },
      },
    },
  ],
  webServer: {
    command: `npx vite build && npx vite preview --host 127.0.0.1 --port ${PORT} --strictPort`,
    env: { ORBIT_WEB_OUT: OUT },
    url: `http://127.0.0.1:${PORT}/`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
