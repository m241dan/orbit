/** Which window h/j/k/l reach from each window. */

import { neighbors } from "./windows";

test.each([
  ["conversation", false, { j: "prompt", l: "tasks" }],
  ["conversation", true, { j: "detail" }],
  ["detail", true, { k: "conversation", j: "prompt" }],
  ["prompt", false, { k: "conversation", l: "steps" }],
  ["prompt", true, { k: "conversation" }],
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

test.each([
  ["tasks", { h: "conversation", j: "prompt" }],
  ["prompt", { k: "conversation" }],
  ["conversation", { j: "prompt", l: "tasks" }],
] as const)("on Reviews, from the %s the keys skip the steps and agents", (selected, moves) => {
  expect(neighbors(selected, false, "shown", ["tasks"])).toEqual(moves);
});

test.each([
  ["conversation", { j: "prompt", l: "steps" }],
  ["steps", { h: "prompt", j: "prompt" }],
  ["prompt", { k: "conversation", l: "steps" }],
] as const)("on Checks, from the %s the keys skip the task list", (selected, moves) => {
  expect(neighbors(selected, false, "shown", ["steps"])).toEqual(moves);
});

test.each([
  ["flow", "shown", ["tasks", "steps", "agents"], { l: "tasks" }],
  ["flow", "hidden", ["tasks", "steps", "agents"], {}],
  ["tasks", "shown", ["tasks", "steps", "agents"], { h: "flow", j: "steps" }],
  ["steps", "shown", ["tasks", "steps", "agents"], { h: "flow", k: "tasks", j: "agents" }],
  ["agents", "shown", ["tasks", "steps", "agents"], { h: "flow", k: "steps" }],
  ["steps", "shown", ["steps"], { h: "flow", j: "flow" }],
  ["flow", "shown", ["steps"], { l: "steps" }],
] as const)(
  "with Flow shown, from the %s, the sidebar %s, Flow takes the conversation's and prompt's place",
  (selected, sidebar, shown, moves) => {
    expect(neighbors(selected, false, sidebar, shown, "flow")).toEqual(moves);
  },
);
