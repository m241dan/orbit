/** Reading the keys docs' tables, for the tests holding them to the TUI's and to the journeys. */

import { readFileSync } from "node:fs";

/** The text of the file at `path`, from the repository's root. */
export function readFromRoot(path: string): string {
  return readFileSync(new URL(`../../../${path}`, import.meta.url), "utf8");
}

/** The keys named in backticks in `text`, and the arrows where it names the arrow keys. */
export function findKeyNames(text: string): string[] {
  const quoted = [...text.matchAll(/`([^`]+)`/g)].flatMap((match) => match[1]?.split(" ") ?? []);
  return /arrow keys/.test(text) ? [...quoted, "up", "down"] : quoted;
}

/** The first cell of each row of the tables in `page`, but their headers and rules. */
function listFirstCells(page: string): string[] {
  return page
    .split("\n")
    .filter((line) => line.startsWith("|") && !line.startsWith("|---") && !line.startsWith("| Key"))
    .map((line) => line.split("|")[1] ?? "");
}

/** The keys the tables of `page` list in their first column. */
export function listTableKeys(page: string): Set<string> {
  return new Set(listFirstCells(page).flatMap(findKeyNames));
}
