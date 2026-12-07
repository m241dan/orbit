/** Which window h/j/k/l reach from each window. */

import { neighbors } from "./windows";

test.each([
  ["conversation", false, { j: "prompt", l: "tasks" }],
  ["conversation", true, { j: "detail", l: "tasks" }],
  ["detail", true, { k: "conversation", j: "prompt", l: "tasks" }],
  ["prompt", false, { k: "conversation", l: "steps" }],
  ["prompt", true, { k: "conversation", l: "steps" }],
  ["tasks", false, { h: "conversation", j: "steps" }],
  ["steps", false, { h: "prompt", k: "tasks", j: "agents" }],
  ["agents", false, { h: "prompt", k: "steps" }],
] as const)("from the %s, with the pane open %s, the keys reach %j", (selected, open, moves) => {
  expect(neighbors(selected, open, "shown")).toEqual(moves);
});

test.each([
  ["conversation", false, { j: "prompt" }],
  ["detail", true, { k: "conversation", j: "prompt" }],
  ["prompt", false, { k: "conversation" }],
  ["steps", false, { h: "prompt" }],
  ["agents", false, { h: "prompt" }],
] as const)("with the sidebar hidden, from the %s the keys skip it", (selected, open, moves) => {
  expect(neighbors(selected, open, "hidden")).toEqual(moves);
});
