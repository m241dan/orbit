/** The centre's view and the Flow view's own state: switching, keeping and stepping its selection. */

import type { TaskState } from "../protocol";
import { findFlowLook, keepFlowSelection, NO_FLOW, stepFlowItem, switchCentreView } from "./flow";

const TASKS: TaskState[] = [{ id: "8", task: { prompt: "Eight" } }];

test("alt+v switches the conversation to Flow, and back", () => {
  expect(switchCentreView("conversation")).toBe("flow");
  expect(switchCentreView("flow")).toBe("conversation");
});

test("the Flow view starts on Metro, filtering nothing, with nothing selected", () => {
  expect(NO_FLOW).toEqual({ view: "conversation", tab: "metro", filter: "all", selected: null });
});

test("a selected task still listed is kept, the very same Flow", () => {
  const flow = { ...NO_FLOW, selected: "8" };

  expect(keepFlowSelection(flow, TASKS)).toBe(flow);
  expect(keepFlowSelection(NO_FLOW, TASKS)).toBe(NO_FLOW);
});

test("a selected task that's gone is dropped", () => {
  expect(keepFlowSelection({ ...NO_FLOW, selected: "9" }, TASKS).selected).toBeNull();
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
