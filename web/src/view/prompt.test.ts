/** The prompt's words and shape: whom it talks to, its title and placeholder, and its lines. */

import { role, WORKSPACE_ROLES } from "../testing/tabs";
import {
  busyNote,
  labelOf,
  PLANNER_LABEL,
  promptPlaceholder,
  promptRows,
  promptTitle,
  seatOf,
} from "./prompt";

test("the prompt talks to the conversational role whose tab is shown", () => {
  expect(seatOf(WORKSPACE_ROLES, "architect")).toEqual({
    name: "architect",
    label: "architect",
    lane: "architect",
  });
});

test.each([
  ["All", null],
  ["a role that isn't conversational", "coder"],
  ["a trigger's tab", "tab:review"],
])("on %s the prompt talks to the planner", (_name, shown) => {
  expect(seatOf(WORKSPACE_ROLES, shown)).toEqual({
    name: "planner",
    label: "planner",
    lane: "planner",
  });
});

test("the planner unlisted is labelled Planner in its own lane", () => {
  expect(seatOf([], null)).toEqual({ name: "planner", label: PLANNER_LABEL, lane: "planner" });
});

test("a role's label is the one its workspace lists", () => {
  expect(labelOf([{ ...role("architect", true), label: "Architect" }], "architect")).toBe(
    "Architect",
  );
});

test("a role not listed has no label", () => {
  expect(labelOf(WORKSPACE_ROLES, "ghost")).toBeNull();
});

test("the placeholder names the role", () => {
  expect(promptPlaceholder("Planner")).toBe("Press i to talk to Planner, esc to stop typing");
});

test.each([
  [false, false, "Prompt · planner"],
  [true, false, "Prompt · planner · busy"],
  [false, true, "Prompt · planner · read-only"],
  [true, true, "Prompt · planner · busy · read-only"],
])("the title while busy is %s and read-only %s reads %s", (busy, readOnly, title) => {
  expect(promptTitle("planner", busy, readOnly)).toBe(title);
});

test("the busy warning names the role answering", () => {
  expect(busyNote("Planner", "Architect")).toBe("Architect is busy");
});

test("the busy warning names the role itself when no one's known to answer", () => {
  expect(busyNote("Planner", null)).toBe("Planner is busy");
});

test.each([
  ["", 1],
  ["one line", 1],
  ["a\nb", 2],
  ["1\n2\n3\n4\n5\n6\n7\n8", 8],
  ["1\n2\n3\n4\n5\n6\n7\n8\n9\n10", 8],
])("the prompt holding %j shows %i lines", (text, rows) => {
  expect(promptRows(text)).toBe(rows);
});
