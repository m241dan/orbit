/** Finding an entry by its id. */

import { findById } from "./ids";

const FIRST = { id: "w1", label: "first" };
const SECOND = { id: "w2", label: "second" };
const DUPLICATE = { id: "w1", label: "duplicate" };

test("the entry with an id is found among the entries", () => {
  expect(findById([FIRST, SECOND], "w2")).toBe(SECOND);
});

test("the first entry of a duplicated id wins", () => {
  expect(findById([FIRST, SECOND, DUPLICATE], "w1")).toBe(FIRST);
});

test("no entry is found for a null id", () => {
  expect(findById([FIRST, SECOND], null)).toBeNull();
});

test("no entry is found for an id none has", () => {
  expect(findById([FIRST, SECOND], "w3")).toBeNull();
});

test("the same array of entries is found through again", () => {
  const entries = [FIRST, SECOND];
  expect(findById(entries, "w1")).toBe(FIRST);
  expect(findById(entries, "w2")).toBe(SECOND);
});

test("a new array of entries is indexed afresh", () => {
  const before = [FIRST];
  expect(findById(before, "w2")).toBeNull();
  const after = [...before, SECOND];
  expect(findById(after, "w2")).toBe(SECOND);
});

test("an entry with a numeric id is found by that number", () => {
  const entries = [
    { id: 1, label: "one" },
    { id: 2, label: "two" },
  ];
  expect(findById(entries, 2)).toBe(entries[1]);
});
