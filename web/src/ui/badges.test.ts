// @vitest-environment node
/** Every key badge in `web/src/ui` is drawn with `Kbd`, which hides it from assistive technology. */

import { readdirSync, readFileSync } from "node:fs";

const UI = new URL("./", import.meta.url);

/** The components in `web/src/ui` but `Kbd.tsx` that draw a raw `<kbd>`. */
function findRawBadges(): string[] {
  return readdirSync(UI, { encoding: "utf8" })
    .filter((name) => name.endsWith(".tsx") && name !== "Kbd.tsx")
    .filter((name) => readFileSync(new URL(name, UI), "utf8").includes("<kbd"));
}

test("no component but Kbd draws a raw kbd", () => {
  expect(findRawBadges()).toEqual([]);
});
