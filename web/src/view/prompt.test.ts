/** The prompt's words: whom it talks to, its title and placeholder, and what sending does. */

import { role, WORKSPACE_ROLES } from "../testing/tabs";
import {
  buildSubmission,
  busyNote,
  findLabel,
  findSeat,
  PLANNER_LABEL,
  promptPlaceholder,
  promptTitle,
  type Sending,
  type Submission,
} from "./prompt";

test("the prompt talks to the conversational role whose tab is shown", () => {
  expect(findSeat(WORKSPACE_ROLES, "architect")).toEqual({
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
  expect(findSeat(WORKSPACE_ROLES, shown)).toEqual({
    name: "planner",
    label: "planner",
    lane: "planner",
  });
});

test("the planner unlisted is labelled Planner in its own lane", () => {
  expect(findSeat([], null)).toEqual({ name: "planner", label: PLANNER_LABEL, lane: "planner" });
});

test("a role's label is the one its workspace lists", () => {
  expect(findLabel([{ ...role("architect", true), label: "Architect" }], "architect")).toBe(
    "Architect",
  );
});

test("a role not listed has no label", () => {
  expect(findLabel(WORKSPACE_ROLES, "ghost")).toBeNull();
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

const SPEC = { name: "spec.md", mediaType: "text/markdown", size: 2, content: "aGk=" };

const SENDING: Sending = {
  text: "hello",
  files: [],
  seat: { name: "planner", label: "Planner", lane: "planner" },
  readOnly: false,
  busy: false,
  answering: null,
};

test.each<[string, Partial<Sending>, Submission]>([
  ["empty text", { text: "" }, { kind: "none" }],
  ["blank text", { text: "  \n " }, { kind: "none" }],
  ["a session viewed read-only", { readOnly: true }, { kind: "none" }],
  ["read-only while busy", { readOnly: true, busy: true }, { kind: "none" }],
  ["a busy lane", { busy: true }, { kind: "warn", note: "Planner is busy" }],
  [
    "a busy lane another role answers in",
    { busy: true, answering: "Architect" },
    { kind: "warn", note: "Architect is busy" },
  ],
  [
    "a free lane",
    {},
    { kind: "send", agent: "planner", lane: "planner", text: "hello", files: [] },
  ],
  [
    "padded text",
    { text: "  hi\n" },
    { kind: "send", agent: "planner", lane: "planner", text: "hi", files: [] },
  ],
  ["blank text while busy", { text: " ", busy: true }, { kind: "none" }],
  [
    "only a file",
    { text: " ", files: [SPEC] },
    { kind: "send", agent: "planner", lane: "planner", text: "", files: [SPEC] },
  ],
  ["only a file while read-only", { text: "", files: [SPEC], readOnly: true }, { kind: "none" }],
  [
    "only a file while busy",
    { text: "", files: [SPEC], busy: true },
    { kind: "warn", note: "Planner is busy" },
  ],
])("sending the prompt with %s does %j", (_name, sending, submission) => {
  expect(buildSubmission({ ...SENDING, ...sending })).toEqual(submission);
});
