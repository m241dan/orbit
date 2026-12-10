// @vitest-environment node
import { readFileSync } from "node:fs";

/** The source of the flow module `name`. */
function readSource(name: string): string {
  return readFileSync(new URL(`./${name}`, import.meta.url), "utf8");
}

/** The module specifiers `text` imports or re-exports from, side-effect imports included. */
function findImports(text: string): string[] {
  return [...text.matchAll(/^\s*(?:import|export)\b[^;'"]*?(?:\bfrom\s*)?["']([^"']+)["']/gm)].map(
    (match) => match[1] ?? "",
  );
}

test("findImports finds import, export and side-effect forms", () => {
  const text = [
    'import type { A } from "./a";',
    "import {\n  b,\n  c,\n} from './b';",
    'export { d } from "./d";',
    'export * from "./e";',
    'import "./f";',
    "export const g = 1;",
  ].join("\n");

  expect(findImports(text)).toEqual(["./a", "./b", "./d", "./e", "./f"]);
});

test("framing.ts imports nothing from orbital3d, keeping the two out of an import cycle", () => {
  expect(findImports(readSource("framing.ts"))).not.toContain("./orbital3d");
});

test("spokeLabels.ts imports no other module of the project, staying a leaf", () => {
  const relative = findImports(readSource("spokeLabels.ts")).filter((name) => name.startsWith("."));

  expect(relative).toEqual([]);
});
