/** An editing tool's call counts the lines its diff adds and removes, as the TUI counts them. */

import { diffChange, lineChange } from "./diffs";

test.each([
  ["a\nb\nc", "a\nB\nc\nd", [2, 1]],
  ["a\nb", "", [0, 2]],
  ["a", "b", [1, 1]],
  ["a\nb\nc", "a\nB\nc", [1, 1]],
  ["a\nc", "a\nb1\nb2\nc", [2, 0]],
  ["a\nb\nc", "a", [0, 2]],
  ["", "x\ny", [2, 0]],
  ["a", "a\nb\nc", [2, 0]],
  ["a", "b\fc", [1, 1]],
])("turning %j into %j adds and removes %j, leaving out unchanged lines", (old, next, change) => {
  expect(lineChange(old, next)).toEqual(change);
});

test("lines matched as difflib matches them leave the rest added and removed", () => {
  expect(lineChange("x\na\ny\na", "a\nx\na")).toEqual([1, 2]);
});

test("an edit's change counts its added and removed lines", () => {
  expect(diffChange("Edit", { old_string: "a\nb\nc", new_string: "a\nB\nc\nd" })).toEqual([2, 1]);
});

test("a multi-edit's change counts every edit", () => {
  const edits = [
    { old_string: "a", new_string: "b" },
    { old_string: "c", new_string: "c\nd" },
  ];

  expect(diffChange("MultiEdit", { edits })).toEqual([2, 1]);
});

test("a multi-edit without edits changes nothing", () => {
  expect(diffChange("MultiEdit", { edits: [] })).toEqual([0, 0]);
});

test("a write's change adds every line of its content", () => {
  expect(diffChange("Write", { content: "one\n\ntwo\n" })).toEqual([3, 0]);
});

test.each([
  ["Read", { file_path: "a.py" }],
  ["Edit", {}],
  ["Edit", { old_string: "a" }],
  ["Edit", { old_string: 1, new_string: "b" }],
  ["MultiEdit", {}],
  ["MultiEdit", { edits: "a" }],
  ["MultiEdit", { edits: [{ old_string: "a", new_string: "b" }, "c"] }],
  ["MultiEdit", { edits: [{ old_string: "a", new_string: "b" }, null] }],
  ["MultiEdit", { edits: [{ old_string: "a" }] }],
  ["Write", {}],
  ["Write", { content: ["a"] }],
])("%s with %j has no change", (name, args) => {
  expect(diffChange(name, args)).toBeNull();
});
