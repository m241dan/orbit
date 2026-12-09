import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { configDefaults, defineConfig } from "vitest/config";

// An `orbit web` running on its default address, which the dev server proxies to.
const relay = "http://127.0.0.1:8433";

const webRoot = fileURLToPath(new URL(".", import.meta.url));

// Vite's default denial, but with its `**/.git/**` anchored to this checkout: orbit's worktrees
// live under the repository's `.git/`, where the unanchored pattern would deny every source file.
const deniedFiles = [
  ".env",
  ".env.*",
  "*.{crt,pem,key,p12,pfx,cer,der}",
  ".npmrc",
  ".yarnrc.yml",
  `${webRoot}**/.git/**`,
  fileURLToPath(new URL("../.git/**", import.meta.url)),
];

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: process.env.ORBIT_WEB_OUT ?? "../src/orbit/web/assets",
    emptyOutDir: true,
    // `.vite/manifest.json`, naming each chunk and what it imports, which e2e/chunks.spec.ts reads
    // to hold Three.js out of the chunk the page loads first.
    manifest: true,
  },
  server: {
    fs: { deny: deniedFiles },
    proxy: {
      "/ws": { target: relay, ws: true },
      "/config.json": { target: relay },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    // The browser journeys in e2e/ and e2e-stack/ are Playwright's, run by `npm run e2e` and
    // `npm run e2e:stack`, as are the screen captures in e2e-screens/, run by `npm run screens`.
    exclude: [...configDefaults.exclude, "e2e/**", "e2e-stack/**", "e2e-screens/**"],
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx,js}"],
      exclude: [
        "src/protocol/generated.ts",
        "src/testing/**",
        "src/**/*.test.ts",
        "src/**/*.test.tsx",
      ],
      thresholds: { lines: 100, branches: 100, functions: 100, statements: 100 },
    },
  },
});
