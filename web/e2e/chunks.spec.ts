/** The production build: Three.js in a chunk of its own, which the first page load doesn't fetch. */

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test } from "@playwright/test";

/** Where the journeys' build is, as `playwright.config.ts` builds it. */
const OUT = resolve(import.meta.dirname, "../.e2e-dist");

/** A chunk of Vite's manifest: its file, the chunks it imports, and those it imports later. */
interface Chunk {
  readonly file: string;
  readonly isEntry?: boolean;
  readonly imports?: readonly string[];
  readonly dynamicImports?: readonly string[];
}

const MANIFEST = JSON.parse(readFileSync(resolve(OUT, ".vite/manifest.json"), "utf8")) as Record<
  string,
  Chunk
>;

/** The keys of `keys`' chunks and of every chunk they import, statically. */
function listStatic(keys: readonly string[]): Set<string> {
  const imported = keys.flatMap((key) => MANIFEST[key]?.imports ?? []);
  const fresh = imported.filter((key) => !keys.includes(key));
  return fresh.length === 0 ? new Set(keys) : listStatic([...new Set([...keys, ...fresh])]);
}

/** The text of the files of `keys`' chunks and of every chunk they import, statically. */
function readStatic(keys: readonly string[]): string {
  return [...listStatic(keys)]
    .map((key) => readFileSync(resolve(OUT, (MANIFEST[key] as Chunk).file), "utf8"))
    .join("");
}

/** Text Three.js's chunk has, naming its WebGL renderer, and the chunks the page loads first don't. */
const THREE_MARK = "WebGLRenderer";

test("the entry chunk and what it imports leave out Three.js, which a lazy chunk holds", () => {
  const entries = Object.keys(MANIFEST).filter((key) => MANIFEST[key]?.isEntry);
  const lazy = entries.flatMap((key) => MANIFEST[key]?.dynamicImports ?? []);

  expect(entries).toHaveLength(1);
  expect(readStatic(entries)).not.toContain(THREE_MARK);
  expect(lazy.some((key) => readStatic([key]).includes(THREE_MARK))).toBe(true);
});

test("the first page load fetches no Three.js", async ({ page }) => {
  const fetched: string[] = [];
  page.on("response", (response) => fetched.push(response.url()));

  await page.goto("/");
  await page.waitForLoadState("networkidle");

  const lazy = Object.values(MANIFEST)
    .map((chunk) => chunk.file)
    .filter((file) => file.endsWith(".js"))
    .filter((file) => readFileSync(resolve(OUT, file), "utf8").includes(THREE_MARK));
  expect(lazy.length).toBeGreaterThan(0);
  expect(fetched.filter((url) => lazy.some((file) => url.endsWith(file)))).toEqual([]);
});
