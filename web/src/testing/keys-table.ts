import { readFileSync } from "node:fs";

export function readFromRoot(path: string): string {
  return readFileSync(new URL(`../../../${path}`, import.meta.url), "utf8");
}

export function findKeyNames(text: string): string[] {
  const quoted = [...text.matchAll(/`([^`]+)`/g)].flatMap((match) => match[1]?.split(" ") ?? []);
  return /arrow keys/.test(text) ? [...quoted, "up", "down"] : quoted;
}

function listFirstCells(page: string): string[] {
  return page
    .split("\n")
    .filter((line) => line.startsWith("|") && !line.startsWith("|---") && !line.startsWith("| Key"))
    .map((line) => line.split("|")[1] ?? "");
}

export function listTableKeys(page: string): Set<string> {
  return new Set(listFirstCells(page).flatMap(findKeyNames));
}
