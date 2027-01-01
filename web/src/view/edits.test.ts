import type { TaskState } from "../protocol";
import { findEditRefusal } from "./edits";
import cases from "./edits.cases.json";
import { ACTIVE_STATUSES } from "./tasks";

test.each(cases.refusals)("a $case is refused as edit_refusal refuses it", ({ state, refusal }) => {
  expect(findEditRefusal(state as TaskState)).toEqual(refusal);
});

test("the active statuses are the protocol's, as the shared cases hold them", () => {
  expect([...ACTIVE_STATUSES].sort()).toEqual([...cases.active_statuses].sort());
});
