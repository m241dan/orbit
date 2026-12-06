/** Which window h/j/k/l reach from each window. */

import { neighbors } from "./windows";

test.each([
  ["conversation", false, { j: "prompt" }],
  ["conversation", true, { j: "detail" }],
  ["detail", true, { k: "conversation", j: "prompt" }],
  ["prompt", false, { k: "conversation" }],
  ["prompt", true, { k: "conversation" }],
] as const)("from the %s, with the pane open %s, the keys reach %j", (selected, open, moves) => {
  expect(neighbors(selected, open)).toEqual(moves);
});
