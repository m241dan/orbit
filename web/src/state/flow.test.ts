/** The centre's view and the Flow view's own state: switching it and stepping its selection. */

import {
  type Flow,
  findFlowLook,
  isFoldChosen,
  NO_FLOW,
  startFlow,
  stepFlowItem,
  switchCentreView,
  switchDimension,
  type WebGLSupport,
} from "./flow";

test("alt+v switches the conversation to Flow, and back", () => {
  expect(switchCentreView("conversation")).toBe("flow");
  expect(switchCentreView("flow")).toBe("conversation");
});

test("the Flow view starts on Metro in 2D, filtering nothing", () => {
  expect(NO_FLOW).toEqual({
    view: "conversation",
    tab: "metro",
    filter: "all",
    fold: null,
    dimension: "2d",
    webgl: "missing",
    window: "live",
  });
});

test.each<[string | null, WebGLSupport, string]>([
  [null, "available", "2d"],
  ["2d", "available", "2d"],
  ["3d", "available", "3d"],
  ["sideways", "available", "2d"],
  ["3d", "missing", "2d"],
])("stored %s with WebGL %s, Flow starts in %s", (stored, webgl, dimension) => {
  expect(startFlow(stored, webgl, null)).toEqual({ ...NO_FLOW, dimension, webgl });
});

test.each<[string | null, string]>([
  ["session", "session"],
  ["live", "live"],
  [null, "live"],
  ["yesterday", "live"],
])("stored window %s, Flow starts in %s", (stored, window) => {
  expect(startFlow(null, "available", stored).window).toBe(window);
});

test("v switches 2D to 3D, and back", () => {
  expect(switchDimension("2d")).toBe("3d");
  expect(switchDimension("3d")).toBe("2d");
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

test.each<[string, Partial<Flow>, boolean]>([
  ["chosen on Orbital", {}, true],
  ["chosen on another tab", { tab: "metro" }, true],
  ["not chosen with no fold", { fold: null }, false],
])("the summary of earlier work is %s", (_, change, chosen) => {
  const flow: Flow = { ...NO_FLOW, tab: "orbital", fold: "selected", ...change };

  expect(isFoldChosen(flow)).toBe(chosen);
});
