import { diffChange, EDIT_SEPARATOR, fileDiff } from "./diffs";

function listEditLines(old: string, next: string): readonly string[] | undefined {
  return fileDiff("Edit", { file_path: "a.py", old_string: old, new_string: next })?.lines;
}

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
  expect(diffChange("Edit", { old_string: old, new_string: next })).toEqual(change);
});

test("lines matched as difflib matches them leave the rest added and removed", () => {
  expect(diffChange("Edit", { old_string: "x\na\ny\na", new_string: "a\nx\na" })).toEqual([1, 2]);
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

test("unchanged lines are kept around the removed then added ones", () => {
  expect(listEditLines("a\nb\nc", "a\nB\nc\nd")).toEqual([" a", "-b", "+B", " c", "+d"]);
});

test("removing everything marks each line removed", () => {
  expect(listEditLines("a\nb", "")).toEqual(["-a", "-b"]);
});

test("lines matched as difflib matches them are unchanged in the diff", () => {
  expect(listEditLines("x\na\ny\na", "a\nx\na")).toEqual(["+a", " x", " a", "-y", "-a"]);
});

test("an edit diffs its old string against its new one", () => {
  const args = { file_path: "a.py", old_string: "x = 1", new_string: "x = 2" };

  expect(fileDiff("Edit", args)).toEqual({ path: "a.py", lines: ["-x = 1", "+x = 2"] });
});

test("replace_all doesn't change an edit's diff", () => {
  const args = { file_path: "a.py", old_string: "x", new_string: "y" };

  expect(fileDiff("Edit", { ...args, replace_all: true })).toEqual(fileDiff("Edit", args));
});

test("a multi-edit separates the diffs of its edits", () => {
  const edits = [
    { old_string: "a", new_string: "b" },
    { old_string: "c", new_string: "c" },
  ];

  expect(fileDiff("MultiEdit", { file_path: "a.py", edits })).toEqual({
    path: "a.py",
    lines: ["-a", "+b", EDIT_SEPARATOR, " c"],
  });
});

test("a write adds every line of its content", () => {
  expect(fileDiff("Write", { file_path: "a.py", content: "one\n\ntwo\n" })).toEqual({
    path: "a.py",
    lines: ["+one", "+", "+two"],
  });
});

test("a write adds a line holding a form feed as one line", () => {
  expect(fileDiff("Write", { file_path: "a.py", content: "a\fb\nc\n" })?.lines).toEqual([
    "+a\fb",
    "+c",
  ]);
});

test("an edit diffs a line holding a form feed as one line", () => {
  const args = { file_path: "a.py", old_string: "a", new_string: "b\fc" };

  expect(fileDiff("Edit", args)?.lines).toEqual(["-a", "+b\fc"]);
});

test.each([
  ["Read", { file_path: "a.py" }],
  ["Edit", { old_string: "a", new_string: "b" }],
  ["Edit", { file_path: "a.py", old_string: "a" }],
  ["Edit", { file_path: "a.py", old_string: 1, new_string: "b" }],
  ["MultiEdit", { file_path: "a.py", edits: "a" }],
  ["MultiEdit", { file_path: "a.py", edits: ["a"] }],
  ["MultiEdit", { file_path: "a.py", edits: [{ old_string: "a", new_string: 2 }] }],
  ["Write", { file_path: "a.py" }],
])("%s with %j has no diff", (name, args) => {
  expect(fileDiff(name, args)).toBeNull();
});
