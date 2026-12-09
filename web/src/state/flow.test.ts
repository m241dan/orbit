/** The centre's view and the Flow view's own state: switching it and stepping its selection. */

import { findFlowLook, listFlowItems, NO_FLOW, stepFlowItem, switchCentreView } from "./flow";

test("alt+v switches the conversation to Flow, and back", () => {
  expect(switchCentreView("conversation")).toBe("flow");
  expect(switchCentreView("flow")).toBe("conversation");
});

test("the Flow view starts on Metro, filtering nothing", () => {
  expect(NO_FLOW).toEqual({ view: "conversation", tab: "metro", filter: "all" });
});

test.each<[string | null, 1 | -1, string | null]>([
  [null, 1, "a"],
  ["gone", -1, "a"],
  ["a", 1, "b"],
  ["c", 1, "c"],
  ["b", -1, "a"],
  ["a", -1, "a"],
])("from %s, stepping %s reaches %s", (selected, by, reached) => {
  expect(stepFlowItem(["a", "b", "c"], selected, by)).toBe(reached);
});

test("stepping through no items reaches none", () => {
  expect(stepFlowItem([], null, 1)).toBeNull();
});

test("the drawing dims while the link is down, and is live connected or before any link", () => {
  expect(findFlowLook({ kind: "reconnecting", url: "wss://cp/", since: 0 })).toBe("dimmed");
  expect(findFlowLook({ kind: "connected", url: "wss://cp/" })).toBe("live");
  expect(findFlowLook(null)).toBe("live");
});

test("Metro's items are its map's, and a listing tab's the tasks it lists, in order", () => {
  const metro = { columns: 7, rows: 0, lines: [], items: ["8", "14"], chips: CHIPS };
  const tasks = [
    { id: "3", task: { prompt: "Three" } },
    { id: "1", task: { prompt: "One" } },
  ];

  expect(listFlowItems({ tab: "metro", metro })).toEqual(["8", "14"]);
  expect(listFlowItems({ tab: "trace", tasks })).toEqual(["3", "1"]);
});

const CHIPS = { checks: "checks free", reviews: "0 reviews running" };
