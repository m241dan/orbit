/** Finding a workspace by its id. */

import { findWorkspace } from "./workspaces";

const FIRST = { id: "w1", label: "first" };
const SECOND = { id: "w2", label: "second" };
const DUPLICATE = { id: "w1", label: "duplicate" };

test("the workspace with an id is found among the workspaces", () => {
  expect(findWorkspace([FIRST, SECOND], "w2")).toBe(SECOND);
});

test("the first workspace of a duplicated id wins", () => {
  expect(findWorkspace([FIRST, SECOND, DUPLICATE], "w1")).toBe(FIRST);
});

test("no workspace is found for a null id", () => {
  expect(findWorkspace([FIRST, SECOND], null)).toBeNull();
});

test("no workspace is found for an id none has", () => {
  expect(findWorkspace([FIRST, SECOND], "w3")).toBeNull();
});

test("the same array of workspaces is found through again", () => {
  const workspaces = [FIRST, SECOND];
  expect(findWorkspace(workspaces, "w1")).toBe(FIRST);
  expect(findWorkspace(workspaces, "w2")).toBe(SECOND);
});

test("a new array of workspaces is indexed afresh", () => {
  const before = [FIRST];
  expect(findWorkspace(before, "w2")).toBeNull();
  const after = [...before, SECOND];
  expect(findWorkspace(after, "w2")).toBe(SECOND);
});
