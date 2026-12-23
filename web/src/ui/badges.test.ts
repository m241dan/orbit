// @vitest-environment node

import { readdirSync, readFileSync } from "node:fs";

const UI = new URL("./", import.meta.url);

function findRawBadges(): string[] {
  return readdirSync(UI, { encoding: "utf8" })
    .filter((name) => name.endsWith(".tsx") && name !== "Kbd.tsx")
    .filter((name) => readFileSync(new URL(name, UI), "utf8").includes("<kbd"));
}

test("no component but Kbd draws a raw kbd", () => {
  expect(findRawBadges()).toEqual([]);
});
