// @vitest-environment node
/** Every key the web app's keys table lists has a browser journey tagged with it, or waits for one. */

import { readdirSync } from "node:fs";
import { UNJOURNEYED_KEYS } from "../e2e/support/unjourneyed";
import { listTableKeys, readFromRoot } from "./testing/keys-table";

/** The keys the `@key:` tags in the journey `source` name. */
function listTaggedKeys(source: string): string[] {
  return [...source.matchAll(/"@key:([^"]+)"/g)].map((match) => match[1] ?? "");
}

/** The source of every journey in `web/e2e`. */
function readJourneys(): string[] {
  return readdirSync(new URL("../e2e", import.meta.url), { recursive: true, encoding: "utf8" })
    .filter((name) => name.endsWith(".spec.ts"))
    .map((name) => readFromRoot(`web/e2e/${name}`));
}

/** The keys the journeys `sources` are tagged with. */
function collectTaggedKeys(sources: readonly string[]): Set<string> {
  return new Set(sources.flatMap(listTaggedKeys));
}

/** The keys of `table` that no journey is tagged with, but those `allowed` to wait. */
function findUnjourneyedKeys(
  table: ReadonlySet<string>,
  tagged: ReadonlySet<string>,
  allowed: readonly string[],
): string[] {
  return [...table].filter((key) => !tagged.has(key) && !allowed.includes(key));
}

/** The `keys` that `table` doesn't list. */
function findUnknownKeys(keys: Iterable<string>, table: ReadonlySet<string>): string[] {
  return [...keys].filter((key) => !table.has(key));
}

/** The keys `allowed` to wait for a journey that a journey is tagged with already. */
function findJourneyedAllowed(tagged: ReadonlySet<string>, allowed: readonly string[]): string[] {
  return allowed.filter((key) => tagged.has(key));
}

const TABLE = listTableKeys(readFromRoot("docs/web/keys.md"));
const JOURNEYS = readJourneys();
const TAGGED = collectTaggedKeys(JOURNEYS);

test("every key of the keys table has a tagged journey or is allowlisted", () => {
  expect(findUnjourneyedKeys(TABLE, TAGGED, UNJOURNEYED_KEYS)).toEqual([]);
});

test("every key a journey is tagged with is in the keys table", () => {
  expect(findUnknownKeys(TAGGED, TABLE)).toEqual([]);
});

test("every allowlisted key is in the keys table", () => {
  expect(findUnknownKeys(UNJOURNEYED_KEYS, TABLE)).toEqual([]);
});

test("no allowlisted key has a tagged journey", () => {
  expect(findJourneyedAllowed(TAGGED, UNJOURNEYED_KEYS)).toEqual([]);
});

test("the journeys' tags are read from every spec", () => {
  expect([...TAGGED]).toEqual(expect.arrayContaining(["enter", "ctrl+k", "alt+w", "/"]));
});

test("a key whose only tag is removed fails, naming it", () => {
  const untagged = JOURNEYS.map((source) => source.replaceAll('"@key:ctrl+k"', '""'));
  expect(findUnjourneyedKeys(TABLE, collectTaggedKeys(untagged), UNJOURNEYED_KEYS)).toEqual([
    "ctrl+k",
  ]);
});

test("a tag naming a key the table lacks fails, naming it", () => {
  const tagged = collectTaggedKeys([...JOURNEYS, 'test("quits", { tag: ["@key:ctrl+q"] })']);
  expect(findUnknownKeys(tagged, TABLE)).toEqual(["ctrl+q"]);
});

test("an allowlisted key that has a journey fails, naming it", () => {
  expect(findJourneyedAllowed(TAGGED, [...UNJOURNEYED_KEYS, "enter"])).toEqual(["enter"]);
});
