/** Moving through the conversation: activating it, its marks per tab, collapsing and hiding. */

import {
  activate,
  type Browsed,
  type Browsing,
  chooseMarked,
  escapeFrom,
  expandGroup,
  findCollapse,
  findGroupCollapse,
  findMark,
  forgetDropped,
  isAtFirst,
  keepGroupShown,
  leave,
  markEntry,
  marksShown,
  moveMark,
  NO_BROWSING,
  toggleEntry,
  toggleGroup,
} from "./browsing";

/** An entry `id` showing `text`, with `fields` set. */
function makeEntry(id: number, text = "one", fields: Partial<Browsed> = {}): Browsed {
  return {
    id,
    kind: "assistant",
    text,
    action: "toggle",
    tab: null,
    turn: null,
    scope: "all",
    ...fields,
  };
}

const shown = [makeEntry(1), makeEntry(2), makeEntry(3)];

/** Browsing active, marking the entry `id` of All. */
function marking(id: number): Browsing {
  return markEntry(NO_BROWSING, null, id);
}

test("activating marks the latest entry", () => {
  const active = activate(NO_BROWSING, null, shown);

  expect(active.focus).toBe("active");
  expect(findMark(active, null)).toBe(3);
});

test("activating keeps the mark the tab holds, and marks nothing in an empty tab", () => {
  expect(findMark(activate(leave(marking(1)), null, shown), null)).toBe(1);
  expect(findMark(activate(NO_BROWSING, null, []), null)).toBeNull();
});

test("moving the mark stays within the entries shown", () => {
  expect(findMark(moveMark(marking(2), null, shown, -1), null)).toBe(1);
  expect(findMark(moveMark(marking(1), null, shown, -1), null)).toBe(1);
  expect(findMark(moveMark(marking(3), null, shown, 1), null)).toBe(3);
});

test("moving a mark on no entry shown leaves it be", () => {
  const browsing = marking(9);

  expect(moveMark(browsing, null, shown, 1)).toBe(browsing);
});

test("only a mark on the first entry is at the first", () => {
  expect(isAtFirst(marking(1), null, shown)).toBe(true);
  expect(isAtFirst(marking(2), null, shown)).toBe(false);
  expect(isAtFirst(NO_BROWSING, null, [])).toBe(false);
});

test("esc leaves, holding the mark, and esc again lets go of it", () => {
  const left = escapeFrom(marking(2), null);
  expect(left.focus).toBe("left");
  expect(findMark(left, null)).toBe(2);

  expect(findMark(escapeFrom(left, null), null)).toBeNull();
});

test("each tab holds its own mark", () => {
  const both = markEntry(marking(1), "coder", 2);

  expect(findMark(both, null)).toBe(1);
  expect(findMark(both, "coder")).toBe(2);
  expect(findMark(escapeFrom(leave(both), "coder"), null)).toBe(1);
});

test("leaving what's left already is the very same browsing", () => {
  expect(leave(NO_BROWSING)).toBe(NO_BROWSING);
});

test.each([
  ["one line", makeEntry(1, "one"), null],
  ["several lines", makeEntry(1, "one\ntwo"), "expanded"],
  ["a tool call of several lines", makeEntry(1, "one\ntwo", { action: "inspect" }), null],
  [
    "a prompt of 16 lines",
    makeEntry(1, Array(16).fill("x").join("\n"), { kind: "prompt" }),
    "collapsed",
  ],
])("an entry of %s starts %s", (_case, entry, collapse) => {
  expect(findCollapse(NO_BROWSING, entry)).toBe(collapse);
});

test("toggling collapses an expanded entry, and expands it again", () => {
  const entry = makeEntry(1, "one\ntwo");
  const collapsed = toggleEntry(NO_BROWSING, entry);

  expect(findCollapse(collapsed, entry)).toBe("collapsed");
  expect(findCollapse(toggleEntry(collapsed, entry), entry)).toBe("expanded");
});

test("toggling an entry that can't collapse leaves the browsing be", () => {
  expect(toggleEntry(NO_BROWSING, makeEntry(1))).toBe(NO_BROWSING);
});

test("choosing the marked entry toggles it, and choosing with no mark shown does nothing", () => {
  const entries = [makeEntry(1, "one\ntwo")];

  expect(findCollapse(chooseMarked(marking(1), null, entries), makeEntry(1, "one\ntwo"))).toBe(
    "collapsed",
  );
  expect(chooseMarked(NO_BROWSING, null, entries)).toBe(NO_BROWSING);
});

test("hiding thinking moves a hidden mark to the entry before it", () => {
  const entries = [makeEntry(1), makeEntry(2, "hmm", { turn: "t1" }), makeEntry(3)];

  expect(findMark(marksShown(marking(2), entries, "hidden"), null)).toBe(1);
});

test("hiding thinking moves a hidden mark on the first entry to the first shown", () => {
  const entries = [makeEntry(1, "hmm", { turn: "t1" }), makeEntry(2)];

  expect(findMark(marksShown(marking(1), entries, "hidden"), null)).toBe(2);
});

test("hiding thinking keeps a mark on an entry still shown, and drops one with none shown", () => {
  const entries = [makeEntry(1), makeEntry(2, "hmm", { turn: "t1", tab: "coder" })];
  const both = markEntry(marking(1), "coder", 2);

  const hidden = marksShown(both, entries, "hidden");

  expect(findMark(hidden, null)).toBe(1);
  expect(findMark(hidden, "coder")).toBeNull();
});

test("dropping the oldest entries moves marks on them to the oldest each tab still shows", () => {
  const kept = [
    makeEntry(3, "one", { tab: "coder" }),
    makeEntry(4),
    makeEntry(5, "x", { turn: "t" }),
  ];
  const browsing = {
    ...NO_BROWSING,
    marks: new Map<string | null, number>([
      [null, 1],
      ["coder", 2],
      ["review", 2],
    ]),
  };

  const forgotten = forgetDropped(browsing, kept, "shown", "oldest");

  expect([...forgotten.marks]).toEqual([
    [null, 3],
    ["coder", 3],
  ]);
});

test("dropping the newest entries moves marks on them to the newest each tab still shows", () => {
  const kept = [makeEntry(3), makeEntry(4), makeEntry(5, "x", { turn: "t" })];

  expect(findMark(forgetDropped(marking(9), kept, "hidden", "newest"), null)).toBe(4);
});

test("dropping entries keeps marks and collapses on those kept, and forgets the others' collapses", () => {
  const long = "one\ntwo";
  const kept = [makeEntry(3, long)];
  const browsing = toggleEntry(toggleEntry(marking(3), makeEntry(3, long)), makeEntry(1, long));

  const forgotten = forgetDropped(browsing, kept, "shown", "oldest");

  expect(findMark(forgotten, null)).toBe(3);
  expect([...forgotten.collapses.keys()]).toEqual([3]);
});

test.each([
  [true, "expanded"],
  [false, "collapsed"],
] as const)("a group left alone that runs: %s starts %s", (running, collapse) => {
  expect(findGroupCollapse(NO_BROWSING, { id: 4, running })).toBe(collapse);
});

test("toggling a group collapses it while it runs, and expands it again once it's finished", () => {
  const collapsed = toggleGroup(NO_BROWSING, { id: 4, running: true });
  expect(findGroupCollapse(collapsed, { id: 4, running: true })).toBe("collapsed");

  const expanded = toggleGroup(collapsed, { id: 4, running: false });
  expect(findGroupCollapse(expanded, { id: 4, running: false })).toBe("expanded");
});

test("expanding a collapsed group expands it, and an expanded one stays the very same", () => {
  const group = { id: 4, running: false };
  const expanded = expandGroup(NO_BROWSING, group);

  expect(findGroupCollapse(expanded, group)).toBe("expanded");
  expect(expandGroup(expanded, group)).toBe(expanded);
});

test("a group kept as it shows stays expanded once it finishes, unless it was left collapsed", () => {
  const kept = keepGroupShown(NO_BROWSING, { id: 4, running: true });
  expect(findGroupCollapse(kept, { id: 4, running: false })).toBe("expanded");

  const collapsed = toggleGroup(NO_BROWSING, { id: 4, running: true });
  expect(keepGroupShown(collapsed, { id: 4, running: true })).toBe(collapsed);
});
