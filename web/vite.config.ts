import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { configDefaults, defineConfig } from "vitest/config";

const orbitWebDefaultAddress = "http://127.0.0.1:8433";

const webRoot = fileURLToPath(new URL(".", import.meta.url));

const viteDefaultDeniedFilesButGit = [
  ".env",
  ".env.*",
  "*.{crt,pem,key,p12,pfx,cer,der}",
  ".npmrc",
  ".yarnrc.yml",
];

const gitDirsAnchoredSoWorktreesUnderGitStayServed = [
  `${webRoot}**/.git/**`,
  fileURLToPath(new URL("../.git/**", import.meta.url)),
];

const deniedFiles = [
  ...viteDefaultDeniedFilesButGit,
  ...gitDirsAnchoredSoWorktreesUnderGitStayServed,
];

const playwrightDirs = ["e2e/**", "e2e-stack/**", "e2e-screens/**"];

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: process.env.ORBIT_WEB_OUT ?? "../src/orbit/web/assets",
    emptyOutDir: true,
    manifest: true,
  },
  server: {
    fs: { deny: deniedFiles },
    proxy: {
      "/ws": { target: orbitWebDefaultAddress, ws: true },
      "/config.json": { target: orbitWebDefaultAddress },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    exclude: [...configDefaults.exclude, ...playwrightDirs],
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
