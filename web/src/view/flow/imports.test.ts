// @vitest-environment node
import { readdirSync, readFileSync } from "node:fs";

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

test("labels.ts imports no other module of the project, staying a leaf", () => {
  const relative = findImports(readSource("labels.ts")).filter((name) => name.startsWith("."));

  expect(relative).toEqual([]);
});

/** The names `text` exports by declaration. */
function findExports(text: string): string[] {
  return [
    ...text.matchAll(
      /^export\s+(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?(?:const|let|var|function\*?|class|interface|type|enum)\s+([A-Za-z_$][\w$]*)/gm,
    ),
  ].map((match) => match[1] ?? "");
}

test("findExports finds each declared export's name", () => {
  const text = [
    "export const A = 1;",
    "export function b() {}",
    "export interface C {}",
    "export type D = number;",
    "export async function e() {}",
    "const f = 2;",
    'export { g } from "./g";',
  ].join("\n");

  expect(findExports(text)).toEqual(["A", "b", "C", "D", "e"]);
});

test("no two flow modules export the same name, so each name has one owner", () => {
  const modules = readdirSync(new URL("./", import.meta.url)).filter(
    (name) => name.endsWith(".ts") && !name.endsWith(".test.ts"),
  );
  const owners = modules.flatMap((module) =>
    findExports(readSource(module)).map((name) => ({ name, module })),
  );
  const shared = owners.filter((owner) =>
    owners.some((other) => other.name === owner.name && other !== owner),
  );

  expect(shared).toEqual([]);
});
