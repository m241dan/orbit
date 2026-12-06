/** The prompt's state: clearing it once accepted, and who answers in each lane. */

import { answeringAfter, NO_PROMPT, promptAccepted } from "./prompt";

const LANES = { planner: "planner", architect: "architect" };

test("an accepted prompt clears the box and the note", () => {
  const prompt = { ...NO_PROMPT, text: "  hello \n", note: "planner is busy" };

  expect(promptAccepted(prompt, "hello")).toEqual(NO_PROMPT);
});

test("an accepted prompt leaves the box as edited since", () => {
  const prompt = { ...NO_PROMPT, text: "hello there" };

  expect(promptAccepted(prompt, "hello")).toBe(prompt);
});

test("a message sent to a conversational role has it answer in its lane", () => {
  const sent = { type: "message_sent", agent: "architect", command_id: "c", text: "hi" } as const;

  expect(answeringAfter({}, sent, LANES)).toEqual({ architect: "architect" });
});

test("a message sent to a role not listed answers in no lane known", () => {
  const sent = { type: "message_sent", agent: "ghost", command_id: "c", text: "hi" } as const;
  const answering = {};

  expect(answeringAfter(answering, sent, LANES)).toBe(answering);
});

test("a lane once free has no one answering", () => {
  const freed = { type: "busy_changed", busy: false, lane: "planner" } as const;

  expect(answeringAfter({ planner: "planner", work: "x" }, freed, LANES)).toEqual({ work: "x" });
});

test("a lane named by none is the work lane", () => {
  const freed = { type: "busy_changed", busy: false } as const;

  expect(answeringAfter({ work: "x" }, freed, LANES)).toEqual({});
});

test("a lane growing busy keeps who answers", () => {
  const busy = { type: "busy_changed", busy: true, lane: "planner" } as const;
  const answering = { planner: "planner" };

  expect(answeringAfter(answering, busy, LANES)).toBe(answering);
});
