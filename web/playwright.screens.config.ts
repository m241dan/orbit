import { defineConfig, devices } from "@playwright/test";

const PREVIEW_PORT = 4874;

const PREVIEW_BUILD_DIR = ".e2e-dist";

const SCENE_TIMEZONE = "UTC";

const REPAINT_WHOLE_TILES_FOR_STEADY_CORNERS = "--disable-partial-raster";

export default defineConfig({
  testDir: "e2e-screens",
  outputDir: "test-results/screens",
  forbidOnly: true,
  retries: 0,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: `http://127.0.0.1:${PREVIEW_PORT}`,
    headless: true,
    timezoneId: SCENE_TIMEZONE,
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1440, height: 900 },
        launchOptions: { args: [REPAINT_WHOLE_TILES_FOR_STEADY_CORNERS] },
      },
    },
  ],
  webServer: {
    command: `npx vite build && npx vite preview --host 127.0.0.1 --port ${PREVIEW_PORT} --strictPort`,
    env: { ORBIT_WEB_OUT: PREVIEW_BUILD_DIR },
    url: `http://127.0.0.1:${PREVIEW_PORT}/`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
