import { expect, test } from "vitest";
import { keepWithin, moveWithin } from "./keptHighlight";

test.each([
  ["an empty list", 3, 0, 0],
  ["below 0", -2, 4, 0],
  ["past the end", 9, 4, 3],
  ["in range", 2, 4, 2],
])("keepWithin keeps an index %s within the rows", (_case, index, count, kept) => {
  expect(keepWithin(index, count)).toBe(kept);
});

test.each([
  ["nothing highlighted", -1, 1, 4, 0],
  ["nothing highlighted moving up", -1, -1, 4, 0],
  ["an empty list", -1, 1, 0, 0],
  ["below 0", 0, -1, 4, 0],
  ["past the end", 3, 1, 4, 3],
  ["in range", 1, 1, 4, 2],
])("moveWithin moves with %s", (_case, at, by, count, moved) => {
  expect(moveWithin(at, by, count)).toBe(moved);
});
