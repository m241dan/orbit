// @vitest-environment node
/** The web app's keys table lists every key the TUI's keys page does. */

import { readFileSync } from "node:fs";

/** The text of the file at `path`, from the repository's root. */
function readFromRoot(path: string): string {
  return readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");
}

/** The keys browsers keep, and the `alt` keys the web app takes in their place. */
const STAND_INS: Readonly<Record<string, string>> = {
  "ctrl+t": "alt+t",
  "ctrl+w": "alt+w",
  "ctrl+n": "alt+n",
};

/** The keys named in backticks in `text`, and the arrows where it names the arrow keys. */
function findKeyNames(text: string): string[] {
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
function listTableKeys(page: string): Set<string> {
  return new Set(listFirstCells(page).flatMap(findKeyNames));
}

/**
 * The keys the TUI's keys `page` names, those browsers keep as their `alt` stand-ins: its table's
 * first column, and the prose after it on the pickers' keys.
 */
function listTuiKeys(page: string): Set<string> {
  const pickers = page.slice(page.indexOf("In a picker"));
  const named = [...listTableKeys(page), ...findKeyNames(pickers)];
  return new Set(named.map((key) => STAND_INS[key] ?? key));
}

/** The keys of the TUI's keys page `tui` that the web app's keys page `web` doesn't list. */
function findMissingKeys(tui: string, web: string): string[] {
  const listed = listTableKeys(web);
  return [...listTuiKeys(tui)].filter((key) => !listed.has(key));
}

const TUI_KEYS = readFromRoot("docs/tui/keys.md");
const WEB_KEYS = readFromRoot("docs/web/keys.md");

test("the web app's keys table lists every key the TUI's keys page names", () => {
  expect(findMissingKeys(TUI_KEYS, WEB_KEYS)).toEqual([]);
});

test("the TUI's keys are read from its table, its pickers' prose and the alt stand-ins", () => {
  const keys = listTuiKeys(TUI_KEYS);
  expect([...keys]).toEqual(
    expect.arrayContaining(["h", "l", "shift+tab", "alt+t", "alt+w", "alt+n", "up", "down", "r"]),
  );
  expect(keys.has("ctrl+t")).toBe(false);
});

test("a web table missing a row fails, naming the key it lacks", () => {
  const trimmed = WEB_KEYS.split("\n")
    .filter((line) => !line.startsWith("| `ctrl+k`"))
    .join("\n");
  expect(findMissingKeys(TUI_KEYS, trimmed)).toEqual(["ctrl+k"]);
});
